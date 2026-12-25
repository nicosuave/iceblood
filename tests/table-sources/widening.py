"""Columns that were widened after a file was written: the values, filters, groups and joins, compared with DuckDB.

    python3 widening.py path/to/iceblood

The format is pkg/listing. Every encoding that the values can have gets its own old file.
"""

import concurrent.futures
import datetime
import decimal
import itertools
import json
import os
import random
import subprocess
import sys
import tempfile

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

D = decimal.Decimal
decimal.getcontext().prec = 60
ROWS = 5000


def dec(p, s):
    return "decimal(%d, %d)" % (p, s), pa.decimal128(p, s)


INT, LONG, DOUBLE = ("int", pa.int32()), ("long", pa.int64()), ("double", pa.float64())
SQL = {"int": "INTEGER", "long": "BIGINT", "double": "DOUBLE", "timestamp": "TIMESTAMP"}
# What the old file has, and what the table and the new file have.
PAIRS = [
    (("short", pa.int16()), INT), (INT, LONG), (("byte", pa.int8()), LONG), (("float", pa.float32()), DOUBLE), (INT, DOUBLE), (("short", pa.int16()), DOUBLE),
    (("date", pa.date32()), ("timestamp", pa.timestamp("us"))),
    (dec(8, 2), dec(14, 4)), (dec(8, 2), dec(18, 12)), (dec(8, 2), dec(38, 2)), (dec(16, 3), dec(18, 5)), (dec(18, 0), dec(38, 18)), (dec(16, 3), dec(30, 17)),
    (dec(25, 4), dec(38, 17)), (dec(25, 0), dec(26, 1)), (dec(9, 0), dec(27, 18)), (INT, dec(12, 1)), (INT, dec(28, 18)), (LONG, dec(20, 1)), (LONG, dec(37, 18)), (LONG, dec(19, 0)),
]
NARROW = [(dec(14, 4), dec(14, 2)), (dec(10, 0), dec(38, 19)), (LONG, DOUBLE), (DOUBLE, LONG)]


def value(rng, t):
    """A value of type , often one of its ends."""
    if pa.types.is_decimal(t):
        most = min(t.precision, 38)
        n = rng.choice([0, 1, -1, 10**most - 1, 1 - 10**most, rng.randrange(-(10**most), 10**most), rng.randrange(-300, 300)])
        n = max(min(n, 10**most - 1), 1 - 10**most)
        return D(n).scaleb(-t.scale)
    if pa.types.is_integer(t):
        ends = 2 ** (t.bit_width - 1)
        return rng.choice([0, 1, -1, ends - 1, -ends, rng.randrange(-ends, ends), rng.randrange(-100, 100)])
    if pa.types.is_date(t):
        return datetime.date(2024, 1, 1) + datetime.timedelta(days=rng.randrange(-20000, 20000))
    if pa.types.is_timestamp(t):
        return datetime.datetime(2024, 1, 1) + datetime.timedelta(seconds=rng.randrange(-(10**9), 10**9))
    return float(rng.randrange(-1000, 1000)) / 8


def column(rng, t, few, nulls):
    pool = [value(rng, t) for _ in range(40 if few else ROWS)]
    return pa.array([None if nulls and rng.random() < 0.2 else rng.choice(pool) if few else pool[i] for i in range(ROWS)], t)


def main():
    binary = os.path.abspath(sys.argv[1])
    checks = 0
    failed = []

    def run(sql):
        p = subprocess.run([binary, "--no-init", sql], capture_output=True, text=True)
        return p.stdout.splitlines()[1:] if p.returncode == 0 else p.stderr.strip()

    def rows_of(lines):
        return [x for x in lines if not x.startswith("time_us=")] if isinstance(lines, list) else lines

    def listing(where, pairs, files):
        fields = [{"id": 1, "name": "k", "type": "long", "required": True}] + [{"id": i + 2, "name": "c%d" % i, "type": new[0], "required": False} for i, (_, new) in enumerate(pairs)]
        with open(where, "w") as f:
            json.dump({"schema": {"fields": fields}, "names": [{"field-id": x["id"], "names": [x["name"]]} for x in fields], "files": [{"path": p, "size": os.path.getsize(p)} for p in files]}, f)

    with tempfile.TemporaryDirectory() as root, concurrent.futures.ThreadPoolExecutor(os.cpu_count()) as pool:
        # Without a dictionary, with one, and packed; decimals as integers or as bytes; with nulls and without.
        layouts = list(itertools.product(["plain", "dictionary", "delta", "split"], [False, True], [False, True]))
        rng = random.Random(7)
        for at, (coding, integers, nulls) in enumerate(layouts):
            new = pa.table({"k": pa.array(range(ROWS, 2 * ROWS), pa.int64()), **{"c%d" % i: column(rng, p[1][1], at % 2 == 0, True) for i, p in enumerate(PAIRS)}})
            old = pa.table({"k": pa.array(range(ROWS), pa.int64()), **{"c%d" % i: column(rng, p[0][1], coding == "dictionary" or at % 3 == 0, nulls) for i, p in enumerate(PAIRS)}})
            paths = [os.path.join(root, "%d-%s.parquet" % (at, x)) for x in ("old", "new")]
            how = {}
            if coding != "dictionary":
                how["use_dictionary"] = False
            if coding in ("delta", "split"):
                how["column_encoding"] = {}
                for i, (o, _) in enumerate(PAIRS):
                    t = o[1]
                    if pa.types.is_decimal(t):
                        whole = integers and t.precision <= 18
                        how["column_encoding"]["c%d" % i] = "BYTE_STREAM_SPLIT" if coding == "split" else "DELTA_BINARY_PACKED" if whole else "DELTA_BYTE_ARRAY"
                    elif pa.types.is_integer(t) or pa.types.is_date(t):
                        how["column_encoding"]["c%d" % i] = "BYTE_STREAM_SPLIT" if coding == "split" else "DELTA_BINARY_PACKED"
            pq.write_table(old, paths[0], store_decimal_as_integer=integers, data_page_size=8192, row_group_size=3000, write_page_index=True, **how)
            pq.write_table(new, paths[1], store_decimal_as_integer=integers)
            doc = os.path.join(root, "%d.json" % at)
            listing(doc, PAIRS, paths)
            db = duckdb.connect()
            db.register("old", old)
            db.register("new", new)
            names = ", ".join("CAST(c%d AS %s) c%d" % (i, SQL.get(n[0], n[0]), i) for i, (_, n) in enumerate(PAIRS))
            db.execute("CREATE TABLE t AS " + " UNION ALL ".join("SELECT k, %s FROM %s" % (names, x) for x in ("old", "new")))
            asks = ["SELECT count(*), count(k) FROM t"]
            for i in range(len(PAIRS)):
                c = "c%d" % i
                asks.append("SELECT k, %s FROM t WHERE k %% 7 = 0 ORDER BY k" % c)
                asks.append("SELECT min(%s), max(%s), count(%s), count(DISTINCT %s) FROM t" % (c, c, c, c))
                ends = [r[0] for r in db.execute("SELECT DISTINCT %s FROM t WHERE k < %d AND %s IS NOT NULL ORDER BY 1" % (c, ROWS, c)).fetchall()]
                lo, hi, one = ends[len(ends) // 4], ends[len(ends) * 3 // 4], ends[len(ends) // 2]
                as_sql = lambda v: "TIMESTAMP '%s'" % v if isinstance(v, datetime.datetime) else "%f" % v if isinstance(v, float) else format(v, "f") if isinstance(v, D) else str(v)
                asks.append("SELECT count(*), sum(k) FROM t WHERE %s BETWEEN %s AND %s" % (c, as_sql(lo), as_sql(hi)))
                asks.append("SELECT count(*), sum(k) FROM t WHERE %s = %s" % (c, as_sql(one)))
                asks.append("SELECT k FROM t WHERE %s IN (%s, %s) ORDER BY k" % (c, as_sql(one), as_sql(lo)))
                asks.append("SELECT %s, count(*), sum(k) FROM t GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT 5" % c)
                asks.append("SELECT %s, k FROM t WHERE %s IS NOT NULL ORDER BY 1 DESC, 2 LIMIT 4" % (c, c))
                asks.append("SELECT count(*), sum(x.k) FROM t x JOIN (SELECT DISTINCT %s FROM t WHERE k < 50) y ON x.%s = y.%s" % (c, c, c))
            for sql, got in zip(asks, pool.map(lambda x: rows_of(run(x.replace("FROM t", "FROM read_listing('%s')" % doc))), asks)):
                want = db.execute(sql).fetchall()
                checks += 1
                if not isinstance(got, list) or not same(got, want):
                    failed.append("%s, %s, nulls %s: %s\n    got  %s\n    want %s" % (coding, "integers" if integers else "bytes", nulls, sql, str(got)[:300], str(want)[:300]))
        for i, (o, n) in enumerate(NARROW):
            p = os.path.join(root, "narrow%d.parquet" % i)
            pq.write_table(pa.table({"k": pa.array([1], pa.int64()), "c0": pa.array([value(rng, o[1])], o[1])}), p)
            doc = os.path.join(root, "narrow%d.json" % i)
            listing(doc, [(o, n)], [p])
            got = run("SELECT c0 FROM read_listing('%s')" % doc)
            checks += 1
            if isinstance(got, list):
                failed.append("%s was read as %s: %s" % (o[0], n[0], got))
    for f in failed[:30]:
        print(f)
    print("%d of %d checks passed" % (checks - len(failed), checks))
    sys.exit(1 if failed else 0)


def same(lines, rows):
    if len(lines) != len(rows):
        return False
    for line, row in zip(lines, rows):
        for a, b in zip(line.split(","), row, strict=True):
            if b is None:
                if a not in ("", "NULL"):
                    return False
            elif isinstance(b, (int, float, D)):
                if D(a) != D(b):
                    return False
            elif a != str(b):
                return False
    return True


main()
