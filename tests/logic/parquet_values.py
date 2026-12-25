#!/usr/bin/env python3
"""Times of day and decimals of more than 38 digits in Parquet files: iceblood against DuckDB.

    parquet_values.py BINARY [--duckdb PATH] [--seed N]

PyArrow writes the decimals, in every encoding that takes them, and times at both ends of a day. DuckDB writes times with a zone,
in nanoseconds, and inside lists and structs. Takes about a minute.
"""

import argparse
import csv
import decimal
import io
import pathlib
import random
import subprocess
import sys
import tempfile

import pyarrow
import pyarrow.parquet

DAY = 86_400_000_000
DIGITS = [(38, 10), (39, 2), (39, 39), (45, 0), (60, 10), (76, 38)]
ENCODINGS = ["", "PLAIN", "DELTA_BYTE_ARRAY", "BYTE_STREAM_SPLIT"]


def rows(command, sql):
    """The rows of the answer, or None and what was said instead."""
    done = subprocess.run(command, input=sql, capture_output=True, text=True, timeout=60)
    if done.returncode != 0 or not done.stdout.strip():
        return None, done.stderr.strip()[:200]
    # The names of unnamed columns aren't what this is about.
    return [row for row in csv.reader(io.StringIO(done.stdout.replace("\r", ""))) if row][1:], ""


def write_decimals(folder, chance):
    """Files of random decimals with their queries, and the file to compare those of an encoding with that DuckDB can't read."""
    decimal.getcontext().prec = 90
    for digits, scale in DIGITS:
        made = []
        for _ in range(6000):
            size = chance.getrandbits(chance.randint(1, int(digits * 3.32))) % 10**digits
            made.append(None if chance.random() < 0.1 else decimal.Decimal(chance.choice([-1, 1]) * size).scaleb(-scale))
        plain = None
        for encoding in ENCODINGS:
            values = made if encoding else [chance.choice(made[:50]) for _ in made]
            kind = pyarrow.decimal256(digits, scale) if digits > 38 else pyarrow.decimal128(digits, scale)
            table = pyarrow.table({"x": pyarrow.array(values, kind), "l": pyarrow.array([[v, v] for v in values], pyarrow.list_(kind)), "i": range(len(values))})
            how = {"use_dictionary": False, "column_encoding": {"x": encoding, "l.list.element": encoding}} if encoding else {}
            path = folder / f"decimal_{digits}_{scale}_{encoding or 'DICTIONARY'}.parquet"
            pyarrow.parquet.write_table(table, path, row_group_size=2500, data_page_size=9000, **how)
            if encoding == "PLAIN":
                plain = path
            theirs = plain if encoding == "BYTE_STREAM_SPLIT" else path
            for sql in [
                "select typeof(x), typeof(l), count(x), min(x), max(x) from {} group by all", "select x, l, i from {} order by i",
                "select count(*) from {} where x > 1000", "select count(*) from {} where x between -5.5 and 5", "select i from {} where x is null order by i",
            ]:
                yield sql.format(f"'{path}'"), sql.format(f"'{theirs}'")


def write_times(folder, duckdb):
    """Files of times with their queries."""
    for unit, day, kind in [("ms", DAY // 1000, pyarrow.time32("ms")), ("us", DAY, pyarrow.time64("us")), ("ns", DAY * 1000, pyarrow.time64("ns"))]:
        for name, values in [("ends", [0, day, None, day - 1]), ("last", [day]), ("past", [day + 1]), ("before", [-1]), ("one_past", [1, 5, day + 1])]:
            path = folder / f"time_{unit}_{name}.parquet"
            stored = pyarrow.array(values, pyarrow.int32() if unit == "ms" else pyarrow.int64())
            pyarrow.parquet.write_table(pyarrow.table({"t": stored.view(kind)}), path)
            yield (f"select t, typeof(t) from '{path}'",) * 2
    clock = "(time '00:00:00' + to_microseconds((i * 7919000023757) % 86400000000))"
    for name, first, last in [("a1", 0, 40000), ("a2", 40000, 50000)]:
        sql = f"""copy (select {clock}::timetz t, {clock} u, make_time(i % 24, i % 60, i % 60 + 0.5)::time_ns n,
            {{'a': {clock}::timetz, 'n': make_time(i % 24, 1, 2)::time_ns}} s, [{clock}::timetz] l, i from range({first}, {last}) r(i))
            to '{folder}/{name}.parquet' (row_group_size 5000)"""
        subprocess.run([duckdb, "-no-init", "-c", sql], check=True, stdout=subprocess.DEVNULL)
    sql = f"copy (select time '10:00:00' t, '11:00:00'::timetz u, '12:00:00'::time n, 1 i) to '{folder}/b.parquet'"
    subprocess.run([duckdb, "-no-init", "-c", sql], check=True, stdout=subprocess.DEVNULL)
    both, one, other = f"read_parquet('{folder}/a*.parquet')", f"'{folder}/a2.parquet'", f"'{folder}/b.parquet'"
    asked = [
        f"select typeof(t), typeof(u), typeof(n), typeof(s), typeof(l) from {both} limit 1",
        f"select t, u, n, s, l, i from {both} order by i",
        f"select min(t), max(t), min(n), max(n), min(u), max(u), count(distinct t), count(t), avg(t), avg(n) from {both}",
        f"select n, count(*) from {both} group by n order by n",
        f"select t, i from {both} order by t desc, i limit 100",
        f"select extract(hour from t) h, count(*) from {both} group by h order by h",
        f"select t + interval 1 hour, t::time, t::varchar, n::time from {both} order by i limit 100",
        f"select count(*) from {both} a join {both} b using (t)",
        f"select column_name, column_type from (describe from read_parquet([{other}, {one}], union_by_name = true))",
    ]
    for test in [
        "t > '12:00:00+00'", "t < '03:00:00+02'", "t between '05:00:00+00' and '05:10:00+00'", "n > '12:00:00'", "n = '05:05:05.5'::time_ns", "u < '01:00:00'",
        "s.a > '10:00:00+00'", "s.n = '05:01:02'::time_ns", "l[1] < '01:10:00+00'", "t is null", "n < '00:30:00' or t > '23:50:00+00'",
    ]:
        asked.append(f"select count(*), min(i), max(i) from {both} where {test}")
    for files in [f"[{other}, {one}]", f"[{one}, {other}]"]:
        for more in ["", ", union_by_name = true"]:
            asked.append(f"select t, u, n, i from read_parquet({files}{more}) order by i limit 100")
    for sql in asked:
        yield sql, sql


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("binary")
    parser.add_argument("--duckdb", default="duckdb")
    parser.add_argument("--seed", type=int, default=1)
    given = parser.parse_args()
    same = refused = apart = 0
    with tempfile.TemporaryDirectory() as made:
        folder = pathlib.Path(made)
        for sql, theirs in [*write_times(folder, given.duckdb), *write_decimals(folder, random.Random(given.seed))]:
            ours, why = rows([given.binary, "--file", "/dev/stdin"], sql)
            want, _ = rows([given.duckdb, "-no-init", "-csv", "-nullvalue", "NULL"], theirs)
            if ours == want:
                same += want is not None
                refused += want is None
                continue
            apart += 1
            print(f"different: {sql.replace(made, '')}\n  iceblood: {why or [r for r in ours if r not in (want or [])][:3]}\n  DuckDB: {'refuses it' if want is None else [r for r in want if r not in (ours or [])][:3]}")
    print(f"{same} the same, {refused} refused by both, {apart} different")
    sys.exit(1 if apart else 0)


if __name__ == "__main__":
    main()
