"""GROUP BY and DISTINCT over many keys of which few repeat, against DuckDB.

    frozen_groups.py ICEBLOOD SEED [QUERIES]

A worker's table of groups stops to grow when it is full, and the rows of new keys pass it by, past a Bloom filter of its keys. So the files have a few
frequent keys and up to a million others, in several shares and orders: first the frequent ones, last, or mixed, with a change of the keys in the middle.
Keys are numbers of all widths, texts, dates, decimals, several columns and NULL. The answers are written to Parquet and compared there row by row,
with one to four workers and much or little memory.
"""

import os
import random
import subprocess
import sys
import tempfile

import duckdb

BINARY, SEED = os.path.abspath(sys.argv[1]), int(sys.argv[2])
QUERIES = int(sys.argv[3]) if len(sys.argv) > 3 else 25
R = random.Random(SEED)
KEYS = {
    "a": "x::BIGINT",
    "b": "(x % 2000003)::INTEGER",
    "c": "'https://example.org/' || x",
    "d": "CASE WHEN x % 5 = 0 THEN NULL ELSE 'k' || (x % 300007) END",
    "e": "(x * 1000003) % 9007199254740993 - 4503599627370496",
    "f": "DATE '1970-01-01' + (x % 60000)::INTEGER",
    "h": "(x / 100)::DECIMAL(18, 2)",
    "i": "x::HUGEINT * 1000000000000000000",
    "j": "(x % 100)::TINYINT",
    "l": "CASE WHEN x % 3 = 0 THEN NULL ELSE x / 7.0 END",
    "m": "substr('abcdefghijklmnop' || x, 1, 1 + (x % 23)::INTEGER)",
}


def one(*xs):
    return R.choice(xs)


def made(path):
    rows, hot = one(60_000, 400_000, 1_200_000), one(1, 10, 1000, 30_000)
    share, spread = one(0.02, 0.25, 0.5, 0.9), one(1000, 100_000, 3_000_000)
    often, seldom = f"(hash(i, 1) % {hot})::BIGINT", f"(hash(i, 2) % {spread})::BIGINT + {one(0, 10_000_000)}"
    x = one(
        f"CASE WHEN hash(i, 3) % 1000 < {int(share * 1000)} THEN {often} ELSE {seldom} END",
        f"CASE WHEN i < {int(rows * share)} THEN {often} ELSE {seldom} END",
        f"CASE WHEN i > {int(rows * share)} THEN {often} ELSE {seldom} END",
        f"CASE WHEN i < {rows // 2} THEN {often} ELSE {often} + 5000000 END",
        "i",
    )
    D.execute(f"COPY (SELECT {', '.join(f'{e} AS {k}' for k, e in KEYS.items())}, (hash(i, 4) % 1000)::INTEGER AS v, nullif(i % 77, 5)::BIGINT AS w, 't' || (i % 501) AS t FROM (SELECT i, {x} AS x FROM range({rows}) r(i))) TO '{path}' (ROW_GROUP_SIZE {one(10_000, 60_000, 122_880)})")
    return f"{rows} rows, {hot} frequent, share {share}, {x}"


D = duckdb.connect()
bad = 0
AGGREGATES = ["count(*)", "count(w)", "sum(v)", "sum(w)", "min(v)", "max(w)", "min(t)", "max(t)", "round(avg(v), 6)", "count(DISTINCT t)", "bool_or(v = 7)", "sum(v) FILTER (WHERE w > 40)", "max(c)", "sum(h)"]
with tempfile.TemporaryDirectory() as folder:
    about = {f"{folder}/f{i}.parquet": None for i in range(3)}
    for path in about:
        about[path] = made(path)
    for n in range(QUERIES):
        path = R.choice(list(about))
        keys = R.sample(list(KEYS), one(1, 1, 1, 2, 3))
        given = [one(k, k, k, f"{k} IS NULL", f"length({k}::VARCHAR)") for k in keys]
        source = f"'{path}'" + one("", "", " WHERE v < 700", " WHERE w IS NOT NULL", " WHERE t <> 't7'")
        k = ", ".join(f"{e} AS k{i}" for i, e in enumerate(given))
        g = ", ".join(str(i + 1) for i in range(len(given)))
        a = "".join(f", {x} AS a{i}" for i, x in enumerate(R.sample(AGGREGATES, R.randint(1, 4))))
        sql = one(
            f"SELECT {k}{a} FROM {source} GROUP BY {g}",
            f"SELECT {k}{a} FROM {source} GROUP BY {g}",
            f"SELECT {k}{a} FROM {source} GROUP BY {g} HAVING count(*) > 1",
            f"SELECT DISTINCT {k} FROM {source}",
            f"SELECT a0, count(*) AS n FROM (SELECT {k}{a} FROM {source} GROUP BY {g}) GROUP BY 1",
            f"SELECT q.* FROM (SELECT {k}{a} FROM {source} GROUP BY {g}) q JOIN (SELECT DISTINCT a FROM '{R.choice(list(about))}' WHERE v < 300) o ON hash(q.k0) <> 1 AND length(q.k0::VARCHAR) = o.a",
        )
        options = ["--workers", one("1", "2", "4"), *one([], [], ["--memory", "16"], ["--memory", "4"], ["--memory", "1"])]
        out = f"{folder}/out.parquet"
        r = subprocess.run([BINARY, *options, f"COPY ({sql}) TO '{out}'"], capture_output=True, text=True, timeout=170)
        if r.returncode:
            bad += 1
            print("BAD", r.returncode, r.stderr.strip()[:300], *options, sql, flush=True)
            continue
        want = f"({sql})"
        only = [D.execute(f"SELECT count(*), any_value(q::VARCHAR) FROM (({x} EXCEPT ALL {y})) q").fetchone() for x, y in ((f"FROM {want}", f"FROM '{out}'"), (f"FROM '{out}'", f"FROM {want}"))]
        if only[0][0] or only[1][0]:
            bad += 1
            print("BAD", *options, sql, "\n  only DuckDB", only[0], "\n  only ours  ", only[1], "\n ", about[path], flush=True)
        os.remove(out)
print(f"{SEED}: {QUERIES} queries, {bad} bad")
sys.exit(bad > 0)
