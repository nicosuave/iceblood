"""Measures what partitioning, compaction and sorting save, for the table in docs/performance.md.

    python layouts.py ICEBLOOD S3SIM

Makes 8 million events in four layouts on a simulated store with 20 ms latency and prints the median of three cold runs of each query. Takes about
a minute and 1.5 GB of disk. Fails if two layouts give different answers.
"""
import os, re, statistics, subprocess, sys, tempfile, time

ICEBLOOD, S3SIM = sys.argv[1:3]
PORT = os.environ.get("PORT", "9107")
COLUMNS = "(ts TIMESTAMP, user_id BIGINT, kind VARCHAR, country VARCHAR, amount DECIMAL(9, 2), payload VARCHAR) PARTITIONED BY (month(ts))"
ROWS = """SELECT TIMESTAMP '2026-01-01' + to_seconds((i * 7919) % 15552000) AS ts, (hash(i) % 200000)::BIGINT AS user_id,
  ['view', 'click', 'cart', 'purchase'][1 + (hash(i + 1) % 4)::INT] AS kind, ['de', 'fr', 'us', 'jp', 'br'][1 + (hash(i + 2) % 5)::INT] AS country,
  ((hash(i + 3) % 100000) / 100)::DECIMAL(9, 2) AS amount, md5(i::VARCHAR) AS payload, i AS n FROM range(8000000) r(i)"""
QUERIES = {
    "one user": "SELECT count(*), sum(amount) FROM {} WHERE user_id = 4242",
    "one day": "SELECT country, sum(amount) FROM {} WHERE ts >= '2026-05-10' AND ts < '2026-05-11' GROUP BY country ORDER BY country",
    "full scan": "SELECT country, sum(amount) FROM {} GROUP BY country ORDER BY country",
}
PARTS = 100


def load():
    yield f"CREATE TEMP TABLE raw AS {ROWS}"
    for table in ("compacted", "sorted", "bloom", "small"):
        yield f"CREATE TABLE demo.{table} {COLUMNS}"
    yield "ALTER TABLE demo.bloom SET ('write.parquet.bloom-filter-enabled.column.user_id' = 'true')"
    yield "INSERT INTO demo.compacted SELECT * EXCLUDE (n) FROM raw"
    yield "INSERT INTO demo.bloom SELECT * EXCLUDE (n) FROM raw"
    yield "INSERT INTO demo.sorted SELECT * EXCLUDE (n) FROM raw ORDER BY user_id"
    for part in range(PARTS):
        yield f"INSERT INTO demo.small SELECT * EXCLUDE (n) FROM raw WHERE n % {PARTS} = {part}"


def main():
    with tempfile.TemporaryDirectory() as root:
        os.mkdir(f"{root}/lake")
        env = os.environ | {"AWS_ENDPOINT_URL": f"http://127.0.0.1:{PORT}", "AWS_ACCESS_KEY_ID": "x", "AWS_SECRET_ACCESS_KEY": "x", "AWS_REGION": "us-east-1"}
        store = subprocess.Popen([S3SIM, "--port", PORT, "--latency-us", "20000", "--conn-mbps", "90", "--total-mbps", "600", root])
        try:
            time.sleep(0.5)

            def run(sql):
                done = subprocess.run([ICEBLOOD, "--no-init", "--folder", "s3://lake", "--file", "/dev/stdin"], input=sql, env=env, text=True, capture_output=True)
                if done.returncode:
                    sys.exit(f"{done.stderr}\n{sql[:300]}")
                return done.stdout

            run(";\n".join(load()))
            print(f"{'query':10} {'layout':10} {'ms':>6}  read")
            for name, query in QUERIES.items():
                answers = set()
                for table in ("small", "compacted", "sorted", "bloom"):
                    sql = query.format(f"demo.{table}")
                    answers.add(run(sql))
                    plans = [run(f"EXPLAIN ANALYZE {sql}") for _ in range(3)]
                    ms = statistics.median(float(re.search(r"rows in ([\d.,]+) ms", p)[1].replace(",", "")) for p in plans)
                    total = re.search(r"ms, (?!of)([^\n]* requests)", plans[0].splitlines()[0])
                    read = re.search(r"of (\d[^\n]*row groups)", plans[0])
                    files = re.search(r"rows of ([^\n]*row groups)", plans[0])
                    print(f"{name:10} {table:10} {ms:6.0f}  {files[1] if files else read}; {total[1] if total else plans[0].splitlines()[0]}")
                if len(answers) != 1:
                    sys.exit(f"{name}: the layouts give different answers")
        finally:
            store.terminate()


main()
