#!/usr/bin/env python3
"""beside_filters.py S3SIM ICEBLOOD [SEED [N]]: columns too short for a request of their own, which are read with the filter columns beside them.

N random tables of short and long columns (constants, few values, texts, nulls, with and without dictionaries and page indexes) in a store
of its own, and four queries of each with filters that statistics can't judge, by 1 to 16 workers, compared with DuckDB. Needs pyarrow, numpy, duckdb."""
import csv, os, random, socket, subprocess, sys, tempfile, time, urllib.request
import duckdb, numpy as np, pyarrow as pa, pyarrow.parquet as pq

sim, ice = sys.argv[1:3]; seed = int(sys.argv[3]) if len(sys.argv) > 3 else 1; n = int(sys.argv[4]) if len(sys.argv) > 4 else 20
R, G, bad = random.Random(seed), np.random.default_rng(seed), 0


def column(rows):
    kind = R.choice(["constant", "few", "few texts", "long", "texts", "sorted", "reals"])
    x = {"constant": lambda: np.full(rows, 7), "few": lambda: G.integers(0, R.choice([2, 30]), rows), "long": lambda: G.integers(0, 1 << 60, rows),
         "few texts": lambda: np.array(["", "a", "some words", "ünï"])[G.integers(0, 4, rows)], "texts": lambda: np.char.add("t", G.integers(0, 1 << 40, rows).astype(str)),
         "sorted": lambda: np.sort(G.integers(0, 1 << 30, rows)), "reals": lambda: G.random(rows).round(3)}[kind]()
    return pa.array(x, mask=G.random(rows) < R.choice([.01, .5]) if R.random() < .4 else None)


with tempfile.TemporaryDirectory(prefix="iceblood-beside-") as d:
    with socket.socket() as s: s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]
    os.mkdir(f"{d}/b"); server = subprocess.Popen([sim, "--port", str(port), d], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    env = {"PATH": os.environ["PATH"], "HOME": d, "AWS_ENDPOINT_URL": f"http://127.0.0.1:{port}", "AWS_ACCESS_KEY_ID": "x", "AWS_SECRET_ACCESS_KEY": "y", "AWS_REGION": "us-east-1"}
    try:
        for _ in range(100):
            try: socket.create_connection(("127.0.0.1", port)).close(); break
            except OSError: time.sleep(.05)
        http = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        for i in range(n):
            rows = R.choice([50_000, 400_000, 1_500_000]); names = [f"c{k}" for k in range(R.randint(3, 7))]
            t = {c: column(rows) for c in names}; at = R.randrange(len(names)); t[names[at]] = pa.array(G.integers(0, R.choice([1000, 1 << 40]), rows)); key = names[at]
            pq.write_table(pa.table(t), f"{d}/b/{i}.parquet", compression=R.choice(["zstd", "snappy", "none"]), row_group_size=R.choice([rows, 100_000]),
                           use_dictionary=R.random() < .6, write_page_index=R.random() < .7, data_page_size=R.choice([20_000, 1 << 20]))
            net = R.choice(["latency-us=20000&conn-mbps=90&total-mbps=0", "latency-us=3000&conn-mbps=20&total-mbps=30"])
            http.open(urllib.request.Request(f"http://127.0.0.1:{port}/_sim/set?{net}", data=b"", method="POST")).read()
            for _ in range(4):
                where = R.choice([f"{key} % 7 = 2 or {key} % 5 = 3", f"{key} + 1 = {R.randrange(1000)}", f"{key} * 2 % 7 = 3", f"{key} % 10 in (1, 4)", f"{key} % 500 < 2", f"{key} * 3 = {3 * R.randrange(1000)}", f"abs({key} - 5) < 20", f"{key} % 3 = 1 and {R.choice(names)} is not null"])
                sql = "select count(*), " + ", ".join(f"max({c}), min({c}), count({c})" for c in names) + f" from '{{}}/{i}.parquet' where {where}"
                p = subprocess.run([ice, "--workers", str(R.choice([1, 4, 16])), sql.format("s3://b")], env=env, capture_output=True, text=True)
                want = ["NULL" if x is None else str(x) for x in duckdb.execute(sql.format(f"{d}/b")).fetchone()]
                have = list(csv.reader(p.stdout.splitlines()))[-1] if p.returncode == 0 else [p.stderr]
                if have != want: bad += 1; print(sql, "\n  have", have, "\n  want", want)
            os.remove(f"{d}/b/{i}.parquet")
    finally: server.kill()
print(f"seed {seed}: {n * 4} queries, {bad} wrong"); sys.exit(bad > 0)
