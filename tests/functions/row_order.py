#!/usr/bin/env python3
"""Checks which rows LIMIT and OFFSET take, and which numbers row_number() gives, without ORDER BY.

    row_order.py BINARY [--duckdb PATH] [--seed N] [--rounds N]

Each round has files of numbers in no order (Parquet with small row groups, CSV and JSON, one file or several) and an
Iceberg table that gets several inserts and deletes, as a table of DuckDB does. Random queries over them with filters,
LIMIT and OFFSET, and windows without an order, have to give the rows that DuckDB gives, which keeps the order of files
and of inserts. DuckDB doesn't keep it within the partitions of a window, so there it gets the order spelled out. Rows
are compared as a set, as only LIMIT chooses by the order. Each query runs with 1 and with 4 workers.
"""

import argparse
import os
import random
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

ROW = "i AS id, (i * 7919 + {salt}) % 1000 AS k, (i * 104729) % 97 AS g, 'v' || (i * 31 % 1013) AS s"


def run(command, sql):
    done = subprocess.run(command, input=sql, capture_output=True, text=True, timeout=120)
    if done.returncode != 0:
        return "error: " + (done.stderr or done.stdout).strip()[:300]
    return sorted(line for line in done.stdout.splitlines() if not line.startswith("time_us="))


def query(r, source, rows):
    where = r.choice(["", "", " WHERE k < 500", " WHERE k = 7", " WHERE g = 3 AND k > 100", " WHERE s = 'v5'", f" WHERE id >= {rows // 2}", " WHERE k % 10 = 3", " WHERE s LIKE '%77'"])
    columns = r.choice(["*", "id", "s, id", "id + 1 AS x, k"])
    limit = r.choice([1, 2, 10, 100, 3000, 70_000])
    tail = f" LIMIT {limit}" + r.choice(["", "", f" OFFSET {r.choice([1, 17, 2500, rows - 3])}"])
    kind = r.randrange(13)
    if kind < 5:
        return f"SELECT {columns} FROM {source}{where}{tail}"
    if kind == 5:
        return f"SELECT id, row_number() OVER () AS n FROM {source}{where}"
    if kind == 6:
        return f"SELECT id, row_number() OVER (PARTITION BY g) AS n, lag(id) OVER (PARTITION BY g) AS p, first_value(id) OVER () AS f FROM {source}{where}"
    if kind > 9:
        value = r.choice(["k", "id", "s", "nullif(k % 5, 2)", "id::DECIMAL(38, 2) * 100000000000000000", "k / 8", "nullif(s, 'v5')"])
        by = r.choice(["", "", "PARTITION BY g", "PARTITION BY k", "PARTITION BY g, k % 3", "PARTITION BY nullif(k % 4, 1)", "PARTITION BY s"])
        off = r.choice([1, 1, 2, 7, 5000, 1_000_000, -1, -3, 0])
        calls = [f"lag({value}, {off}) OVER ({by})", f"lead({value}, {off}) OVER ({by})", f"lag({value}) OVER ({by})", f"lead({value}, 2, {value}) OVER ({by})", f"max({value}) OVER ({by} ROWS UNBOUNDED PRECEDING)", f"sum(k) OVER ({by} ROWS UNBOUNDED PRECEDING)", f"count({value}) OVER ({by} ROWS 5 PRECEDING)", f"sum(id) OVER ({by} ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING)", f"row_number() OVER ({by})", "lag(id) OVER ()", f"first_value({value}) OVER ({by} ORDER BY id % 1000, id)"]
        # Named, as DuckDB's own names for them hold the order that it gets.
        named = [f"{c} AS c{i}" for i, c in enumerate(r.sample(calls, r.choice([1, 1, 2, 4])))]
        return f"SELECT id, {', '.join(named)} FROM {source}{where}"
    if kind > 7:
        calls = ["lag(id) OVER ()", "lead(k, 2) OVER ()", "sum(k) OVER (ROWS BETWEEN 3 PRECEDING AND 1 FOLLOWING)", "count(*) OVER (ROWS UNBOUNDED PRECEDING)", "sum(k) OVER (RANGE UNBOUNDED PRECEDING)", "rank() OVER ()", "last_value(id) OVER ()"]
        return f"SELECT id, {', '.join(r.sample(calls, r.choice([1, 1, 3])))} FROM {source}{where}"
    return f"SELECT count(*), sum(id), min(k) FROM (SELECT * FROM {source}{where}{tail})"


def goes_by(sql, column):
    """`sql` with the order that windows go by spelled out where DuckDB may take another: in partitions, which it sorts without
    regard to it, and in frames, for which it takes the order of another window of the query."""
    sql = sql.replace("OVER ( ROWS", f"OVER (ORDER BY {column} ROWS")
    return re.sub(r"OVER \((PARTITION BY (?:(?!ORDER BY|ROWS)[^()]|\([^()]*\))*)(\)|ROWS)", rf"OVER (\1 ORDER BY {column} \2", sql)


def round_of(k, seed, folder, ours, duck):
    r = random.Random(seed * 100_003 + k)
    here = os.path.join(folder, str(k))
    os.makedirs(here)
    rows = r.choice([50, 5000, 60_000, 150_000])
    parts = r.choice([1, 1, 3, 12])
    make = []
    for p in range(parts):
        of = f"(SELECT {ROW.format(salt=p)} FROM range({p * rows}, {(p + 1) * rows}) t(i))"
        make.append(f"COPY {of} TO '{here}/f{p:02}.parquet' (ROW_GROUP_SIZE {r.choice([2048, 10_000])});")
        make.append(f"COPY {of} TO '{here}/f{p:02}.csv' (HEADER);")
        make.append(f"COPY {of} TO '{here}/f{p:02}.json';")
    told = run(duck, "\n".join(make))
    if isinstance(told, str):
        return [("making files", told, "")], 0
    turns = []
    for _ in range(r.choice([1, 3, 20])):
        a = r.randrange(1_000_000)
        n = r.choice([3, 1000, 20_000])
        turns.append(f"INSERT INTO t SELECT {ROW.format(salt=a)} FROM range({a}, {a + n}) x(i) ORDER BY i;")
        if r.random() < 0.3:
            turns.append(f"DELETE FROM t WHERE k % 9 = {r.randrange(9)};")
    create = "CREATE TABLE t (id BIGINT, k BIGINT, g BIGINT, s VARCHAR);"
    base = os.path.join(here, "db")
    os.makedirs(base)
    mine = [ours, "--mode", "csv", "--folder", base]
    told = run(mine, "\n".join([create] + turns))
    if isinstance(told, str):
        return [("making the table", told, "")], 0
    wrong, asked = [], 0
    for _ in range(12):
        source = r.choice(["t", "t", "parquet", "parquet", "csv", "json"])
        name = source if source == "t" else f"'{here}/*.{source}'"
        sql = query(r, name, rows)
        want = run(duck, "\n".join(([create] + turns if source == "t" else [])) + "\n.mode csv\n" + goes_by(sql, "rowid" if source == "t" else "id") + ";")
        for workers in ["1", "4"]:
            got = run([*mine, "--workers", workers], sql + ";")
            asked += 1
            if got != want:
                wrong.append((f"{workers} workers: {sql}", got if isinstance(got, str) else got[:4], want if isinstance(want, str) else want[:4]))
    return wrong, asked


def main():
    a = argparse.ArgumentParser()
    a.add_argument("binary")
    a.add_argument("--duckdb", default="duckdb")
    a.add_argument("--seed", type=int, default=1)
    a.add_argument("--rounds", type=int, default=24)
    o = a.parse_args()
    duck = [o.duckdb, "-no-init", "-csv"]
    wrong, asked = [], 0
    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(2) as pool:
        for bad, n in pool.map(lambda k: round_of(k, o.seed, folder, o.binary, duck), range(o.rounds)):
            wrong += bad
            asked += n
    for sql, got, want in wrong[:20]:
        print(f"{sql}\n  iceblood: {got}\n  DuckDB:   {want}")
    print(f"{asked} queries, {len(wrong)} with other rows")
    sys.exit(1 if wrong else 0)


main()
