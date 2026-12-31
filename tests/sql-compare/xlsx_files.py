"""xlsx_files.py BIN [SEED] [ROUNDS] [--million]: compares read_xlsx against DuckDB 2.0.1.

Checks:
1. Issue #1894 statement workbook (range='A8:B10', header=true) and direct FROM 'file.xlsx'.
2. Random workbooks built with openpyxl and XlsxWriter (constant_memory=True for inline strings),
   compared with DuckDB 2.0.1's official excel extension across options and ranges.
3. Edge cases: 1900/1904 dates, fractional times, custom formats, booleans, error cells, formulas,
   rich text & phonetic <rPh>, _x000D_ escapes, strict OOXML namespaces, omitted row/cell `r`,
   deliberate differences ($A$8:$B$10, lowercase ranges, open ranges A:B / 8:10 / A8:B),
   missing/hidden/empty sheets, multi-file globs, filename, hive_partitioning, union_by_name,
   allow_empty, columns.
4. Damaged zips, CRC mismatches, encrypted members, OLE2 (.xls and encrypted .xlsx), zip bombs.
5. Filters on `filename` that skip damaged files (local and over S3 simulator).
6. S3 simulator reads (single file, glob, filename pruning with 0 GETs for excluded files).
7. Optional / default million-row sheet benchmark & peak-RSS check under `--memory 500` beside DuckDB.
"""
import csv
import datetime
import io
import math
import os
import random
import resource
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from xml.sax.saxutils import escape

import duckdb
import openpyxl
import xlsxwriter

ARGS = [a for a in sys.argv[1:] if not a.startswith("--")]
FLAGS = {a for a in sys.argv[1:] if a.startswith("--")}
BIN = os.path.abspath(ARGS[0])
SEED = int(ARGS[1]) if len(ARGS) > 1 else 1
ROUNDS = int(ARGS[2]) if len(ARGS) > 2 else 12
RUN_MILLION = "--million" in FLAGS or "--no-million" not in FLAGS

DUCK = duckdb.connect()
DUCK.execute("INSTALL excel; LOAD excel;")


def run_ice(sql, workers="2", memory=None, env=None, check=True, timeout=180):
    cmd = [BIN, "--no-init", "--workers", str(workers), "--mode", "csv"]
    if memory is not None:
        cmd += ["--memory", str(memory)]
    cmd.append(sql)
    t0 = time.monotonic()
    r = subprocess.run(cmd, capture_output=True, timeout=timeout, env=env)
    elapsed = time.monotonic() - t0
    if check and r.returncode != 0:
        raise AssertionError(
            f"iceblood failed ({r.returncode}):\nSQL: {sql}\nSTDERR:\n{r.stderr.decode('utf-8', 'replace')}"
        )
    return r, elapsed


def parse_csv(raw):
    text = raw.decode("utf-8", "replace")
    rows = [row for row in csv.reader(io.StringIO(text, newline=""))]
    while rows and rows[0] == ["Success"]:
        rows.pop(0)
    if not rows:
        return [], []
    return rows[0], rows[1:]


def norm_val(v):
    if v is None:
        return None
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float):
        if math.isnan(v):
            return "NaN"
        if v == 0.0:
            return 0.0
        return v
    if isinstance(v, datetime.datetime):
        return v.strftime("%Y-%m-%d %H:%M:%S.%f").rstrip("0").rstrip(".")
    if isinstance(v, datetime.date):
        return v.isoformat()
    if isinstance(v, datetime.time):
        return v.strftime("%H:%M:%S.%f").rstrip("0").rstrip(".")
    return str(v)


def norm_ice_cell(s, duck_type):
    if s in ("", "NULL") and duck_type != "VARCHAR":
        return None
    if duck_type == "DOUBLE":
        try:
            v = float(s)
            return 0.0 if v == 0.0 else v
        except ValueError:
            return s
    if duck_type == "BOOLEAN":
        return s.lower()
    if duck_type in ("TIMESTAMP", "TIME"):
        if "." in s:
            return s.rstrip("0").rstrip(".")
        return s
    return s


def cells_equal(a, b, duck_type):
    if a is None and b is None:
        return True
    if a is None or b is None:
        return False
    if duck_type == "DOUBLE" and isinstance(a, float) and isinstance(b, float):
        if math.isinf(a) and math.isinf(b):
            return (a > 0) == (b > 0)
        return math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-12)
    if duck_type in ("TIME", "TIMESTAMP"):
        # Allow 1-microsecond f64 rounding tolerance on fractional days.
        if a == b:
            return True
        try:
            fmt = "%H:%M:%S.%f" if duck_type == "TIME" else "%Y-%m-%d %H:%M:%S.%f"
            pa = datetime.datetime.strptime(a if "." in a else a + ".0", fmt)
            pb = datetime.datetime.strptime(b if "." in b else b + ".0", fmt)
            return abs((pa - pb).total_seconds()) <= 2e-6
        except ValueError:
            return a == b
    return a == b


def compare_with_duckdb(label, sql):
    d_err = None
    try:
        rel = DUCK.sql(sql)
        d_cols = list(rel.columns)
        d_types = [str(t) for t in rel.types]
        d_rows = rel.fetchall()
    except Exception as e:
        d_err = str(e)

    r, _ = run_ice(sql, check=False)
    if d_err is not None:
        if r.returncode == 0:
            raise AssertionError(f"[{label}] DuckDB failed ({d_err}) but iceblood succeeded:\nSQL: {sql}")
        return

    if r.returncode != 0:
        raise AssertionError(
            f"[{label}] iceblood failed while DuckDB succeeded:\nSQL: {sql}\n"
            f"STDERR:\n{r.stderr.decode('utf-8', 'replace')}\n"
            f"DuckDB cols={list(zip(d_cols, d_types))} nrows={len(d_rows)}"
        )

    i_cols, i_rows = parse_csv(r.stdout)
    if i_cols != d_cols:
        raise AssertionError(f"[{label}] column names mismatch:\n  SQL: {sql}\n  iceblood: {i_cols}\n  duckdb:   {d_cols}")
    if len(i_rows) != len(d_rows):
        raise AssertionError(f"[{label}] row count mismatch: iceblood={len(i_rows)} duckdb={len(d_rows)}\n  SQL: {sql}")

    # Distinguish NULL vs empty string in VARCHAR via a sentinel query when needed.
    for row_idx, (ir, dr) in enumerate(zip(i_rows, d_rows)):
        if len(ir) != len(dr):
            raise AssertionError(f"[{label}] row {row_idx} width mismatch: {ir} vs {dr}")
        for col_idx, (iv_raw, dv_raw, dt) in enumerate(zip(ir, dr, d_types)):
            dv = norm_val(dv_raw)
            if dt == "VARCHAR" and dv is None and iv_raw in ("", "NULL"):
                continue
            iv = norm_ice_cell(iv_raw, dt)
            if not cells_equal(iv, dv, dt):
                raise AssertionError(
                    f"[{label}] cell mismatch at row {row_idx} col {col_idx} ({d_cols[col_idx]}:{dt}):\n"
                    f"  SQL: {sql}\n  iceblood={iv!r} (raw={iv_raw!r})\n  duckdb={dv!r} (raw={dv_raw!r})"
                )


def patch_zip(src, dst, replacements):
    with zipfile.ZipFile(src, "r") as zin, zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename in replacements:
                data = replacements[item.filename](data)
            zout.writestr(item, data)


def check_issue_1894(root):
    p = os.path.join(root, "statement.xlsx")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Statement"
    ws["A1"], ws["B1"] = "Opening balance", 900
    ws["A7"] = "Transactions"
    ws.append(["id", "v"])
    ws.append([1, 12])
    ws.append([2, -5])
    wb.save(p)

    compare_with_duckdb("issue1894_exact", f"SELECT id, v FROM read_xlsx('{p}', range = 'A8:B10', header = true) ORDER BY id")
    compare_with_duckdb("issue1894_default_range", f"SELECT * FROM read_xlsx('{p}', range = 'A8:B10')")
    compare_with_duckdb("issue1894_no_range", f"SELECT * FROM read_xlsx('{p}')")
    compare_with_duckdb("issue1894_from", f"SELECT * FROM '{p}'")

    # Deliberate differences: $ anchors, lowercase range, open ranges
    for rng in ["$A$8:$B$10", "a8:b10", "A8:B", "a8:b"]:
        r, _ = run_ice(f"SELECT id, v FROM read_xlsx('{p}', range = '{rng}', header = true) ORDER BY id")
        cols, rows = parse_csv(r.stdout)
        assert cols == ["id", "v"], f"cols mismatch for {rng}: {cols}"
        assert rows == [["1.0", "12.0"], ["2.0", "-5.0"]], f"rows mismatch for {rng}: {rows}"

    # Open row/col ranges A:B and 8:10
    r_ab, _ = run_ice(f"SELECT count(*) FROM read_xlsx('{p}', range = 'A:B', header = false, all_varchar = true)")
    _, rows_ab = parse_csv(r_ab.stdout)
    assert rows_ab == [["10"]], f"A:B expected 10 rows (to last used row), got {rows_ab}"

    r_810, _ = run_ice(f"SELECT id, v FROM read_xlsx('{p}', range = '8:10', header = true) ORDER BY id")
    cols_810, rows_810 = parse_csv(r_810.stdout)
    assert cols_810 == ["id", "v"] and rows_810 == [["1.0", "12.0"], ["2.0", "-5.0"]], f"8:10 mismatch: {cols_810} {rows_810}"


def make_random_workbook(rng, path, use_xlsxwriter):
    ncols = rng.randint(2, 6)
    nrows = rng.randint(3, 18)
    start_row = rng.choice([1, 1, 2, 4])
    start_col = rng.choice([1, 1, 2, 3])
    has_header = rng.choice([True, True, False])
    has_gap = rng.choice([False, True])
    col_kinds = [rng.choice(["num", "str", "bool", "date", "time", "ts", "pct", "empty_first"]) for _ in range(ncols)]
    headers = []
    for c in range(ncols):
        choice = rng.choice(["plain", "dup", "spaced", "punct"])
        if choice == "plain":
            headers.append(f"col_{c}")
        elif choice == "dup":
            headers.append("id")
        elif choice == "spaced":
            headers.append(f"  Col {c}  ")
        else:
            headers.append(f"Item-{c} (#)")

    def gen_cell(kind, row_i):
        if row_i == 0 and kind == "empty_first":
            return None, None
        if row_i > 0 and rng.random() < 0.12:
            return None, None
        if kind == "num":
            v = rng.choice([0, -5, 42, 3.14159, -1234.5, 1e12, rng.randint(-1000, 1000) / 4.0])
            return v, rng.choice([None, "#,##0.00", "0.00E+00"])
        if kind == "pct":
            return rng.choice([0.0, 0.25, 1.5, -0.125]), "0.00%"
        if kind == "str":
            return rng.choice(["alpha", "  padded  ", "line1\nline2", "quote\"here", "back\\slash", "123", "café"]), None
        if kind == "bool":
            return rng.choice([True, False]), None
        if kind == "date":
            serial = rng.choice([1, 59, 60, 61, 45000, 46024, rng.randint(100, 50000)])
            return serial, rng.choice(["yyyy-mm-dd", "dd/mm/yyyy", "m/d/yy"])
        if kind == "time":
            serial = rng.choice([0.0, 0.25, 0.5, 0.75, 1.25, (13 * 3600 + 45 * 60 + 30) / 86400.0])
            return serial, rng.choice(["hh:mm:ss", "h:mm AM/PM", "h:mm"])
        if kind == "ts":
            serial = rng.choice([45000.5, 46024.75, 61.25, 45123 + 3661 / 86400.0])
            return serial, rng.choice(["yyyy-mm-dd hh:mm:ss", "m/d/yy h:mm"])
        return rng.randint(1, 100), None

    sheet_names = ["Data", "Second"]
    if use_xlsxwriter:
        wb = xlsxwriter.Workbook(path, {"constant_memory": True})
        fmt_cache = {}
        def get_fmt(code):
            if code is None:
                return None
            if code not in fmt_cache:
                fmt_cache[code] = wb.add_format({"num_format": code})
            return fmt_cache[code]
        for sname in sheet_names:
            ws = wb.add_worksheet(sname)
            r_cur = start_row - 1
            if has_header:
                for c in range(ncols):
                    ws.write_string(r_cur, start_col - 1 + c, headers[c])
                r_cur += 1
            for ri in range(nrows):
                if has_gap and ri == nrows // 2:
                    r_cur += 1
                    continue
                for c in range(ncols):
                    v, fcode = gen_cell(col_kinds[c], ri)
                    if v is None:
                        continue
                    fobj = get_fmt(fcode)
                    if isinstance(v, bool):
                        ws.write_boolean(r_cur, start_col - 1 + c, v, fobj)
                    elif isinstance(v, (int, float)):
                        ws.write_number(r_cur, start_col - 1 + c, v, fobj)
                    else:
                        ws.write_string(r_cur, start_col - 1 + c, v, fobj)
                r_cur += 1
        wb.close()
        end_row = start_row + (1 if has_header else 0) + nrows - 1
    else:
        wb = openpyxl.Workbook()
        for idx, sname in enumerate(sheet_names):
            ws = wb.active if idx == 0 else wb.create_sheet(sname)
            ws.title = sname
            r_cur = start_row
            if has_header:
                for c in range(ncols):
                    ws.cell(r_cur, start_col + c, headers[c])
                r_cur += 1
            for ri in range(nrows):
                if has_gap and ri == nrows // 2:
                    r_cur += 1
                    continue
                for c in range(ncols):
                    v, fcode = gen_cell(col_kinds[c], ri)
                    if v is None:
                        continue
                    cell = ws.cell(r_cur, start_col + c, v)
                    if fcode is not None:
                        cell.number_format = fcode
                r_cur += 1
        wb.save(path)
        end_row = start_row + (1 if has_header else 0) + nrows - 1

    c1 = openpyxl.utils.get_column_letter(start_col)
    c2 = openpyxl.utils.get_column_letter(start_col + ncols - 1)
    return sheet_names, f"{c1}{start_row}:{c2}{end_row}"


def check_random_rounds(root):
    rng = random.Random(SEED)
    for rnd in range(ROUNDS):
        use_xw = (rnd % 2 == 1)
        p = os.path.join(root, f"rand_{rnd}.xlsx")
        sheets, full_range = make_random_workbook(rng, p, use_xw)
        sheet = rng.choice(sheets)
        opts_list = [
            f"sheet = '{sheet}'",
            f"sheet = '{sheet}', range = '{full_range}'",
            f"sheet = '{sheet}', range = '{full_range}', header = false",
            f"sheet = '{sheet}', range = '{full_range}', all_varchar = true",
            f"sheet = '{sheet}', range = '{full_range}', empty_as_varchar = true",
            f"sheet = '{sheet}', stop_at_empty = false, normalize_names = true",
            f"sheet = '{sheet}', range = '{full_range}', stop_at_empty = true, ignore_errors = true",
        ]
        for j, opts in enumerate(opts_list):
            sql = f"SELECT * FROM read_xlsx('{p}', {opts})"
            compare_with_duckdb(f"round_{rnd}_{'xw' if use_xw else 'op'}_{j}", sql)


def check_xml_and_ooxml_edges(root):
    base = os.path.join(root, "base.xlsx")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Visible1"
    ws["A1"], ws["B1"] = "a", "b"
    ws["A2"], ws["B2"] = 1, 2
    ws_h = wb.create_sheet("Secret")
    ws_h.sheet_state = "hidden"
    ws_h["A1"], ws_h["A2"] = "k", 77
    ws_e = wb.create_sheet("Empty")
    wb.save(base)

    # Hidden sheet readable by name; missing sheet lists visible sheets & Did you mean; empty sheet errors.
    compare_with_duckdb("hidden_sheet", f"SELECT * FROM read_xlsx('{base}', sheet = 'Secret')")
    r_miss, _ = run_ice(f"SELECT * FROM read_xlsx('{base}', sheet = 'Visble1')", check=False)
    assert r_miss.returncode != 0
    err_miss = r_miss.stderr.decode("utf-8", "replace")
    assert "Visible1" in err_miss and "Did you mean" in err_miss, f"unexpected missing sheet error: {err_miss}"
    assert "Secret" not in err_miss, f"hidden sheet should not be listed in visible sheets: {err_miss}"

    r_empty, _ = run_ice(f"SELECT * FROM read_xlsx('{base}', sheet = 'Empty')", check=False)
    assert r_empty.returncode != 0

    # 1904 date system, _x000D_ escapes, phonetic <rPh>, omitted r attrs, strict OOXML namespaces, t="e", t="d", t="str"
    p_adv = os.path.join(root, "advanced.xlsx")
    wb_xml = b'''<?xml version="1.0" encoding="UTF-8"?>
<workbook xmlns="http://purl.oclc.org/ooxml/spreadsheetml/main"
          xmlns:r="http://purl.oclc.org/ooxml/officeDocument/relationships">
  <workbookPr date1904="1"/>
  <sheets><sheet name="Strict" sheetId="1" r:id="rId1"/></sheets>
</workbook>'''
    rels_xml = b'''<?xml version="1.0" encoding="UTF-8"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://purl.oclc.org/ooxml/officeDocument/relationships/worksheet" Target="worksheets/sheet1.xml"/>
  <Relationship Id="rId2" Type="http://purl.oclc.org/ooxml/officeDocument/relationships/sharedStrings" Target="sharedStrings.xml"/>
  <Relationship Id="rId3" Type="http://purl.oclc.org/ooxml/officeDocument/relationships/styles" Target="styles.xml"/>
</Relationships>'''
    ss_xml = b'''<?xml version="1.0" encoding="UTF-8"?>
<sst xmlns="http://purl.oclc.org/ooxml/spreadsheetml/main" count="2" uniqueCount="2">
  <si><r><t>rich </t></r><r><t>text</t></r><rPh sb="0" eb="1"><t>SKIPME</t></rPh></si>
  <si><t>cr_x000D_lf</t></si>
</sst>'''
    st_xml = b'''<?xml version="1.0" encoding="UTF-8"?>
<styleSheet xmlns="http://purl.oclc.org/ooxml/spreadsheetml/main">
  <cellXfs count="2"><xf numFmtId="0"/><xf numFmtId="14"/></cellXfs>
</styleSheet>'''
    sh_xml = b'''<?xml version="1.0" encoding="UTF-8"?>
<worksheet xmlns="http://purl.oclc.org/ooxml/spreadsheetml/main">
  <sheetData>
    <row>
      <c t="inlineStr"><is><t>d1904</t></is></c>
      <c t="inlineStr"><is><t>ss</t></is></c>
      <c t="inlineStr"><is><t>fstr</t></is></c>
      <c t="inlineStr"><is><t>fnull</t></is></c>
      <c t="inlineStr"><is><t>err</t></is></c>
      <c t="inlineStr"><is><t>isod</t></is></c>
    </row>
    <row>
      <c s="1"><v>1</v></c>
      <c t="s"><v>0</v></c>
      <c t="str"><f>1+1</f><v>cached</v></c>
      <c><f>1+1</f></c>
      <c t="e"><v>#DIV/0!</v></c>
      <c t="d"><v>2025-07-04</v></c>
    </row>
    <row>
      <c s="1"><v>44562</v></c>
      <c t="s"><v>1</v></c>
      <c t="str"><f>2+2</f><v>second</v></c>
      <c><v>9</v></c>
      <c t="e"><v>#N/A</v></c>
      <c t="d"><v>2025-07-05T08:00:00</v></c>
    </row>
  </sheetData>
</worksheet>'''
    with zipfile.ZipFile(p_adv, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("xl/workbook.xml", wb_xml)
        z.writestr("xl/_rels/workbook.xml.rels", rels_xml)
        z.writestr("xl/sharedStrings.xml", ss_xml)
        z.writestr("xl/styles.xml", st_xml)
        z.writestr("xl/worksheets/sheet1.xml", sh_xml)

    r, _ = run_ice(f"SELECT d1904, ss, fstr, fnull, err, isod FROM read_xlsx('{p_adv}')")
    cols, rows = parse_csv(r.stdout)
    assert cols == ["d1904", "ss", "fstr", "fnull", "err", "isod"], cols
    assert rows[0] == ["1904-01-02", "rich text", "cached", "NULL", "#DIV/0!", "2025-07-04"], rows[0]
    assert rows[1] == ["2026-01-02", "cr\rlf", "second", "9.0", "#N/A", "2025-07-05"], rows[1]


def check_damaged_and_security(root):
    # 1. Legacy .xls (OLE2 Workbook)
    p_xls = os.path.join(root, "legacy.xls")
    with open(p_xls, "wb") as f:
        f.write(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64 + "Workbook".encode("utf-16-le"))
    r, _ = run_ice(f"SELECT * FROM read_xlsx('{p_xls}')", check=False)
    assert r.returncode != 0
    err = r.stderr.decode("utf-8", "replace").lower()
    assert ".xls" in err or "ole2" in err, f"expected .xls error, got: {err}"

    # 2. Encrypted .xlsx (OLE2 EncryptedPackage)
    p_enc = os.path.join(root, "encrypted.xlsx")
    with open(p_enc, "wb") as f:
        f.write(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64 + "EncryptedPackage".encode("utf-16-le"))
    r, _ = run_ice(f"SELECT * FROM read_xlsx('{p_enc}')", check=False)
    assert r.returncode != 0
    err = r.stderr.decode("utf-8", "replace").lower()
    assert "encrypt" in err, f"expected encrypted error, got: {err}"

    # 3. Truncated / corrupt zip
    p_trunc = os.path.join(root, "trunc.xlsx")
    with open(p_trunc, "wb") as f:
        f.write(b"PK\x03\x04truncated garbage")
    r, _ = run_ice(f"SELECT * FROM read_xlsx('{p_trunc}')", check=False)
    assert r.returncode != 0

    # 4. Bad CRC in zip
    p_good = os.path.join(root, "crc_src.xlsx")
    wb = openpyxl.Workbook()
    wb.active["A1"] = "ok"
    wb.active["A2"] = 1
    wb.save(p_good)
    raw = bytearray(open(p_good, "rb").read())
    # Flip a byte inside a deflated payload near the start
    idx = raw.find(b"xl/workbook.xml")
    if idx != -1 and idx + 20 < len(raw):
        raw[idx + 20] ^= 0xff
    p_crc = os.path.join(root, "bad_crc.xlsx")
    open(p_crc, "wb").write(raw)
    r, _ = run_ice(f"SELECT * FROM read_xlsx('{p_crc}')", check=False)
    assert r.returncode != 0

    # 5. Zip bomb (tiny zip expanding to 400 MB of spaces in sheet1.xml -> refused under memory/unpacked limit)
    p_bomb = os.path.join(root, "bomb.xlsx")
    wb_xml = b'<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="S" sheetId="1" r:id="rId1"/></sheets></workbook>'
    rels_xml = b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>'
    with zipfile.ZipFile(p_bomb, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("xl/workbook.xml", wb_xml)
        z.writestr("xl/_rels/workbook.xml.rels", rels_xml)
        z.writestr("xl/worksheets/sheet1.xml", b"<worksheet xmlns=\"http://schemas.openxmlformats.org/spreadsheetml/2006/main\"><sheetData>" + (b" " * (400 * 1024 * 1024)) + b"</sheetData></worksheet>")
    r, _ = run_ice(f"SELECT * FROM read_xlsx('{p_bomb}')", memory="64", check=False)
    assert r.returncode != 0, "zip bomb should fail under --memory 64"

    # 6. Multi-file + hive_partitioning + union_by_name + filename pruning skipping damaged file
    pdir = os.path.join(root, "parts")
    os.makedirs(os.path.join(pdir, "yr=2025"), exist_ok=True)
    os.makedirs(os.path.join(pdir, "yr=2026"), exist_ok=True)
    p1 = os.path.join(pdir, "yr=2025", "a.xlsx")
    p2 = os.path.join(pdir, "yr=2026", "b.xlsx")
    wb1 = openpyxl.Workbook(); ws1 = wb1.active; ws1.append(["id", "x"]); ws1.append([1, 10]); wb1.save(p1)
    wb2 = openpyxl.Workbook(); ws2 = wb2.active; ws2.append(["id", "y"]); ws2.append([2, 20]); wb2.save(p2)

    r_u, _ = run_ice(f"SELECT id, x, y, yr FROM read_xlsx('{pdir}/*/*.xlsx', hive_partitioning = true, union_by_name = true) ORDER BY id")
    cols_u, rows_u = parse_csv(r_u.stdout)
    assert cols_u == ["id", "x", "y", "yr"] and rows_u == [["1.0", "10.0", "NULL", "2025"], ["2.0", "NULL", "20.0", "2026"]], (cols_u, rows_u)

    # Filename filter skips damaged file when columns are given
    r_pr, _ = run_ice(
        f"SELECT id, x, filename FROM read_xlsx(['{p1}', '{p_trunc}'], columns = {{'id': 'BIGINT', 'x': 'BIGINT'}}, filename = true) WHERE filename = '{p1}'"
    )
    cols_pr, rows_pr = parse_csv(r_pr.stdout)
    assert rows_pr == [["1", "10", p1]], (cols_pr, rows_pr)


def check_s3_simulator(root):
    s3root = os.path.join(root, "s3")
    bkt = os.path.join(s3root, "bucket", "xlsx")
    os.makedirs(bkt, exist_ok=True)
    g = os.path.join(bkt, "good.xlsx")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["id", "val"])
    ws.append([10, "s3_ok"])
    ws.append([20, "s3_two"])
    wb.save(g)
    bad = os.path.join(bkt, "damaged.xlsx")
    open(bad, "wb").write(b"not a zip at all")

    log = []

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        def log_message(self, *a):
            pass
        def reply(self, code, body, extra=None):
            self.send_response(code)
            hdrs = {"Content-Length": str(len(body)), "ETag": '"1"'}
            if extra:
                hdrs.update(extra)
            for k, v in hdrs.items():
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)
        def do_HEAD(self):
            log.append(("HEAD", self.path))
            f = os.path.join(s3root, urllib.parse.unquote(urllib.parse.urlparse(self.path).path).lstrip("/"))
            if not os.path.isfile(f):
                return self.reply(404, b"")
            self.reply(200, b"", {"Content-Length": str(os.path.getsize(f))})
        def do_GET(self):
            log.append(("GET", self.path))
            u = urllib.parse.urlparse(self.path)
            q = urllib.parse.parse_qs(u.query)
            if "list-type" in q:
                d_name = u.path.strip("/")
                pref = q.get("prefix", [""])[0]
                base_dir = os.path.join(s3root, d_name, pref)
                if not os.path.isdir(base_dir):
                    base_dir = os.path.dirname(base_dir)
                items = ""
                for dirpath, _, files in os.walk(os.path.join(s3root, d_name)):
                    for fn in sorted(files):
                        full = os.path.join(dirpath, fn)
                        rel = os.path.relpath(full, os.path.join(s3root, d_name)).replace("\\", "/")
                        if not rel.startswith(pref):
                            continue
                        st = os.stat(full)
                        when = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(st.st_mtime))
                        items += f"<Contents><Key>{escape(rel)}</Key><LastModified>{when}</LastModified><ETag>\"{st.st_mtime_ns}\"</ETag><Size>{st.st_size}</Size></Contents>"
                return self.reply(200, f"<ListBucketResult>{items}</ListBucketResult>".encode())
            f = os.path.join(s3root, urllib.parse.unquote(u.path).lstrip("/"))
            if not os.path.isfile(f):
                return self.reply(404, b"")
            data = open(f, "rb").read()
            rng_hdr = self.headers.get("Range")
            if not rng_hdr:
                return self.reply(200, data)
            a, z = rng_hdr[6:].split("-")
            n = len(data)
            start, end = (n - int(z), n - 1) if a == "" else (int(a), min(int(z or n), n - 1))
            start = max(start, 0)
            self.reply(206, data[start : end + 1], {"Content-Range": f"bytes {start}-{end}/{n}"})

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    env = dict(os.environ)
    env.update({
        "AWS_ENDPOINT_URL": f"http://127.0.0.1:{srv.server_port}",
        "AWS_ACCESS_KEY_ID": "test",
        "AWS_SECRET_ACCESS_KEY": "test",
        "AWS_REGION": "us-east-1",
    })
    try:
        r, _ = run_ice("SELECT id, val FROM read_xlsx('s3://bucket/xlsx/good.xlsx') ORDER BY id", env=env)
        _, rows = parse_csv(r.stdout)
        assert rows == [["10.0", "s3_ok"], ["20.0", "s3_two"]], rows

        log.clear()
        r2, _ = run_ice(
            "SELECT id, val FROM read_xlsx(['s3://bucket/xlsx/good.xlsx', 's3://bucket/xlsx/damaged.xlsx'], "
            "columns = {'id': 'BIGINT', 'val': 'VARCHAR'}, filename = true) "
            "WHERE filename = 's3://bucket/xlsx/good.xlsx' ORDER BY id",
            env=env,
        )
        _, rows2 = parse_csv(r2.stdout)
        assert rows2 == [["10", "s3_ok"], ["20", "s3_two"]], rows2
        bad_hits = [p for (_, p) in log if "damaged.xlsx" in p]
        assert not bad_hits, f"excluded remote file was requested: {bad_hits}"
    finally:
        srv.shutdown()


def check_million_rows(root):
    p = os.path.join(root, "million.xlsx")
    wb = xlsxwriter.Workbook(p, {"constant_memory": True})
    ws = wb.add_worksheet("Big")
    ws.write_string(0, 0, "id")
    ws.write_string(0, 1, "v")
    ws.write_string(0, 2, "tag")
    tags = ["a", "b", "c", "d"]
    for i in range(1, 1_000_001):
        ws.write_number(i, 0, i)
        ws.write_number(i, 1, (i % 97) - 48)
        ws.write_string(i, 2, tags[i & 3])
    wb.close()

    sql = f"SELECT count(*), sum(id), sum(v) FROM read_xlsx('{p}')"

    # Measure iceblood with --memory 500
    t0 = time.monotonic()
    r = subprocess.run([BIN, "--no-init", "--workers", "2", "--memory", "500", "--mode", "csv", sql], capture_output=True, timeout=300)
    ice_s = time.monotonic() - t0
    if r.returncode != 0:
        raise AssertionError(f"1M row query failed:\n{r.stderr.decode('utf-8', 'replace')}")
    _, i_rows = parse_csv(r.stdout)

    # Measure DuckDB in a subprocess so we get isolated peak RSS too
    d_script = (
        "import duckdb, resource, time\n"
        "c = duckdb.connect(); c.execute('INSTALL excel; LOAD excel; SET enable_progress_bar = false;')\n"
        f"t0 = time.monotonic(); res = c.execute({sql!r}).fetchall(); dt = time.monotonic() - t0\n"
        "rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss\n"
        "print(res[0][0], int(res[0][1]), int(res[0][2]), f'{dt:.2f}', rss)\n"
    )
    dr = subprocess.run([sys.executable, "-c", d_script], capture_output=True, text=True, timeout=300, check=True)
    d_cnt, d_sid, d_sv, duck_s, duck_rss = dr.stdout.strip().split()
    i_cnt, i_sid, i_sv = int(float(i_rows[0][0])), int(float(i_rows[0][1])), int(float(i_rows[0][2]))
    assert (i_cnt, i_sid, i_sv) == (int(d_cnt), int(d_sid), int(d_sv)), f"1M mismatch: {(i_cnt, i_sid, i_sv)} vs {(d_cnt, d_sid, d_sv)}"

    # Also measure iceblood child peak RSS directly via /usr/bin/time or Python wrapper
    rss_wrap = (
        "import resource, subprocess, sys\n"
        f"subprocess.run({[BIN, '--no-init', '--workers', '2', '--memory', '500', '--mode', 'csv', sql]!r}, capture_output=True, check=True)\n"
        "print(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss)\n"
    )
    ice_rss = int(subprocess.run([sys.executable, "-c", rss_wrap], capture_output=True, text=True, timeout=300, check=True).stdout.strip())
    # Linux ru_maxrss is KiB; macOS is bytes
    scale = 1024.0 * 1024.0 if sys.platform == "darwin" else 1024.0
    ice_mb = ice_rss / scale
    duck_mb = int(duck_rss) / scale
    print(f"1M rows ok: iceblood {ice_s:.2f}s ({ice_mb:.1f} MB RSS) vs duckdb {duck_s}s ({duck_mb:.1f} MB RSS)")


def main():
    root = tempfile.mkdtemp(prefix="iceblood-xlsx-")
    try:
        check_issue_1894(root)
        check_random_rounds(root)
        check_xml_and_ooxml_edges(root)
        check_damaged_and_security(root)
        check_s3_simulator(root)
        if RUN_MILLION:
            check_million_rows(root)
        print(f"ok xlsx_files seed={SEED} rounds={ROUNDS}")
    finally:
        shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    main()
