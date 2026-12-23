"""Rewrite Iceberg tables with an encoding and a codec chosen per column.

Each column's first 500,000 rows are written with a dictionary, plainly and delta-packed, each with
and without zstd. The choice is the one that takes a core least time to fetch and undo:
compressed bytes / NET, plus uncompressed bytes / ZSTD where there is a codec.

    python rewrite_encodings.py SOURCE TARGET MODE TABLE...

SOURCE and TARGET are warehouse directories with one directory a table. MODE is
  base    a dictionary where it fits, and zstd (what most writers do)
  none    a dictionary where it fits, and no codec
  codec   a dictionary where it fits, codec chosen
  best    both chosen
Needs pyarrow and pyiceberg. Deletes in SOURCE are ignored.
"""
import glob
import io
import os
import shutil
import sys
from concurrent.futures import ProcessPoolExecutor

import pyarrow as pa
import pyarrow.parquet as pq
from pyiceberg.catalog.sql import SqlCatalog

ZSTD = 1.0e9  # bytes a second that zstd puts out on one core
NET = 0.3e9  # bytes a second of network that one core gets
SAMPLE = 500_000


def encodings(t):
    if pa.types.is_integer(t) or pa.types.is_date32(t):
        return ["dict", "PLAIN", "DELTA_BINARY_PACKED"]
    if pa.types.is_decimal(t):
        return ["dict", "PLAIN"] + (["DELTA_BINARY_PACKED"] if t.precision <= 18 else [])
    if pa.types.is_string(t) or pa.types.is_large_string(t):
        return ["dict", "PLAIN", "DELTA_LENGTH_BYTE_ARRAY"]
    return ["dict"]


def options(chosen, names):
    coded = {n: chosen[n][0] for n in names if chosen[n][0] != "dict"}
    return dict(
        use_dictionary=[n for n in names if n not in coded] or False,
        column_encoding=coded or None,
        compression={n: chosen[n][1] for n in names},
        compression_level={n: 3 for n in names if chosen[n][1] == "zstd"} or None,
        store_decimal_as_integer=True,
        write_page_index=True,
        data_page_size=1 << 20,
        row_group_size=1 << 20,
        max_rows_per_page=20_000,
        dictionary_pagesize_limit=2 << 20,
    )


def choose(table, mode):
    chosen = {}
    sample = table.slice(0, SAMPLE)
    for f in sample.schema:
        tried = []
        for enc in encodings(f.type) if mode == "best" else ["dict"]:
            for codec in {"base": ["zstd"], "none": ["none"]}.get(mode, ["none", "zstd"]):
                out = io.BytesIO()
                pq.write_table(sample.select([f.name]), out, **options({f.name: (enc, codec)}, [f.name]))
                m = pq.ParquetFile(io.BytesIO(out.getvalue())).metadata.row_group(0).column(0)
                cost = m.total_compressed_size / NET
                if codec == "zstd":
                    cost += m.total_uncompressed_size / ZSTD
                tried.append((cost, enc, codec))
        chosen[f.name] = min(tried)[1:]
    return chosen


def bare(table):
    return pa.table(table.columns, schema=pa.schema([pa.field(f.name, f.type) for f in table.schema]))


def rewrite(job):
    source, target, chosen = job
    table = bare(pq.read_table(source))
    pq.write_table(table, target, **options(chosen, table.schema.names))
    return os.path.getsize(target)


def main():
    source, target, mode, *tables = sys.argv[1:]
    source, target = os.path.abspath(source), os.path.abspath(target)
    for t in tables:
        home = f"{target}/{t}"
        os.makedirs(home + "/data")
        files = sorted(glob.glob(f"{source}/{t}/data/**/*.parquet", recursive=True))
        first = bare(pq.ParquetFile(files[0]).read_row_group(0))
        chosen = choose(first, mode)
        outs = [f"{home}/data/{i:03d}.parquet" for i in range(len(files))]
        with ProcessPoolExecutor(3) as pool:
            size = sum(pool.map(rewrite, [(f, o, chosen) for f, o in zip(files, outs)]))
        print(t, "%.1f MB" % (size / 1e6), {k: "/".join(v) for k, v in chosen.items()}, flush=True)
        catalog = SqlCatalog("x", uri=f"sqlite:///{target}/{t}.db", warehouse=f"file://{target}")
        catalog.create_namespace("m")
        made = catalog.create_table(f"m.{t}", first.schema, location=f"file://{home}")
        made.add_files(["file://" + o for o in outs])
        now = catalog.load_table(f"m.{t}").metadata_location.replace("file://", "")
        shutil.copy(now, f"{home}/metadata/v1.metadata.json")
        with open(f"{home}/metadata/version-hint.text", "w") as f:
            f.write("1")


if __name__ == "__main__":
    main()
