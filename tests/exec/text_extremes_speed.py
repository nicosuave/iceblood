"""text_extremes_speed.py BIN..: latency of MIN and MAX of strings against DuckDB, on local files, on one thread and on four.

8 million rows with a string of 1,000 values and a nearly unique one, and 12 million of 1.5 million keys. Median of 7 or 3, for each iceblood build given.
"""
import statistics, subprocess, sys, tempfile, time
import duckdb

W = tempfile.mkdtemp()
db = duckdb.connect()
db.execute('SET enable_progress_bar = false')
db.execute(f"""COPY (SELECT 'val' || ((i * 7919) % 1000) v, 'name' || lpad(((i * 2654435761) % 8000000)::VARCHAR, 9, '0') u, i % 100 f
               FROM range(8000000) t(i)) TO '{W}/t.parquet'""")
# 12 million rows of 1.5 million keys that return at random, so that a string that leads in one worker mostly loses in the merge.
db.execute(f"""COPY (SELECT (hash(i, 1) % 1500000)::INT k, md5(i::VARCHAR) || (i % 1000) s FROM range(12000000) t(i)) TO '{W}/k.parquet'""")


def median(run, times=7):
    out = []
    for _ in range(times):
        t = time.time()
        run()
        out.append((time.time() - t) * 1000)
    return round(statistics.median(out))


db.execute('SET threads = 4')
for f in ['max(s)', 'first(s ORDER BY k)']:
    sql = f"SELECT count(*), min(m) FROM (SELECT k, {f} m FROM '{W}/k.parquet' GROUP BY k)"
    ours = [median(lambda: subprocess.run([b, '--no-init', '--workers', '4', sql], capture_output=True, check=True), 3) for b in sys.argv[1:]]
    print(f'{f} of 1.5M groups, 4 threads: iceblood {ours} ms, DuckDB {median(lambda: db.execute(sql).fetchall(), 3)} ms', flush=True)
db.execute('SET threads = 1')
for q in ['SELECT max(v), min(v) FROM t WHERE f < 90', 'SELECT f, max(v) FROM t GROUP BY f', 'SELECT f, max(u) FROM t GROUP BY f']:
    sql = q.replace(' t ', f" '{W}/t.parquet' ")
    ours = [median(lambda: subprocess.run([b, '--no-init', '--workers', '1', sql], capture_output=True, check=True)) for b in sys.argv[1:]]
    print(f'{q:<46} iceblood {ours} ms, DuckDB {median(lambda: db.execute(sql).fetchall())} ms', flush=True)
