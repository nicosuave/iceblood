"""Times joins and functions whose cost is in the probe, the pairs or null rows, for two builds and DuckDB on the same Parquet files.

usage: probe_speed.py ICEBLOOD DIR [OTHER_ICEBLOOD]     DIR keeps the generated files, about 550 MB

All get 4 threads. A time is the median of 4 warm runs, in ms. The answers of all must agree.
"""
import os, re, statistics, subprocess, sys, time

import duckdb

exes, home = [os.path.abspath(sys.argv[1])] + [os.path.abspath(x) for x in sys.argv[3:]], os.path.abspath(sys.argv[2])
os.makedirs(home, exist_ok=True)
con = duckdb.connect()
con.execute("SET threads=4; SET enable_progress_bar=false")
TIME = "timestamp '2024-01-01' + interval (hash(i, 9) % 30000000) second"
TABLES = {
    # `big` has 4 million values, `dup` 100,000 and `few` 5,000, all too scattered for a bitmap. Every 100th `note` is null.
    "fact": f"""SELECT i, (hash(i, 1) % 4000000)::BIGINT * 1000003 AS big, (hash(i, 2) % 100000)::BIGINT * 7919777 AS dup,
                (hash(i, 3) % 5000)::BIGINT * 1000000007 AS few, (hash(i, 4) % 1000)::INT AS k,
                CASE WHEN i % 100 <> 0 THEN 'note-' || hash(i, 8) END AS note, {TIME} AS ts FROM range(8000000) r(i)""",
    "dim": f"""SELECT i, i * 1000003 AS big, (i % 100000) * 7919777 AS dup, (hash(i, 3) % 5000)::BIGINT * 1000000007 AS few,
               (i % 1000)::INT AS k, {TIME} AS ts, i * 3 AS x FROM range(2000000) r(i)""",
}
for name, sql in TABLES.items():
    path = f"{home}/{name}.parquet"
    if not os.path.exists(path):
        con.execute(f"COPY ({sql}) TO '{path}.part' (FORMAT parquet, ROW_GROUP_SIZE 250000)")
        os.rename(path + ".part", path)

CASES = {
    "left join, half unmatched": "SELECT count(*), count(d.x), sum(d.x) FROM fact f LEFT JOIN dim d ON f.big = d.big",
    "left join, 6 columns": "SELECT count(*), sum(d.x), sum(d.i), sum(d.k), max(epoch(d.ts)::BIGINT), sum(d.few) FROM fact f LEFT JOIN (SELECT * FROM dim WHERE i % 100 <> 1) d ON f.big = d.big",
    "asof join": "SELECT count(*), sum(epoch(d.ts)::BIGINT) FROM fact f ASOF JOIN dim d ON f.k = d.k AND f.ts >= d.ts",
    "exists with or": "SELECT count(*) FROM (SELECT * FROM dim WHERE i < 400000) d WHERE EXISTS (SELECT 1 FROM fact f WHERE f.dup = d.dup OR f.big = d.big)",
    "semi join, 400 rows a key": "SELECT count(*) FROM fact WHERE few IN (SELECT few FROM dim)",
    "length of text with nulls": "SELECT sum(length(note)), count(*) FILTER (WHERE note = 'note-5') FROM fact",
}

# DuckDB compares all pairs for the OR, which takes minutes.
SPLIT = {"exists with or": CASES["exists with or"].replace("EXISTS (", "(EXISTS (").replace(" OR f.big", ") OR EXISTS (SELECT 1 FROM fact f WHERE f.big") + ")"}


def ours(exe, sql):
    r = subprocess.run([exe, "--no-init", "--workers", "4", "--repeat", "5", sql], capture_output=True, text=True)
    took = [int(x) / 1000 for x in re.findall(r"time_us=(\d+)", r.stdout + r.stderr)]
    rows = [x for x in r.stdout.splitlines() if x and not x.startswith("time_us")]
    return (statistics.median(took[1:]) if len(took) > 1 else None), (rows[-1] if r.returncode == 0 and rows else r.stderr.strip()[:200])


def theirs(sql):
    took = []
    for _ in range(5):
        t = time.perf_counter()
        row = con.execute(sql).fetchall()[0]
        took.append((time.perf_counter() - t) * 1000)
    return statistics.median(took[1:]), ",".join(str(x) for x in row)


def placed(sql):
    return re.sub(r"(FROM|JOIN) (fact|dim)\b", rf"\1 '{home}/\2.parquet'", sql)


bad = 0
print(f"{'case':<28}" + "".join(f"{os.path.basename(x):>12}" for x in exes) + f"{'DuckDB':>12}")
for name, sql in CASES.items():
    got = [ours(x, placed(sql)) for x in exes] + [theirs(placed(SPLIT.get(name, sql)))]
    wrong = len({x for _, x in got}) > 1
    bad += wrong
    print(f"{name:<28}" + "".join(f"{'-' if t is None else round(t):>12}" for t, _ in got) + (f"  {[x for _, x in got]}" if wrong else ""), flush=True)
sys.exit(bool(bad))
