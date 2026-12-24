"""text_extremes_speed.py BIN..: latency of MIN and MAX of strings on one thread, against DuckDB, on local files.

8 million rows with a string of 1,000 values and a nearly unique one. Median of 7, for each iceblood build given.
"""
import statistics, subprocess, sys, tempfile, time
import duckdb

W = tempfile.mkdtemp()
db = duckdb.connect()
db.execute('SET enable_progress_bar = false')
db.execute(f"""COPY (SELECT 'val' || ((i * 7919) % 1000) v, 'name' || lpad(((i * 2654435761) % 8000000)::VARCHAR, 9, '0') u, i % 100 f
               FROM range(8000000) t(i)) TO '{W}/t.parquet'""")
db.execute('SET threads = 1')


def median(run):
    out = []
    for _ in range(7):
        t = time.time()
        run()
        out.append((time.time() - t) * 1000)
    return round(statistics.median(out))


for q in ['SELECT max(v), min(v) FROM t WHERE f < 90', 'SELECT f, max(v) FROM t GROUP BY f', 'SELECT f, max(u) FROM t GROUP BY f']:
    sql = q.replace(' t ', f" '{W}/t.parquet' ")
    ours = [median(lambda: subprocess.run([b, '--no-init', '--workers', '1', sql], capture_output=True, check=True)) for b in sys.argv[1:]]
    print(f'{q:<46} iceblood {ours} ms, DuckDB {median(lambda: db.execute(sql).fetchall())} ms')
