#!/usr/bin/env python3
"""Checks the whole numbers and times of day that COPY writes to Parquet: types, values and what filters find.

    written_types.py BINARY [--duckdb PATH] [--seed N] [--files N]

DuckDB makes a file with columns of every width, with and without a sign, also in lists, structs and maps. iceblood
copies it, as it is or by casts from text, with random row groups, codecs and Bloom filters. Then both read the copy:
DuckDB must find the original's types and rows, and both must count as many rows as the original has for filters at
and beside the limits of each type, which go by statistics, page indexes and Bloom filters.

TIMETZ and TIME_NS, by themselves, nested and in PARTITION_BY, are written by both engines, and the files compared.
"""

import argparse
import os
import random
import subprocess
import sys
import tempfile

TYPES = {
    "TINYINT": (-(2**7), 2**7 - 1), "SMALLINT": (-(2**15), 2**15 - 1), "INTEGER": (-(2**31), 2**31 - 1), "BIGINT": (-(2**63), 2**63 - 1),
    "UTINYINT": (0, 2**8 - 1), "USMALLINT": (0, 2**16 - 1), "UINTEGER": (0, 2**32 - 1), "UBIGINT": (0, 2**64 - 1),
}


def numbers(r, lo, hi, n):
    """`n` numbers of one of the shapes that get different encodings, and nulls among them."""
    middle = (lo + hi + 1) // 2
    some = [lo, lo + 1, middle - 1, middle, middle + 1, hi - 1, hi]
    shape = r.randrange(6)
    if shape == 0:
        out = [r.choice(some) for _ in range(n)]
    elif shape == 1:
        out = [r.randint(lo, hi) for _ in range(n)]
    elif shape == 2:
        start = r.choice([lo, max(lo, middle - n // 2), max(lo, hi - n)])
        out = [min(hi, start + i) for i in range(n)]
    elif shape == 3:
        out = [r.choice(some)] * n
    elif shape == 4:
        out = [r.randint(middle, hi) for _ in range(n)]
    else:
        out = [r.randint(lo, max(lo, middle - 1)) for _ in range(n)]
    share = r.choice([0, 0, 0.1, 0.9])
    return [None if r.random() < share else x for x in out]


def run(command, sql):
    done = subprocess.run(command, input=sql, capture_output=True, text=True, timeout=120)
    if done.returncode != 0:
        raise RuntimeError((done.stderr or done.stdout).strip()[:300])
    return done.stdout.splitlines()


def times(r, folder, k, ours, duck):
    """What differs between the files that both engines write of the same random times, and their directories."""
    rows = []
    for i in range(r.choice([1, 500, 9000])):
        at = r.choice([0, 1, 86_399_999_999, 86_400_000_000, r.randrange(86_400_000_000)])
        ahead = r.choice([0, 0, 57_599, -57_599, 19_800, r.randint(-57_599, 57_599)])
        text = "%02d:%02d:%02d.%06d" % (at // 3_600_000_000, at // 60_000_000 % 60, at // 1_000_000 % 60, at % 1_000_000)
        zone = "%s%02d:%02d:%02d" % ("-" if ahead < 0 else "+", abs(ahead) // 3600, abs(ahead) // 60 % 60, abs(ahead) % 60)
        rows.append(f"{i},{text}{zone},{text}{'000' if at == 86_400_000_000 else '%03d' % r.randrange(1000)}" if r.random() < 0.9 else f"{i},,")
    text = os.path.join(folder, f"{k}times.csv")
    with open(text, "w") as f:
        f.write("i,z,n\n" + "\n".join(rows) + "\n")
    query = f"SELECT i, z::TIMETZ AS z, n::TIME_NS AS n, [z, NULL] AS l, {{'n': n, 'z': [z]}} AS s, MAP {{i: z}} AS m FROM (SELECT i, z::TIMETZ AS z, n::TIME_NS AS n FROM read_csv('{text}', all_varchar = true))"
    said = []
    for how, end in (("FORMAT parquet", ".parquet"), ("FORMAT parquet, PARTITION_BY (part, half)", "")):
        got = []
        for name, command in (("ours", ours), ("theirs", duck)):
            to = os.path.join(folder, f"{k}{name}{end}")
            few = query if end else f"SELECT *, z AS part, n AS half FROM ({query}) WHERE i::INTEGER < 40"
            run(command, f"COPY ({few}) TO '{to}' ({how})")
            files = to if end else f"{to}/**/*.parquet"
            got.append((f"read_parquet('{files}', hive_partitioning = false)", [] if end else sorted(d[len(to):] for d, _, _ in os.walk(to))))
        (a, mine), (b, theirs) = got
        if mine != theirs:
            said.append(f"other directories: {[d for d in mine if d not in theirs][:3]} for {[d for d in theirs if d not in mine][:3]}")
        checks = f"SELECT column_name AS head, column_type FROM (DESCRIBE FROM %s); SELECT count(*) AS head FROM (FROM {a} EXCEPT ALL FROM {b}); SELECT count(*) AS head, count(*) FILTER (z > '12:00:00+00'), count(*) FILTER (n < '12:00:00'), max(n) FROM %s"
        for command in (ours, duck):
            left, right = ([x for x in run(command, checks % (x, x)) if not x.startswith(("head", "time_us="))] for x in (a, b))
            if left != right or left[-2] != "0":
                said.append(f"{how}, read by {command[0]}: {left} should be {right}")
    return said


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("binary")
    p.add_argument("--duckdb", default="duckdb")
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--files", type=int, default=40)
    o = p.parse_args()
    r = random.Random(o.seed)
    duck = [o.duckdb, "-no-init", "-csv", "-noheader", "-nullvalue", "NULL"]
    same, wrong = 0, 0
    with tempfile.TemporaryDirectory() as folder:
        for k in range(o.files):
            n = r.choice([1, 7, 1000, 20000])
            text, source, copy = (os.path.join(folder, f"{k}{x}") for x in ("t.csv", "s.parquet", "c.parquet"))
            columns = {t: numbers(r, *TYPES[t], n) for t in TYPES}
            with open(text, "w") as f:
                f.write(",".join(TYPES) + "\n")
                for row in zip(*columns.values()):
                    f.write(",".join("" if x is None else str(x) for x in row) + "\n")
            nested = ", ".join(
                f"CASE WHEN {t} % 3 = 0 THEN [] ELSE [{t}, NULL, {t}] END AS l_{t}, {{'a': {t}, 'b': [{t}]}} AS s_{t}, MAP {{coalesce({t}, 0::{t}): {t}}} AS m_{t}"
                for t in TYPES
            )
            kinds = "{" + ", ".join(f"'{t}': '{t}'" for t in TYPES) + "}"
            for what in times(r, folder, k, [o.binary, "--file", "/dev/stdin"], duck):
                wrong += 1
                print(f"seed {o.seed}, file {k}, times: {what}"[:600])
            run(duck, f"COPY (SELECT *, {nested} FROM read_csv('{text}', columns = {kinds}, header = true)) TO '{source}' (FORMAT parquet)")
            picked = "*"
            if r.random() < 0.5:
                picked = f"* REPLACE ({', '.join(f'({t}::VARCHAR)::{t} AS {t}' for t in TYPES)})"
            options = ["FORMAT parquet", f"COMPRESSION {r.choice(['zstd', 'snappy', 'uncompressed', 'gzip'])}"]
            if r.random() < 0.5:
                options.append(f"ROW_GROUP_SIZE {r.choice([2048, 5000])}")
            order = r.choice(["", f" ORDER BY {r.choice(list(TYPES))}"])
            run([o.binary, "--file", "/dev/stdin"], f"COPY (SELECT {picked} FROM '{source}'{order}) TO '{copy}' ({', '.join(options)})")
            name = f"seed {o.seed}, file {k}, {n} rows, {', '.join(options)}{order}"
            checks = ["SELECT column_name AS head, column_type FROM (DESCRIBE FROM '%s')"]
            checks.append(f"SELECT count(*) AS head FROM (FROM '%s' EXCEPT ALL FROM '{source}')")
            counted = ["count(*) AS head"]
            for t, (lo, hi) in TYPES.items():
                middle = (lo + hi + 1) // 2
                some = [lo, middle - 1, middle, hi] + [x for x in r.sample(columns[t], min(3, n)) if x is not None]
                for x in some:
                    counted.append(f"count(*) FILTER ({t} {r.choice(['=', '<', '<=', '>', '>=', '<>'])} ({x})::{t})")
                    checks.append(f"SELECT count(*) AS head, min({t}), max({t}) FROM '%s' WHERE {t} {r.choice(['=', '=', '<', '>='])} ({x})::{t}")
            checks.append(f"SELECT {', '.join(counted)} FROM '%s'")
            right = run(duck, ";\n".join(q % source if "%s" in q else q for q in checks))
            theirs = run(duck, ";\n".join(q % copy for q in checks))
            ours = [x for x in run([o.binary, "--file", "/dev/stdin"], ";\n".join(q % copy for q in checks)) if not x.startswith("time_us=")]
            # iceblood says the names of the columns, a line for each query.
            ours = [x for x in ours if not x.startswith("head")]
            for who, got in (("DuckDB", theirs), ("iceblood", ours)):
                if got == right:
                    same += len(checks)
                    continue
                wrong += 1
                print(f"{name}: {who} reads other rows")
                print("\n".join(f"  {a}   should be   {b}" for a, b in zip(got, right) if a != b)[:600])
    print(f"{o.files} files, {same} queries with the same rows, {wrong} differences")
    sys.exit(1 if wrong else 0)


if __name__ == "__main__":
    main()
