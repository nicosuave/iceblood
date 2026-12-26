#!/usr/bin/env python3
"""written_keys.py BIN [SEED [N]]: what depends on how a query is written and not only on what it computes, against DuckDB.

Grouping sets over keys that say the same in other words, as `x > 1` and `NOT (x <= 1)`, which are different keys: a set
with one of them leaves the other NULL. Some have subqueries, and some are positions in the select list. And recursive queries whose start may have no rows, with aggregates in the step,
which make a row of none. N of each, all in one run of either engine.
"""
import random, re, subprocess, sys

BIN, SEED, N = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 1, int(sys.argv[3]) if len(sys.argv) > 3 else 500
SAME = [
    ["x", "x::INTEGER", "x + 0", "x * 1", "- (- x)", "coalesce(x)", "CASE WHEN true THEN x END"],
    ["x > 1", "NOT (x <= 1)", "1 < x", "NOT NOT (x > 1)"],
    ["x + y", "y + x", "x + y + 0"],
    ["s", "s::VARCHAR", "s || ''"],
    ["upper(s)", "upper(s::VARCHAR)", "ucase(s)"],
    ["x IS NULL", "NOT (x IS NOT NULL)", "x"],
    ["2", "1 + 1", "2::INTEGER"],
    ["x = (SELECT 3)", "x < (SELECT max(i) FROM range(3) u(i))", "(SELECT 3) = x"],
]
ROWS = "(VALUES (1, 10, 'a'), (1, 20, 'b'), (2, 10, 'a'), (NULL, 5, NULL), (3, NULL, 'B'), (3, NULL, 'B')) t(x, y, s)"


def grouped(r):
    keys = []
    for family in r.sample(SAME, r.choice([1, 1, 2])):
        keys += r.sample(family, min(len(family), r.choice([1, 2, 2, 3])))
    # A number alone is a position in the select list.
    keys = [k for k in dict.fromkeys(keys) if k != "2"] or ["x"]
    r.shuffle(keys)
    kind = r.choice(["sets", "sets", "sets", "rollup", "cube"])
    # Some by their position in the select list, which has the query's number first.
    named = dict(zip(keys, (str(i + 2) if r.random() < 0.3 else k for i, k in enumerate(keys))))
    if kind == "sets":
        sets = [r.sample(keys, r.randint(0, min(2, len(keys)))) for _ in range(r.choice([1, 2, 3, 4]))] + [[k] for k in keys]
        by = f"GROUPING SETS ({', '.join('(' + ', '.join(named[k] for k in s) + ')' for s in sets)})"
    else:
        by = f"{kind}({', '.join(named.values())})"
    shown = [k.upper() if r.random() < 0.2 and "'" not in k and "SELECT" not in k else k for k in keys]
    more = [f"grouping({', '.join(keys)})", "count(*)", "sum(y)", f"count({keys[0]})"]
    if r.random() < 0.3: more.append(f"concat({keys[-1]}, '!')")
    of = r.choice(keys)
    having = r.choice(["", "", "", f" HAVING ({of}) IS NOT NULL", f" HAVING NOT (({of}) IS NOT NULL)", f" HAVING ({of}) IS NULL OR count(*) > 1", " HAVING count(*) > 1"])
    where = r.choice(["", "", " WHERE y > 5", " WHERE false"])
    return f"{', '.join(shown + more)} FROM {ROWS}{where} GROUP BY {by}{having}"


def recursive(r):
    start = r.choice(["SELECT 1 WHERE false", "SELECT i::INTEGER FROM range(3) t(i) WHERE i > 7", "SELECT 1", "SELECT NULL::INTEGER", "SELECT i::INTEGER FROM range(1) t(i)"])
    step = r.choice([
        "SELECT count(*)::INTEGER FROM c", "SELECT count(*)::INTEGER FROM c WHERE false", "SELECT (max(x) + 1)::INTEGER FROM c", "SELECT coalesce(max(x), 0) + 1 FROM c",
        "SELECT least(coalesce(max(x), 0) + 1, 3) FROM c", "SELECT count(*)::INTEGER + 1 FROM c HAVING count(*) = 0", "SELECT x + 1 FROM c WHERE x < 3",
        "SELECT i::INTEGER FROM range(1) t(i) WHERE (SELECT count(*) FROM c) = 0", "SELECT 5 WHERE NOT EXISTS (FROM c)", "SELECT max(x) + 1 FROM c HAVING max(x) < 4",
    ])
    if "coalesce" not in step and "count(*)::INTEGER FROM c" not in step and "+ 1)::" not in step and r.random() < 0.3:
        return "x FROM c", f"WITH RECURSIVE c(x) USING KEY (x) AS ({start} UNION{r.choice(['', ' ALL'])} {step}) "
    limit = r.choice([" LIMIT 5", " LIMIT 5", " LIMIT 1", " LIMIT 5 OFFSET 1"])
    return f"x FROM c{limit}", f"WITH RECURSIVE c(x) AS ({start} UNION{r.choice(['', ' ALL'])} {step}) "


def answers(command, text):
    done = subprocess.run(command, input=text, capture_output=True, text=True, timeout=100)
    if done.returncode: sys.exit(f"{command[0]}: " + "\n".join(l for l in (done.stderr or done.stdout).splitlines() if not l.startswith("time_us="))[:500])
    out = {}
    for line in done.stdout.splitlines():
        m = re.match(r"q(\d+),(.*)", line)
        if m: out.setdefault(int(m[1]), []).append(m[2])
    return {k: sorted(v) for k, v in out.items()}


r, asked = random.Random(SEED), []
for k in range(N):
    asked.append(f"SELECT 'q{2 * k}', {grouped(r)};")
    rest, first = recursive(r)
    asked.append(f"{first}SELECT 'q{2 * k + 1}', {rest};")
text = "\n".join(asked)
got, want = answers([BIN, "--no-init", "--mode", "csv"], text), answers(["duckdb", "-no-init", "-csv"], text)
bad = [k for k in range(len(asked)) if got.get(k) != want.get(k)]
for k in bad[:5]: print(f"{asked[k]}\n  {got.get(k)}, not\n  {want.get(k)}")
print(f"{len(asked)} checked, {len(want)} with rows, {len(bad)} different")
sys.exit(len(bad) > 0)
