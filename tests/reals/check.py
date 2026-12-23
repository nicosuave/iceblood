"""Random expressions over doubles, answered by iceblood and by DuckDB. See README.md."""
import csv
import io
import math
import random
import subprocess
import sys

import duckdb

VALUES = ["'nan'", "'inf'", "'-inf'", "0.0", "-0.0", "1.5", "5.0", "-2.0", "null"]
WIDTH = 40


def number(r, deep=True):
    # Calls aren't put inside each other: iceblood writes their arguments out twice, so such a query doubles.
    k = r.randrange(6) if deep else 0
    if k < 4:
        return r.choice("xyz")
    a, b = number(r, False), number(r, False)
    return f"greatest({a}, {b})" if k == 4 else f"nullif({a}, {b})"


def question(r):
    a, b, c = number(r), number(r), number(r)
    op = r.choice(["=", "<>", "<", "<=", ">", ">=", "is distinct from", "is not distinct from"])
    return r.choice([
        f"{a} {op} {b}",
        f"{a} between {b} and {c}",
        f"{a} in ({b}, {c})",
        f"{a} not in ({b}, {c})",
        f"case {a} when {b} then 1 when {c} then 2 else 3 end",
        f"least({a}, {b}, {c}) {op} {c}",
        f"list_contains([{a}, {b}], {c})",
        f"[{a}, {b}] {op} [{b}, {c}]",
        f"map {{coalesce({a}, 77.0): 1}}[coalesce({b}, 77.0)]",
        f"not ({a} {op} {b} and {b} {op} {c})",
    ])


def cell(v):
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return str(v).lower()
    return "nan" if isinstance(v, float) and math.isnan(v) else str(v)


def ask(program, sql):
    p = subprocess.run([program, "--warehouse", "/tmp", sql], capture_output=True, timeout=60)
    if p.returncode:
        return p.stderr.decode().strip()
    return [row for row in csv.reader(io.StringIO(p.stdout.decode(), newline=""))][1:]


def main():
    program, seed = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 1
    rounds = int(sys.argv[3]) if len(sys.argv) > 3 else 60
    r, db, wrong, asked = random.Random(seed), duckdb.connect(), 0, 0
    for _ in range(rounds):
        row = [r.choice(VALUES) + "::double" for _ in range(3)]
        items = [question(r) for _ in range(WIDTH)]
        constants = f"(select {row[0]} x, {row[1]} y, {row[2]} z)"
        columns = f"(values ({', '.join(row)})) t(x, y, z)"
        for source in (constants, columns):
            sql = f"select {', '.join(f'{q} as c{i}' for i, q in enumerate(items))} from {source}"
            theirs = [cell(v) for v in db.sql(sql).fetchall()[0]]
            ours = ask(program, sql)
            asked += WIDTH
            if isinstance(ours, str):
                wrong += 1
                print(f"{ours}\n  {sql}")
                continue
            for q, a, b in zip(items, ours[0], theirs):
                if a != b:
                    wrong += 1
                    print(f"{q} over {source}: {a}, DuckDB {b}")
    for text in ["a\rb", "a\nb", "a\r\nb", 'a"b', "a,b"]:
        asked += 1
        got = ask(program, "select '" + text + "' as x, 1 as y")
        if got != [[text, "1"]]:
            wrong += 1
            print(f"CSV of {text!r} reads as {got}")
    print(f"{asked} questions, {wrong} differences")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
