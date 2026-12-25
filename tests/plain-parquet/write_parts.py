"""COPY with PARTITION_BY, against DuckDB's files for the same statement: directories, the rows in each, one file for each directory.
After ORDER BY the rows of each file have to be in that order.

    python3 write_parts.py path/to/iceblood SEED N

Partition columns have the types whose values name directories while the query runs (numbers, reals, decimals, dates, moments, texts, UUIDs) and others,
for which rows are collected first. Texts have slashes, percent signs and the name for nulls. Row groups are
small and there are 1 to 32 workers, so that several tasks write files.
"""

import collections
import os
import random
import shutil
import subprocess
import sys
import tempfile

import duckdb

BIN, SEED, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(SEED)
D = tempfile.mkdtemp(prefix="parts-")
db = duckdb.connect()
db.execute("set timezone = 'UTC'")
ROWS = R.choice([20_000, 120_000, 300_000])
db.execute(f"""copy (select x::bigint id, repeat('p', (x % 30)::int) || x pad,
    case when x % 11 > 0 then (x * 7919 % 97)::int end i, (x * 31 % 5)::tinyint t, (x * 7 % 23 - 11)::decimal(9, 2) / 4 d, (x * 7 % 23 - 11)::decimal(38, 2) * 1e30::decimal(38, 0) w,
    case when x % 13 > 0 then date '2020-01-01' + (x * 17 % 400)::int end dt, timestamp '2021-03-04 05:06:07' + (x % 60) * interval 1 minute ts,
    (timestamp '2021-03-04 05:06:07.25' + (x % 12) * interval 1 hour)::timestamptz tz, x % 3 = 0 b, (x % 7) / 8.0::double r, ((x % 9) / 3)::float f,
    case x % 9 when 0 then null when 1 then 'a/b' when 2 then '100%' when 3 then '__HIVE_DEFAULT_PARTITION__' when 4 then '' when 5 then 'é ü=' else 'n' || (x % 1500) end s,
    md5((x % 40)::varchar)::uuid u, [x % 3] l, (x % 6)::hugeint h, time '01:02:03' + (x % 5) * interval 1 second c
    from range({ROWS}) q(x)) to '{D}/t.parquet' (row_group_size {R.choice([3000, 20_000, 122_880])})""")
STREAMED = ["i", "t", "d", "w", "dt", "ts", "b", "r", "f", "s", "u", "h", "c"]


def tree(d):
    """The files of each directory."""
    out = collections.defaultdict(list)
    for at, _, files in os.walk(d):
        for f in files:
            out[os.path.relpath(at, d)].append(os.path.join(at, f))
    return out


def rows(files):
    names = ", ".join("'" + f.replace("'", "''") + "'" for f in files)
    return [str(x) for x in db.execute(f"select * exclude (file_row_number) from read_parquet([{names}], hive_partitioning = false, file_row_number = true) order by file_row_number").fetchall()]


def descends(files):
    """Whether the ids of a file go down. DuckDB 2.0.1's own files are not always in the query's order."""
    ids = [int(x[1:].split(",")[0]) for x in rows(files)]
    return ids == sorted(ids, reverse=True)


bad = 0
for n in range(N):
    parts = R.sample(STREAMED, R.choice([1, 1, 1, 2, 3]))
    others = R.sample([c for c in STREAMED + ["l"] if c not in parts], 2)
    ordered = R.random() < .2
    if ordered: parts = parts[:1]
    where = R.choice(["", "", f" where id % {R.choice([2, 7])} = 1", " where id < 0"])
    body = f"select id, {', '.join(R.sample(parts + others + ['pad'], len(parts) + 3))} from '{D}/t.parquet'{where}" + (" order by id desc" if ordered else "")
    options = f"FORMAT parquet, PARTITION_BY ({', '.join(parts)}), ROW_GROUP_SIZE {R.choice([700, 4000, 122880])}" + R.choice(["", "", ", WRITE_PARTITION_COLUMNS"])
    ours, theirs = f"{D}/ours", f"{D}/theirs"
    for d in (ours, theirs): shutil.rmtree(d, ignore_errors=True)
    copy = "COPY ({}) TO '{}' ({})"
    p = subprocess.run([BIN, "--no-init", "--workers", str(R.choice([1, 4, 4, 32])), "--memory", str(R.choice([600, 4096, 16000])), copy.format(body, ours, options)], capture_output=True, text=True)
    db.execute(copy.format(body, theirs, options))
    why = ""
    if p.returncode != 0: why = p.stderr[-300:]
    else:
        a, b = tree(ours), tree(theirs)
        if set(a) != set(b): why = f"directories: {sorted(set(a) ^ set(b))[:6]}"
        elif any(len(x) > 1 for x in a.values()): why = f"several files in one directory: {[d for d in a if len(a[d]) > 1][:4]}"
        else:
            for d in R.sample(sorted(a), min(len(a), 25)):
                if sorted(rows(a[d])) != sorted(rows(b[d])): why = f"rows of {d}"; break
                if ordered and not descends(a[d]): why = f"order in {d}"; break
            total = lambda t: db.execute(f"select count(*), sum(id), bit_xor(hash(id, pad)) from read_parquet({[f for x in t.values() for f in x]}, hive_partitioning = false)").fetchone() if t else None
            if not why and "pad" in body and total(a) != total(b): why = f"totals {total(a)}, {total(b)}"
    if why:
        bad += 1
        print(f"{n}: {why}\n  {copy.format(body, 'd', options)}", flush=True)
shutil.rmtree(D, ignore_errors=True)
print(f"{N} statements, {bad} wrong")
sys.exit(bad > 0)
