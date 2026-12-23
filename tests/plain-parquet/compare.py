"""Runs queries over plain Parquet files in iceblood and in DuckDB, and shows where they differ.

    python3 compare.py path/to/iceblood [part of a query]
"""

import csv
import io
import math
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

import duckdb

import data

TYPES = "id i8 i16 i32 u8 u16 u32 u64 u64s f d b s bin day ts_s ts_ms ts_us ts_tz tm tm_ms dec4 dec18 dec38 list st mp".split()

QUERIES = [
    "select * from '{r}/types/arrow.parquet'",
    "select * from '{r}/types/v2.parquet'",
    "select * from '{r}/types/int96.parquet'",
    "select * from '{r}/types/duck.parquet'",
    *["select %s, count(*) from '{r}/types/arrow.parquet' group by 1" % c for c in TYPES[1:24]],
    *["select min(%s), max(%s), count(%s) from '{r}/types/arrow.parquet'" % (c, c, c) for c in TYPES[:24]],
    "select id from '{r}/types/arrow.parquet' where u64 > 9223372036854775807",
    "select id from '{r}/types/arrow.parquet' where u64s = 18446744073709551615",
    "select id from '{r}/types/arrow.parquet' where u32 > 3000000000",
    "select id from '{r}/types/arrow.parquet' where u32 between 5 and 2000000000 and id < 100",
    "select id, st.a, st.b from '{r}/types/arrow.parquet' where st.a = 3",
    "select id from '{r}/types/arrow.parquet' where ts_ms < timestamp '2024-06-01'",
    "select id from '{r}/types/arrow.parquet' where ts_s >= timestamp '2025-06-01' and d > 0",
    "select id from '{r}/types/arrow.parquet' where s = 's007'",
    "select id from '{r}/types/arrow.parquet' where id >= 2990",
    "select id from '{r}/types/arrow.parquet' where dec38 > 0 and dec18 < 0",
    "select count(*) from '{r}/types/arrow.parquet'",
    "select sum(u64), sum(u32), avg(d) from '{r}/types/arrow.parquet'",
    # Finding files.
    *["select * from '{r}/many/%s'" % p for p in ("*/*.parquet", "**/*.parquet", "a/?.parquet", "a/[0-9].parquet", "a/[!0-9]*.parquet", "a/1*.parquet", "a/x[1].parquet", "b/**/*.parquet", "b/c/?.parquet", "**/4.parquet", "*/c/*.parquet", "a/none*.parquet", "a/none.parquet")],
    "select file from glob('{r}/many/**')",
    "select file from glob('{r}/many/a/*[0-9].parquet')",
    "select file from glob(['{r}/many/a/1*', '{r}/many/b/*'])",
    "select file from glob('{r}/none/*')",
    "select * from read_parquet('{r}/many')",
    "select * from read_parquet(['{r}/many/a/1.parquet', '{r}/many/a/1.parquet', '{r}/many/b/*.parquet'])",
    "select i, filename from read_parquet('{r}/many/a/*.parquet')",
    "select * from read_parquet('{r}/many/a/*.parquet', filename = true)",
    "select * from read_parquet('{r}/many/a/*.parquet', filename := 'f') where f like '%/1%'",
    "select * from read_parquet('{r}/many/a/*.parquet', filename => true, file_row_number => true)",
    "select file_index, file_row_number, i from '{r}/many/**/*.parquet' where file_row_number = 1",
    "select filename, count(*) from '{r}/many/**/*.parquet' group by 1",
    "select count(*) from '{r}/many/**/*.parquet' where filename like '%/c/%'",
    "select a.i, b.i as j from '{r}/many/a/1.parquet' a join '{r}/many/*/*.parquet' b on a.v < b.v",
    # The same files more than once, with the same options and with others.
    "select a.i, b.v from '{r}/many/a/*.parquet' a join '{r}/many/a/*.parquet' b on a.i = b.i and a.v = b.v",
    "select count(*), (select max(v) from read_parquet('{r}/many/a/*.parquet')) from read_parquet('{r}/many/a/*.parquet') where i > (select min(i) from '{r}/many/a/*.parquet')",
    "select * from (select i, v from read_parquet('{r}/many/a/*.parquet') where i > 1 union all select v, i from read_parquet('{r}/many/a/*.parquet') where i < 3)",
    "select * from read_parquet('{r}/many/a/2.parquet') a, read_parquet('{r}/many/a/2.parquet', filename = true) b, read_parquet('{r}/many/a/2.parquet', filename = 'f') c",
    "select a.*, b.* from read_parquet('{r}/hive/**/*.parquet') a join read_parquet('{r}/hive/**/*.parquet', hive_partitioning = false) b on a.i = b.i",
    "select a.year, b.year, a.i from read_parquet('{r}/hive/**/*.parquet') a join read_parquet('{r}/hive/**/*.parquet', hive_types = {{'year': varchar}}) b on a.i = b.i",
    "select a.file_row_number, b.file_row_number, a.i from '{r}/many/a/2.parquet' a join read_parquet('{r}/many/a/2.parquet') b on a.i = b.i",
    "select a.c, b.c from read_parquet('{r}/mixed/*.parquet', union_by_name = true) a join read_parquet('{r}/mixed/*.parquet', union_by_name = true) b on a.a = b.a",
    "with x as (select i, v from read_parquet('{r}/many/a/*.parquet')) select count(*) from x join read_parquet('{r}/many/a/*.parquet') y using (i) where i in (select i from x where v > 1)",
    "from '{r}/many/a/2.parquet'",
    "from '{r}/many/a/2.parquet' select v where i = 1",
    "select \"2\".i from '{r}/many/a/2.parquet'",
    "select read_parquet.i from read_parquet('{r}/many/a/2.parquet')",
    "select t.q from '{r}/many/a/2.parquet' t(q)",
    "with x as (from '{r}/many/a/2.parquet') select sum(i) from x",
    "select * from read_parquet([])",
    "select * from read_parquet('{r}/many/a/2.parquet', bogus = 1)",
    "select * from read_parquet('{r}/many/a/2.parquet', filename = null)",
    "select * from parquet_scan('{r}/many/a/2.parquet')",
    # Hive partitions.
    "select * from '{r}/hive/**/*.parquet'",
    "select * from '{r}/hive/*/*/*.parquet' where year = 2022 and month = 2",
    "select year, count(*), sum(i) from '{r}/hive/**/*.parquet' where month > 1 group by year",
    "select * from read_parquet('{r}/hive/**/*.parquet', hive_partitioning = false)",
    "select * from read_parquet('{r}/hive/**/*.parquet', hive_types = {{'year': varchar}}) where year = '2021'",
    "select * from read_parquet('{r}/hive/**/*.parquet', hive_types_autocast = false) where month = '1'",
    "select * from '{r}/days/*/*.parquet' where d > date '2024-01-03'",
    "select * from '{r}/words/*/*.parquet'",
    "select k, count(*) from '{r}/words/*/*.parquet' group by k",
    "select count(*) from '{r}/words/*/*.parquet' where k is null",
    "select distinct year, month from '{r}/hive/**/*.parquet' order by 1, 2",
    "select max(year), min(month) from '{r}/hive/**/*.parquet'",
    # Schemas that differ.
    "select a, b from '{r}/mixed/[12].parquet'",
    "select a from '{r}/mixed/*.parquet'",
    "select * from read_parquet('{r}/mixed/*.parquet', union_by_name = true)",
    "select * from read_parquet('{r}/mixed/*.parquet', union_by_name = true) where c is null",
    "select filename, c from read_parquet('{r}/mixed/*.parquet', union_by_name = true)",
    "select b from '{r}/mixed/*.parquet'",
    "select * from read_parquet('{r}/wider/*.parquet', union_by_name = true)",
    "select * from read_parquet('{r}/wider/[01].parquet', union_by_name = true)",
    "select sum(v) from read_parquet('{r}/wider/[012].parquet', union_by_name = true, filename = true) where filename not like '%/1.%'",
    "select * from read_parquet('{r}/dup/[123].parquet', union_by_name = true)",
    "select * from read_parquet('{r}/dup/[12].parquet', union_by_name = true)",
    "select * from '{r}/dup/names.parquet'",
    "select a, a_1 from '{r}/dup/names.parquet'",
    "select count(*), count(n), count(m), min(m), max(n) from '{r}/nulls/*.parquet'",
    "select * from '{r}/nulls/*.parquet' where n is null and m is not null",
    "select * from '{r}/empty/*.parquet'",
    "select count(*) from '{r}/empty/0.parquet'",
    "select * from '{r}/empty/0.parquet'",
]

# Lists and options right after FROM, which DuckDB only takes in read_parquet.
SHORT = [
    ("select * from ['{r}/wider/0.parquet', '{r}/wider/[12].parquet'] (union_by_name = true, filename = true)",
     "select * from read_parquet(['{r}/wider/0.parquet', '{r}/wider/[12].parquet'], union_by_name = true, filename = true)"),
    ("select * from '{r}/dup/[123].parquet' (union_by_name = true)", "select * from read_parquet('{r}/dup/[123].parquet', union_by_name = true)"),
    ("select * from ['{r}/nulls/*.parquet', '{r}/nulls/*.parquet'] x where x.n is null", "select * from read_parquet(['{r}/nulls/*.parquet', '{r}/nulls/*.parquet']) x where x.n is null"),
    ("select count(*) from ['{r}/types/arrow.parquet'] a join '{r}/types/arrow.parquet' b on a.id = b.id", "select count(*) from '{r}/types/arrow.parquet' a join '{r}/types/arrow.parquet' b on a.id = b.id"),
]


def duck(con, q):
    try:
        names = [d[0] for d in con.execute("from (%s) limit 0" % q).description]
        rows = con.execute("select columns(*)::varchar from (%s)" % q).fetchall()
        return names, [["NULL" if v is None else v for v in r] for r in rows]
    except duckdb.Error as e:
        return None, str(e).split("\n")[0]


def ours(binary, q):
    p = subprocess.run([binary, q], capture_output=True, text=True, timeout=60)
    if p.returncode != 0:
        return None, p.stderr.strip().split("\n")[0]
    rows = list(csv.reader(io.StringIO(p.stdout)))
    return rows[0], rows[1:]


def same(a, b):
    if a == b:
        return True
    try:
        return math.isclose(float(a), float(b), rel_tol=1e-9)
    except ValueError:
        return False


def differs(q, x, y):
    if (x[0] is None) != (y[0] is None):
        return "DuckDB: %s\n    iceblood: %s" % (x[1] if x[0] is None else "%d rows" % len(x[1]), y[1] if y[0] is None else "%d rows" % len(y[1]))
    if x[0] is None:
        return None
    # Aggregates without a name of their own are called differently.
    if "(" not in q and [n.lower() for n in x[0]] != [n.lower() for n in y[0]]:
        return "names: %s\n    iceblood: %s" % (x[0], y[0])
    a, b = sorted(x[1]), sorted(y[1])
    if len(a) != len(b):
        return "%d rows, iceblood %d" % (len(a), len(b))
    for r, s in zip(a, b):
        if len(r) != len(s) or not all(same(u, v) for u, v in zip(r, s)):
            return "%s\n    iceblood: %s" % ([u for u, v in zip(r, s) if not same(u, v)][:4], [v for u, v in zip(r, s) if not same(u, v)][:4])
    return None


def main():
    binary = os.path.abspath(sys.argv[1])
    only = sys.argv[2] if len(sys.argv) > 2 else ""
    with tempfile.TemporaryDirectory() as tmp:
        root = os.path.join(tmp, "files")
        data.make(root)
        con = duckdb.connect()
        con.execute("set timezone = 'UTC'")
        pairs = [(q.format(r=root), t.format(r=root)) for q, t in [(q, q) for q in QUERIES] + SHORT if only in q]
        qs = [q for q, _ in pairs]
        with ThreadPoolExecutor(4) as pool:
            got = list(pool.map(lambda q: ours(binary, q), qs))
        bad = 0
        for (q, t), y in zip(pairs, got):
            why = differs(q, duck(con, t), y)
            if why:
                bad += 1
                print("%s\n    %s" % (q.replace(root, "R"), why.replace(root, "R")))
        print("%d of %d queries the same" % (len(qs) - bad, len(qs)))
    sys.exit(bad > 0)


if __name__ == "__main__":
    main()
