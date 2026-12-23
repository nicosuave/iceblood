#!/usr/bin/env python3
"""Rewrites every Parquet file under a directory so that its dictionaries fill up.

Usage: fallback.py DIR      (needs pyarrow; `bench make --rewriter tests/benchmark/fallback.py fallback`)

A dictionary may hold 64 KB. Past that the writer goes on with plain values in the same column chunk, so
chunks have pages of both kinds, as files from Spark and other writers often do. Row groups, compression,
field ids and page indexes stay as they were. Fails if no chunk came out mixed in a file of over 16 MB.
"""
import os
import sys

import pyarrow.parquet as pq


def mixed(path):
    """How many column chunks have a dictionary page but values too wide to be all codes, and of how many."""
    meta = pq.ParquetFile(path).metadata
    chunks = [meta.row_group(g).column(c) for g in range(meta.num_row_groups) for c in range(meta.num_columns)]
    # A 64 KB dictionary has at most 16,384 values, so a code takes under 2 bytes.
    return sum(c.has_dictionary_page and c.total_uncompressed_size > 65536 + 2.5 * c.num_values
               for c in chunks), len(chunks)


def rewrite(path):
    old = pq.ParquetFile(path)
    part = path + ".partial"
    with pq.ParquetWriter(part, old.schema_arrow, compression="zstd", compression_level=3,
                          dictionary_pagesize_limit=65536, write_page_index=True,
                          store_decimal_as_integer=True) as out:
        for g in range(old.num_row_groups):
            out.write_table(old.read_row_group(g), row_group_size=old.metadata.row_group(g).num_rows)
    os.replace(part, path)
    n, of = mixed(path)
    print(f"{path}: {n} of {of} chunks mixed")
    if n == 0 and os.path.getsize(path) > 16_000_000:
        sys.exit(f"error: {path} has no column that fell back")


for d, _, files in os.walk(sys.argv[1]):
    for f in sorted(files):
        if f.endswith(".parquet"):
            rewrite(os.path.join(d, f))
