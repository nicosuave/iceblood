"""more_suites_make.py imdb FROM TO | group DIR ROWS KEYS NULLS SORTED | join DIR ROWS NULLS SORTED: the data of more_suites.py, written by the duckdb
package of this interpreter.

  imdb   Rewrites FROM/*.parquet (the tables of github.com/duckdb/duckdb-data, release v1.0, job_NAME.parquet or NAME.parquet) as TO/NAME.parquet with
         DuckDB's row groups. Integers that are DOUBLE there because of their nulls become INTEGER, as in the suite's schema.sql.
  group  G1_<rows>_<keys>_<nulls>_<sorted> of db-benchmark, after its groupby-datagen.R: id1, id2, id4, id5 with KEYS values, id3, id6 with ROWS / KEYS.
  join   J1_<rows>_NA_<nulls>_<sorted>_{x,small,medium,big}, after its join-datagen.R: 90% of the keys of each side are on the other one too.

ROWS may be written as 1e7. NULLS is a percentage, SORTED 0 or 1. The values come from hashes of the row number, so every run writes the same rows."""
import os
import sys
import time

import duckdb

MOST = "18446744073709551616.0::DOUBLE"
con = duckdb.connect()


def save(folder, name, sql):
    start = time.time()
    path = f"{folder}/{name}.parquet"
    con.execute(f"copy ({sql}) to '{path}' (format parquet)")
    print(f"{name}: {os.path.getsize(path) >> 20} MB in {time.time() - start:.1f} s", flush=True)


def imdb(source, folder):
    for file in sorted(os.listdir(source)):
        if not file.endswith(".parquet"):
            continue
        columns = con.execute(f"describe from '{source}/{file}'").fetchall()
        kept = ", ".join(f'"{c[0]}"::INTEGER as "{c[0]}"' if c[1] == "DOUBLE" else f'"{c[0]}"' for c in columns)
        save(folder, file.removesuffix(".parquet").removeprefix("job_"), f"select {kept} from '{source}/{file}'")


def power(n):
    digits, exponent = f"{n:.0e}".split("e")
    return f"{digits}e{int(exponent)}"


def group(folder, rows, keys, nulls, ordered):
    few, many = keys, rows // keys
    ids = dict(id1=(few, "id%03d"), id2=(few, "id%03d"), id3=(many, "id%010d"), id4=(few, None), id5=(few, None), id6=(many, None))
    numbers, out = [], []
    for salt, (name, (count, form)) in enumerate(ids.items(), 1):
        numbers.append(f"(1 + hash(i * 64 + {salt}) % {count})::BIGINT as n{salt}")
        value = f"printf('{form}', n{salt})" if form else f"n{salt}::INTEGER"
        gone = count * nulls // 100
        out.append((f"case when n{salt} > {gone} then {value} end" if gone else value) + f" as {name}")
    values = dict(v1="(1 + hash(i * 64 + 7) % 5)::INTEGER", v2="(1 + hash(i * 64 + 8) % 15)::INTEGER", v3=f"round(hash(i * 64 + 9) / {MOST} * 100, 6)")
    for salt, (name, value) in enumerate(values.items(), 20):
        out.append((f"case when hash(i * 64 + {salt}) % 100 >= {nulls} then {value} end" if nulls else value) + f" as {name}")
    order = " order by id1, id2, id3, id4, id5, id6" if ordered else ""
    save(folder, f"G1_{power(rows)}_{power(keys)}_{nulls}_{ordered}",
         f"select {', '.join(out)} from (select i, {', '.join(numbers)} from range({rows}) t(i)){order}")


def join(folder, rows, nulls, ordered):
    if nulls:
        sys.exit("join: NULLS must be 0")
    counts = [rows // 10**6, rows // 1000, rows]
    # Shuffled keys, of which the first 90% are on both sides, 10% only on the left and 10% only on the right.
    for k, n in enumerate(counts):
        con.execute(f"create temp table keys{k} as select row_number() over (order by hash(k * 64 + {40 + k}), k) - 1 as i, k from range(1, {n * 11 // 10 + 1}) t(k)")

    def left(k):
        return f"(from keys{k} where i < {counts[k]})"

    def right(k):
        n = counts[k]
        return f"(select i - {n // 10} * (i >= {n})::INT as i, k from keys{k} where i < {n * 9 // 10} or i >= {n})"

    def drawn(side, k, salt):
        return f"join {side(k)} k{k} on k{k}.i = (hash(b.i * 64 + {salt}) % {counts[k]})::BIGINT"

    def text(key):
        return f"'id' || {key}"

    def number(salt):
        return f"round(hash(b.i * 64 + {salt}) / {MOST} * 100, 6)"

    def wide(name, side, salts, value, order):
        save(folder, f"{base}_{name}",
             f"select k0.k as id1, k1.k as id2, b.k as id3, {text('k0.k')} as id4, {text('k1.k')} as id5, {text('b.k')} as id6, {value} "
             f"from {side(2)} b {drawn(side, 0, salts[0])} {drawn(side, 1, salts[1])} order by {order}")

    base = f"J1_{power(rows)}_NA_{nulls}_{ordered}"
    wide("x", left, (11, 12), f"{number(13)} as v1", "1, 2, 3" if ordered else "b.i")
    save(folder, f"{base}_small", f"select b.k as id1, {text('b.k')} as id4, {number(14)} as v2 from {right(0)} b order by b.i")
    save(folder, f"{base}_medium", f"select k0.k as id1, b.k as id2, {text('k0.k')} as id4, {text('b.k')} as id5, {number(16)} as v2 "
         f"from {right(1)} b {drawn(right, 0, 15)} order by b.i")
    wide("big", right, (17, 18), f"{number(19)} as v2", "b.i")


kinds = {"imdb": 2, "group": 5, "join": 4}
if len(sys.argv) < 2 or kinds.get(sys.argv[1]) != len(sys.argv) - 2:
    sys.exit(__doc__)
kind, folder = sys.argv[1], sys.argv[3 if sys.argv[1] == "imdb" else 2]
os.makedirs(folder, exist_ok=True)
con.execute(f"set temp_directory = '{folder}/tmp'")
if kind == "imdb":
    imdb(sys.argv[2], folder)
else:
    {"group": group, "join": join}[kind](folder, *(int(float(x)) for x in sys.argv[3:]))
