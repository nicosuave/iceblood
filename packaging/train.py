"""train.py ICEBLOOD: the queries that a release is optimized for. ICEBLOOD is a build with `--pgo generate`, which counts what runs.

Reads and joins are those of tests/shapes, over a made-up web shop. The rest is below: Iceberg tables that are written, changed and read, files in
other formats, and the server. NO QUERY AND NO DATA OF A BENCHMARK THAT WE PUBLISH GOES IN HERE (TPC-H, TPC-DS, ClickBench): our own charts would
gain from it. Needs duckdb, as tests/shapes does. Takes about two minutes on four cores and 1 GB of disk."""
import os
import signal
import subprocess
import sys
import tempfile
import time
import urllib.request

ROWS = 1_000_000
WINDOWS = os.name == "nt"
CHANGES = """
CREATE TABLE sales AS SELECT id, customer_id, session_id, event, ts, product_id, category, price, quantity, channel, page, props FROM '{s}';
CREATE TABLE customers AS SELECT * FROM '{c}';
CREATE TABLE daily (day DATE, category VARCHAR, n BIGINT, total DECIMAL(18, 2)) PARTITIONED BY (month(day));
INSERT INTO daily SELECT ts::DATE, category, count(*), sum(price * quantity) FROM sales GROUP BY ALL;
INSERT INTO sales SELECT id + 1000000, customer_id, session_id, event, ts + INTERVAL 1 DAY, product_id, category, price, quantity, channel, page, props FROM sales WHERE id % 10 = 0;
UPDATE sales SET price = price * 2 WHERE product_id % 50 = 3;
DELETE FROM sales WHERE customer_id % 40 = 7;
MERGE INTO customers c USING (SELECT customer_id + 100000 AS customer_id, max(ts) AS ts FROM sales GROUP BY 1) n ON c.customer_id = n.customer_id WHEN MATCHED THEN UPDATE SET signed_up = n.ts WHEN NOT MATCHED THEN INSERT VALUES (n.customer_id, n.ts, 'new');
SELECT event, count(*), sum(price), max(page) FROM sales GROUP BY 1 ORDER BY 2 DESC;
SELECT c.country, count(DISTINCT s.session_id), sum(s.quantity) FROM sales s JOIN customers c USING (customer_id) WHERE s.ts >= TIMESTAMP '2026-03-01' GROUP BY 1 ORDER BY 3 DESC LIMIT 10;
SELECT id, page, props FROM sales WHERE product_id = 77 ORDER BY ts DESC LIMIT 20;
SELECT * FROM daily WHERE day BETWEEN DATE '2026-02-01' AND DATE '2026-02-07' ORDER BY total DESC LIMIT 10;
COPY (SELECT * FROM sales) TO '{out}/zstd.parquet' (FORMAT parquet, COMPRESSION zstd);
COPY (SELECT id, event, ts, price, page FROM sales) TO '{out}/sales.csv' (FORMAT csv, HEADER);
COPY (SELECT id, event, ts, price, page FROM sales WHERE id % 5 = 0) TO '{out}/sales.json' (FORMAT json);
SELECT category, sum(price), count(DISTINCT customer_id), min(ts) FROM '{out}/zstd.parquet' WHERE channel <> 'mail' GROUP BY 1;
SELECT event, count(*), avg(price) FROM '{out}/sales.csv' GROUP BY 1;
SELECT event, count(*), avg(price) FROM '{out}/sales.json' GROUP BY 1;
"""
SERVED = [
    "SELECT count(*) FROM sales",
    "SELECT channel, count(*) AS n, sum(price) FROM sales WHERE event = 'purchase' GROUP BY 1 ORDER BY 2 DESC",
    "SELECT product_id, count(*) AS n FROM sales WHERE ts >= TIMESTAMP '2026-05-01' GROUP BY 1 ORDER BY 2 DESC LIMIT 10",
    "SELECT * FROM customers WHERE customer_id = 4711",
    "SELECT min(ts), max(ts) FROM sales",
    "SELECT page, count(*) FROM sales WHERE page LIKE '%/shop/1%' GROUP BY 1 ORDER BY 2 DESC LIMIT 10",
]


def serve(iceblood, folder):
    server = subprocess.Popen([iceblood, "serve", "--no-init", "--workers", "2", "--folder", folder, "--listen", "127.0.0.1:8479"], stderr=subprocess.DEVNULL,
                              creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if WINDOWS else 0)
    try:
        for query in SERVED * 5:
            for _ in range(100):
                try:
                    with urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:8479/v1/query", query.encode())) as answer: answer.read()
                    break
                except urllib.error.HTTPError: raise
                except OSError: time.sleep(0.1)
            else: sys.exit("the server didn't answer")
    finally:
        # Ended any other way, it wouldn't write its counts. Windows sends Ctrl+C to no single process, only Ctrl+Break to a group.
        server.send_signal(signal.CTRL_BREAK_EVENT if WINDOWS else signal.SIGINT)
        server.wait(60)


iceblood = os.path.abspath(sys.argv[1])
shapes = os.path.join(os.path.dirname(os.path.abspath(__file__)), "../tests/shapes/shapes.py")
with tempfile.TemporaryDirectory() as out:
    env = {**os.environ, "SHAPES_DATA": out}
    # Workers that count in the same places slow each other down sixfold. So one worker runs the most rows, and several only show how they share.
    for rows, workers in ((ROWS, 1), (ROWS // 10, 4)):
        runs = []
        for queries, compression in zip(("reports.sql", "shop.sql", "shapes.sql"), ("zstd", "snappy", "zstd") if workers == 1 else ("snappy", "zstd", "snappy")):
            runs.append((queries, subprocess.Popen([sys.executable, shapes, iceblood, "--rows", str(rows), "--runs", "2", "--workers", str(workers), "--queries", queries,
                                                    "--compression", compression],
                                                   env={**env, "SHAPES_DATA": f"{out}/{queries}"}, stdout=subprocess.PIPE, text=True)))
        for queries, run in runs:
            said = run.communicate()[0]
            failed = [line for line in said.splitlines() if line.startswith("FAILED")]
            if run.returncode or failed: sys.exit("\n".join(failed) or f"{queries} failed")
            print(f"{queries}, {rows} rows, {workers} workers:", said.split("\n\n")[0].count("\n") + 1, "queries", flush=True)
    os.makedirs(f"{out}/tables")
    changes = CHANGES
    for name, value in (("s", f"{out}/shop.sql/{ROWS}/s.parquet"), ("c", f"{out}/shop.sql/{ROWS}/c.parquet"), ("out", out)): changes = changes.replace("{" + name + "}", value)
    subprocess.run([iceblood, "--no-init", "--workers", "2", "--folder", f"{out}/tables", changes], check=True, stdout=subprocess.DEVNULL)
    print("changes", flush=True)
    serve(iceblood, f"{out}/tables")
    print("server", flush=True)
