"""make.py DIR: files of 8 million rows, each with a filter column `f` (0 to 999, scattered) and a column `v` in one encoding."""
import os, sys
import numpy as np, pyarrow as pa, pyarrow.parquet as pq

os.makedirs(sys.argv[1], exist_ok=True)
os.chdir(sys.argv[1])
n = 8_000_000
r = np.random.default_rng(1)
f = pa.array(r.integers(0, 1000, n), pa.int64())


def write(name, values, encoding=None, codec="none"):
    """Without an encoding, `v` gets a dictionary."""
    pq.write_table(pa.table({"f": f, "v": values}), name + ".parquet", compression=codec, use_dictionary=False if encoding else ["v"],
                   column_encoding={"v": encoding, "f": "PLAIN"} if encoding else None, row_group_size=1_000_000,
                   write_page_index=True, data_page_size=1 << 20, dictionary_pagesize_limit=1 << 22)


DELTA = "DELTA_BINARY_PACKED"
wide = pa.array(r.integers(0, 1 << 40, n), pa.int64())
walk = pa.array(np.cumsum(r.integers(0, 200, n)), pa.int64())
key = pa.array(r.integers(0, 2_000_000, n), pa.int64())
key32 = pa.array(r.integers(0, 2_000_000, n), pa.int32())
low = pa.array(r.integers(0, 1000, n), pa.int64())
runs = pa.array(np.repeat(r.integers(0, 1000, n // 50), 50), pa.int64())
price = pa.array(np.round(r.random(n) * 100000, 2))
write("i64_plain", wide, "PLAIN")
write("i64_delta_walk", walk, DELTA)
write("i64_delta_key", key, DELTA)
write("i64_delta_wide", wide, DELTA)
write("i32_delta_key", key32, DELTA)
write("i64_dict10", low)
write("i64_dict_runs", runs)
write("i64_dict10_null", pa.array(low.to_numpy(), pa.int64(), mask=r.random(n) < 0.1))
write("f64_plain", price, "PLAIN")
write("f64_bss", price, "BYTE_STREAM_SPLIT")
write("f64_bss_zstd", price, "BYTE_STREAM_SPLIT", "zstd")
write("f64_plain_zstd", price, "PLAIN", "zstd")
for codec in ("zstd", "snappy", "lz4"):
    write("i64_key_" + codec, key, "PLAIN", codec)
url = pa.array(np.char.add("https://example.com/item/", r.integers(0, 1 << 40, n).astype(str)))
write("s_plain", url, "PLAIN")
write("s_dlba", url, "DELTA_LENGTH_BYTE_ARRAY")
write("s_dba", url, "DELTA_BYTE_ARRAY")
write("s_zstd", url, "PLAIN", "zstd")
names = pa.array(["name%04d" % i for i in range(1000)])
write("s_dict", pa.DictionaryArray.from_arrays(pa.array(r.integers(0, 1000, n), pa.int32()), names).cast(pa.string()))
