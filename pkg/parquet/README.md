# parquet

Reads Apache Parquet from byte slices, in Blood. It does no I/O: [pkg/scan](../scan) fetches the bytes and
[pkg/pqwrite](../pqwrite) writes files. It began as the reader in Blood's repository and has grown well past it.

| Files | What they do |
|---|---|
| `thrift.blood`, `meta.blood` | Footers and page headers |
| `page_index.blood`, `bloom.blood` | Page indexes and Bloom filters, to skip reading what a filter rules out |
| `cursor.blood`, `pick.blood`, `keep.blood` | A column a batch at a time, decoding only the rows still wanted, and filtering dictionary codes |
| `nested.blood`, `vectors.blood` | Structs, lists and maps, and lists of floats |
| `strings.blood`, `unite.blood`, `dictionary.blood` | Strings as numbers, and dictionaries |
| `encoding/`, `kernels.blood`, `snappy.blood` | Every value encoding, SIMD kernels and decompression |
| `make.blood` | Pages made in memory, which ORC and Avro files are read through |
| `reader.blood`, `reader/` | The original reader over a whole file in memory |

Pages can be uncompressed or compressed with Snappy, Zstandard, gzip or `LZ4_RAW`. Brotli, LZO, the older `LZ4`
and encrypted files aren't read.

```sh
blood test pkg/parquet
```
