"""Times query shapes that Velox, Photon or DataFusion optimize and iceblood may not, against DuckDB on the same local files.

usage: gaps.py ICEBLOOD DIR [NAME...]     DIR keeps the generated Parquet files. NAMES pick cases.

Both engines get 4 threads. Each case reports the best of 3 processes for iceblood and of 3 runs for DuckDB,
less the time of `SELECT 1` for iceblood, and whether the answers agree.
"""
import os, re, subprocess, sys, time
import duckdb

exe, home, only = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3:]
os.makedirs(home, exist_ok=True)
con = duckdb.connect()
con.execute("SET threads=4")
LIMIT = 40


def make(name, sql, opts="ROW_GROUP_SIZE 122880"):
    path = f"{home}/{name}.parquet"
    if not os.path.exists(path):
        con.execute(f"COPY ({sql}) TO '{path}.part' (FORMAT parquet, {opts})")
        os.rename(path + ".part", path)


def alp_like(name):
    """A file whose column `d` claims encoding 10 (ALP) in the footer. `a` stays readable."""
    import pyarrow as pa, pyarrow.parquet as pq
    path = f"{home}/{name}.parquet"
    t = pa.table({"a": pa.array(range(1000)), "d": pa.array([i / 4 for i in range(1000)])})
    pq.write_table(t, path, use_dictionary=False, column_encoding={"a": "PLAIN", "d": "BYTE_STREAM_SPLIT"}, compression="none")
    b = bytearray(open(path, "rb").read())
    start = len(b) - 8 - int.from_bytes(b[-8:-4], "little")
    # Field 2 of ColumnMetaData, a list of i32: BYTE_STREAM_SPLIT is 9, zigzag 0x12, and ALP 0x14.
    at = [i for i in range(start, len(b) - 4) if b[i] == 0x19 and b[i + 1] & 15 == 5 and 0x12 in b[i + 2 : i + 2 + (b[i + 1] >> 4)]]
    assert len(at) == 1, at
    b[b.index(0x12, at[0] + 2)] = 0x14
    open(path, "wb").write(b)


def wide(name, cols, groups):
    import numpy as np, pyarrow as pa, pyarrow.parquet as pq
    path = f"{home}/{name}.parquet"
    if os.path.exists(path):
        return
    n = 100
    t = pa.table({f"column_number_{i}": np.arange(n) + i for i in range(cols)})
    with pq.ParquetWriter(path, t.schema, use_dictionary=False) as w:
        for _ in range(groups):
            w.write_table(t)


make("points", "SELECT (hash(i) % 100000000)::BIGINT AS t, i AS v FROM range(1000000) r(i)")
make("spans", "SELECT i, (i * 20000)::BIGINT AS lo, (i * 20000 + 20000)::BIGINT AS hi FROM range(5000) r(i)")
make("many_spans", "SELECT i, (hash(i) % 100000000)::BIGINT AS lo, (hash(i) % 100000000 + 1000)::BIGINT AS hi FROM range(100000) r(i)")
make("few_points", "SELECT * FROM points_ WHERE v < 100000".replace("points_", f"'{home}/points.parquet'"))
make("sales", "SELECT (i % 200000)::BIGINT AS o, (hash(i) % 100)::BIGINT AS s, i AS v FROM range(4000000) r(i)")
make("hot", "SELECT (hash(i) % 2000)::BIGINT AS o, (hash(i, 1) % 3)::BIGINT AS s, i AS v FROM range(1000000) r(i)")
make("sorted", "SELECT i AS k, (hash(i) % 1000)::BIGINT AS v FROM range(10000000) r(i)")
make("shuffled", "SELECT (hash(i) % 10000000)::BIGINT AS k, (hash(i, 1) % 1000)::BIGINT AS v FROM range(10000000) r(i)")
make("nulls", "SELECT CASE WHEN i % 10 = 0 THEN NULL ELSE i END AS k FROM range(100000) r(i)")
make("nulls_few", "SELECT CASE WHEN i = 0 THEN NULL ELSE i * 7 END AS k FROM range(100) r(i)")
make("parts", "SELECT i AS p, (hash(i) % 200)::BIGINT AS kind FROM range(2000000) r(i)")
make("offers", "SELECT i // 4 AS p, (hash(i) % 100000)::BIGINT AS cost FROM range(8000000) r(i)")
wide("wide", 1000, 100)
wide("wide_one", 1000, 1)
wide("narrow", 10, 100)
alp_like("alp")

SORT = "SELECT sum(rn * v % 1000) FROM (SELECT v, row_number() OVER (ORDER BY k) AS rn FROM {})"
PRUNE = "SELECT count(*) FROM sorted p JOIN spans s ON p.k >= {} AND p.k < {} WHERE {}"
FAN = "SELECT count(*) FROM (SELECT v % {0} AS o, s FROM hot) a WHERE EXISTS (SELECT 1 FROM (SELECT v % {0} AS o, s FROM hot) b WHERE b.o = a.o AND b.s <> a.s)"
CASES = {
    "one": "SELECT 1",
    "range_5e3": "SELECT count(*), sum(p.v + s.i) FROM points p JOIN spans s ON p.t >= s.lo AND p.t < s.hi",
    "range_1e5": "SELECT count(*), sum(p.v + s.i) FROM few_points p JOIN many_spans s ON p.t >= s.lo AND p.t < s.hi",
    "semi_ne": "SELECT count(*) FROM sales a WHERE EXISTS (SELECT 1 FROM sales b WHERE b.o = a.o AND b.s <> a.s)",
    "anti_ne": "SELECT count(*) FROM sales a WHERE NOT EXISTS (SELECT 1 FROM sales b WHERE b.o = a.o AND b.s > a.s)",
    **{f"semi_ne_{1000000 // k}": FAN.format(k) for k in (100000, 10000, 1000, 100)},
    "band": "SELECT count(*) FROM hot a JOIN hot b ON a.o = b.o AND b.v BETWEEN a.v AND a.v + 1000",
    "sort_sorted": SORT.format("sorted"),
    "sort_shuffled": "SELECT sum(k * rn % 7) FROM (SELECT k, row_number() OVER (ORDER BY k) AS rn FROM shuffled)",
    "null_equal": "SELECT count(*), count(n.k) FROM nulls n JOIN nulls_few f ON n.k IS NOT DISTINCT FROM f.k",
    "intersect": "SELECT count(*), count(k) FROM (SELECT k FROM nulls INTERSECT SELECT k FROM nulls_few)",
    "agg_key": "SELECT count(*), sum(o.v) FROM (SELECT * FROM parts WHERE kind = 7) p JOIN (SELECT p, cost AS v FROM offers) o ON o.p = p.p "
               "WHERE o.v = (SELECT min(cost) FROM offers x WHERE x.p = p.p)",
    "prune_column": PRUNE.format("s.lo", "s.hi", "s.i < 3"),
    "prune_computed": PRUNE.format("s.lo + 5000000", "s.hi + 5000000", "s.i < 3"),
    "prune_apart": PRUNE.format("s.lo", "s.hi", "s.i IN (1, 250, 499)"),
    "prune_exists": "SELECT count(*) FROM sorted p WHERE EXISTS (SELECT 1 FROM spans s WHERE p.k >= s.lo AND p.k < s.hi AND s.i < 3)",
    "wide": "SELECT sum(column_number_500) FROM wide",
    "wide_one": "SELECT sum(column_number_500) FROM wide_one",
    "narrow": "SELECT sum(column_number_5) FROM narrow",
    "alp_other_column": "SELECT sum(a) FROM alp",
}
TABLES = "points spans many_spans few_points sales hot sorted shuffled nulls nulls_few parts offers wide wide_one narrow alp".split()


def named(sql):
    return re.sub(r"\b(FROM|JOIN) (\w+)", lambda m: f"{m[1]} '{home}/{m[2]}.parquet' " if m[2] in TABLES else m[0], sql)


def ours(sql):
    best, out = None, ""
    for _ in range(3):
        t = time.perf_counter()
        try:
            r = subprocess.run([exe, "--no-init", "--workers", "4", sql], capture_output=True, text=True, timeout=LIMIT)
        except subprocess.TimeoutExpired:
            return None, f"over {LIMIT} s"
        took = time.perf_counter() - t
        if r.returncode:
            return None, r.stderr.strip()[:160]
        best, out = min(best or took, took), r.stdout.strip().split("\n")[-1]
        if took > 5:
            break
    return best, out


def theirs(sql):
    best, out = None, ""
    for _ in range(3):
        t = time.perf_counter()
        try:
            out = ",".join(str(x) for x in con.execute(sql).fetchone())
        except duckdb.Error as e:
            return None, str(e)[:160]
        took = time.perf_counter() - t
        best = min(best or took, took)
        if took > 5:
            break
    return best, out


def skipped(sql):
    """Row groups of `sorted` that the scan skipped, of all it has."""
    r = subprocess.run([exe, "--no-init", "--workers", "4", "--profile", sql], capture_output=True, text=True, timeout=LIMIT)
    line = next((x for x in (r.stderr + r.stdout).split("\n") if "sorted.parquet" in x and "row groups;" in x), "")
    of, gone = re.search(r"([\d,]+) row groups;", line), re.search(r"([\d,]+) row groups skipped", line)
    return f"{gone[1] if gone else 0} of {of[1]} row groups skipped" if of else ""


base = ours("SELECT 1")[0]
print(f"{'case':<18}{'iceblood':>10}{'DuckDB':>10}  answers")
for name, sql in CASES.items():
    if only and name not in only:
        continue
    a, x = ours(named(sql))
    b, y = theirs(named(sql))
    f = lambda s, less=0: "-" if s is None else f"{(s - less) * 1000:.0f} ms"
    more = skipped(named(sql)) if name.startswith("prune") else ""
    print(f"{name:<18}{f(a, base):>10}{f(b):>10}  {'same' if x == y else f'ours {x!r}, DuckDB {y!r}'}  {more}", flush=True)
