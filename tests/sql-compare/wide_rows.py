"""DISTINCT, GROUP BY, EXCEPT, INTERSECT and UNION over random tables of 40 to 200 columns, and Parquet files whose types differ from
those of the first one, each beside DuckDB.

    wide_rows.py ICEBLOOD SEED [ROUNDS]

A table of groups has room for 63 keys, so that wider rows go another way (pkg/engine/wide_keys.blood). The values are few, so that rows repeat,
and have nulls, both zeros, NaN, empty texts and numbers past 64 bits.
"""

import os
import pathlib
import random
import subprocess
import sys
import tempfile

import duckdb

binary, seed = os.path.abspath(sys.argv[1]), int(sys.argv[2])
rounds = int(sys.argv[3]) if len(sys.argv) > 3 else 8

VALUES = {
    "INTEGER": ["1", "2", "-7"],
    "BIGINT": ["9223372036854775807", "-1", "0"],
    "HUGEINT": ["170141183460469231731687303715884105727", "5"],
    "DECIMAL(9,2)": ["1.25", "-3.50"],
    "DECIMAL(38,4)": ["1234567890123456789012345678901234.5678", "0.0001"],
    "DOUBLE": ["0.0", "-0.0", "'nan'", "1.5"],
    "BOOLEAN": ["true", "false"],
    "DATE": ["'2024-02-29'", "'1900-01-01'"],
    "TIMESTAMP": ["'2024-02-29 12:30:00.123456'", "'1969-12-31'"],
    "VARCHAR": ["''", "'a'", "'a longer text that is no key of eight bytes'"],
    "UUID": ["'00112233-4455-6677-8899-aabbccddeeff'"],
    "BLOB": ["'\\x00\\xFF'", "''"],
    "INTERVAL": ["'1 month'", "'30 days'"],
    "INTEGER[]": ["[1, NULL]", "[]"],
}


def ask(folder, sql):
    got = subprocess.run([binary, "--no-init", "--folder", folder, "--mode", "csv", sql], capture_output=True, text=True)
    return ("error", got.stderr.strip()) if got.returncode else sorted(got.stdout.splitlines()[1:])


def csv_of(con, sql, folder):
    out = os.path.join(folder, "duck.csv")
    con.execute(f"COPY ({sql}) TO '{out}' (HEADER, NULLSTR 'NULL')")
    return sorted(pathlib.Path(out).read_text().replace('""', "").splitlines()[1:])


def tables(r, con, folder):
    width = r.choice([40, 62, 63, 64, 65, 90, 200])
    kinds = r.sample(sorted(VALUES), r.randint(1, 5))
    if r.random() < 0.3:
        kinds = [r.choice(["INTEGER", "VARCHAR", "BIGINT"])]
    types = [r.choice(kinds) for _ in range(width)]
    # Those keep a word each, so that only so many of them can be there.
    for i, t in enumerate(types):
        if t in ("INTERVAL", "INTEGER[]") and i > 25:
            types[i] = "VARCHAR"
    for name in "tu":
        con.execute(f"CREATE OR REPLACE TABLE {name} ({', '.join(f'c{i} {t}' for i, t in enumerate(types))})")
        base = [[r.choice(["NULL", *VALUES[t]]) for t in types] for _ in range(3)]
        rows = []
        for _ in range(r.randint(1, 40)):
            row = list(r.choice(base))
            if r.random() < 0.5:
                at = r.randrange(width)
                row[at] = r.choice(["NULL", *VALUES[types[at]]])
            rows.append(row)
        con.execute(f"INSERT INTO {name} VALUES " + ", ".join("(" + ", ".join(x) + ")" for x in rows))
        con.execute(f"COPY {name} TO '{folder}/{name}.parquet'")
    return width


def questions(r, width):
    names = [f"c{i}" for i in range(width)]
    some = ", ".join(r.sample(names, max(width - r.randint(0, 5), 1)))
    yield f"SELECT count(*) FROM (SELECT DISTINCT * FROM {{t}})"
    # Which of two equal zeros or intervals comes back isn't said, so that the answers are counts and sums over groups.
    yield f"SELECT n, count(*) FROM (SELECT {some}, count(*) AS n FROM {{t}} GROUP BY ALL) GROUP BY n"
    yield f"SELECT count(*) FROM (SELECT {some} FROM {{t}} UNION SELECT {some} FROM {{u}})"
    for op in ("EXCEPT", "INTERSECT", "EXCEPT ALL", "INTERSECT ALL"):
        yield f"SELECT count(*), count(c0), count(c{width - 1}) FROM (SELECT * FROM {{t}} {op} SELECT * FROM {{u}})"
    yield f"SELECT count(*) FROM (SELECT DISTINCT * FROM {{t}} WHERE c{width - 1} IS NOT NULL)"


# The type of the first file, that of another, and values of it that the first has room for.
CASTS = [
    ("VARCHAR", "INTEGER", ["7", "NULL"]), ("INTEGER", "VARCHAR", ["'7'", "' 8'", "NULL"]), ("DOUBLE", "INTEGER", ["3"]), ("INTEGER", "DOUBLE", ["3.0", "2.6"]),
    ("DATE", "VARCHAR", ["'2024-01-31'"]), ("VARCHAR", "DATE", ["'2024-01-31'"]), ("TIMESTAMP", "DATE", ["'2024-01-31'"]), ("DATE", "TIMESTAMP", ["'2024-01-31 10:00:00'"]),
    ("BIGINT", "DECIMAL(9,2)", ["1.25", "2.75"]), ("DECIMAL(9,2)", "BIGINT", ["12"]), ("BOOLEAN", "INTEGER", ["1", "0"]), ("INTEGER", "BOOLEAN", ["true"]),
    ("VARCHAR", "DOUBLE", ["1.5"]), ("INTEGER", "VARCHAR", ["'x'"]),
]


def files(r, con, folder):
    first, other, values = r.choice(CASTS)
    con.execute(f"COPY (SELECT 1 AS k, CAST(NULL AS {first}) AS v UNION ALL SELECT 2, {VALUES[first][0] if first in VALUES else '1'}::{first}) TO '{folder}/f0.parquet'")
    names = [f"{folder}/f0.parquet"]
    for i in range(1, r.randint(2, 4)):
        t, xs = (other, values) if r.random() < 0.7 else (first, ["NULL"])
        con.execute(f"COPY (SELECT * FROM (VALUES {', '.join(f'({10 * i + j}, {x}::{t})' for j, x in enumerate(xs))}) x(k, v)) TO '{folder}/f{i}.parquet'")
        names.append(f"{folder}/f{i}.parquet")
    listed = "read_parquet([" + ", ".join(f"'{n}'" for n in names) + "])"
    for q in ("SELECT k, v FROM F", "SELECT k FROM F WHERE k > 9", "SELECT count(*), count(v), max(k) FROM F", "SELECT v, count(*) FROM F GROUP BY v"):
        yield q.replace("FROM F", "FROM " + listed)


def main():
    r = random.Random(seed)
    asked = wrong = refused = 0
    with tempfile.TemporaryDirectory() as folder:
        con = duckdb.connect()
        for _ in range(rounds):
            width = tables(r, con, folder)
            pairs = [(q.format(t="t", u="u"), q.format(t=f"'{folder}/t.parquet'", u=f"'{folder}/u.parquet'")) for q in questions(r, width)]
            pairs += [(q, q) for q in files(r, con, folder)]
            for theirs, ours in pairs:
                asked += 1
                try:
                    want = csv_of(con, theirs, folder)
                except duckdb.Error:
                    want = None
                got = ask(folder, ours)
                if want is None and got[:1] == ("error",):
                    refused += 1
                elif got != want:
                    wrong += 1
                    print(f"DIFFERENT, {width} columns: {ours[:300]}\n  DuckDB   {str(want)[:300]}\n  iceblood {str(got)[:300]}")
    print(f"seed {seed}: {asked} queries, {refused} refused by both, {wrong} different")
    sys.exit(wrong > 0)


main()
