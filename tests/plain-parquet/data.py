"""Makes the Parquet files that compare.py queries, in a directory that must not exist yet."""

import datetime
import decimal
import os
import random
import sys

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq


def typed_table(n, seed):
    """A column of every type that Parquet files commonly have, with nulls."""
    r = random.Random(seed)
    day = datetime.date(2024, 1, 1)
    at = datetime.datetime(2024, 1, 1)

    def some(make):
        return [None if r.random() < 0.1 else make(i) for i in range(n)]

    cols = {
        "id": pa.array(range(n), pa.int64()),
        "i8": pa.array(some(lambda i: r.randint(-128, 127)), pa.int8()),
        "i16": pa.array(some(lambda i: r.randint(-32768, 32767)), pa.int16()),
        "i32": pa.array(some(lambda i: r.randint(-(2**31), 2**31 - 1)), pa.int32()),
        "u8": pa.array(some(lambda i: r.randint(0, 255)), pa.uint8()),
        "u16": pa.array(some(lambda i: r.randint(0, 65535)), pa.uint16()),
        "u32": pa.array(some(lambda i: r.randint(0, 2**32 - 1)), pa.uint32()),
        "u64": pa.array(some(lambda i: r.randint(0, 2**64 - 1)), pa.uint64()),
        "u64s": pa.array(some(lambda i: r.choice([0, 1, 2**63 - 1, 2**63, 2**64 - 1])), pa.uint64()),
        "f": pa.array(some(lambda i: r.randint(-1000, 1000) / 8), pa.float32()),
        "d": pa.array(some(lambda i: r.randint(-10**6, 10**6) / 64), pa.float64()),
        "b": pa.array(some(lambda i: r.random() < 0.5), pa.bool_()),
        "s": pa.array(some(lambda i: "s%03d" % r.randint(0, 300)), pa.string()),
        "bin": pa.array(some(lambda i: b"x%d" % r.randint(0, 50)), pa.binary()),
        "day": pa.array(some(lambda i: day + datetime.timedelta(days=r.randint(0, 900))), pa.date32()),
        "ts_s": pa.array(some(lambda i: at + datetime.timedelta(seconds=r.randint(0, 10**8))), pa.timestamp("s")),
        "ts_ms": pa.array(some(lambda i: at + datetime.timedelta(milliseconds=r.randint(0, 10**11))), pa.timestamp("ms")),
        "ts_us": pa.array(some(lambda i: at + datetime.timedelta(microseconds=r.randint(0, 10**14))), pa.timestamp("us")),
        "ts_tz": pa.array(some(lambda i: at + datetime.timedelta(microseconds=r.randint(0, 10**14))), pa.timestamp("us", "UTC")),
        "tm": pa.array(some(lambda i: datetime.time(r.randint(0, 23), r.randint(0, 59), 5, 123000)), pa.time64("us")),
        "tm_ms": pa.array(some(lambda i: datetime.time(r.randint(0, 23), r.randint(0, 59), 5, 123000)), pa.time32("ms")),
        "dec4": pa.array(some(lambda i: decimal.Decimal(r.randint(-9999, 9999)).scaleb(-2)), pa.decimal128(4, 2)),
        "dec18": pa.array(some(lambda i: decimal.Decimal(r.randint(-(10**17), 10**17)).scaleb(-3)), pa.decimal128(18, 3)),
        "dec38": pa.array(some(lambda i: decimal.Decimal(r.randint(-(10**35), 10**35)).scaleb(-5)), pa.decimal128(38, 5)),
        "list": pa.array(some(lambda i: [None if r.random() < 0.2 else r.randint(0, 9) for _ in range(r.randint(0, 4))]), pa.list_(pa.int32())),
        "st": pa.array(some(lambda i: {"a": r.randint(0, 9), "B": "t%d" % r.randint(0, 9)}), pa.struct([("a", pa.int32()), ("B", pa.string())])),
        "mp": pa.array(some(lambda i: [("k%d" % k, k) for k in range(r.randint(0, 3))]), pa.map_(pa.string(), pa.int32())),
    }
    return pa.table(cols)


def make(root):
    os.makedirs(root)
    sub = lambda *p: os.path.join(root, *p)
    for d in ("types", "many/a", "many/b/c", "mixed", "wider", "dup", "nulls", "empty"):
        os.makedirs(sub(d))
    pq.write_table(typed_table(3000, 1), sub("types/arrow.parquet"), row_group_size=700)
    pq.write_table(typed_table(500, 2), sub("types/v2.parquet"), data_page_version="2.0", compression="zstd", use_dictionary=False)
    pq.write_table(typed_table(500, 3).select(["id", "ts_us", "s"]), sub("types/int96.parquet"), use_deprecated_int96_timestamps=True)

    con = duckdb.connect()
    con.execute("create table t as select * from read_parquet(?)", [sub("types/arrow.parquet")])
    con.execute("copy t to '%s' (format parquet, row_group_size 2048)" % sub("types/duck.parquet"))
    # Names that a pattern has to tell apart.
    for i, name in enumerate(["a/1", "a/2", "a/10", "a/x[1]", "a/_9", "a/.h", "b/3", "b/c/4", "b/c/é"]):
        con.execute("copy (select %d as i, %d * 10 as v from range(3)) to '%s'" % (i, i, sub("many", name + ".parquet")))
    con.execute("""create table o as select i, 'n' || (i %% 7) as name, i / 4.0 as x, 2021 + i %% 4 as year, i %% 3 + 1 as month,
        date '2024-01-01' + (i %% 5)::int as d, case when i %% 6 = 0 then null else 'a b/' || (i %% 6) end as k from range(2000) t(i)""".replace("%%", "%"))
    for name, keys in (("hive", "year, month"), ("days", "d"), ("words", "k")):
        con.execute("copy o to '%s' (format parquet, partition_by (%s))" % (sub(name), keys))
    con.execute("copy (select 1 as a, 'x' as b) to '%s'" % sub("mixed/1.parquet"))
    con.execute("copy (select 'y' as B, 2 as A, 7 as c) to '%s'" % sub("mixed/2.parquet"))
    con.execute("copy (select 3 as a, {'p': 1, 'q': 'z'} as s) to '%s'" % sub("mixed/3.parquet"))
    for i, t in enumerate(["1::int", "2::bigint", "3.5::decimal(4,1)", "4.25::double", "null::int"]):
        con.execute("copy (select %d as i, %s as v) to '%s'" % (i, t, sub("wider/%d.parquet" % i)))
    con.execute("copy (select 1 as i, date '2024-01-02' as v) to '%s'" % sub("dup/1.parquet"))
    con.execute("copy (select 2 as i, timestamp '2024-01-02 03:04:05' as v) to '%s'" % sub("dup/2.parquet"))
    con.execute("copy (select 3 as i, 'text' as v) to '%s'" % sub("dup/3.parquet"))
    pq.write_table(pa.table([[1, 2], [3, 4], [5, 6]], names=["a", "A", "b"]), sub("dup/names.parquet"))
    con.execute("copy (select i, null::int as n, case when i > 10 then i end as m from range(50) t(i)) to '%s'" % sub("nulls/1.parquet"))
    con.execute("copy (select i, i::int as n, i as m from range(50, 90) t(i)) to '%s'" % sub("nulls/2.parquet"))
    con.execute("copy (select 1 as i where false) to '%s'" % sub("empty/0.parquet"))
    con.execute("copy (select 5 as i) to '%s'" % sub("empty/1.parquet"))


if __name__ == "__main__":
    make(sys.argv[1])
