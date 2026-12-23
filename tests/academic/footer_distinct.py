"""How close do Parquet footers alone come to a column's number of distinct values?

A chunk with a dictionary holds S = d * width + rows * ceil(log2 d) / 8 bytes, so its size gives d
(arXiv 2603.24606). A column gets the most of its chunks, their sum where row groups don't overlap,
and never more than its rows or the range of its bounds. Compared with DuckDB's approximate count.

    python footer_distinct.py WAREHOUSE TABLE...

Prints each column's factor of error, for the footers and for bounds alone. Needs pyarrow and duckdb.
"""
import glob
import math
import sys

import duckdb
import pyarrow.parquet as pq

WIDTHS = {"INT32": 4, "INT64": 8, "FLOAT": 4, "DOUBLE": 8}


def solve(size, rows, width):
    """The d at which a dictionary of d values and `rows` codes takes `size` bytes."""
    lo, hi = 1.0, float(max(rows, 2))
    held = lambda d: d * width + rows * math.ceil(math.log2(max(d, 2))) / 8
    if held(hi) <= size:
        return hi
    for _ in range(50):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if held(mid) < size else (lo, mid)
    return lo


def number(v):
    return v if type(v) is int else v.toordinal() if hasattr(v, "toordinal") else None


def chunks(files):
    columns = {}
    for f in files:
        meta = pq.ParquetFile(f).metadata
        for g in range(meta.num_row_groups):
            for k in range(meta.num_columns):
                c = meta.row_group(g).column(k)
                s = c.statistics
                known = s is not None and s.has_min_max
                rows = c.num_values - (s.null_count if s is not None and s.has_null_count else 0)
                if c.physical_type == "FIXED_LEN_BYTE_ARRAY":
                    width = meta.schema.column(k).length
                elif c.physical_type in WIDTHS:
                    width = WIDTHS[c.physical_type]
                else:
                    width = 4 + (len(s.min) + len(s.max)) / 2 if known else 20
                d = solve(c.total_uncompressed_size, rows, width) if rows else 0
                columns.setdefault(c.path_in_schema, []).append((d, rows, s.min if known else None, s.max if known else None, c.physical_type))
    return columns


def off(a, b):
    a, b = max(a, 1), max(b, 1)
    return max(a / b, b / a)


def main():
    lake, *tables = sys.argv[1:]
    db = duckdb.connect()
    found = []
    for t in tables:
        path = f"{lake}/{t}/data/**/*.parquet"
        columns = chunks(glob.glob(path, recursive=True))
        counts = ",".join(f'approx_count_distinct("{c}")' for c in columns)
        truth = db.execute(f"select {counts} from '{path}'").fetchone()
        for (name, parts), true in zip(columns.items(), truth):
            rows = sum(p[1] for p in parts)
            guess, plain = max(p[0] for p in parts), rows
            spans = sorted((p[2], p[3]) for p in parts if p[2] is not None)
            if len(spans) > 1 and all(a[1] <= b[0] for a, b in zip(spans, spans[1:])):
                guess = sum(p[0] for p in parts)
            if spans and number(spans[0][0]) is not None:
                plain = min(rows, number(max(s[1] for s in spans)) - number(spans[0][0]) + 1)
            guess = min(guess, plain)
            found.append((parts[0][4] == "BYTE_ARRAY", off(guess, true), off(plain, true)))
            print(f"{t}.{name}: {true} distinct, footers say {guess:.0f} ({found[-1][1]:.1f}x off), bounds {plain} ({found[-1][2]:.1f}x off)")
    for text, what in ((True, "text"), (False, "other")):
        kind = [f for f in found if f[0] == text]
        for i, how in ((1, "footers"), (2, "bounds")):
            e = sorted(f[i] for f in kind)
            if e:
                print(f"{what}, {how}: {len(e)} columns, median {e[len(e) // 2]:.2f}x off, nine in ten within {e[int(.9 * (len(e) - 1))]:.1f}x, worst {e[-1]:.0f}x")


if __name__ == "__main__":
    main()
