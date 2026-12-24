# text_speed.py BINARY...: milliseconds (best of 7) and peak memory of filters and totals over functions of 5 million texts that all differ,
# for each binary and for DuckDB over the same files, 4 threads.
import glob, os, re, subprocess, sys, tempfile, time

import duckdb

QUERIES = """sum(y) FROM r WHERE upper(s) = 'ABC'
sum(y) FROM r WHERE trim(s) = 'abc'
sum(y) FROM r WHERE length(s) > 40
sum(y) FROM r WHERE s LIKE '%zzz%'
sum(length(s)) FROM r
max(upper(s)) FROM r""".splitlines()
folder = os.path.join(tempfile.gettempdir(), "iceblood-text-speed")


def run(binary, sql):
    """Its time, and the most memory it took in MB."""
    p = subprocess.Popen([binary, "--no-init", "--workers", "4", "--folder", folder, "--stats", sql], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    told = p.stdout.read()
    _, status, used = os.wait4(p.pid, 0)
    if status:
        sys.exit(told)
    return int(re.search(r"time_us=(\d+)", told)[1]) / 1e3, used.ru_maxrss // 1024


if not os.path.exists(folder):
    os.makedirs(folder)
    run(sys.argv[1], "CREATE TABLE r AS SELECT md5(i::VARCHAR) s, i::BIGINT y FROM range(5000000) t(i)")
con = duckdb.connect(config={"threads": 4})
files = glob.glob(folder + "/r/data/**/*.parquet", recursive=True)
con.execute(f"CREATE VIEW r AS FROM read_parquet({files})")
for q in QUERIES:
    line = []
    for b in sys.argv[1:]:
        got = [run(b, "SELECT " + q) for _ in range(7)]
        line.append(f"{min(t for t, _ in got):5.0f} ms {max(m for _, m in got):4} MB")
    took = []
    for _ in range(7):
        start = time.time()
        con.execute("SELECT " + q).fetchall()
        took.append(time.time() - start)
    print(*line, f"DuckDB {min(took) * 1e3:4.0f} ms", q, sep="  ")
