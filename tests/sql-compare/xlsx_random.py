"""Random workbooks and options, read_xlsx beside DuckDB's.

    python3 tests/sql-compare/xlsx_random.py ICEBLOOD [SEED] [ROUNDS]

Names, types and values have to be the same, or both refuse the file. Then 3,000 serial numbers, whole seconds, fractions and those about a
millisecond off a second, each as a timestamp, a time and a date. Left out on purpose are the differences that docs/xlsx.md lists: dates
out of range, `nan`, `true` and `false` as text, empty cells in a first row without `range`, and `empty_as_varchar` with absent cells.
"""
import datetime
import json
import os
import random
import subprocess
import sys
import tempfile

import duckdb
import openpyxl
from openpyxl.utils import get_column_letter

FORMATS = ["General", "0.00", "#,##0", "yyyy-mm-dd", "h:mm:ss", "yyyy-mm-dd hh:mm", "0%", "[Red]0", "m/d/yy", "mm:ss", "[h]:mm", '"d"0', "@", "dd", "mmm", "hh AM/PM", "yyyy", "[mm]:ss", "0.00E+00"]
TEXTS = ["a", "x y", " pad ", "", "1", "2.5", "2024-01-02", "é😀", 'a"b\\', "a\nb", "NULL", "id", "ID", "name", "select", "61"]
HEADERS = ["id", "name", "v", "Id", " amount ", "a b", "2x", "select", "é", "type"]


def fill(r, cell):
    k = r.random()
    if k < 0.4:
        cell.value = r.choice([1, 2.5, -3, 0.1 + 0.2, 0, 45000, 45000.75, r.randint(-(10**5), 10**5)])
        if r.random() < 0.5: cell.number_format = r.choice(FORMATS)
    elif k < 0.72: cell.value = r.choice(TEXTS)
    elif k < 0.8: cell.value = r.random() < 0.5
    elif k < 0.92: cell.value = r.choice([datetime.datetime(2024, 1, 2, 3, 4, 5), datetime.date(1999, 12, 31), datetime.time(12, 30), datetime.datetime(1900, 3, 1), datetime.timedelta(hours=30)])
    elif k < 0.96: cell.value = r.choice(["#N/A", "#DIV/0!"])
    else: cell.value = "=1+1"


def workbook(r, path):
    """Writes one and returns the options to read it with."""
    wb = openpyxl.Workbook()
    ws = wb.active
    row, col = r.choice([1, 1, 2, 8]), r.choice([1, 1, 2, 27])
    high, wide = r.randint(1, 8), r.randint(1, 5)
    gaps, typed = r.random() < 0.3, r.random() < 0.6
    kinds = [r.randint(0, 3) for _ in range(wide)]
    ranged = r.random() < 0.5
    for i in range(high):
        if gaps and i and r.random() < 0.2: continue
        for j in range(wide):
            cell = ws.cell(row + i, col + j)
            if i == 0 and r.random() < 0.75: cell.value = r.choice(HEADERS)
            elif i and r.random() < 0.1: continue
            elif typed: cell.value = [r.randint(0, 99), r.choice(["p", "q", "7"]), r.random() < 0.5, datetime.datetime(2024, 1, r.randint(1, 28))][kinds[j]]
            else: fill(r, cell)
            if i == 0 and not ranged and cell.value in (None, "", "=1+1"): cell.value = "h"
    if r.random() < 0.2: wb.create_sheet("Other")["A1"] = "z"
    wb.save(path)
    options = []
    if ranged:
        top, left = max(1, row + r.randint(-1, 1)), max(1, col + r.randint(-1, 1))
        options.append(f"range = '{get_column_letter(left)}{top}:{get_column_letter(left + r.randint(0, wide))}{top + r.randint(0, high + 1)}'")
    for name, odds in [("header", 0.5), ("all_varchar", 0.2), ("ignore_errors", 0.4), ("stop_at_empty", 0.3), ("normalize_names", 0.2)]:
        if r.random() < odds: options.append(f"{name} = {r.choice(['true', 'false'])}")
    if r.random() < 0.1: options.append("sheet = 'Sheet'")
    return options


def texts(names, query):
    return "SELECT " + ", ".join(f"CAST(#{i + 1} AS VARCHAR) AS c{i}" for i in range(len(names))) + f" FROM ({query})"


def of_duckdb(con, query):
    try:
        described = con.execute("DESCRIBE " + query).fetchall()
        names = [d[0] for d in described]
        return names, [d[1] for d in described], con.execute(texts(names, query)).fetchall()
    except duckdb.Error as e:
        return str(e).split("\n")[0]


def of_iceblood(con, program, query, out):
    def run(sql):
        p = subprocess.run([program, "--no-init", "--mode", "json", sql], capture_output=True, text=True, timeout=60)
        if p.returncode: raise RuntimeError(p.stderr.strip() or f"exit code {p.returncode}")
        return p.stdout
    try:
        described = json.loads(run("DESCRIBE " + query))
        names = [d["column_name"] for d in described]
        run(f"COPY ({texts(names, query)}) TO '{out}' (FORMAT parquet)")
        return names, [d["column_type"] for d in described], con.execute(f"FROM '{out}'").fetchall()
    except RuntimeError as e:
        return str(e)


def moments(r, path):
    """Numbers whose seconds have no exact serial number, in cells of three formats."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["t", "u", "d"])
    for i in range(3000):
        off = r.choice([0, 0, r.random(), r.choice([-1, 1]) * (0.001 + r.choice([0, 1e-7, -1e-7, 1e-6, -1e-6])), r.randrange(1000) / 1000])
        serial = r.choice([0, 1, 30, 60, 45000, 45000, -3, -20000, 200000]) + (r.choice([0, 1, 86399, r.randrange(86400), r.randrange(86400)]) + off) / 86400
        for j, form in enumerate(["m/d/yy h:mm:ss", "h:mm:ss", "yyyy-mm-dd"]):
            cell = ws.cell(i + 2, j + 1, serial)
            cell.number_format = form
    wb.save(path)


def main():
    program = sys.argv[1]
    seed = int(sys.argv[2]) if len(sys.argv) > 2 else 1
    rounds = int(sys.argv[3]) if len(sys.argv) > 3 else 150
    con = duckdb.connect()
    con.execute("INSTALL excel; LOAD excel")
    same = refused = bad = 0
    with tempfile.TemporaryDirectory() as d:
        path, out = os.path.join(d, "t.xlsx"), os.path.join(d, "o.parquet")
        for k in range(seed, seed + rounds):
            options = workbook(random.Random(k), path)
            query = f"SELECT * FROM read_xlsx({', '.join([repr(path)] + options)})"
            want, got = of_duckdb(con, query), of_iceblood(con, program, query, out)
            if isinstance(want, str) and isinstance(got, str): refused += 1
            elif want == got: same += 1
            else:
                bad += 1
                print(f"FAIL seed {k}: {query}\n  DuckDB   {str(want)[:600]}\n  iceblood {str(got)[:600]}")
        moments(random.Random(seed), path)
        query = f"SELECT * FROM read_xlsx('{path}')"
        want, got = of_duckdb(con, query), of_iceblood(con, program, query, out)
        if want != got:
            bad += 1
            unlike = [(w, g) for w, g in zip(want[2], got[2]) if w != g] if not isinstance(got, str) else got
            print(f"FAIL moments of seed {seed}: {len(unlike)} rows, DuckDB beside iceblood: {unlike[:5]}")
        else: same += 1
    print(f"{same} the same, {refused} refused by both, {bad} differ")
    sys.exit(1 if bad else 0)


main()
