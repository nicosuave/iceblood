#!/usr/bin/env python3
"""Reads the Arrow IPC files and streams that COPY writes with pyarrow, Polars and DuckDB.

    copy_arrow.py BINARY [SEED [ROUNDS]]

First every type, with its Arrow type and values, then empty results, metadata and repeated long texts. Each round then
copies random rows of DuckDB's with random options: codec, batch size, order, directories, several files, 1 to 4 workers
and little memory. pyarrow and Polars have to read the rows of the original, in its order where there is one file, and no
batch may have more rows than asked for.
"""

import concurrent.futures
import datetime as dt
import decimal
import glob
import os
import random
import subprocess
import sys
import tempfile
import uuid

import duckdb
import polars as pl
import pyarrow as pa

D, UTC = decimal.Decimal, dt.timezone.utc
TEXT, WHEN = pa.string(), dt.datetime(2024, 2, 29, 1, 2, 3, 456789)
# SQL, Arrow type, value. Each column also has a null. Integers inside other types have 64 bits.
TYPES = [
    ("true", pa.bool_(), True), ("(-128)::TINYINT", pa.int8(), -128), ("(-32768)::SMALLINT", pa.int16(), -32768), ("(-2147483648)::INT", pa.int32(), -(1 << 31)),
    ("9223372036854775807::BIGINT", pa.int64(), (1 << 63) - 1), ("255::UTINYINT", pa.uint8(), 255), ("65535::USMALLINT", pa.uint16(), 65535),
    ("4294967295::UINTEGER", pa.uint32(), (1 << 32) - 1), ("18446744073709551615::UBIGINT", pa.uint64(), (1 << 64) - 1),
    ("(-99999999999999999999999999999999999999)::HUGEINT", pa.decimal128(38, 0), D(-(10**38 - 1))), ("340282366920938463463374607431768211455::UHUGEINT", TEXT, str((1 << 128) - 1)),
    ("123456789012345678901234567890123456789012::BIGNUM", TEXT, "123456789012345678901234567890123456789012"),
    ("0.1::FLOAT", pa.float32(), 0.10000000149011612), ("0.1::DOUBLE", pa.float64(), 0.1), ("'-inf'::DOUBLE", pa.float64(), float("-inf")),
    ("(-1.25)::DECIMAL(4, 2)", pa.decimal128(4, 2), D("-1.25")), ("12345678901234567890123456.789::DECIMAL(38, 3)", pa.decimal128(38, 3), D("12345678901234567890123456.789")),
    ("'é\"\n'::VARCHAR", TEXT, 'é"\n'), ("''::VARCHAR", TEXT, ""), ("'\\x00\\xFF'::BLOB", pa.binary(), b"\0\xff"), ("'0110'::BIT", TEXT, "0110"),
    ("'00112233-4455-6677-8899-aabbccddeeff'::UUID", pa.binary(16), uuid.UUID("00112233-4455-6677-8899-aabbccddeeff").bytes), ("'{\"a\": [1]}'::JSON", TEXT, '{"a": [1]}'),
    ("'b'::ENUM('a', 'b')", TEXT, "b"), ("DATE '1969-12-31'", pa.date32(), dt.date(1969, 12, 31)), ("TIME '01:02:03.456789'", pa.time64("us"), dt.time(1, 2, 3, 456789)),
    ("TIMETZ '01:02:03+05'", TEXT, "01:02:03+05"), ("TIMESTAMP '2024-02-29 01:02:03.456789'", pa.timestamp("us"), WHEN), ("TIMESTAMP_S '2024-02-29 01:02:03'", pa.timestamp("s"), WHEN.replace(microsecond=0)),
    ("TIMESTAMP_MS '2024-02-29 01:02:03.456'", pa.timestamp("ms"), WHEN.replace(microsecond=456000)), ("TIMESTAMP_NS '2024-02-29 01:02:03.456789'", pa.timestamp("ns"), WHEN),
    ("TIMESTAMPTZ '2024-02-29 01:02:03.456789+00'", pa.timestamp("us", "UTC"), WHEN.replace(tzinfo=UTC)),
    ("INTERVAL '1 year 2 days 3 seconds'", pa.month_day_nano_interval(), pa.MonthDayNano([12, 2, 3_000_000_000])), ("NULL", pa.null(), None),
    ("[1, NULL, 3]", pa.list_(pa.field("element", pa.int64())), [1, None, 3]), ("[]::VARCHAR[]", pa.list_(pa.field("element", TEXT)), []),
    ("[1, 2]::SMALLINT[2]", pa.list_(pa.field("element", pa.int64())), [1, 2]),
    ("{'a': 1, 'B': ['x', NULL], 'c': NULL::DATE}", pa.struct([("a", pa.int64()), ("B", pa.list_(pa.field("element", TEXT))), ("c", pa.date32())]), {"a": 1, "B": ["x", None], "c": None}),
    ("MAP(['k', 'l'], [[1.5], NULL])", pa.map_(TEXT, pa.list_(pa.field("element", pa.decimal128(2, 1)))), [("k", [D("1.5")]), ("l", None)]),
    ("[{'h': 170141183460469231731::HUGEINT, 'u': '00112233-4455-6677-8899-aabbccddeeff'::UUID, 'i': INTERVAL 1 DAY}]",
     pa.list_(pa.field("element", pa.struct([("h", pa.decimal128(38, 0)), ("u", pa.binary(16)), ("i", pa.month_day_nano_interval())]))),
     [{"h": D(170141183460469231731), "u": uuid.UUID("00112233-4455-6677-8899-aabbccddeeff").bytes, "i": pa.MonthDayNano([0, 1, 0])}]),
]
# The types that Polars has no reader for.
NOT_IN_POLARS = ("INTERVAL",)
OPEN = {"arrow": pa.ipc.open_file, "arrows": pa.ipc.open_stream}


def copy(binary, query, to, options="", workers=2, memory=1000):
    sql = f"COPY ({query}) TO '{to}'{f' ({options})' if options else ''};"
    done = subprocess.run([binary, "--workers", str(workers), "--memory", str(memory)], input=sql, capture_output=True, text=True, timeout=120)
    if done.returncode != 0:
        raise RuntimeError(f"{sql[:300]}: {(done.stderr or done.stdout).strip()[:300]}")


def read(path, kind):
    with OPEN[kind](path) as f:
        table = f.read_all()
    table.validate(full=True)
    return table


def same(what, got, want):
    if got != want:
        sys.exit(f"BAD {what}: {str(got)[:400]} instead of {str(want)[:400]}")


def check_types(binary, folder):
    columns = ", ".join(f"CASE WHEN i % 3 <> 1 THEN {sql} END AS c{k}" if sql != "NULL" else f"NULL AS c{k}" for k, (sql, _, _) in enumerate(TYPES))
    for kind in OPEN:
        for codec in ("none", "lz4", "zstd"):
            to = f"{folder}/types.{kind}"
            copy(binary, f"SELECT i, {columns} FROM range(1000) t(i)", to, f"COMPRESSION {codec}, ROW_GROUP_SIZE 300")
            table = read(to, kind)
            same("row numbers", table["i"].to_pylist(), list(range(1000)))
            for k, (sql, typ, value) in enumerate(TYPES):
                same(f"the type of {sql}", table.schema.field(f"c{k}").type, typ)
                same(f"{sql} as {kind} with {codec}", table[f"c{k}"].to_pylist(), [value if i % 3 != 1 else None for i in range(1000)])
            simple = ", ".join(f"c{k}" for k, (sql, _, _) in enumerate(TYPES) if not any(x in sql for x in NOT_IN_POLARS))
            copy(binary, f"SELECT {simple} FROM (SELECT i, {columns} FROM range(1000) t(i))", to, f"COMPRESSION {codec}")
            frame = (pl.read_ipc if kind == "arrow" else pl.read_ipc_stream)(to)
            back = frame.to_arrow()
            for k, (sql, typ, value) in enumerate(TYPES):
                if f"c{k}" not in frame.columns or pa.types.is_nested(typ):
                    continue
                same(f"{sql} in Polars as {kind} with {codec}", back[f"c{k}"].to_pylist()[:3], [value, None, value])
            for k, (sql, typ, value) in enumerate(TYPES):
                if pa.types.is_struct(typ):
                    same("structs in Polars", frame[f"c{k}"][0], value)


def check_cases(binary, folder):
    # Polars and DuckDB know that these are geometries, and a variant, from the names of Arrow's extensions.
    to = f"{folder}/rich.arrow"
    copy(binary, "SELECT ST_Point(1, 2)::GEOMETRY('EPSG:4326') AS g, {'a': 1}::VARIANT AS v, [{'b': 2}::VARIANT] AS l", to)
    table = read(to, "arrow")
    same("the extension of a geometry", table.schema.field("g").metadata[b"ARROW:extension:name"], b"geoarrow.wkb")
    same("its bytes", table["g"][0].as_py(), bytes.fromhex("0101000000000000000000f03f0000000000000040"))
    same("a variant", sorted(table["v"][0].as_py()), ["metadata", "value"])
    # No rows, and a schema all the same.
    for kind in OPEN:
        to = f"{folder}/none.{kind}"
        copy(binary, "SELECT i, 'x' AS s, [i] AS l, i::HUGEINT AS h FROM range(3) t(i) WHERE i > 5", to, "KV_METADATA {origin: 'größe'}")
        with OPEN[kind](to) as f:
            table = f.read_all()
            same("batches of nothing", f.num_record_batches if kind == "arrow" else len(table.to_batches()), 0)
        same("the schema of nothing", [str(t) for t in table.schema.types], ["int64", "string", "list<element: int64>", "decimal128(38, 0)"])
        same("metadata", table.schema.metadata[b"origin"].decode(), "größe")
        same("nothing in Polars", (pl.read_ipc if kind == "arrow" else pl.read_ipc_stream)(to).shape, (0, 4))
    # The types are known only once all rows are there: a sum and a decimal that outgrow theirs.
    to = f"{folder}/wide.arrow"
    copy(binary, "SELECT i, i::HUGEINT * 10000000000000000000 AS h, (CASE WHEN i = 199999 THEN 99.9 ELSE 1.5 END)::DECIMAL(3, 1) * i::DECIMAL(17, 0) * 10000000000000 AS d FROM range(200000) t(i)", to)
    table = read(to, "arrow")
    same("wide numbers", (table["h"][199999].as_py(), table["d"][199999].as_py()), (D(199999 * 10**19), D("99.9") * 199999 * 10**13))
    grown = "SELECT i % 3 AS p, i, (CASE WHEN i = 199999 THEN 99.9 ELSE 1.5 END)::DECIMAL(3, 1) * i::DECIMAL(17, 0) * 10000000000000 AS d FROM range(200000) t(i)"
    copy(binary, grown, f"{folder}/wide", "FORMAT arrow, PARTITION_BY (p)")
    parts = pa.concat_tables([read(f, "arrow") for f in glob.glob(f"{folder}/wide/*/*.arrow")])
    same("wide numbers in directories", (parts.num_rows, max(parts["d"].to_pylist())), (200000, D("99.9") * 199999 * 10**13))
    # No decimal has more than 38 digits.
    for sql in ("100000000000000000000000000000000000000::HUGEINT", "[100000000000000000000000000000000000000::HUGEINT]"):
        try:
            copy(binary, f"SELECT i, {sql} AS h FROM range(3) t(i)", f"{folder}/past.arrow")
            sys.exit(f"BAD {sql} was written")
        except RuntimeError as e:
            same(f"why not {sql}", "more than 38 digits" in str(e) and not os.path.exists(f"{folder}/past.arrow"), True)
    # A batch of a text that repeats is as small as its bytes ask for.
    to = f"{folder}/long.arrow"
    copy(binary, "SELECT i, repeat('x', 20000) AS s FROM range(20000) t(i)", to, "COMPRESSION lz4")
    with OPEN["arrow"](to) as f:
        most = max(f.get_batch(k).num_rows for k in range(f.num_record_batches))
        same("rows with long texts", sum(f.get_batch(k).num_rows for k in range(f.num_record_batches)), 20000)
        same("their order", f.read_all()["i"].to_pylist(), list(range(20000)))
        if most * 20000 > 1 << 26:
            sys.exit(f"BAD a batch of {most} rows with texts of 20,000 bytes")


def one(seed, binary, folder):
    """What is wrong with one copy, and how it was made."""
    r = random.Random(seed)
    db = duckdb.connect()
    rows, few = r.choice([0, 1, 500, 20_000, 200_000, 500_000]), r.choice([3, 1000, 1 << 30])
    data, to = f"{folder}/{seed}.parquet", f"{folder}/{seed}.out"
    db.execute(f"SELECT setseed({r.random():.6f})").fetchall()
    db.execute(f"""COPY (SELECT i, CASE WHEN random() < 0.1 THEN NULL ELSE (random() * {few})::INT END AS n, i % 1000 < 500 AS b,
        CASE WHEN random() < 0.1 THEN NULL ELSE repeat(chr((65 + random() * 57)::INT), (random() * {r.choice([1, 40])})::INT) || (random() * {few})::INT END AS t,
        (i % {r.choice([2, 7, 60])})::INT AS p, ((random() * 1e6)::INT / 100)::DECIMAL(9, 2) AS d, [i, NULL, (random() * 9)::INT] AS l, {{'a': i, 'b': 'x' || (random() * {few})::INT}} AS s
        FROM range({rows}) t(i)) TO '{data}' (ROW_GROUP_SIZE {r.choice([10_000, 122_880])})""").fetchall()
    kind, size = r.choice(list(OPEN)), r.choice([None, None, 1000, 30_000, 300_000])
    way = r.choice(["one", "one", "sorted", "parts", "order", "threads", "sizes", "groups"])
    said = [f"FORMAT {kind}", f"COMPRESSION {r.choice(['none', 'lz4', 'zstd'])}"] + ([f"{r.choice(['ROW_GROUP_SIZE', 'BATCH_SIZE', 'CHUNK_SIZE'])} {size}"] if size else [])
    said += {"parts": ["PARTITION_BY (p)", "WRITE_PARTITION_COLUMNS"], "order": ["ORDER_BY (t, i)"], "threads": ["PER_THREAD_OUTPUT"], "sizes": ["FILE_SIZE_BYTES '300kB'"], "groups": ["BATCHES_PER_FILE 2"]}.get(way, [])
    workers, memory = r.choice([1, 2, 4]), r.choice([64, 1000])
    query = f"SELECT * FROM '{data}'" + (" ORDER BY t NULLS LAST, i" if way == "sorted" else "")
    how = f"seed {seed}, {rows} rows, {workers} workers, {memory} MB: COPY ({query}) TO '..' ({', '.join(said)})"
    try:
        copy(binary, query, to, ", ".join(said), workers, memory)
        many = way not in ("one", "sorted")
        files = sorted(glob.glob(f"{to}/**/*.{kind}", recursive=True)) if many else [to]
        if rows == 0 and not files:
            return None, how
        tables = [read(f, kind) for f in files]
        got = pa.concat_tables(tables)
        if max((b.num_rows for b in got.to_batches()), default=0) > (size or 122_880):
            return "a batch above its size", how
        frames = pl.concat([(pl.read_ipc if kind == "arrow" else pl.read_ipc_stream)(f) for f in files]).to_arrow()
        for name, table in (("pyarrow", got), ("Polars", frames)):
            db.register("got", table)
            lost = db.execute(f"SELECT count(*) FROM ((FROM '{data}' EXCEPT ALL FROM got) UNION ALL (FROM got EXCEPT ALL FROM '{data}'))").fetchall()[0][0]
            if lost or table.num_rows != rows:
                return f"{lost} other rows in {name}, {table.num_rows} in all", how
        if way == "one" and got["i"].to_pylist() != list(range(rows)):
            return "rows out of order", how
        for t in [got] if way == "sorted" else tables if way == "order" else []:
            keys = [(x is None, (x or "").encode(), i) for x, i in zip(t["t"].to_pylist(), t["i"].to_pylist())]
            if keys != sorted(keys):
                return "rows out of ORDER BY", how
        if way == "groups" and any(len(t.to_batches()) > 2 for t in tables):
            return "a file with too many batches", how
        return None, how
    except Exception as e:
        return f"{type(e).__name__}: {str(e)[:400]}", how


def main():
    binary, seed, rounds = os.path.realpath(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else 1, int(sys.argv[3]) if len(sys.argv) > 3 else 40
    with tempfile.TemporaryDirectory(dir=os.environ.get("ICEBLOOD_TESTS")) as folder:
        check_types(binary, folder)
        check_cases(binary, folder)
        bad = 0
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            for wrong, how in pool.map(lambda s: one(s, binary, folder), range(seed * 1000, seed * 1000 + rounds)):
                if wrong:
                    bad += 1
                    print(f"BAD {wrong}: {how}")
    if bad:
        sys.exit(f"{bad} of {rounds} copies are wrong")
    print(f"{len(TYPES)} types and {rounds} random copies read back the same")


if __name__ == "__main__":
    main()
