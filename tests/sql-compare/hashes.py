"""hashes.py ICEBLOOD [SEED] [QUERIES]: HASH of random columns and what is done with it, compared with DuckDB.

Columns are of 32, 64 and 128 bits, UBIGINT with values past 2^63, doubles, dates, timestamps, decimals, UUIDs and strings, some from
a dictionary, with and without nulls. Queries hash up to three of them, take the remainder or a quotient, and filter, group by, or
take MIN and MAX of it. INTEGER values are not below 0, whose hashes differ from DuckDB's.
"""
import os, random, re, subprocess, sys, tempfile
import duckdb

BIN, SEED, COUNT = os.path.abspath(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else 1, int(sys.argv[3]) if len(sys.argv) > 3 else 60
rnd = random.Random(SEED)
con = duckdb.connect()
con.execute(f"SELECT setseed({SEED % 100 / 100})")
COLS = {
    "i": "(random() * 1000)::INTEGER", "b": "((random() - 0.5) * 1e18)::BIGINT", "u": "hash(range, 'u')", "h": "((random() - 0.5) * 1e18)::HUGEINT * 1000000007",
    "d": "round((random() - 0.5) * 1e6, 3)", "f": "(random() > 0.5)", "day": "DATE '2020-01-01' + (random() * 2000)::INTEGER", "ts": "TIMESTAMP '2020-01-01' + to_seconds((random() * 1e8)::INTEGER)",
    "m": "((random() - 0.5) * 1e6)::DECIMAL(15, 2)", "id": "md5(range::VARCHAR)::UUID", "word": "'w' || (random() * 40)::INTEGER", "text": "repeat('x', (random() * 12)::INTEGER) || range", }
made = ", ".join(f"{e} AS {c}, CASE WHEN random() < 0.3 THEN NULL ELSE {e} END AS {c}_n" for c, e in COLS.items())


def answer(sql):
    r = subprocess.run([BIN, "--no-init", "--workers", str(rnd.choice([1, 4])), sql], capture_output=True, text=True, timeout=60)
    if r.returncode:
        return r.stderr.strip()[:300]
    return sorted(r.stdout.replace("\t", ",").splitlines()[1:])


with tempfile.TemporaryDirectory() as d:
    con.execute(f"COPY (SELECT range % 7 AS g, {made} FROM range(30000)) TO '{d}/t.parquet' (ROW_GROUP_SIZE 9000)")
    bad = 0
    for _ in range(COUNT):
        cols = rnd.sample([c + s for c in COLS for s in ("", "_n")], rnd.choice([1, 1, 2, 3]))
        h = f"hash({', '.join(cols)})"
        n = rnd.choice([2, 3, 10, 16, 1000, 4294967297, 9223372036854775807])
        x = rnd.choice([h, f"{h} % {n}", f"{h} // {n}"])
        sql = rnd.choice([
            f"SELECT min({x}) AS lo, max({x}) AS hi, count(*) AS n FROM '{d}/t.parquet'", f"SELECT g, min({x}) AS lo, max({x}) AS hi FROM '{d}/t.parquet' GROUP BY g",
            f"SELECT count(*) AS n, min(i) AS i FROM '{d}/t.parquet' WHERE {h} % {rnd.choice([2, 3, 10])} = 0", f"SELECT {h} % 13 AS k, count(*) AS n FROM '{d}/t.parquet' GROUP BY k",
            f"SELECT {x} AS k, i FROM '{d}/t.parquet' WHERE i < 20", f"SELECT max({x}) FILTER (WHERE i > 500) AS hi, min({x}) FILTER (WHERE g = 3) AS lo FROM '{d}/t.parquet'"])
        got, want = answer(sql), sorted(",".join("" if v is None else str(v) for v in r) for r in con.execute(sql).fetchall())
        if got != want:
            bad += 1
            print("DIFFERS", sql, got[:3] if isinstance(got, list) else got, want[:3], sep="\n  ")
print(f"{COUNT} queries, {bad} bad")
sys.exit(bad > 0)
