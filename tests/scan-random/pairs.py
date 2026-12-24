"""pairs.py BIN [SEED [N]]: filters that compare two columns, alone and beside filters on one column, over Parquet written by PyArrow with and
without nulls, dictionaries and data page v2. Compares with DuckDB."""
import os
import random
import subprocess
import sys
import tempfile

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

BIN, SEED, N = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 1, int(sys.argv[3]) if len(sys.argv) > 3 else 300
rnd, rng = random.Random(SEED), np.random.default_rng(SEED)
home = os.path.join(os.environ.get("ICEBLOOD_TESTS", os.path.join(tempfile.gettempdir(), "iceblood-tests")), "pairs")
os.makedirs(home, exist_ok=True)
ROWS = 50_000


def nulls(xs, share):
    return pa.array(xs, mask=rng.random(ROWS) < share if share else None)


def make(i):
    share = [0, 0.02, 0.5, 0][i % 4]
    near = rng.integers(8000, 10500, ROWS)
    # Nulls in stretches too, so that some batches have none.
    text = np.array(["AIR", "MAIL", "SHIP", "", "a longer text than twelve"], dtype=object)[rng.integers(0, 5, ROWS)]
    t = pa.table({
        "a": nulls(rng.integers(-50, 50, ROWS), share), "b": nulls(rng.integers(-50, 50, ROWS), 0 if i % 2 else share),
        "d": nulls(near, share).cast(pa.int32()).cast(pa.date32()), "e": nulls(near + rng.integers(-30, 90, ROWS), share).cast(pa.int32()).cast(pa.date32()),
        "w": nulls(rng.integers(-2**62, 2**62, ROWS), share), "s": nulls(text, share), "x": nulls(rng.integers(0, 40, ROWS) / 4, share),
        "sorted": pa.array(np.arange(ROWS)),
    })
    path = f"{home}/{i}.parquet"
    pq.write_table(t, path, row_group_size=rnd.choice([3000, 20_000, ROWS]), use_dictionary=rnd.choice([True, False, ["d", "e", "s"]]),
                   data_page_version=rnd.choice(["1.0", "2.0"]), data_page_size=rnd.choice([2000, 100_000, 1 << 20]), compression=rnd.choice(["zstd", "snappy", "none"]))
    return path


OPS = ["<", "<=", ">", ">=", "=", "<>"]
PAIRS = [("a", "b"), ("d", "e"), ("a", "w"), ("w", "b"), ("e", "d"), ("a", "a"), ("sorted", "a")]


def one():
    k = rnd.randrange(6)
    if k == 0:
        return f"a {rnd.choice(OPS)} {rnd.randint(-55, 55)}"
    if k == 1:
        return f"d {rnd.choice(OPS)} DATE '1970-01-01' + {rnd.randint(7990, 10510)}"
    if k == 2:
        return rnd.choice(["s IN ('MAIL','SHIP')", "s = 'AIR'", "s <> ''", "s LIKE '%longer%'", "s IS NOT NULL"])
    if k == 3:
        return f"sorted {rnd.choice(['<', '>'])} {rnd.randrange(ROWS)}"
    if k == 4:
        return f"b BETWEEN {rnd.randint(-55, 0)} AND {rnd.randint(-5, 55)}"
    return f"x {rnd.choice(OPS)} {rnd.randint(0, 40) / 4}"


def query(path):
    terms = [f"{a} {rnd.choice(OPS)} {b}" for a, b in rnd.choices(PAIRS, k=rnd.randint(1, 2))] + [one() for _ in range(rnd.randint(0, 3))]
    rnd.shuffle(terms)
    got = rnd.choice(["count(*), sum(sorted)", "count(*), sum(a), min(d), max(e), sum(b)", "s, count(*), sum(a), max(w)", "count(s), min(s), max(s), sum(x)"])
    end = " GROUP BY s ORDER BY s NULLS LAST" if got.startswith("s,") else ""
    return f"SELECT {got} FROM '{path}' WHERE {' AND '.join(terms)}{end}"


paths, bad = [make(i) for i in range(8)], 0
queries = [query(rnd.choice(paths)) for _ in range(N)]
for q in queries:
    want = duckdb.sql(q).fetchall()
    r = subprocess.run([BIN, "--no-init", "--workers", rnd.choice(["1", "3"]), f"COPY ({q}) TO '{home}/out.parquet'"], capture_output=True, text=True)
    got = duckdb.sql(f"FROM '{home}/out.parquet'").fetchall() if r.returncode == 0 else r.stderr
    if got != want:
        bad += 1
        print(q, "\n  want", want[:3], "\n  got ", got[:3] if r.returncode == 0 else got, flush=True)
print(f"{bad} of {len(queries)} differ")
sys.exit(bad > 0)
