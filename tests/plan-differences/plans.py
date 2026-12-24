"""plans.py [options] FOLDER: where iceblood's plan of a query looks worse than DuckDB's. Runs only EXPLAIN, on every .sql file in FOLDER, each with
one SELECT. What it prints has no names and no constants of the queries: files are numbered in the order of their names, tables and columns too, and
only operators and functions keep their names. With --names FILE the numbers and the names of the files go there.

  --iceblood "CMD .."    the command, options included; the statements become its last argument (default: iceblood)
  --iceblood-setup FILE  statements to run before each EXPLAIN
  --duckdb "CMD .."      DuckDB's shell with its options, given the statements on its input (default: the Python package)
  --duckdb-setup FILE    the same for DuckDB
  --jobs N               queries at a time (default 4)
  --all                  also the findings that are often harmless, marked with ~
  --show N               both plans of query N, without names and constants
  --saved DIR            keeps the plans there, WITH names and constants, and uses those that are there already

A finding is a place to look at, not a proof: the same step may be cheap in one engine and expensive in the other.
Scans of a table with the same filter usually run once, see engine/twins.blood: they count as one unless --all is given.
iceblood decides the order of joins and which side it stores while it runs, so EXPLAIN can't show them: a join without equal keys is printed with the
place that DuckDB gives it. Compare with EXPLAIN ANALYZE."""
import argparse, collections, concurrent.futures, glob, json, os, re, shlex, subprocess, sys, threading

p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
p.add_argument("folder")
p.add_argument("--iceblood", default="iceblood")
p.add_argument("--duckdb", default="")
for x in ("--iceblood-setup", "--duckdb-setup", "--names", "--saved"):
    p.add_argument(x)
p.add_argument("--jobs", type=int, default=4)
p.add_argument("--show", type=int)
p.add_argument("--all", action="store_true")
A = p.parse_args()

# ---- iceblood's plan ----

START = re.compile(r"( *)(one row$|\d+ rows$|metadata \d|scan \d|filter |project ?|(?:asof |latest )*\w+ join\b|region of|aggregate ?|sort \d|window \d|match |unnest |unionall$|intersect(?:all)?$|except(?:all)?$|shared \d|repeat,|stored \d)")
BLOCK = re.compile(r"(shared|value) \$?(\d+):$")


class Node:
    def __init__(self, line, depth):
        self.line, self.depth, self.kids = line, depth, []
        self.kind = re.match(r"(?:asof |latest )*(\w+)", line)[1] if " join" not in line.split("#")[0] else "join"

    def walk(self):
        yield self
        for k in self.kids:
            yield from k.walk()


def ids(s):
    return [int(x) for x in re.findall(r"#(\d+)", s)]


def bare(s):
    """Without constants, which could look like anything."""
    s = re.sub(r"'(?:[^']|'')*'", "?", s, flags=re.S)
    return re.sub(r'"(?:[^"\\]|\\.)*"', "?", s, flags=re.S)


def ours(text):
    blocks, node, last, stack = {}, None, None, []
    name = "top"
    for line in bare(text).split("\n"):
        if re.match(r"time_us=\d+$|Success$|physical_plan|explain_key", line) or not line.strip():
            continue
        m = BLOCK.match(line)
        if m:
            name, stack = f"{m[1]} {m[2]}", []
            continue
        m = START.match(line)
        if not m:
            if last:
                last.line += " " + line.strip()
            continue
        depth = len(m[1]) // 2
        last = Node(line.strip(), depth)
        while stack and stack[-1].depth >= depth:
            stack.pop()
        if stack:
            stack[-1].kids.append(last)
        else:
            # The last block has no name, and starts at the margin.
            if depth == 0:
                name = "top"
            blocks[name] = last
        stack.append(last)
    return blocks


def split(s, by=", "):
    """`s` at each `by` that isn't in parentheses."""
    out, deep, at, i = [], 0, 0, 0
    while i < len(s):
        deep += (s[i] in "([{") - (s[i] in ")]}")
        if deep == 0 and s.startswith(by, i):
            out.append(s[at:i])
            i = at = i + len(by)
            continue
        i += 1
    return [x for x in out + [s[at:]] if x.strip()]


def made(n):
    """The columns that `n` makes, each with its expression."""
    if n.kind not in ("project", "aggregate"):
        return {}
    out = {}
    for x in split(n.line[len(n.kind) + 1:]):
        m = re.match(r"#(\d+) = (.*)", x, re.S)
        if m:
            out[int(m[1])] = m[2]
    return out


AGG = re.compile(r"[a-z]\w*(?:\([^)]*\))?\(")


def region(n):
    m = re.match(r"region of (\d+) where (.*?); ?(.*)$", n.line, re.S)
    if not m:
        return 0, [], []
    hung = [re.match(r"(\w+) on (.*)", h, re.S) for h in split(m[3], "; ")]
    return int(m[1]), split(m[2], " and "), [(h[1], split(h[2], " and ")) for h in hung if h]


def source(n, col):
    """The scan below `n` that column `col` is read by, if a condition on it could move there. None otherwise."""
    if n.kind == "scan":
        return n if col in ids(n.line) else None
    if n.kind == "project":
        e = made(n).get(col)
        if e is None:
            return None
        got = {id(s): s for s in (source(n.kids[0], c) for c in set(ids(e)))} if ids(e) else {}
        return next(iter(got.values())) if len(got) == 1 else None
    if n.kind == "aggregate":
        e = made(n).get(col)
        # A key, not an aggregate. Grouping sets make nulls of keys.
        if e is None or not re.fullmatch(r"#\d+", e):
            return None
        return source(n.kids[0], int(e[1:]))
    if n.kind in ("filter",):
        return source(n.kids[0], col)
    if n.kind == "sort":
        return None if "limit" in n.line else source(n.kids[0], col)
    if n.kind == "join":
        kind = n.line.split(" join")[0].split()[-1]
        sides = {"inner": (0, 1), "left": (0,), "semi": (0,), "anti": (0,), "right": (1,)}.get(kind, ())
        return next((s for s in (source(n.kids[i], col) for i in sides if i < len(n.kids)) if s), None)
    if n.kind == "region":
        parts, _, hung = region(n)
        some = n.kids[:parts] + [k for k, h in zip(n.kids[parts:], hung) if h[0] == "inner"]
        return next((s for s in (source(k, col) for k in some) if s), None)
    return None


def movable(n, e):
    """The one scan below `n` that condition `e` is about."""
    cs = set(ids(e))
    got = [source(n, c) for c in cs]
    return got[0] if cs and all(got) and len({id(g) for g in got}) == 1 else None


# ---- DuckDB's plan ----

NOT_TABLES = re.compile(r"CTE|DELIM|COLUMN_DATA|DUMMY|EMPTY|EXPRESSION|CHUNK|RECURSIVE|INOUT|UNNEST|RANGE")
EQUAL = ("Op.Eq(", "Op.Same(")
LOOSE = re.compile(r"NESTED_LOOP|BLOCKWISE|CROSS_PRODUCT|PIECEWISE|IE_?JOIN|POSITIONAL")


def theirs(text):
    """The JSON plan in what DuckDB printed, which may have answers of the setup before it."""
    for m in re.finditer(r"\[", text):
        try:
            x = json.JSONDecoder().raw_decode(text, m.start())[0]
        except ValueError:
            continue
        if x and isinstance(x[0], dict) and "children" in x[0]:
            return x[0]
    raise RuntimeError("no plan in what duckdb printed")


def every(n, above=()):
    yield n, above
    for k in n["children"]:
        yield from every(k, above + (n,))


def as_list(x):
    return x if isinstance(x, list) else [x] if x else []


def tables_of(d):
    return [(n, up) for n, up in every(d) if not n["children"] and not NOT_TABLES.search(n["name"].upper())]


def table_name(n):
    i = n.get("extra_info") or {}
    if not isinstance(i, dict):
        return None
    for k in ("Table", "Path", "File", "Filename(s)", "Files"):
        if i.get(k):
            return str(i[k])
    return None


# ---- Findings ----


class Shown:
    """Numbers instead of names."""

    def __init__(self):
        self.cols, self.tabs = {}, {}

    def text(self, s, most=260):
        out = []
        for m in re.finditer(r"#\d+|\b(?:Op|Func)\.\w+|\b[A-Za-z_]\w*(?=\()|[(),]|[^\s(),#]+", s):
            t = m[0]
            if t[0] == "#":
                t = "c" + str(self.cols.setdefault(t, len(self.cols) + 1))
            elif not (re.match(r"(Op|Func)\.\w+$", t) or t in "()," or re.fullmatch(WORDS, t)):
                t = "?"
            out.append(re.sub(r"^(Op|Func)\.", "", t))
        m = re.match(r"(?:region of|scan|window|shared|stored|sort) (\d+)|(\d+) rows", s)
        if m:
            # Counts and the numbers of tables, not constants of the query.
            out[out.index("?")] = m[1] or m[2]
        s = re.sub(r" ?([(),]) ?", r"\1", " ".join(out)).replace(",", ", ")
        s = re.sub(r"\?(?:,? \?)+", lambda m: f"{m[0].count('?')} constants" if "," in m[0] else "?", s)
        return s if len(s) <= most else s[:most] + " .."

    def table(self, n):
        return "t" + str(self.tabs.setdefault(n, len(self.tabs) + 1))


WORDS = (r"one|rows?|metadata|scan|filter|project|asof|latest|\w* ?join|inner|left|right|full|semi|anti|mark|single|region|of|where|and|on|aggregate|sort|keys|limit|after|window|calls|match|unnest|as|unionall|intersect(all)?|"
         r"except(all)?|shared|value|repeat|with|the|before|stored|count|sum|min|max|avg|any|first|stddevsamp|varsamp|stddevpop|varpop|bitand|bitor|bitxor|product|closesum|closeavg|skewness|kurtosis|kurtosispop|covarpop|covarsamp|"
         r"aboutdistinct|near|leastby|mostby|firstby|lastby|=|;")


def ranks(n):
    """Whether `n` keeps the first rows of a window right below it, by a number that the window makes: those run without sorting all rows."""
    below = n.kids[0]
    while below.kind == "project":
        below = below.kids[0]
    if below.kind != "window":
        return False
    old = {c for k in below.kids for x in k.walk() for c in ids(x.line)}
    return any(re.fullmatch(r"Op\.(Eq|Less|LessEq)\(#\d+, \d+\)", e) and not set(ids(e)) & old for e in split(n.line[7:], " and "))


def asked(n):
    """The filter of scan `n`, alike for two scans of one table that want the same rows: their columns are numbered in the same order."""
    f = n.line.split("]", 1)[-1]
    least = min(ids(f), default=0)
    return re.sub(r"#(\d+)", lambda m: f"#{int(m[1]) - least}", f)


def compare(blocks, d):
    """(what kind, whether it's often harmless, text) of each finding."""
    s, out = Shown(), []
    say = lambda kind, text, soft=False: out.append((kind, soft, text))
    nodes = [n for b in blocks.values() for n in b.walk()]
    kinds = collections.Counter(n.kind for n in nodes)
    d_all = list(every(d))
    d_names = collections.Counter(n["name"].upper() for n, _ in d_all)
    has = lambda *xs: sum(v for k, v in d_names.items() if any(x in k for x in xs))

    # DuckDB drops what its statistics show to be empty.
    empty = has("EMPTY_RESULT") > 0

    # Windows and sorts
    streaming, windows = has("STREAMING_WINDOW"), has("WINDOW")
    if kinds["window"] > windows:
        ranked = sum(n.kind == "filter" and ranks(n) for n in nodes)
        lists = sum(n.kind == "aggregate" and n.kids[0].kind == "window" for n in nodes)
        say("window", f"{kinds['window']} windows, {ranked} of them only for their first rows and {lists} for lists, quantiles and the like of a grouping, DuckDB {windows} and {has('GROUP_BY', 'AGGREGATE')} groupings", empty or kinds["window"] - ranked <= windows)
    elif kinds["window"] and streaming:
        say("window", f"{streaming} of {windows} windows stream in DuckDB, ours sort or collect", True)
    sorts = [n for n in nodes if n.kind == "sort" and not n.line.startswith("sort 0")]
    if len(sorts) > has("ORDER_BY", "TOP_N") - has("TOP_N_WINDOW"):
        say("sort", f"{len(sorts)} sorts ({sum('limit' in n.line for n in sorts)} with a limit), DuckDB {has('ORDER_BY')} and {has('TOP_N')} top-N", empty)

    # Scans
    mine = collections.defaultdict(list)
    for n in nodes:
        if n.kind == "scan":
            mine[int(re.match(r"scan (\d+)", n.line)[1])].append(n)
    scans = tables_of(d)
    total, d_total = sum(map(len, mine.values())), len(scans)
    apart = sum(len({asked(n) for n in v}) for v in mine.values())
    named = collections.Counter(table_name(n) for n, _ in scans)
    many = sorted((len(v) for v in mine.values()), reverse=True)
    if total > d_total:
        say("scan", f"{total} scans of {len(mine)} tables, DuckDB {d_total}. Ours for each table: {many}" + ("" if None in named else f", DuckDB's: {sorted(named.values(), reverse=True)}") + f", {total - apart} with the filter of another, which often share its rows", empty or apart <= d_total)
    elif None not in named:
        theirs_ = sorted(named.values(), reverse=True)
        if len(many) == len(theirs_) and any(a > b for a, b in zip(many, theirs_)):
            say("scan", f"scans for each table: {many}, DuckDB {theirs_}")
    cols = sum(len(set(ids(n.line.split("]")[0]))) for v in mine.values() for n in v)
    d_cols = sum(len(as_list((n.get("extra_info") or {}).get("Projections"))) for n, _ in scans)
    if d_cols and cols > d_cols * 1.3 + 2 and total <= d_total:
        say("columns", f"{cols} columns leave the scans, in DuckDB {d_cols}", True)

    # Conditions that could be in a scan
    for n in nodes:
        if n.kind == "filter":
            for e in split(n.line[7:], " and "):
                t = movable(n.kids[0], e)
                if t:
                    above = [k.kind for k in n.kids[0].walk() if t in list(k.walk()) and k is not t]
                    # A projection right above the scan runs in the same pipeline.
                    say("filter", f"{s.text(e)} is about one scan but runs after {', '.join(above) or 'it'}", set(above) <= {"project"})
            below = [k.kind for k in n.kids[0].walk()]
            if "window" in below and not has("FILTER") and not ranks(n):
                say("filter", f"above a window, DuckDB has no filter outside scans: {s.text(n.line[7:])}")
            if n.kids[0].kind == "unionall":
                say("filter", f"above a union: {s.text(n.line[7:])}")
        if n.kind == "region":
            parts, conds, hung = region(n)
            for e in conds:
                t = movable(n, e)
                if t:
                    say("filter", f"{s.text(e)} is about one input of a join of {parts} but isn't in its scan")
            for k, (kind, on) in zip(n.kids[parts:], hung):
                for e in on:
                    if ids(e) and movable(k, e):
                        say("filter", f"{s.text(e)} is about the right side of a {kind} join but isn't in its scan")
            loose(n, parts, conds, hung, d_all, s, say)
        if n.kind == "join":
            on = split(re.sub(r"^.*? join ?", "", n.line, count=1, flags=re.S), " and ")
            kind = n.line.split(" join")[0]
            if len(n.kids) == 2:
                side = {"left": 1, "semi": 1, "anti": 1, "right": 0}.get(kind.split()[-1])
                for e in on:
                    if side is not None and ids(e) and movable(n.kids[side], e):
                        say("filter", f"{s.text(e)} is about the {'right' if side else 'left'} side of a {kind} join but isn't in its scan")
                if "asof" not in kind and "latest" not in kind and not any(e.startswith(EQUAL) for e in on):
                    say("loose join", f"{kind} join without equal keys on {s.text(' and '.join(on)) or 'nothing'}; {places(d_all)}", empty or forked(on))

    # Joins and groupings that DuckDB doesn't have
    joins = sum(region(n)[0] - 1 + len(region(n)[2]) for n in nodes if n.kind == "region") + kinds["join"]
    if joins > has("JOIN", "CROSS_PRODUCT"):
        say("join", f"{joins} joins, DuckDB {has('JOIN', 'CROSS_PRODUCT')}", empty)
    if kinds["aggregate"] > has("GROUP_BY", "AGGREGATE", "DISTINCT"):
        say("grouping", f"{kinds['aggregate']} groupings, DuckDB {has('GROUP_BY', 'AGGREGATE', 'DISTINCT')}", True)

    # Rows collected whole
    reads = collections.Counter(re.match(r"shared (\d+)", n.line)[1] for n in nodes if n.kind == "shared")
    ctes = has("CTE") - has("CTE_SCAN")
    for name, b in blocks.items():
        if name.startswith("shared ") and not any(n.kind in ("aggregate", "window", "sort", "intersect", "except") for n in b.walk()):
            of = reads[name.split()[1]]
            scans_ = sum(n.kind == "scan" for n in b.walk())
            if of < 2 or ctes < sum(k.startswith("shared ") for k in blocks):
                say("collected", f"a shared query without a grouping, over {scans_} scans, read {of} times; DuckDB keeps {ctes} queries", of > 1)
    for n in nodes:
        if n.kind in ("intersect", "intersectall", "except", "exceptall") and not has("INTERSECT", "EXCEPT"):
            say("collected", f"{n.kind} over whole inputs, DuckDB has none", True)
    return out


def places(d_all):
    """Where DuckDB has its joins without equal keys: how many other joins come after and before."""
    out = []
    for n, up in d_all:
        if LOOSE.search(n["name"].upper()):
            j = lambda x: "JOIN" in x["name"].upper() or "CROSS" in x["name"].upper()
            out.append(f"{n['name']} after {sum(j(x) for x, _ in every(n)) - 1} joins and before {sum(map(j, up))}")
    return "DuckDB: " + ("; ".join(out) if out else "none, it has equal keys or no such join")


def forked(all):
    """Whether one of the conditions is an OR with an equality in each branch: iceblood joins those with an index for each branch."""
    return any(e.startswith("Op.Or(") and all_equal(e) for e in all)


def all_equal(e):
    return all(any(x in b for x in EQUAL) for b in split(e[6:-1]))


def loose(n, parts, conds, hung, d_all, s, say):
    """Says so if the parts of a region aren't all connected by equalities."""
    at = {}
    for i, k in enumerate(n.kids[:parts]):
        for x in k.walk():
            for c in list(made(x)) + (ids(x.line) if x.kind == "scan" else []):
                at.setdefault(c, i)
    group = list(range(parts))
    find = lambda i: i if group[i] == i else find(group[i])
    for e in conds:
        if e.startswith(EQUAL):
            ps = {at[c] for c in ids(e) if c in at}
            for a in ps:
                group[find(a)] = find(next(iter(ps)))
            # Columns of shared queries and unions have no visible origin.
            if any(c not in at for c in ids(e)):
                return
    left = len({find(i) for i in range(parts)})
    if left > 1:
        rest = [e for e in conds if len({at.get(c) for c in ids(e)}) > 1 and not e.startswith(EQUAL)]
        say("loose join", f"a join of {parts} in {left} groups without equal keys between them, on {s.text(' and '.join(rest)) or 'nothing'}; {places(d_all)}", any(x["name"].upper() == "EMPTY_RESULT" for x, _ in d_all) or forked(rest) or not rest and any(LOOSE.search(x["name"].upper()) for x, _ in d_all))


# ---- Running ----


def read(path):
    return open(path).read() if path else ""


def run(cmd, **how):
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=300, **how)
    if r.returncode:
        raise RuntimeError(r.stderr or r.stdout)
    return r.stdout


here = threading.local()


def explain(i, sql):
    """Both plans as text."""
    texts = []
    for engine in ("iceblood", "duckdb"):
        at = f"{A.saved}/{i}.{engine}" if A.saved else ""
        if at and os.path.exists(at):
            texts.append(read(at))
            continue
        try:
            if engine == "iceblood":
                t = run(shlex.split(A.iceblood) + [f"{read(A.iceblood_setup)}\nEXPLAIN {sql}"])
            elif A.duckdb:
                t = run(shlex.split(A.duckdb), input=f"{read(A.duckdb_setup)}\n.mode list\nEXPLAIN (FORMAT JSON) {sql}\n;\n")
            else:
                if not hasattr(here, "con"):
                    import duckdb
                    here.con = duckdb.connect()
                    here.con.execute(read(A.duckdb_setup) or "SELECT 1")
                t = here.con.execute(f"EXPLAIN (FORMAT JSON) {sql}\n").fetchall()[0][1]
        except Exception as e:
            # Its message may have names in it, so it only goes to --saved.
            if A.saved:
                os.makedirs(A.saved, exist_ok=True)
                open(f"{at}.failed", "w").write(f"{e}")
            raise RuntimeError(f"{engine} can't explain it ({type(e).__name__})") from None
        if at:
            os.makedirs(A.saved, exist_ok=True)
            open(at, "w").write(t)
        texts.append(t)
    return texts


def outline(d, s, depth=0):
    i = d.get("extra_info") or {}
    n = len(as_list(i.get("Projections"))) if isinstance(i, dict) else 0
    rows = i.get("Estimated Cardinality", "") if isinstance(i, dict) else ""
    kind = i.get("Join Type", "") if isinstance(i, dict) else ""
    name = d["name"] if d["children"] or NOT_TABLES.search(d["name"].upper()) else "SCAN"
    print("  " * depth + " ".join(x for x in (name, kind, f"{n} columns" if n else "", "filtered" if isinstance(i, dict) and i.get("Filters") else "", f"~{rows}" if rows else "") if x))
    for k in d["children"]:
        outline(k, s, depth + 1)


files = sorted(glob.glob(f"{A.folder}/*.sql"))
if A.names:
    open(A.names, "w").write("".join(f"{i}\t{os.path.basename(f)}\n" for i, f in enumerate(files, 1)))
work = [(i, read(f).strip().rstrip(";")) for i, f in enumerate(files, 1) if A.show in (None, i)]


def one(job):
    try:
        a, b = explain(*job)
        return ours(a), theirs(b)
    except Exception as e:
        return str(e) if isinstance(e, RuntimeError) else f"{type(e).__name__} while reading the plans"


counts, clean = collections.Counter(), 0
with concurrent.futures.ThreadPoolExecutor(A.jobs) as pool:
    for (i, _), got in zip(work, pool.map(one, work)):
        if isinstance(got, str):
            print(f"{i}: {got}")
            counts["not explained"] += 1
            continue
        if A.show:
            s = Shown()
            for name, b in got[0].items():
                print(name)
                for n in b.walk():
                    print("  " * (n.depth + 1) + s.text(n.line, 2000))
            print("DuckDB")
            outline(got[1], s, 1)
        found = [f for f in compare(*got) if A.all or not f[1]]
        clean += not found
        for (kind, soft, text), n in collections.Counter(found).items():
            print(f"{i}: {'~' if soft else ''}{kind}: {text}{f' ({n} times)' if n > 1 else ''}")
            counts[kind] += 1
print(f"{len(work)} queries, {clean} without a finding. " + ", ".join(f"{k} {n}" for k, n in counts.most_common()))
