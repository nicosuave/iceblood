#!/usr/bin/env python3
"""waiting_filters.py S3SIM ICEBLOOD [SEED [N]]: filters on long columns that wait for those on short ones, such as the keys of a join.

N random fact tables (a code in runs or at random, ids, long texts, a number, nulls, with and without dictionaries and page indexes) and
two small tables in a store of its own, and six queries of each that join them and filter codes, ids and texts at once, by 1 to 16 workers,
compared with DuckDB. Says how many units were read in more than one pass. Needs pyarrow, numpy, duckdb."""
import csv, os, random, re, socket, subprocess, sys, tempfile, time, urllib.request
import duckdb, numpy as np, pyarrow as pa, pyarrow.parquet as pq

sim, ice = sys.argv[1:3]; seed = int(sys.argv[3]) if len(sys.argv) > 3 else 1; n = int(sys.argv[4]) if len(sys.argv) > 4 else 12
R, G, bad, late, units = random.Random(seed), np.random.default_rng(seed), 0, 0, 0
WORDS = np.array(["alpha", "beta", "gamma", "delta", "ünï", "omega", "", "x_y%z"])


def nulls(x): return pa.array(x, mask=G.random(len(x)) < R.choice([.01, .3]) if R.random() < .3 else None)


def texts(rows):
    if R.random() < .4: return np.array([f"{WORDS[i % 8]} comment {i}" * 3 for i in range(R.choice([5, 3000]))])[G.integers(0, 5, rows)]
    long = np.char.add(np.char.add(WORDS[G.integers(0, 8, rows)], G.integers(0, 1 << 60, rows).astype(str)), G.integers(0, 1 << 60, rows).astype(str))
    return np.char.add(long, WORDS[G.integers(0, 8, rows)])


def text_filter(c, have):
    word = R.choice(["alpha", "gamma", "ünï", "77", "zzz"]); some = [x for x in have if x is not None][:3] or ["none"]
    given = ", ".join("'" + x.replace("'", "''") + "'" for x in some + ["absent"])
    return R.choice([f"{c} like '%{word}%'", f"{c} like '{word}%'", f"{c} in ({given})", f"{c} = '{some[0]}'", f"({c} like '%{word}%' or {c} like '%11%22%')", f"{c} not like '%{word}%'", f"contains({c}, '{word}')"])


with tempfile.TemporaryDirectory(prefix="iceblood-waiting-") as d:
    with socket.socket() as s: s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]
    os.mkdir(f"{d}/b"); server = subprocess.Popen([sim, "--port", str(port), d], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    env = {"PATH": os.environ["PATH"], "HOME": d, "AWS_ENDPOINT_URL": f"http://127.0.0.1:{port}", "AWS_ACCESS_KEY_ID": "x", "AWS_SECRET_ACCESS_KEY": "y", "AWS_REGION": "us-east-1"}
    try:
        for _ in range(100):
            try: socket.create_connection(("127.0.0.1", port)).close(); break
            except OSError: time.sleep(.05)
        http = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        for i in range(n):
            rows = R.choice([60_000, 300_000, 700_000]); ids = R.choice([500, 200_000])
            code = G.integers(0, 40, rows); code = np.sort(code) if R.random() < .6 else code
            fact = {"code": nulls(code), "id": nulls(G.integers(0, ids, rows)), "note": nulls(texts(rows)), "info": nulls(texts(rows)), "v": nulls(G.integers(0, 1 << 40, rows))}
            order = list(fact); R.shuffle(order)
            pq.write_table(pa.table({c: fact[c] for c in order}), f"{d}/b/f{i}.parquet", compression=R.choice(["zstd", "snappy", "none"]), row_group_size=R.choice([rows, 100_000]),
                           use_dictionary=R.choice([True, False, ["code"]]), write_page_index=R.random() < .7, data_page_size=R.choice([20_000, 1 << 20]))
            pq.write_table(pa.table({"code": np.arange(40), "kind": [f"kind {k % 9}" for k in range(40)]}), f"{d}/b/c{i}.parquet")
            pq.write_table(pa.table({"id": np.arange(ids), "g": G.integers(0, R.choice([4, 2000]), ids)}), f"{d}/b/i{i}.parquet")
            net = R.choice(["latency-us=20000&conn-mbps=90&total-mbps=0", "latency-us=3000&conn-mbps=20&total-mbps=30", "latency-us=1000&conn-mbps=5&total-mbps=20"])
            http.open(urllib.request.Request(f"http://127.0.0.1:{port}/_sim/set?{net}", data=b"", method="POST")).read()
            some = {c: fact[c].slice(R.randrange(rows - 9), 3).to_pylist() for c in ("note", "info")}
            for _ in range(6):
                tables, where = [f"'{{0}}/f{i}.parquet' f"], []
                if R.random() < .7: tables.append(f"'{{0}}/c{i}.parquet' c"); where += ["c.code = f.code", R.choice(["c.kind = 'kind 3'", "c.kind in ('kind 1', 'kind 8')", "c.kind < 'kind 1x'"])]
                else: where.append(R.choice([f"f.code = {R.randrange(41)}", f"f.code in (3, {R.randrange(40)})", "f.code between 30 and 33"]))
                if R.random() < .5: tables.append(f"'{{0}}/i{i}.parquet' i"); where += ["i.id = f.id", "i.g = 1"]
                elif R.random() < .3: where.append(f"f.id in ({R.randrange(ids)}, {R.randrange(ids)}, 7)")
                for c in R.sample(["note", "info"], R.randint(1, 2)): where.append(text_filter(f"f.{c}", some[c]))
                if R.random() < .4: where.append(R.choice(["f.v > 1000", "f.v % 3 = 1", f"f.v > {1 << 39}"]))
                out = R.sample(["min(f.note)", "max(f.info)", "sum(f.v)", "count(f.id)", "max(f.id)", "min(f.code)", "count(distinct f.note)"], R.randint(0, 4))
                sql = f"select {', '.join(['count(*)'] + out)} from {', '.join(tables)} where {' and '.join(where)}"
                if R.random() < .25:
                    # The first rows of the table that pass: a filter that waits must not be left out of the count.
                    first = f"select f.* from {tables[0]} where {' and '.join(w for w in where if not re.search(r'[ci][.]', w))} limit {R.choice([1, 20, 1000])}"
                    sql = f"select count(*), sum(v), max(id), min(note), max(info) from ({first})"
                p = subprocess.run([ice, "--no-init", "--stats", "--workers", str(R.choice([1, 4, 16])), sql.replace("{0}", "s3://b")], env=env, capture_output=True, text=True)
                want = ["NULL" if x is None else str(x) for x in duckdb.execute(sql.replace("{0}", f"{d}/b")).fetchone()]
                have = list(csv.reader(p.stdout.splitlines()))[-1] if p.returncode == 0 else [p.stderr[-500:]]
                if have != want: bad += 1; print(sql, "\n  have", have, "\n  want", want)
                late += sum(map(int, re.findall(r"\blate: (\d+)", p.stderr))); units += sum(map(int, re.findall(r"\b(?:early|late): (\d+)", p.stderr)))
            for t in "fci": os.remove(f"{d}/b/{t}{i}.parquet")
    finally: server.kill()
print(f"seed {seed}: {n * 6} queries, {bad} wrong, {late} of {units} units in more than one pass"); sys.exit(bad > 0)
