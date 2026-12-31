#!/usr/bin/env python3
"""Checks what COPY writes with random options for row groups, pages, dictionaries, order and directories.

    copy_options.py BINARY [--duckdb PATH] [--seed N] [--files N]

DuckDB makes a file of numbers, texts, reals, lists and structs, some of them wide. iceblood copies it as Parquet, CSV
or JSON with random limits, PARQUET_VERSION, ORDER_BY and PARTITION_BY, and with little memory at times. DuckDB then
reads the copy: it must have the rows of the original, each file must be in the order of ORDER_BY, and no row group may
be above ROW_GROUP_SIZE or have more bytes than ROW_GROUP_SIZE_BYTES, unless it is a single row.
"""

import argparse
import concurrent.futures
import os
import random
import subprocess
import sys
import tempfile


def run(command, sql):
    done = subprocess.run(command, input=sql, capture_output=True, text=True, timeout=120)
    if done.returncode != 0:
        raise RuntimeError((done.stderr or done.stdout).strip()[:300])
    return done.stdout.splitlines()


ORDERS = ["n", "n DESC", "t, i", "t DESC NULLS FIRST, i DESC", "n NULLS FIRST, i", "abs(n - 50) DESC, i", "t COLLATE nocase, i", "i", "d DESC, i", "length(t), i"]


def one(seed, folder, ours, duck):
    """What is wrong with one copy, and how it was made."""
    r = random.Random(seed)
    rows = r.choice([0, 1, 3, 500, 5000, 40_000])
    wide = r.choice([1, 20, 300, 3000]) if rows <= 5000 else r.choice([1, 20])
    few = r.choice([2, 40, 30_000])
    data = os.path.join(folder, f"{seed}.parquet")
    run(duck, f"""SELECT setseed({r.random():.6f}); COPY (SELECT i, CASE WHEN random() < 0.1 THEN NULL ELSE (random() * {few})::INT END AS n,
        CASE WHEN random() < 0.1 THEN NULL ELSE repeat(chr((65 + random() * 57)::INT), (random() * {wide})::INT) || (random() * {few})::INT END AS t,
        (random() * {few})::INT / 4 AS d, i % {r.choice([1, 3, 20])} AS p, [i, NULL, (random() * 9)::INT] AS l, {{'a': i, 'b': 'x' || (random() * {few})::INT}} AS s
        FROM range({rows}) t(i)) TO '{data}'""")
    kind = r.choice(["parquet", "parquet", "parquet", "csv", "json"])
    order, part = r.choice(ORDERS) if r.random() < 0.6 else "", r.random() < 0.4
    said, limit, most = [f"FORMAT {kind}"], None, None
    if order:
        said.append(r.choice([f"ORDER_BY ({order})", f"ORDER BY ({order})"]))
    if part:
        said.append(r.choice(["PARTITION_BY (p)", "PARTITION BY p", "PARTITIONED BY (p)"]))
    if r.random() < 0.5:
        most = r.choice([1, 7, 1000, 20_000]) if rows <= 5000 else r.choice([1000, 20_000])
        said.append(f"ROW_GROUP_SIZE {most}")
    if r.random() < 0.6:
        limit = r.choice([1000, 20_000, 300_000]) if rows <= 5000 else r.choice([50_000, 300_000])
        said.append(f"{r.choice(['ROW_GROUP_SIZE_BYTES', 'BATCH_SIZE_BYTES'])} {limit}")
    if (order or part) and r.random() < 0.3:
        said.append(r.choice(["ROW_GROUPS_PER_FILE 2", "FILE_SIZE_BYTES '100kB'"]))
    if kind == "parquet":
        said.append(f"COMPRESSION {r.choice(['uncompressed', 'snappy', 'zstd'])}")
        for option in (f"PARQUET_VERSION {r.choice(['V1', 'V2'])}", f"DATA_PAGE_SIZE_LIMIT {r.choice([1, 500, 100_000])}", f"DICTIONARY_SIZE_LIMIT {r.choice([0, 1, 100, 1_000_000])}", f"STRING_DICTIONARY_PAGE_SIZE_LIMIT {r.choice([1, 1000, 1 << 30])}"):
            if r.random() < 0.5:
                said.append(option)
    many = order or part
    to = os.path.join(folder, f"{seed}.out")
    how = f"seed {seed}, {rows} rows: COPY (FROM data) TO '..' ({', '.join(said)})"
    # Collected rows, and those that are spilled, take another way than rows that are written as they come.
    query = r.choice([f"FROM '{data}'", f"FROM '{data}'", f"SELECT * FROM '{data}' ORDER BY t"])
    run(ours + ["--memory", str(r.choice([64, 1000]))], f"COPY ({query}) TO '{to}' ({', '.join(said)});")
    if rows == 0 and many:
        return ("files without rows" if os.path.isdir(to) and os.listdir(to) else None), how
    files = f"{to}/**/*.{kind}" if many else to
    typed = "columns = {i: 'BIGINT', n: 'INT', t: 'VARCHAR', d: 'DOUBLE', p: 'BIGINT', l: 'BIGINT[]', s: 'STRUCT(a BIGINT, b VARCHAR)'}"
    if kind == "csv" and part:
        typed = typed.replace(" p: 'BIGINT',", "")
    # An empty text and a null are the same in CSV.
    source = {
        "parquet": f"read_parquet('{files}', filename = true, file_row_number = true, hive_partitioning = {bool(part)})",
        "csv": f"(SELECT *, row_number() OVER () AS file_row_number FROM read_csv('{files}', header = true, nullstr = '', max_line_size = 10000000, filename = true, hive_partitioning = {bool(part)}, {typed}))",
        "json": f"(SELECT *, row_number() OVER () AS file_row_number FROM read_json('{files}', format = 'newline_delimited', filename = true, hive_partitioning = {bool(part)}, {typed}))",
    }[kind]
    columns = "i, n, t, d::DOUBLE AS d, p::BIGINT AS p, l::BIGINT[] AS l, {'a': s.a::BIGINT, 'b': s.b} AS s"
    asked = [f"SELECT count(*), sum(hash(COLUMNS(*)))::VARCHAR FROM (SELECT {columns} FROM {x});" for x in (f"'{data}'", source)]
    if order:
        asked.append(f"SELECT count(*) FROM (SELECT list(i ORDER BY file_row_number) AS a, list(i ORDER BY {order}, file_row_number) AS b FROM {source} GROUP BY filename) WHERE a <> b;")
    if kind == "parquet":
        asked.append(f"SELECT count(*) FROM (SELECT any_value(row_group_num_rows) AS n, sum(total_uncompressed_size) AS b FROM parquet_metadata('{files}') GROUP BY file_name, row_group_id) WHERE n > {most or 122_880} OR n > 1 AND b > {(limit or 1 << 40) * 1.02 + 2000};")
    got = run(duck, "\n".join(asked))
    if got[0] != got[1]:
        return "other rows", how
    for line, what in zip(got[2:], ["rows out of order"] * bool(order) + ["a row group above its limit"]):
        if line != "0":
            return what, how
    return None, how


def check_large_limits(folder, ours, duck):
    """Checks ROW_GROUP_SIZE and DICTIONARY_SIZE_LIMIT > 65,536 (with and without STRING_DICTIONARY_PAGE_SIZE_LIMIT)."""
    src = os.path.join(folder, "large_dict_src.parquet")
    run(duck, f"""COPY (
        SELECT ((i * 2654435761) % 80000)::BIGINT AS k,
               (((i * 2654435761) % 80000) / 100.0)::DECIMAL(7, 2) AS dec,
               (((i * 2654435761) % 80000) * 1.25)::DOUBLE AS dbl,
               'item_' || ((i * 2654435761) % 80000)::VARCHAR || '_0123456789abcdef' AS txt
        FROM range(300000) t(i)
    ) TO '{src}' (ROW_GROUP_SIZE 300000)""")

    def encodings_of(path):
        rows = run(duck, f"SELECT path_in_schema, encodings FROM parquet_metadata('{path}');")
        return dict(r.split(",", 1) for r in rows)

    # 1) DICTIONARY_SIZE_LIMIT without STRING_DICTIONARY_PAGE_SIZE_LIMIT: fixed-width > 1 MiB allowed, text keeps 1 MiB cap.
    out_fixed = os.path.join(folder, "large_fixed.parquet")
    run(ours, f"COPY (FROM '{src}') TO '{out_fixed}' (ROW_GROUP_SIZE 300000, DICTIONARY_SIZE_LIMIT 200000);")
    enc = encodings_of(out_fixed)
    for col in ("k", "dec", "dbl"):
        if "RLE_DICTIONARY" not in enc.get(col, ""):
            return f"expected RLE_DICTIONARY for {col} with DICTIONARY_SIZE_LIMIT 200000, got {enc}"
    if "RLE_DICTIONARY" in enc.get("txt", ""):
        return f"expected default 1 MiB cap to keep txt out of dictionary, got {enc}"

    # 2) Explicit STRING_DICTIONARY_PAGE_SIZE_LIMIT allows text > 65,536 too; small explicit limit caps fixed-width too.
    out_both = os.path.join(folder, "large_both.parquet")
    run(ours, f"COPY (FROM '{src}') TO '{out_both}' (ROW_GROUP_SIZE 300000, DICTIONARY_SIZE_LIMIT 200000, STRING_DICTIONARY_PAGE_SIZE_LIMIT 33554432);")
    enc_both = encodings_of(out_both)
    for col in ("k", "dec", "dbl", "txt"):
        if "RLE_DICTIONARY" not in enc_both.get(col, ""):
            return f"expected RLE_DICTIONARY for {col} with explicit 32 MiB byte limit, got {enc_both}"

    out_small = os.path.join(folder, "small_explicit.parquet")
    run(ours, f"COPY (FROM '{src}') TO '{out_small}' (ROW_GROUP_SIZE 300000, DICTIONARY_SIZE_LIMIT 200000, STRING_DICTIONARY_PAGE_SIZE_LIMIT 100000);")
    enc_small = encodings_of(out_small)
    for col in ("k", "dec", "dbl", "txt"):
        if "RLE_DICTIONARY" in enc_small.get(col, ""):
            return f"expected explicit 100 KB limit to cap {col}, got {enc_small}"

    for p in (out_fixed, out_both, out_small):
        diff = run(duck, f"SELECT count(*) FROM ((FROM '{src}' EXCEPT ALL FROM '{p}') UNION ALL (FROM '{p}' EXCEPT ALL FROM '{src}'));")
        if diff != ["0"]:
            return f"{p} rows differed from source: {diff}"

    # 3) Large ROW_GROUP_SIZE produces one full row group of 3,000,000 rows.
    out_rg = os.path.join(folder, "rg_3m.parquet")
    run(ours, f"COPY (SELECT * FROM range(3000000)) TO '{out_rg}' (ROW_GROUP_SIZE 3000000);")
    rg_info = run(duck, f"SELECT count(*), sum(row_group_num_rows) FROM parquet_metadata('{out_rg}');")
    if rg_info != ["1,3000000"]:
        return f"expected 1 row group of 3000000 rows, got {rg_info}"
    return None


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("binary")
    p.add_argument("--duckdb", default="duckdb")
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--files", type=int, default=120)
    a = p.parse_args()
    ours, duck = [os.path.abspath(a.binary)], [a.duckdb, "-no-init", "-csv", "-noheader"]
    bad = 0
    with tempfile.TemporaryDirectory() as folder, concurrent.futures.ThreadPoolExecutor(max(1, (os.cpu_count() or 2) // 2)) as pool:
        err = check_large_limits(folder, ours, duck)
        if err:
            bad += 1
            print(f"FAIL large limits: {err}")
        waiting = {pool.submit(one, a.seed * 100_000 + k, folder, ours, duck): k for k in range(a.files)}
        for f in concurrent.futures.as_completed(waiting):
            try:
                what, how = f.result()
            except Exception as e:
                what, how = str(e), f"seed {a.seed * 100_000 + waiting[f]}"
            if what:
                bad += 1
                print(f"FAIL {what}\n  {how}")
    print(f"{a.files} copies, {bad} wrong")
    sys.exit(bad > 0)


if __name__ == "__main__":
    main()
