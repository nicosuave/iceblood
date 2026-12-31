#!/usr/bin/env python3
"""Generates compact pyarrow IPC stream test vectors for pkg/exec/arrow_read_tests.blood."""
import datetime
import decimal
import pyarrow as pa


def to_stream_bytes(table_or_batches, schema=None, compression=None):
    sink = pa.BufferOutputStream()
    opts = pa.ipc.IpcWriteOptions(compression=compression) if compression else pa.ipc.IpcWriteOptions()
    if isinstance(table_or_batches, pa.Table):
        schema = table_or_batches.schema
        batches = table_or_batches.to_batches()
    else:
        batches = table_or_batches
    with pa.ipc.new_stream(sink, schema, options=opts) as writer:
        for b in batches:
            writer.write_batch(b)
    return sink.getvalue().to_pybytes()


def make_vectors():
    vectors = {}

    # 1. Mixed scalars, narrower ints, LargeUtf8, Utf8View, Dictionary, Decimal128, Interval, Timestamp, FixedSizeBinary(16)
    schema1 = pa.schema([
        pa.field("i8", pa.int8()),
        pa.field("u16", pa.uint16()),
        pa.field("u64", pa.uint64()),
        pa.field("f32", pa.float32()),
        pa.field("ls", pa.large_string()),
        pa.field("sv", pa.string_view()),
        pa.field("d", pa.dictionary(pa.int8(), pa.string())),
        pa.field("dec", pa.decimal128(38, 2)),
        pa.field("iv", pa.month_day_nano_interval()),
        pa.field("ts_s", pa.timestamp("s")),
        pa.field("ts_ns_tz", pa.timestamp("ns", tz="UTC")),
        pa.field("uuid", pa.binary(16)),
    ])
    b1 = pa.record_batch([
        pa.array([-128, 0, None, 127], type=pa.int8()),
        pa.array([0, 65535, None, 42], type=pa.uint16()),
        pa.array([0, (1 << 63) + 7, None, (1 << 64) - 1], type=pa.uint64()),
        pa.array([1.5, -0.25, None, 0.0], type=pa.float32()),
        pa.array(["hi", "", None, "café"], type=pa.large_string()),
        pa.array(["short", "longer than twelve bytes here", None, "🎉utf8"], type=pa.string_view()),
        pa.DictionaryArray.from_arrays(pa.array([0, 1, None, 0], type=pa.int8()), pa.array(["alpha", "beta"])),
        pa.array([decimal.Decimal("12345678901234567890123456.78"), decimal.Decimal("-0.05"), None, decimal.Decimal("0.00")], type=pa.decimal128(38, 2)),
        pa.array([(1, 2, 3_000_000), (-1, -2, -5_000_000), None, (0, 0, 0)], type=pa.month_day_nano_interval()),
        pa.array([0, 1700000000, None, -86400], type=pa.timestamp("s")),
        pa.array([0, 1700000000_123456789, None, -1000], type=pa.timestamp("ns", tz="UTC")),
        pa.array([bytes(range(16)), bytes([0xff] * 16), None, bytes([0] * 16)], type=pa.binary(16)),
    ], schema=schema1)
    vectors["pyarrow_scalars"] = to_stream_bytes([b1], schema1)
    vectors["pyarrow_scalars_lz4"] = to_stream_bytes([b1], schema1, compression="lz4")
    vectors["pyarrow_scalars_zstd"] = to_stream_bytes([b1], schema1, compression="zstd")

    # 2. Nested: List, LargeList, FixedSizeList, Map, Struct
    schema2 = pa.schema([
        pa.field("lst", pa.list_(pa.int32())),
        pa.field("llst", pa.large_list(pa.string())),
        pa.field("flst", pa.list_(pa.int16(), 2)),
        pa.field("mp", pa.map_(pa.string(), pa.int64())),
        pa.field("st", pa.struct([pa.field("k", pa.string()), pa.field("v", pa.int64())])),
    ])
    b2 = pa.record_batch([
        pa.array([[1, None, 3], [], None], type=pa.list_(pa.int32())),
        pa.array([["a", "bb"], None, []], type=pa.large_list(pa.string())),
        pa.array([[10, 20], None, [-5, None]], type=pa.list_(pa.int16(), 2)),
        pa.array([[("x", 1), ("y", None)], None, []], type=pa.map_(pa.string(), pa.int64())),
        pa.array([{"k": "one", "v": 100}, None, {"k": None, "v": -7}], type=pa.struct([pa.field("k", pa.string()), pa.field("v", pa.int64())])),
    ], schema=schema2)
    vectors["pyarrow_nested"] = to_stream_bytes([b2], schema2)

    # 3. Sliced batch at non-multiple-of-8 offset (offset=3, len=11) with bools, nulls, utf8, list
    schema3 = pa.schema([
        pa.field("b", pa.bool_()),
        pa.field("n", pa.int64()),
        pa.field("s", pa.string()),
        pa.field("l", pa.list_(pa.int64())),
    ])
    full3 = pa.record_batch([
        pa.array([None if i % 4 == 0 else (i % 3 == 0) for i in range(20)], type=pa.bool_()),
        pa.array([None if i % 5 == 0 else i * 10 for i in range(20)], type=pa.int64()),
        pa.array([None if i % 3 == 1 else f"row-{i}" for i in range(20)], type=pa.string()),
        pa.array([None if i % 6 == 0 else [i, i + 1] for i in range(20)], type=pa.list_(pa.int64())),
    ], schema=schema3)
    vectors["pyarrow_sliced"] = to_stream_bytes([full3.slice(3, 11)], schema3)

    # 4. Unsupported type (Float16) to check error names type
    schema4 = pa.schema([pa.field("half", pa.float16())])
    vectors["pyarrow_float16"] = to_stream_bytes([], schema4)

    # 5. SQL types via iceblood:type metadata
    schema5 = pa.schema([
        pa.field("j", pa.string(), metadata={"iceblood:type": "JSON"}),
        pa.field("u", pa.string(), metadata={"iceblood:type": "UUID"}),
        pa.field("bits", pa.string(), metadata={"iceblood:type": "BIT"}),
        pa.field("e", pa.string(), metadata={"iceblood:type": "ENUM('red', 'green', 'blue')"}),
        pa.field("tz", pa.string(), metadata={"iceblood:type": "TIME WITH TIME ZONE"}),
        pa.field("bn", pa.string(), metadata={"iceblood:type": "BIGNUM"}),
        pa.field("uh", pa.string(), metadata={"iceblood:type": "UHUGEINT"}),
        pa.field("unk", pa.int32(), metadata={"iceblood:type": "UNKNOWN_FUTURE_TYPE"}),
    ])
    b5 = pa.record_batch([
        pa.array(['{"a":1}', None, '[1,2]']),
        pa.array(["00112233-4455-6677-8899-aabbccddeeff", None, "ffffffff-ffff-ffff-ffff-ffffffffffff"]),
        pa.array(["10110", None, "0"]),
        pa.array(["green", None, "red"]),
        pa.array(["12:34:56+02:00", None, "00:00:00Z"]),
        pa.array(["1234567890123456789012345678901234567890", None, "-999999999999999999999999999999"]),
        pa.array(["340282366920938463463374607431768211455", None, "42"]),
        pa.array([7, None, -9], type=pa.int32()),
    ], schema=schema5)
    vectors["pyarrow_sql_types"] = to_stream_bytes([b5], schema5)

    return vectors


if __name__ == "__main__":
    vecs = make_vectors()
    for name, data in vecs.items():
        print(f"// {name}: {len(data)} bytes")
        print(f"priv fn vec_{name}() -> Vec<u8> {{")
        hex_str = data.hex()
        chunks = [hex_str[i:i + 96] for i in range(0, len(hex_str), 96)]
        print('    hex_bytes("' + '"\n        + "'.join(chunks) + '")')
        print("}\n")
