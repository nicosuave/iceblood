"""Random MATCH_RECOGNIZE queries on small tables, against two other opinions: DuckDB 2.1 (when this Python has it) and
a plain backtracking matcher below, written from the standard's rules with no cleverness.

usage: compare.py BINARY [SEED] [COUNT] [cores | runs | windows]

With "cores" each query is about one partition of 300,000 rows, and iceblood on one core has the other opinion.
With "windows" row patterns are in window functions, and only the plain matcher answers them too.
With "runs" the rows change slowly, so that one variable holds for long, and iceblood without leaps has it."""
import csv, io, os, random, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor

try:
    import duckdb
    if tuple(int(n) for n in duckdb.__version__.split(".")[:2]) < (2, 1):
        duckdb = None
except ImportError:
    duckdb = None

BINARY = sys.argv[1]
SEED = int(sys.argv[2]) if len(sys.argv) > 2 else 1
COUNT = int(sys.argv[3]) if len(sys.argv) > 3 else 3000
HOME = os.path.join(os.environ.get("ICEBLOOD_TESTS") or os.path.join(tempfile.gettempdir(), "iceblood-tests"), "match")
os.makedirs(HOME, exist_ok=True)
VARIABLES = ["a", "b", "c"]
OPERATORS = {"<": lambda l, r: l < r, "<=": lambda l, r: l <= r, "=": lambda l, r: l == r, "<>": lambda l, r: l != r, ">": lambda l, r: l > r}


class TooHard(Exception):
    pass


class Refused(Exception):
    pass


# ---- A row pattern: how it is written, and what it matches ----


def pattern(r, depth):
    kind = r.random()
    if depth == 0 or kind < 0.3:
        return ("row", r.choice(VARIABLES))
    if kind < 0.6:
        return ("seq", [pattern(r, depth - 1) for _ in range(r.randint(2, 3))])
    if kind < 0.72:
        return ("or", [pattern(r, depth - 1) for _ in range(2)])
    if kind < 0.94:
        least, most = r.choice([(0, None), (0, None), (1, None), (1, None), (0, 1), (2, 2), (1, 2), (0, 2), (2, None), (2, 3)])
        return ("many", pattern(r, depth - 1), least, most, r.random() < 0.3)
    if kind < 0.97:
        return ("any order", [("row", v) for v in r.sample(VARIABLES, r.randint(2, 3))])
    return ("hidden", pattern(r, depth - 1))


def written(p):
    match p:
        case ("row", v):
            return v
        case ("front",):
            return "^"
        case ("back",):
            return "$"
        case ("seq", parts):
            return "(" + " ".join(map(written, parts)) + ")"
        case ("or", parts):
            return "(" + " | ".join(map(written, parts)) + ")"
        case ("any order", parts):
            return "PERMUTE(" + ", ".join(map(written, parts)) + ")"
        case ("hidden", q):
            return "{- " + written(q) + " -}"
        case ("many", q, least, most, lazy):
            mark = {(0, None): "*", (1, None): "+", (0, 1): "?"}.get((least, most))
            mark = mark or ("{%d}" % least if least == most else "{%d,%s}" % (least, "" if most is None else most))
            return "(" + written(q) + ")" + mark + ("?" if lazy else "")


def variables(p):
    if p[0] == "row":
        return {p[1]}
    if p[0] in ("seq", "or", "any order"):
        return set().union(*map(variables, p[1]))
    return variables(p[1]) if p[0] in ("many", "hidden") else set()


def has_hidden(p):
    if p[0] in ("seq", "or"):
        return any(map(has_hidden, p[1]))
    return p[0] == "hidden" or p[0] == "many" and has_hidden(p[1])


def may_be_empty(p):
    if p[0] == "many":
        return p[2] == 0 or may_be_empty(p[1])
    if p[0] in ("row", "any order"):
        return False
    return p[0] in ("front", "back") or (any if p[0] == "or" else all)(may_be_empty(q) for q in (p[1] if p[0] in ("seq", "or") else [p[1]]))


def repeats_nothing(p):
    """Whether something that may match no row is repeated. DuckDB tries further ways after such a round, where the
    standard, Perl and this end the repetition."""
    if p[0] == "many":
        return may_be_empty(p[1]) and p[3] != 1 or repeats_nothing(p[1])
    return p[0] in ("seq", "or", "hidden") and any(map(repeats_nothing, p[1] if p[0] != "hidden" else [p[1]]))


def orders(parts):
    if len(parts) == 1:
        return [parts]
    return [[parts[i]] + rest for i in range(len(parts)) for rest in orders(parts[:i] + parts[i + 1 :])]


def ways(p, at, taken, hidden, m):
    """All ways to match p from row at, best first: the rows taken as (variable, hidden)."""
    m.steps += 1
    if m.steps > 60000:
        raise TooHard
    match p:
        case ("row", v):
            if at < min(len(m.rows), m.start + m.reach):
                now = taken + [(v, hidden)]
                if m.holds(v, now):
                    yield now
        case ("front",):
            if at == 0:
                yield taken
        case ("back",):
            if at == len(m.rows):
                yield taken
        case ("seq", parts):
            if not parts:
                yield taken
            else:
                for one in ways(parts[0], at, taken, hidden, m):
                    yield from ways(("seq", parts[1:]), at + len(one) - len(taken), one, hidden, m)
        case ("or", parts):
            for q in parts:
                yield from ways(q, at, taken, hidden, m)
        case ("any order", parts):
            for q in orders(parts):
                yield from ways(("seq", q), at, taken, hidden, m)
        case ("hidden", q):
            yield from ways(q, at, taken, True, m)
        case ("many", q, least, most, lazy):
            if least == 0 and lazy:
                yield taken
            if most is None or most > 0:
                for one in ways(q, at, taken, hidden, m):
                    if len(one) == len(taken) and least == 0:
                        # Doing nothing once more ends it.
                        yield one
                        continue
                    left = ("many", q, max(least - 1, 0), None if most is None else most - 1, lazy)
                    yield from ways(left, at + len(one) - len(taken), one, hidden, m)
            if least == 0 and not lazy:
                yield taken


# ---- Expressions: how they are written, and their value ----
# A value is a function of a view: the rows of the partition, where the match starts, what was taken, which of the rows
# taken is the current one, the variable being defined and the match's number.


class View:
    def __init__(self, m, start, taken, current, defined, number):
        self.m, self.start, self.taken, self.current, self.defined, self.number = m, start, taken, current, defined, number

    def places(self, v, final):
        last = len(self.taken) if final else self.current + 1
        return [i for i in range(last) if v is None or self.taken[i][0] in self.m.sets.get(v, {v})]

    def value(self, place, by, column):
        i = self.start + place + by
        return self.m.rows[i][column] if 0 <= i < len(self.m.rows) else None


def navigation(r, define):
    """One value about rows of the match."""
    v = r.choice([None, None] + VARIABLES + ["u"])
    column = r.choice(["x", "x", "y"])
    name = column if v is None else f"{v}.{column}"
    final, word = False, ""
    if not define and r.random() < 0.4:
        final, word = r.choice([(True, "FINAL "), (False, "RUNNING ")])
    kind = r.random()
    if kind < 0.25:
        return name, v, lambda w: at(w, w.places(v, False), -1, 0, column)
    if kind < 0.45:
        by = r.choice([0, 1, 1, 1, 2])
        ahead = r.random() < 0.4
        text = ("NEXT" if ahead else "PREV") + (f"({name})" if by == 1 else f"({name}, {by})")
        return text, v, lambda w: at(w, w.places(v, False), -1, by if ahead else -by, column)
    if kind < 0.75:
        n = r.choice([0, 0, 0, 1, 2])
        first = r.random() < 0.5
        text = word + ("FIRST" if first else "LAST") + (f"({name}, {n})" if n else f"({name})")
        by = 0
        if r.random() < 0.3 and not word:
            by = r.choice([-2, -1, 1])
            text = f"{'NEXT' if by > 0 else 'PREV'}({text}, {abs(by)})"
        return text, v, lambda w: at(w, w.places(v, final), n if first else -1 - n, by, column)
    how = r.choice(["count", "sum", "min", "max", "count(*)"])
    if how == "count(*)":
        return word + how, None, lambda w: len(w.places(None, final))
    return f"{word}{how}({name})", v, lambda w: total(how, [w.value(i, 0, column) for i in w.places(v, final)])


def at(w, places, n, by, column):
    return w.value(places[n], by, column) if -len(places) <= n < len(places) else None


def total(how, values):
    values = [x for x in values if x is not None]
    if how == "count":
        return len(values)
    return {"sum": sum, "min": min, "max": max}[how](values) if values else None


def condition(r, depth=1):
    if depth and r.random() < 0.3:
        (left, f), (right, g) = condition(r, 0), condition(r, 0)
        if r.random() < 0.6:
            return f"({left}) AND ({right})", lambda w: both(f(w), g(w))
        return f"({left}) OR ({right})", lambda w: negated(both(negated(f(w)), negated(g(w))))
    kind = r.random()
    if kind < 0.05:
        return "true", lambda w: True
    if kind < 0.1:
        n = r.randint(1, 3)
        return f"MATCH_NUMBER() <= {n}", lambda w: w.number <= n
    if kind < 0.15:
        v = r.choice(VARIABLES)
        return f"PREV(CLASSIFIER()) = '{v}'", lambda w: None if w.current == 0 else w.taken[w.current - 1][0] == v
    text, _, f = navigation(r, True) if kind < 0.6 else ("x", None, lambda w: at(w, w.places(None, False), -1, 0, "x"))
    if kind > 0.95:
        return f"{text} IS NULL", lambda w: f(w) is None
    op = r.choice(list(OPERATORS))
    if r.random() < 0.4:
        n = r.randint(0, 6)
        return f"{text} {op} {n}", lambda w: compared(op, f(w), n)
    other, _, g = navigation(r, True)
    return f"{text} {op} {other}", lambda w: compared(op, f(w), g(w))


def compared(op, l, r):
    return None if l is None or r is None else OPERATORS[op](l, r)


def both(l, r):
    return False if l is False or r is False else None if l is None or r is None else True


def negated(x):
    return None if x is None else not x


def measure(r, one):
    kind = r.random()
    if kind < 0.15:
        return "CLASSIFIER()", lambda w: w.taken[w.current][0] if w.current >= 0 else None
    if kind < 0.25:
        return "MATCH_NUMBER()", lambda w: w.number
    if kind < 0.32:
        return "string_agg(CLASSIFIER(), '')", lambda w: "".join(w.taken[i][0] for i in w.places(None, False)) or None
    if kind < 0.39:
        v = r.choice(VARIABLES)
        return f"count(DISTINCT {v}.x)", lambda w: len({w.value(i, 0, "x") for i in w.places(v, False)} - {None})
    text, _, f = navigation(r, False)
    if kind < 0.5:
        other, _, g = navigation(r, False)
        return f"{text} + {other}", lambda w: None if f(w) is None or g(w) is None else f(w) + g(w)
    return text, f


# ---- The plain matcher ----


class Matcher:
    def __init__(self, case, rows):
        self.case, self.rows, self.sets, self.steps = case, rows, case.sets, 0
        # How many rows a match may have.
        self.reach = getattr(case, "reach", None) or len(rows)
        # The matches by their first rows.
        self.found = {}

    def holds(self, v, taken):
        test = self.case.tests.get(v)
        return test is None or test(View(self, self.start, taken, len(taken) - 1, v, self.number)) is True

    def run(self):
        c, out, self.number, self.start = self.case, [], 1, 0
        matched = set()
        while self.start < len(self.rows):
            taken = next(ways(c.pattern, self.start, [], False, self), None)
            s = self.start
            if taken is None:
                if c.rows == "unmatched" and s not in matched:
                    out.append(self.line(s, None))
                self.start += 1
                continue
            matched.update(range(s, s + len(taken)))
            self.found[s] = View(self, s, taken, len(taken) - 1, None, self.number)
            if c.rows == "one":
                out.append(self.line(s, View(self, s, taken, len(taken) - 1, None, self.number)))
            elif not taken:
                if c.rows in ("empty", "unmatched"):
                    out.append(self.line(s, View(self, s, taken, -1, None, self.number)))
            else:
                for i, (_, hidden) in enumerate(taken):
                    if not hidden:
                        out.append(self.line(s + i, View(self, s, taken, i, None, self.number)))
            self.number += 1
            if not taken or c.skip == "next":
                self.start += 1
            elif c.skip == "past":
                self.start += len(taken)
            else:
                end, v = c.skip
                places = [i for i, (name, _) in enumerate(taken) if name in self.sets.get(v, {v})]
                if not places or places[0 if end == "FIRST" else -1] == 0:
                    raise Refused
                self.start += places[0 if end == "FIRST" else -1]
        return out

    def line(self, i, w):
        row = self.rows[i]
        said = [None if w is None else f(w) for _, f in self.case.measures]
        return [row["p"]] + said if self.case.rows == "one" else [row["p"], row["o"]] + said + [row["x"], row["y"]]


class Case:
    def __init__(self, seed):
        r = random.Random(seed)
        self.rows = r.choice(["one", "one", "all", "empty", "unmatched"])
        self.pattern = pattern(r, r.randint(1, 3))
        if self.rows == "unmatched":
            while has_hidden(self.pattern):
                self.pattern = pattern(r, r.randint(1, 3))
        if r.random() < 0.08:
            self.pattern = ("seq", [("front",), self.pattern])
        if r.random() < 0.08:
            self.pattern = ("seq", [self.pattern, ("back",)])
        # Every variable must be in the pattern for conditions to name it.
        for v in VARIABLES:
            if v not in variables(self.pattern):
                self.pattern = ("seq", [self.pattern, ("many", ("row", v), 0, r.choice([None, 1]), r.random() < 0.3)])
        self.sets = {"u": set(r.sample(VARIABLES, 2))}
        chosen = {v: condition(r) for v in VARIABLES if r.random() < 0.8} or {"a": condition(r)}
        self.tests = {v: f for v, (_, f) in chosen.items()}
        self.measures = [measure(r, self.rows == "one") for _ in range(r.randint(1, 4))]
        self.skip = r.choice(["past", "past", "past", "next", "next", (r.choice(["FIRST", "LAST"]), r.choice(VARIABLES + ["u"]))])
        small = lambda: None if r.random() < 0.1 else r.randint(0, 6)
        self.data = [dict(p=p, o=o, x=small(), y=small()) for p in range(r.randint(1, 3)) for o in range(r.randint(1, 9))]
        self.long = r.random() < 0.02 and duckdb
        mixed = r.sample(self.data, len(self.data))
        values = ", ".join("(%d, %d, %s, %s)" % (d["p"], d["o"], *(f"{d[c]}::INT" if d[c] is not None else "NULL::INT" for c in "xy")) for d in mixed)
        rows = {"one": "ONE ROW PER MATCH", "all": "ALL ROWS PER MATCH OMIT EMPTY MATCHES", "empty": "ALL ROWS PER MATCH SHOW EMPTY MATCHES", "unmatched": "ALL ROWS PER MATCH WITH UNMATCHED ROWS"}[self.rows]
        skip = {"past": "PAST LAST ROW", "next": "TO NEXT ROW"}.get(self.skip) or f"TO {self.skip[0]} {self.skip[1]}"
        table = f"SELECT * FROM (VALUES {values}) v(p, o, x, y)"
        if self.long:
            # Rows for several batches, only for DuckDB to compare.
            (n, cut), k = r.choice([(5000, 100000), (20000, 50), (20000, 700), (100000, 200)]), r.randint(1, 1000)
            # From every row on, one long partition would have millions of rows in its answer.
            cut = min(cut, 50) if self.skip == "next" else cut
            table = f"SELECT i // {cut} AS p, i AS o, CASE WHEN i % 13 <> 5 THEN (i * i * 31 + i * {k}) % 11 % 7 END AS x, (i * 5 + i * i * {k}) % 17 % 7 AS y FROM range({n}) s(i)"
        self.sql = (
            f"SELECT * FROM ({table}) t MATCH_RECOGNIZE (PARTITION BY p ORDER BY o MEASURES "
            + ", ".join(f"{text} AS m{i}" for i, (text, _) in enumerate(self.measures))
            + f" {rows} AFTER MATCH SKIP {skip} PATTERN ({written(self.pattern)}) SUBSET u = ({', '.join(sorted(self.sets['u']))}) DEFINE "
            + ", ".join(f"{v} AS {text}" for v, (text, _) in chosen.items())
            + ")"
        )

    def plainly(self):
        out = []
        if self.long:
            return None
        try:
            for p in sorted({d["p"] for d in self.data}):
                out += Matcher(self, [d for d in self.data if d["p"] == p]).run()
        except Refused:
            return "error"
        except TooHard:
            return None
        return shown(out)


def plain_pattern(r):
    p = pattern(r, r.randint(1, 3))
    return plain_pattern(r) if has_hidden(p) else p


def drawn(make):
    """What `make` draws, without the number of the match, which windows don't have, or what they can't compute."""
    while True:
        text, f = make()
        if not any(x in text for x in ("MATCH_NUMBER", "string_agg", "DISTINCT")):
            return text, f


class WindowCase:
    """Functions and measures over a window with a row pattern."""

    def __init__(self, seed):
        r = random.Random(seed)
        self.rows = "one"
        self.pattern = plain_pattern(r)
        for v in VARIABLES:
            if v not in variables(self.pattern):
                self.pattern = ("seq", [self.pattern, ("many", ("row", v), 0, r.choice([None, 1]), False)])
        self.sets = {"u": set(r.sample(VARIABLES, 2))}
        chosen = {v: drawn(lambda: condition(r)) for v in VARIABLES if r.random() < 0.8} or {"a": drawn(lambda: condition(r))}
        self.tests = {v: f for v, (_, f) in chosen.items()}
        self.measures = [drawn(lambda: measure(r, True)) for _ in range(r.randint(1, 3))]
        self.skip = r.choice(["past", "past", "next", "next", (r.choice(["FIRST", "LAST"]), r.choice(VARIABLES + ["u"]))])
        end = r.choice([None, None, 0, 1, 2, 4])
        self.reach = None if end is None else end + 1
        small = lambda: None if r.random() < 0.1 else r.randint(0, 6)
        self.data = [dict(p=p, o=o, x=small(), y=small()) for p in range(r.randint(1, 3)) for o in range(r.randint(1, 9))]
        values = ", ".join("(%d, %d, %s, %s)" % (d["p"], d["o"], *(f"{d[c]}::INT" if d[c] is not None else "NULL::INT" for c in "xy")) for d in r.sample(self.data, len(self.data)))
        skip = {"past": "PAST LAST ROW", "next": "TO NEXT ROW"}.get(self.skip) or f"TO {self.skip[0]} {self.skip[1]}"
        x = lambda w: [w.value(i, 0, "x") for i in w.places(None, True)]
        nth = lambda n: lambda w: x(w)[n] if -len(x(w)) <= n < len(x(w)) else None
        # Each with what it is without a match.
        known = [("sum(x)", lambda w: total("sum", x(w)), None), ("count(x)", lambda w: total("count", x(w)), 0), ("count(*)", lambda w: len(x(w)), 0), ("max(x)", lambda w: total("max", x(w)), None), ("first_value(x)", nth(0), None), ("last_value(x)", nth(-1), None), ("nth_value(x, 2)", nth(1), None)]
        self.calls = r.sample(known, r.randint(1, 3)) + [(f"m{i}", f, None) for i, (_, f) in enumerate(self.measures)]
        self.sql = (
            "SELECT p, o, " + ", ".join(f"{text} OVER w" for text, _, _ in self.calls) + f", row_number() OVER w FROM (VALUES {values}) v(p, o, x, y) WINDOW w AS (PARTITION BY p ORDER BY o MEASURES "
            + ", ".join(f"{text} AS m{i}" for i, (text, _) in enumerate(self.measures))
            + f" ROWS BETWEEN CURRENT ROW AND {'UNBOUNDED' if end is None else end} FOLLOWING AFTER MATCH SKIP {skip} INITIAL PATTERN ({written(self.pattern)}) SUBSET u = ({', '.join(sorted(self.sets['u']))}) DEFINE "
            + ", ".join(f"{v} AS {text}" for v, (text, _) in chosen.items())
            + ")"
        )

    def plainly(self):
        out = []
        try:
            for p in sorted({d["p"] for d in self.data}):
                rows = [d for d in self.data if d["p"] == p]
                m = Matcher(self, rows)
                m.run()
                for i, d in enumerate(rows):
                    out.append([p, d["o"]] + [f(m.found[i]) if i in m.found else none for _, f, none in self.calls] + [i + 1])
        except Refused:
            return "error"
        except TooHard:
            return None
        return shown(out)


def on_windows(seed):
    case = WindowCase(seed)
    plain = case.plainly()
    if plain is None:
        return None, case.sql
    mine = iceblood(case.sql)
    if isinstance(mine, str) and mine.startswith("error") and plain == "error":
        return "error", case.sql
    return mine == plain, f"{case.sql}\nplain    {str(plain)[:600]}\niceblood {str(mine)[:600]}"


def shown(rows):
    return sorted(["NULL" if x is None else str(x) for x in row] for row in rows)


def iceblood(sql, *more):
    p = subprocess.run([BINARY, "--folder", HOME, *more, sql], capture_output=True, text=True, timeout=60)
    if p.returncode not in (0, 1):
        return f"crash {p.returncode} {p.stderr[:300]}"
    if p.returncode:
        return "error " + p.stderr.strip()
    return sorted(list(csv.reader(io.StringIO(p.stdout)))[1:])


def of_duckdb(sql):
    try:
        return shown(duckdb.connect().execute(sql).fetchall())
    except duckdb.Error as e:
        return "error " + str(e).split("\n")[0]


def one(seed):
    case = Case(seed)
    mine, plain = iceblood(case.sql), case.plainly()
    theirs = of_duckdb(case.sql) if duckdb else None
    if case.long and (other := iceblood(case.sql, "--without", "parts")) != mine:
        mine = f"changes without its shortcut: {str(mine)[:200]} {str(other)[:200]}"
    same = lambda l, r: l == r or isinstance(l, str) and isinstance(r, str) and l.startswith("error") and r.startswith("error")
    return case, mine, plain, theirs, plain is None or same(mine, plain), theirs is None or same(mine, theirs)


def on_cores(seed):
    """Whether several cores find what one does. Queries that take long on one are left out."""
    case = Case(seed)
    k = seed % 997
    table = f"SELECT 0 AS p, i AS o, CASE WHEN i % 13 <> 5 THEN (i * i * 31 + i * {k}) % 1013 % 7 END AS x, (i * 5 + i * i * {k}) % 1709 % 7 AS y FROM range(300000) s(i)"
    names = [f"m{i}" for i in range(len(case.measures))] + ([] if case.rows == "one" else ["o", "x"])
    pattern = case.sql[case.sql.index("MATCH_RECOGNIZE") :]
    sql = f"SELECT count(*), " + ", ".join(f"count({c}), sum(hash({c}, {names[0]}, {names[-1]}) % 100000)" for c in names) + f" FROM ({table}) t {pattern}"
    try:
        alone, together = (subprocess.run([BINARY, "--folder", HOME, "--workers", w, sql], capture_output=True, text=True, timeout=4) for w in ("1", "4"))
    except subprocess.TimeoutExpired:
        return None, sql
    return (alone.stdout, alone.returncode) == (together.stdout, together.returncode), sql


def on_runs(seed):
    """Whether leaps over long runs change nothing, for conditions that compare a row with the start of a match."""
    r = random.Random(seed)
    typ, step = r.choice([("BIGINT", 1), ("DOUBLE", 0.25), ("DECIMAL(12,2)", 0.5), ("TIMESTAMP", 1), ("DATE", 1)])
    wave = r.choice(["i % {}", "abs(i % {} - 150)", "0 - i % {}", "i // 3 + i % {} // 100"]).format(r.choice([90, 300, 701]))
    noise = r.choice(["0", "i * i % 5", "i * 7 % 11"])
    value = {"TIMESTAMP": f"TIMESTAMP '2024-01-01' + ({wave} + {noise}) * INTERVAL 1 SECOND", "DATE": f"DATE '2024-01-01' + ({wave} + {noise})"}.get(typ, f"(({wave} + {noise}) * {step})::{typ}")
    odd = r.choice(["WHEN false THEN NULL ", "WHEN false THEN NULL ", "WHEN i % 97 = 5 THEN NULL "] + ["WHEN i % 211 = 7 THEN 'inf'::DOUBLE WHEN i % 307 = 9 THEN 'nan'::DOUBLE "] * (typ == "DOUBLE"))
    data = f"SELECT i // {r.choice([400, 1000, 1500])} AS p, i AS o, CASE {odd}ELSE {value} END AS x, i % {r.choice([2, 50, 333])} AS y FROM range(3000) s(i)"

    def bound(names):
        of = r.choice(names)
        base = r.choice([f"{of}.x", f"FIRST({of}.x)", f"LAST({of}.x)", f"MIN({of}.x)", f"MAX({of}.x)", "FIRST(x)", f"PREV({of}.x, 1)"])
        n = r.randint(-120, 120)
        if typ == "TIMESTAMP":
            return base + r.choice(["", f" + INTERVAL {abs(n)} SECOND", f" - INTERVAL {abs(n)} SECOND"])
        if typ == "DATE":
            return base + r.choice(["", f" + {n}"])
        return base + r.choice(["", f" + {n}", f" - {n}", " * 1.05" if typ != "BIGINT" else " * 2", " * 0"])

    def one(names):
        kind = r.random()
        op = r.choice(["<", "<=", ">", ">=", "<", ">", "=", "<>"])
        if kind < 0.15:
            return f"y <> {r.randint(0, 60)}"
        if kind < 0.3 and typ not in ("TIMESTAMP", "DATE"):
            return f"x {r.choice('+-*')} {r.choice(names)}.x {op} {r.randint(-50, 300)}"
        if kind < 0.35:
            return f"count({r.choice(names)}.*) {op} {r.randint(0, 200)}"
        return f"x {op} {bound(names)}"

    names = ["a", "a", "a", "b", "c", "u"]
    tests = {v: r.choice([" AND ", " AND ", " AND ", " OR "]).join(one(names) for _ in range(r.randint(1, 2))) for v in r.choice(["b", "bc", "bc", "bcd"])}
    tests["d" if "d" not in tests else "a"] = r.choice(["y = 1", "y < 25", "x IS NOT NULL"])
    form = r.choice(["a b* c", "a b+ c", "a b* c d", "a b* c+ d", "a b* c?", "a (b+ c)+ d", "a b* (c | d)", "a b* (d | c)", "a b*? c", "a b{3,} c", "a (b | c)* d", "a b* c b* d", "b+ c", "a b* $", "^ a b* c"])
    used = [v for v in "abcd" if v in form]
    for v in "abcd":
        if v not in used:
            form += f" {v}{r.choice('?*')}"
    rows = r.choice(["ONE ROW PER MATCH", "ALL ROWS PER MATCH"])
    skip = r.choice(["TO NEXT ROW", "TO NEXT ROW", "PAST LAST ROW"])
    sql = (
        f"SELECT count(*), sum(hash(n, s, l, k) % 100000) FROM ({data}) t MATCH_RECOGNIZE (PARTITION BY p ORDER BY o MEASURES MATCH_NUMBER() AS n, FIRST(o) AS s, LAST(o) AS l, LAST(c.o) AS k "
        f"{rows} AFTER MATCH SKIP {skip} PATTERN ({form}) SUBSET u = (a, b) DEFINE " + ", ".join(f"{v} AS {t}" for v, t in tests.items()) + ")"
    )
    try:
        leaping, plain = (subprocess.run([BINARY, "--folder", HOME, *more, sql], capture_output=True, text=True, timeout=5) for more in ([], ["--without", "leaps"]))
    except subprocess.TimeoutExpired:
        return None, sql
    answer = lambda p: (p.stdout.splitlines()[:2], p.returncode)
    if leaping.returncode not in (0, 1):
        return False, sql
    if leaping.returncode:
        return "error", sql + "\n" + leaping.stderr
    return answer(leaping) == answer(plain), sql


def cores(ask):
    with ThreadPoolExecutor(2 if ask is on_cores else 3) as pool:
        all = list(pool.map(ask, range(SEED * 1000000, SEED * 1000000 + COUNT)))
    for same, sql in all:
        if same is False:
            print("DIFFERENT", sql, "", sep="\n")
    print(f"{COUNT} queries: {sum(s is False for s, _ in all)} differ, {sum(s is None for s, _ in all)} took too long, {sum(s == 'error' for s, _ in all)} refused")
    sys.exit(any(s is False for s, _ in all))


def main():
    if not duckdb:
        print("no DuckDB 2.1 here: only the plain matcher is asked")
    wrong = other = known = hard = errors = 0
    with ThreadPoolExecutor(os.cpu_count()) as pool:
        for case, mine, plain, theirs, as_plain, as_theirs in pool.map(one, range(SEED * 1000000, SEED * 1000000 + COUNT)):
            hard += plain is None
            errors += isinstance(mine, str)
            if not as_plain:
                wrong += 1
            elif not as_theirs and repeats_nothing(case.pattern):
                known += 1
                continue
            elif not as_theirs:
                other += 1
            else:
                continue
            if (wrong if not as_plain else other) <= 5:
                print(("DIFFERENT" if not as_plain else "only DuckDB differs"), case.sql, "", f"iceblood {str(mine)[:1000]}", f"plain    {str(plain)[:1000]}", f"DuckDB   {str(theirs)[:1000]}", "", sep="\n")
    print(f"{COUNT} queries: {wrong} wrong, {other} where only DuckDB differs and {known} more in repeating nothing, {errors} errors, {hard} too long for the plain matcher")
    sys.exit(wrong + other > 0)


{"cores": lambda: cores(on_cores), "runs": lambda: cores(on_runs), "windows": lambda: cores(on_windows)}.get(sys.argv[4] if len(sys.argv) > 4 else "", main)()
