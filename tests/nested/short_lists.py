"""short_lists.py BIN SEED N: list functions, lambdas and counts over 60,000 to 250,000 lists, most of them short, against DuckDB. Lists are null, empty or
long, elements are null, and lists are inside structs and other lists, so that rounds of elements end within lists and lists end within batches. Needs no tables."""
import csv, io, os, random, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
import duckdb

BIN, SEED, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(SEED); C = R.choice
db, D = duckdb.connect(), tempfile.TemporaryDirectory(prefix="short-lists-")
rows, most, gone, hole, long = C([60_000, 250_000]), C([1, 3, 6]), C([0, 0, 9, 60]), C([0, 0, 9, 50]), C([0, 0, 5000])
some = lambda k, e, rate: f"case when hash(i, {k}) % 100 < {rate} then null else {e} end" if rate else e
size = lambda k: f"(case when {long} > 0 and hash(i, {k}) % 9000 = 0 then {long} else hash(i, {k}) % {most + 1} end)::int"
made = lambda k, e: some(k, f"list_transform(range({size(k + 1)}), lambda j: {some(k + 2, e, hole).replace('hash(i,', 'hash(i * 31 + j,')})", gone)
db.execute(f"""copy (select i::bigint id, (i % 7)::int v, {made(1, '(hash(i * 7 + j) % 12)::int')} n, {made(5, "'t' || (hash(i * 5 + j) % 30)")} s, {made(9, '(hash(i * 3 + j) % 9)::double / 2')} x,
  {made(13, "{'a': (i + j) % 11, 'b': case when (i + j) % 4 = 0 then null else [j, i % 5] end}")} p, {made(17, '(hash(i + j) % 90)::decimal(38, 0) * 100000000000000000000000')} w,
  {some(21, "{'l': case when i % 5 = 0 then null when i % 6 = 0 then [] else [i % 9, null, i % 4] end, 'k': i % 3}", gone)} o
  from range({rows}) r(i)) to '{D.name}/t.parquet' (row_group_size {C([20_000, 122_880])})""")
T = f"'{D.name}/t.parquet'"
N_ = lambda: C(["n", "n", "n", "o.l"])
test = lambda: C(["x > 5", "x % 2 = 0", "x is null", "x is not null", "x > v", "x + v < 9", "x = id % 12", "true", "false"])


def value():
    n = N_()
    return C([f"list_sum(list_transform({n}, lambda x: {C(['x + 1', 'x * v', 'coalesce(x, 3)', 'case when ' + test() + ' then x end', 'id % 5', '7'])}))", f"len(list_filter({n}, lambda x: {test()}))", f"list_sum(list_filter({n}, lambda x: {test()}))",
              f"list_sum([x * 2 for x in {n} if {test()}])", f"len(list_transform({n}, lambda x: [x, v]))", f"list_transform({n}, lambda x: x + v)[{C([1, 2, -1])}]", f"list_max(list_transform(list_filter({n}, lambda x: {test()}), lambda y: y - v))",
              f"list_reduce(list_append({n}, 1), lambda a, b: coalesce(a, 0) + coalesce(b, 0))", "list_sum(list_transform(s, lambda x: length(x)))", "len(list_filter(s, lambda x: x like '%1'))", "list_transform(s, lambda x: x || v)[1]",
              "list_sum(list_transform(p, lambda q: q.a))", "len(list_filter(p, lambda q: q.b is null))", "list_sum(list_transform(p, lambda q: len(q.b)))", "list_transform(p, lambda q: q.b[2])[1]", "len(list_filter(w, lambda x: x > 5000000000000000000000000))",
              "list_sum(list_transform(w, lambda x: x + 1))::varchar", "list_sum(list_transform(x, lambda y: y + 0.5))", "list_transform(o.l, lambda x: x + o.k)[1]", f"list_sum(list_transform({n}, lambda x, i: x * i))", f"list_contains({n}, {C(['5', 'v', '0', 'null'])})::int", f"len({n})", f"list_sum({n})"])


def holds(): return C([f"list_contains({N_()}, {C(['0', '5', 'v', 'id % 9', '99'])})", f"not list_contains({N_()}, {C(['0', 'v'])})", f"list_contains({N_()}, 3) or v = 2", "list_contains(s, 't7')", "list_contains(x, 1.5)", "list_contains(w, 300000000000000000000000)", "len(n) > 1", "o.l is null", f"len(list_filter(n, lambda x: {test()})) > 0", "v < 5"])


def query():
    where = f" where {holds()}" if R.random() < .5 else ""
    counted = lambda: f"count({C(['n', 's', 'x', 'p', 'w', 'o', 'o.l', 'n[1]', 'p[1]', 'p[1].b'])})" + C(["", "", " filter (where v > 2)"])
    parts = C([1, 2, 3])
    aggs = [counted() if R.random() < .4 else f"{f}({value()})" for f in [C(["max", "min", "count"]) for _ in range(parts)]] + ["count(*)"]
    if R.random() < .3: return f"select v, {', '.join(aggs)} from {T}{where} group by v order by v"
    if R.random() < .15: return f"select id, {value()} a from {T}{where} order by id limit 50 offset {C([0, 1000])}"
    return f"select {', '.join(aggs)} from {T}{where}"


def text(v): return "" if v is None else str(v).lower() if isinstance(v, bool) else str(v)


def same(a, b):
    if a == b: return True
    try: return abs(float(a) - float(b)) <= 1e-9 * max(abs(float(a)), 1)
    except ValueError: return False


def ask(q, how):
    r = subprocess.run([BIN, "--no-init", *how, q], capture_output=True, text=True, timeout=100)
    return r.stderr[-300:] if r.returncode else [["" if v == "NULL" else v for v in x] for x in list(csv.reader(io.StringIO(r.stdout)))[1:]]


jobs, refused, bad = [], 0, 0
with ThreadPoolExecutor(3) as pool:
    for _ in range(N):
        q, how = query(), C([[], ["--workers", "1"], ["--workers", "3"], ["--memory", "100"]])
        try: want = [[text(v) for v in x] for x in db.execute(q).fetchall()]
        except duckdb.Error as e:
            refused += 1
            if refused < 3: print("refused", q, str(e)[:200])
            continue
        jobs.append((q, how, want, pool.submit(ask, q, how)))
    for q, how, want, f in jobs:
        got = f.result()
        if isinstance(got, str) or len(got) != len(want) or not all(len(a) == len(b) and all(map(same, a, b)) for a, b in zip(got, want)):
            bad += 1
            print("BAD", how, q.replace(T, "t"), "\n ", str(got)[:300], "\n ", str(want)[:300], flush=True)
print(f"{SEED}: {len(jobs)} queries, {bad} bad, {refused} refused by DuckDB")
sys.exit(bad > 0)
