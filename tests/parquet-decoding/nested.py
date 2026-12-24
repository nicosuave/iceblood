"""nested.py FILE BINARY: nanoseconds a row for lists and structs of 4 million rows, one worker, best of 4, against DuckDB with
one thread. Writes FILE when it isn't there. Ends with an error when an answer differs."""
import os, re, subprocess, sys, time
import duckdb

ROWS = 4_000_000
path, binary = sys.argv[1:3]
con = duckdb.connect()
con.execute("SET threads = 1")
if not os.path.exists(path):
    con.execute(f"""COPY (SELECT i f, [i, i + 1, i * 7 % 1000] l, {{'a': i, 'b': i % 100}} s, ['t' || (i % 50), 'x'] t
                    FROM range({ROWS}) r(i)) TO '{path}' (COMPRESSION uncompressed, ROW_GROUP_SIZE 262144)""")
bad = 0
for sql in ("SELECT sum(len(l)) FROM T", "SELECT sum(l[1]) FROM T", "SELECT sum(x) FROM (SELECT unnest(l) x FROM T)", "SELECT max(t[1]) FROM T",
            "SELECT sum(l[1]) FROM T WHERE f % 100 = 0", "SELECT sum(s.a) FROM T", "SELECT sum(s.b) FROM T"):
    q = re.sub(r"\bT\b", lambda _: f"'{path}'", sql)
    p = subprocess.run([binary, "--no-init", "--workers", "1", "--cache-memory", "1", "--repeat", "4", q], capture_output=True, text=True)
    times = [int(x) for x in re.findall(r"time_us=(\d+)", p.stdout + p.stderr)]
    best = 1e9
    for _ in range(4):
        start = time.perf_counter()
        rows = con.execute(q).fetchall()
        best = min(best, time.perf_counter() - start)
    same = bool(times) and p.stdout.split("\n")[1].strip('"') == str(rows[0][0])
    bad += not same
    print(f"{sql:52} iceblood {min(times or [0]) * 1e3 / ROWS:6.2f}  duckdb {best * 1e9 / ROWS:6.2f}  {'same' if same else 'DIFFERS'}", flush=True)
sys.exit(bad > 0)
