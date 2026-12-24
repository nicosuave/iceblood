"""odd_ids.py SEED N BIN ..: N random queries on text columns that look like UUIDs by their bounds but aren't in some rows, against DuckDB.

Each column of each file has UUIDs at both ends, so that statistics promise nothing else. Between them a file, a row group or single rows
have upper case, no hyphens, cut, longer and short texts, nulls, or the same UUID in two spellings. GROUP BY, DISTINCT, rollups,
counts, joins above and below, unions and windows, with and without memory enough."""
import collections, os, random, shutil, subprocess, sys, tempfile
import duckdb

seed, N, BINS = int(sys.argv[1]), int(sys.argv[2]), [os.path.abspath(b) for b in sys.argv[3:]]
R = random.Random(seed)
W = tempfile.mkdtemp(prefix="odd-ids-")
C = duckdb.connect()
ODD = ["upper(x)", "replace(x, '-', '')", "x || '}'", "x[1:35]", "x || '0'", "'1'", "null", "x[1:8] || 'g' || x[10:36]", "x[1:35] || 'G'", "x[1:18] || '_' || x[20:36]",
       "x[1:35] || 'é'", "x[1:23] || ' ' || x[25:36]", "x[1:14] || upper(x[15:36])", "x[1:35] || chr(58)", "x[1:35] || chr(96)", "x[1:35] || chr(103)"]


def column(name, rows, group):
    """A UUID of row `i`, except where an odd spelling is asked for."""
    some = R.choice([70, 5000, 60000, 250000])
    x = f"md5((hash(i, {R.randrange(3)}) % {some})::varchar)::uuid::varchar"
    form = lambda: "case (hash(i, 7) % 3)::int when 0 then {} when 1 then {} else x end".format(*R.choices(ODD, k=2)) if R.random() < .5 else R.choice(ODD)
    where = R.choice(["false", "false", f"i = {R.randrange(1, rows - 1)}", f"(i // {group}) = {R.randrange(rows // group + 1)}", "i % 1000 = 7", "i % 3 = 1", "true"])
    whole = f"case when i = 0 then '00000000-0000-0000-0000-000000000000' when i = 1 then 'ffffffff-ffff-ffff-ffff-ffffffffffff' when {where} then {form()} else x end"
    return f"(select {whole} from (select {x} x)) {name}", where


for t in "ab":
    os.mkdir(f"{W}/{t}")
    said = []
    for f in range(R.randrange(1, 5)):
        rows, group = R.choice([40000, 120000, 200000][f == 0:]), R.choice([2048, 20480, 122880])
        (p, a), (q, b) = column("p", rows, group), column("q", rows, group)
        said.append((rows, a, b))
        C.execute(f"copy (select *, try_cast(p as uuid) u from (select {p}, {q}, (hash(i, 4) % 6)::int k, 't' || hash(i, 5) % 50 t, (hash(i, 6) % 1000)::int v from range({rows}) r(i))) to '{W}/{t}/{f}.parquet' (row_group_size {group}, compression {R.choice(['snappy', 'zstd'])})")
    print(t, said)
A, B = f"'{W}/a/*.parquet'", f"'{W}/b/*.parquet'"


def aggregates():
    return "".join(f", {a} x{i}" for i, a in enumerate(R.choices(["count(*)", "count(q)", "sum(v)::bigint", "min(p)", "max(q)", "min(u)", "count(distinct p)", "count(distinct q)", "count(distinct u)", "count(distinct v)", "max(t)",
                                                                 "count(*) filter (where v < 9)", "count(distinct p) filter (where k = 2)", "bool_or(p = q)", "min(upper(p))"], k=R.randrange(0, 4))))


def groups(src):
    where = R.choice(["", "", "", " where v < 500", " where p is not null", " where q like '%a%'", " where length(p) = 36", " where p <> lower(p) or k < 3", " where p < '8'"])
    keys = R.choice(["p", "p", "p", "q", "u", "p, q", "p, k", "p, u", "k, p", "p, t", "lower(p)", "p, v % 3"])
    having = R.choice(["", "", "", " having count(*) > 1", " having min(v) < 100"])
    names = ", ".join(f"{k} g{i}" for i, k in enumerate(keys.split(", ")))
    pad = "".join(f", null g{i}" for i in range(keys.count(",") + 1, 2))
    by = R.choice([keys] * 6 + [f"rollup ({keys})", f"cube ({keys})", f"grouping sets (({keys}), ({keys.split(', ')[-1]}), ())"])
    return f"select {names}{pad}{aggregates()} from {src}{where} group by {by}{having}"


def query():
    s = lambda: R.choice([A, A, B, f"(select * from {A} union all select * from {B})", f"(select * from {A} where v < 900)", f"(select a.* from {A} a join (select distinct p from {B} where v < 40) b on a.p = b.p)"])
    g = groups(s())
    return R.choice([
        lambda: g,
        lambda: g,
        lambda: f"select distinct {R.choice(['p', 'p, k', 'u', 'p, q', 'q', 'u, p'])} from {s()}",
        lambda: f"select count(distinct p), count(distinct q), count(distinct u), count(distinct upper(p)), count(*) from {s()}",
        lambda: f"select k, count(distinct p) a, count(distinct q) b, count(distinct u) c from {s()} group by k",
        lambda: f"select g0, count(*) n, min(g1::varchar) m from ({g}) group by g0",
        lambda: f"select b.k, count(*), min(g0::varchar), max(b.q) from ({g}) x {R.choice(['', 'left ', 'full '])}join {B} b on x.g0::varchar = b.{R.choice('pq')} group by b.k",
        lambda: f"select count(*), min(p), max(p) from {A} where p {R.choice(['', 'not '])}in (select p from {B} where p is not null group by p having count(*) > 1)",
        lambda: f"select p from {A} where v < 300 {R.choice(['intersect', 'except', 'union'])} select {R.choice('pq')} from {B}",
        lambda: f"select g0, n, rank() over (order by n desc, g0::varchar nulls last) r from (select {R.choice('pq')} g0, count(*) n from {s()} group by 1) qualify r <= 50",
        lambda: f"select {R.choice('pq')} g, count(*) n from {s()} group by 1 order by n desc, g nulls last limit {R.choice([1, 10, 500])}",
        lambda: f"select k, list(p order by p nulls last)[1:3] l, arg_max(q, (v, p, q)) m from (select p, q, k, max(v) v from {s()} group by all) group by k",
    ])()


bad, seen = 0, collections.Counter()
try:
    for i in range(N):
        q = query()
        if os.environ.get("ONLY", str(i)) != str(i): continue
        try: want = collections.Counter(map(str, C.execute(q).fetchall()))
        except duckdb.Error as e:
            seen["refused by DuckDB"] += 1; print("DuckDB:", str(e)[:200], q[:300]); continue
        for b in BINS:
            how = ["--workers", R.choice(["1", "2", "8", "16"]), *R.choice([[], [], ["--memory", "64"], ["--memory", "200"]]), *R.choice([[], [], [], ["--cache-memory", "0"]])]
            out = f"{W}/out.parquet"
            r = subprocess.run([b, "--no-init", *how, f"copy ({q}) to '{out}'"], capture_output=True, text=True, timeout=300)
            if r.returncode: seen["error"] += 1; bad += 1; print("ERROR", os.path.basename(b), how, r.stderr[-300:], i, q); continue
            got = collections.Counter(map(str, C.execute(f"select * from '{out}'").fetchall()))
            os.remove(out)
            seen["same" if got == want else "DIFFERENT"] += 1
            if got != want:
                bad += 1
                print("DIFFERENT", os.path.basename(b), how, i, q, "\n  ours", list((got - want).items())[:3], "\n  DuckDB", list((want - got).items())[:3], sum(got.values()), sum(want.values()), flush=True)
finally: None if os.environ.get("KEEP") else shutil.rmtree(W)
print(seed, dict(seen), bad, "bad")
sys.exit(bad > 0)
