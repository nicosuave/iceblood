"""in_nulls.py BIN SEED N [WORKERS]: random IN and NOT IN over queries, in WHERE and as values, against DuckDB. One to four columns, with
nulls on both sides, on one or on none, correlated by equality, IS NOT DISTINCT FROM, inequality or not at all. Some groups are empty and
some hold only nulls, some queries give no row at all, and the tables' files say how many nulls they have, wrongly for none."""
import csv, io, os, random, re, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
import duckdb

BIN, SEED, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(SEED); C = R.choice
db, D = duckdb.connect(), tempfile.TemporaryDirectory(prefix="in-nulls-")
COLUMNS = ["k", "s", "d", "w", "x"]
THEIRS = {}


def table(name, rows, groups):
    """`g` is the group. In group 1 every value is null, in group 2 none. Each column has nulls at a rate of its own."""
    def value(i, e):
        rate = C([0, 0, 1, 10, 40])
        return e if rate == 0 else f"case when g = 1 or (g is distinct from 2 and hash(i, {20 + i}) % 100 < {rate}) then null else {e} end"
    few = C([5, 60, 4000])
    picks = [f"(hash(i, 1) % {few})::int", f"'t' || hash(i, 2) % {few}", f"date '2024-01-01' + (hash(i, 3) % {few})::int", f"(hash(i, 4) % {few})::decimal(38, 2) * 1000000000000000000000", f"(hash(i, 5) % {few})::double / 4"]
    group = f"hash(i, 9) % {groups}" if R.random() < .6 else f"case when hash(i, 8) % 9 = 0 then null else hash(i, 9) % {groups} end"
    db.execute(f"create table {name} as select i::bigint id, g, {', '.join(f'{value(k, e)} {c}' for k, (c, e) in enumerate(zip(COLUMNS, picks)))}, (hash(i, 6) % 50)::int v from (select i, ({group})::int g from range({rows}) r(i))")
    db.execute(f"copy {name} to '{D.name}/{name}.parquet' (row_group_size {C([3000, 40000])})")


SIZES = {"a": C([3000, 20000]), "b": C([3000, 9000]), "few": 12, "none": 0}
for t, rows in SIZES.items(): table(t, rows, C([4, 9, 700]))


def members(cols):
    """A query with that many columns."""
    t = C(["b", "b", "b", "b", "few", "none", "a"])
    where = [C(["b.g = a.g", "b.g = a.g", "b.g = a.g", "b.g is not distinct from a.g", "b.g + 1 = a.g", "b.g = a.g and b.v = a.v", "b.g = a.g and b.v < a.v", "b.v > a.v"])] if R.random() < .75 else []
    if R.random() < .3: where.append(C(["b.v < 25", "b.v > 60", "b.g <> 1", "b.k is not null", "b.s is null", "b.g = 1"]))
    given = [C([f"b.{c}", f"b.{c}", f"b.{c}", f"b.{c}", "null" if R.random() < .2 else f"coalesce(b.{c}, null)"]) for c in cols]
    q = f"select {C(['', '', 'distinct '])}{', '.join(given)} from {t} b" + (f" where {' and '.join(where)}" if where else "")
    if not any("a." in w for w in where) and R.random() < .3:
        # A grouping's keys and least and greatest values: null only where keys are, or all values of a group.
        keys = cols[:R.randrange(len(cols) + 1)]
        rest = [f"{C(['min', 'max'])}(b.{c}){C(['', '', '', ' filter (where b.v < 20)'])}" for c in cols[len(keys):]]
        by = keys or C([[], ["g"], ["v"]])
        return f"select {', '.join([f'b.{c}' for c in keys] + rest)} from {t} b" + (f" where {' and '.join(where)}" if where else "") + (f" group by {C(['', '', 'rollup '])}({', '.join(f'b.{c}' for c in by)})" if by else "")
    if not where and R.random() < .3: q = f"select {', '.join(f'b.{c}' for c in cols)} from {t} b where b.v < 9 union all select {', '.join(f'b.{c}' for c in cols)} from few b"
    return q


def test():
    cols = R.sample(COLUMNS, C([1, 1, 1, 2, 2, 3, 4]))
    mine = [C([f"a.{c}"] * 8 + ["null", f"nullif(a.{c}, a.{c})"]) for c in cols]
    neg, q = C(["", "not ", "not "]), members(cols)
    if len(mine) == 1: return f"{mine[0]} {neg}in ({q})"
    ours = f"({', '.join(mine)}) {neg}in ({q})"
    if "a." in q:
        # What it means, as DuckDB doesn't correlate several columns.
        z = f"select 1 from ({q}) z({', '.join(f'c{i}' for i in range(len(cols)))}) where "
        same = " and ".join(f"{m} = c{i}" for i, m in enumerate(mine))
        near = " and ".join(f"({m} = c{i} or {m} is null or c{i} is null)" for i, m in enumerate(mine))
        THEIRS[ours] = f"({neg}(case when exists ({z}{same}) then true when exists ({z}{near}) then null else false end))"
    return ours


def query():
    t, x = C(["a", "a", "few", "none", "(select * from a where v < 30)", "(select a.*, b.v u from a left join few b on a.g = b.id)"]), test()
    if "null" == x[:4] and R.random() < .5: x = test()
    form = R.randrange(8)
    if form < 3: return f"select count(*) c, sum(a.id) s, min(a.g) g from {t} a where {x}"
    if form == 3: return f"select count(*) c, sum(a.id) s from {t} a where {x} and {C(['a.v < 20', 'not (' + test() + ')', test()])}"
    if form == 4: return f"select count(*) c, sum(a.id) s from {t} a where {x} or {C(['a.v < 5', test()])}"
    if form == 5: return f"select count(*) c, sum(a.id) s from {t} a where ({x}) is {C(['null', 'not null', 'not true', 'false'])}"
    if form == 6: return f"select {x} m, count(*) c, sum(a.id) s from {t} a group by 1 order by 1 nulls first"
    return f"select sum(case when {x} then 1 when a.v < 9 then 2 else 0 end) c, count(*) n from {t} a"


def ask(q, how):
    q = re.sub(r"(from|join) (a|b|few|none)\b(?!\.)", rf"\1 '{D.name}/\2.parquet'", q)
    q = re.sub(r"(/(\w+)\.parquet')(?= (where|left))", r"\1 \2", q)
    r = subprocess.run([BIN, "--no-init", *how, q], capture_output=True, text=True, timeout=100)
    return r.stderr[-300:] if r.returncode else [["" if v == "NULL" else v for v in x] for x in list(csv.reader(io.StringIO(r.stdout)))[1:]]


def text(v): return "" if v is None else str(v).lower() if isinstance(v, bool) else str(v)


jobs, refused, bad = [], 0, 0
with ThreadPoolExecutor(int(sys.argv[4]) if len(sys.argv) > 4 else 3) as pool:
    for i in range(N):
        q, how = query(), C([[], [], ["--workers", "1"], ["--workers", "3"], ["--memory", "50"]])
        theirs = q
        for a, b in THEIRS.items(): theirs = theirs.replace(a, b)
        THEIRS.clear()
        try: want = [[text(v) for v in x] for x in db.execute(theirs).fetchall()]
        except duckdb.Error as e:
            refused += 1
            if refused < 3: print("refused", q, str(e)[:200])
            continue
        jobs.append((q, how, want, pool.submit(ask, q, how)))
    for q, how, want, f in jobs:
        try: got = f.result()
        except subprocess.TimeoutExpired: got = "took more than 100 s"
        if got != want:
            bad += 1
            print("BAD", how, q, "\n ", str(got)[:300], "\n ", str(want)[:300], flush=True)
print(f"{SEED}: {len(jobs)} queries, {bad} bad, {refused} refused by DuckDB")
sys.exit(bad > 0)
