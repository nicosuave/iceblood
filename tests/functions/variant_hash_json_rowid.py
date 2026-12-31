#!/usr/bin/env python3
"""variant_hash_json_rowid.py BINARY [SEED] [COUNT]
Compares hash(VARIANT) and rowid of json_each/json_tree against DuckDB 2.0.1
over randomized values and queries (default: seed=1, count=200).
"""
import csv
import io
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile

import duckdb

BIN = os.path.abspath(sys.argv[1])
SEED = int(sys.argv[2]) if len(sys.argv) > 2 else 1
COUNT = int(sys.argv[3]) if len(sys.argv) > 3 else 200
R = random.Random(SEED)


def q(s):
    return "'" + s.replace("'", "''") + "'"


def rand_text():
    pool = [
        "", "a", "b", "abc", "0123456789abcdef", "a" * 30,
        "hello world", "it's", "é", "日本", "a\tb\nc", "k: v",
        "1", "null", "true", "a\"b\\c",
    ]
    if R.random() < 0.65:
        return R.choice(pool)
    alphabet = "abcxyz0123_ -/é日"
    return "".join(R.choice(alphabet) for _ in range(R.randint(0, 24)))


def rand_blob_hex():
    n = R.choice([0, 1, 2, 4, 8, 13, 20])
    bs = [R.choice([0, 1, 2, 0x7F, 0x80, 0xFE, 0xFF, R.randint(0, 255)]) for _ in range(n)]
    return "".join(f"\\x{b:02x}" for b in bs)


def rand_uuid():
    bs = [R.randint(0, 255) for _ in range(16)]
    h = "".join(f"{b:02x}" for b in bs)
    return f"{h[:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:]}"


def rand_scalar_variant_sql():
    kind = R.choice([
        "null", "bool", "i8", "i16", "i32", "i64", "u8", "u16", "u32", "u64",
        "i128", "f32", "f64", "dec4", "dec8", "dec16", "date", "time",
        "ts_s", "ts_ms", "ts", "ts_ns", "tstz", "uuid", "blob", "varchar",
    ])
    if kind == "null":
        return "NULL::VARIANT"
    if kind == "bool":
        return R.choice(["true::VARIANT", "false::VARIANT"])
    if kind == "i8":
        v = R.choice([-128, -1, 0, 1, 127, R.randint(-128, 127)])
        return f"({v})::TINYINT::VARIANT"
    if kind == "i16":
        v = R.choice([-32768, -1, 0, 1, 32767, R.randint(-32768, 32767)])
        return f"({v})::SMALLINT::VARIANT"
    if kind == "i32":
        v = R.choice([-2147483648, -1, 0, 1, 2147483647, R.randint(-10**9, 10**9)])
        return f"({v})::INTEGER::VARIANT"
    if kind == "i64":
        v = R.choice([-9223372036854775808, -1, 0, 1, 9223372036854775807, R.randint(-10**15, 10**15)])
        return f"({v})::BIGINT::VARIANT"
    if kind == "u8":
        return f"{R.choice([0, 1, 255, R.randint(0, 255)])}::UTINYINT::VARIANT"
    if kind == "u16":
        return f"{R.choice([0, 1, 65535, R.randint(0, 65535)])}::USMALLINT::VARIANT"
    if kind == "u32":
        return f"{R.choice([0, 1, 4294967295, R.randint(0, 4294967295)])}::UINTEGER::VARIANT"
    if kind == "u64":
        v = R.choice([0, 1, 2**63 - 1, 2**63, 2**64 - 1, R.randint(0, 2**64 - 1)])
        return f"{v}::UBIGINT::VARIANT"
    if kind == "i128":
        v = R.choice([
            0, 1, -1, 2**64, -2**64,
            170141183460469231731687303715884105727,
            -170141183460469231731687303715884105727,
            R.randint(-10**30, 10**30),
        ])
        return f"({v})::HUGEINT::VARIANT"
    if kind == "f32":
        v = R.choice(["0.0", "-0.0", "'nan'", "'inf'", "'-inf'", "1.5", "-2.25", "1e-20", "1e20", str(round(R.uniform(-1e4, 1e4), 3))])
        return f"({v})::FLOAT::VARIANT"
    if kind == "f64":
        v = R.choice(["0.0", "-0.0", "'nan'", "'inf'", "'-inf'", "1.5", "-2.25", "5e-324", "1.7976931348623157e308", str(R.uniform(-1e6, 1e6))])
        return f"({v})::DOUBLE::VARIANT"
    if kind == "dec4":
        s = R.randint(0, 4)
        n = R.choice([0, 100, -100, 120, -12345, R.randint(-999999, 999999)])
        neg = "-" if n < 0 else ""
        digits = str(abs(n)).zfill(s + 1)
        val = f"{neg}{digits[:-s]}.{digits[-s:]}" if s > 0 else f"{neg}{digits}"
        return f"({val})::DECIMAL(9, {s})::VARIANT"
    if kind == "dec8":
        s = R.randint(0, 6)
        n = R.choice([0, 10**s, -10**s, R.randint(-10**14, 10**14)])
        neg = "-" if n < 0 else ""
        digits = str(abs(n)).zfill(s + 1)
        val = f"{neg}{digits[:-s]}.{digits[-s:]}" if s > 0 else f"{neg}{digits}"
        return f"({val})::DECIMAL(18, {s})::VARIANT"
    if kind == "dec16":
        s = R.randint(0, 10)
        n = R.choice([0, 10**s, -10**s, R.randint(-10**28, 10**28)])
        neg = "-" if n < 0 else ""
        digits = str(abs(n)).zfill(s + 1)
        val = f"{neg}{digits[:-s]}.{digits[-s:]}" if s > 0 else f"{neg}{digits}"
        return f"({val})::DECIMAL(38, {s})::VARIANT"
    if kind == "date":
        d = R.choice([
            "1970-01-01", "1960-02-29", "2020-01-01", "1900-01-01", "2099-12-31",
            "infinity", "-infinity",
            f"{R.randint(1950, 2050):04d}-{R.randint(1, 12):02d}-{R.randint(1, 28):02d}",
        ])
        return f"DATE '{d}'::VARIANT"
    if kind == "time":
        us = R.choice([0, 1, 500000, 999999, R.randint(0, 999999)])
        return f"TIME '{R.randint(0, 23):02d}:{R.randint(0, 59):02d}:{R.randint(0, 59):02d}.{us:06d}'::VARIANT"
    if kind in ("ts_s", "ts_ms", "ts", "ts_ns", "tstz"):
        y = R.randint(1950, 2050)
        mo = R.randint(1, 12)
        da = R.randint(1, 28)
        h, mi, se = R.randint(0, 23), R.randint(0, 59), R.randint(0, 59)
        if kind == "ts_s":
            return f"TIMESTAMP_S '{y:04d}-{mo:02d}-{da:02d} {h:02d}:{mi:02d}:{se:02d}'::VARIANT"
        if kind == "ts_ms":
            return f"TIMESTAMP_MS '{y:04d}-{mo:02d}-{da:02d} {h:02d}:{mi:02d}:{se:02d}.{R.randint(0, 999):03d}'::VARIANT"
        if kind == "ts":
            if R.random() < 0.15:
                return R.choice(["TIMESTAMP 'infinity'::VARIANT", "TIMESTAMP '-infinity'::VARIANT"])
            return f"TIMESTAMP '{y:04d}-{mo:02d}-{da:02d} {h:02d}:{mi:02d}:{se:02d}.{R.randint(0, 999999):06d}'::VARIANT"
        if kind == "ts_ns":
            return f"TIMESTAMP_NS '{y:04d}-{mo:02d}-{da:02d} {h:02d}:{mi:02d}:{se:02d}.{R.randint(0, 999999999):09d}'::VARIANT"
        return f"TIMESTAMPTZ '{y:04d}-{mo:02d}-{da:02d} {h:02d}:{mi:02d}:{se:02d}.{R.randint(0, 999999):06d}+00'::VARIANT"
    if kind == "uuid":
        return f"UUID '{rand_uuid()}'::VARIANT"
    if kind == "blob":
        return f"'{rand_blob_hex()}'::BLOB::VARIANT"
    return f"{q(rand_text())}::VARIANT"


def rand_json_obj(depth=0):
    r = R.random()
    if depth < 2 and r < 0.35:
        return [rand_json_obj(depth + 1) for _ in range(R.randint(0, 4))]
    if depth < 2 and r < 0.70:
        keys = R.sample(["a", "b", "c", "z", "", "a b", "é", "k1", "k2"], R.randint(0, 4))
        return {k: rand_json_obj(depth + 1) for k in keys}
    return R.choice([
        None, True, False, 0, 1, -1, 42, R.randint(-10**12, 10**12),
        0.0, 1.5, -2.25, rand_text(),
    ])


def rand_variant_sql():
    r = R.random()
    if r < 0.65:
        return rand_scalar_variant_sql()
    if r < 0.85:
        return f"{q(json.dumps(rand_json_obj(), ensure_ascii=False))}::JSON::VARIANT"
    # Struct/list cast to VARIANT with mixed key orders and nested values
    if R.random() < 0.5:
        items = [rand_scalar_variant_sql() for _ in range(R.randint(0, 4))]
        return f"[{', '.join(items)}]::VARIANT"
    keys = R.sample(["z", "a", "m", "b", "x y", "é"], R.randint(0, 4))
    if not keys:
        return "{}::VARIANT"
    pairs = ", ".join(f"{q(k)}: {rand_scalar_variant_sql()}" for k in keys)
    return "{" + pairs + "}::VARIANT"


def run_iceblood(folder, sql):
    p = subprocess.run([BIN, "--folder", folder, sql], capture_output=True, text=True, timeout=60)
    if p.returncode != 0:
        return ("ERR", (p.stderr or p.stdout).strip())
    rows = [tuple(r) for r in csv.reader(io.StringIO(p.stdout, newline=""))][1:]
    return ("OK", rows)


def run_duckdb(con, sql):
    try:
        rel = con.sql(sql)
        n = len(rel.columns)
        cols = ", ".join(f"c{i}" for i in range(n))
        casted = ", ".join(f"c{i}::VARCHAR" for i in range(n))
        rows = [
            tuple("NULL" if v is None else str(v) for v in row)
            for row in con.sql(f"SELECT {casted} FROM ({sql}) _z({cols})").fetchall()
        ]
        return ("OK", rows)
    except Exception as e:
        return ("ERR", str(e).splitlines()[0])


def main():
    con = duckdb.connect()
    con.execute("SET timezone = 'UTC'")
    folder = tempfile.mkdtemp(prefix="iceblood-vhjr-")
    try:
        _run_checks(con, folder)
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def _run_checks(con, folder):
    bad = 0
    checked = 0

    def check(label, sql, expect_err=False):
        nonlocal bad, checked
        checked += 1
        d = run_duckdb(con, sql)
        g = run_iceblood(folder, sql)
        if expect_err:
            if d[0] != "ERR" or g[0] != "ERR":
                bad += 1
                print(f"BAD {label}: expected both ERR; duckdb={d[0]} iceblood={g[0]}")
            return
        if d != g:
            bad += 1
            print(f"BAD {label}:\n  SQL:      {sql[:240]}\n  duckdb:   {str(d)[:300]}\n  iceblood: {str(g)[:300]}")

    # 1. Randomized hash(VARIANT) values (single-arg, multi-arg, inside list/struct/tuple)
    vals = [rand_variant_sql() for _ in range(COUNT)]
    values_sql = ", ".join(f"({i}, {v})" for i, v in enumerate(vals))
    check(
        f"hash(variant) x{COUNT}",
        f"SELECT id, hash(v), hash(v, id), hash([v]), hash({{'k': v}}), hash((v, id)) "
        f"FROM (VALUES {values_sql}) t(id, v) ORDER BY id",
    )

    # Multi-argument hash(v1, v2) and lists/structs of multiple variants
    pairs_sql = ", ".join(
        f"({i}, {vals[i]}, {vals[(i * 7 + 3) % len(vals)]})" for i in range(COUNT)
    )
    check(
        f"hash(v1, v2) & nested x{COUNT}",
        f"SELECT id, hash(a, b), hash([a, b]), hash({{'x': a, 'y': b}}) "
        f"FROM (VALUES {pairs_sql}) t(id, a, b) ORDER BY id",
    )

    # Equal-value cross-representation checks (int widths, decimal scales, -0.0/0.0, key order, date/timestamp)
    eq_pairs = [
        ("1::TINYINT::VARIANT", "1::BIGINT::VARIANT"),
        ("(-42)::SMALLINT::VARIANT", "(-42.000)::DECIMAL(10, 3)::VARIANT"),
        ("0::INTEGER::VARIANT", "(-0.00)::DECIMAL(18, 2)::VARIANT"),
        ("(-0.0)::FLOAT::VARIANT", "0.0::DOUBLE::VARIANT"),
        ("'nan'::FLOAT::VARIANT", "'nan'::DOUBLE::VARIANT"),
        ("DATE '2024-06-15'::VARIANT", "TIMESTAMP '2024-06-15 00:00:00'::VARIANT"),
        ("TIMESTAMP_S '2024-06-15 01:02:03'::VARIANT", "TIMESTAMP_NS '2024-06-15 01:02:03'::VARIANT"),
        ("{'b': [1::INT, 2::BIGINT], 'a': 1.50::DECIMAL(5, 2)}::VARIANT",
         "{'a': 1.5::DECIMAL(18, 1), 'b': [1::TINYINT, 2.0::DECIMAL(4, 1)]}::VARIANT"),
    ]
    eq_sql = ", ".join(f"({i}, {a}, {b})" for i, (a, b) in enumerate(eq_pairs))
    check(
        "hash(variant) cross-representation equality",
        f"SELECT id, hash(a), hash(b), hash(a) = hash(b) FROM (VALUES {eq_sql}) t(id, a, b) ORDER BY id",
    )

    # 2. Randomized json_each / json_tree rowid tests
    json_rows = []
    for i in range(COUNT):
        if R.random() < 0.12:
            json_rows.append((i, "NULL"))
        else:
            doc = rand_json_obj(0)
            json_rows.append((i, q(json.dumps(doc, ensure_ascii=False))))
    jvals = ", ".join(f"({i}, {j})" for i, j in json_rows)

    check(
        f"json_each lateral rowid x{COUNT}",
        f"SELECT o.id, e.rowid, e.key, e.value FROM (VALUES {jvals}) o(id, j), json_each(o.j) e ORDER BY o.id, e.rowid",
    )
    check(
        f"json_tree lateral rowid x{COUNT}",
        f"SELECT o.id, e.rowid, e.fullkey, e.value FROM (VALUES {jvals}) o(id, j), json_tree(o.j) e ORDER BY o.id, e.rowid",
    )
    check(
        f"json_each left join rowid x{COUNT}",
        f"SELECT o.id, e.rowid, e.key FROM (VALUES {jvals}) o(id, j) LEFT JOIN json_each(o.j) e ON true ORDER BY o.id, e.rowid",
    )
    check(
        "json_each rowid with path, aliases, filter, group by, limit",
        "SELECT t.rowid, t.a, t.b FROM json_each('{\"p\": [10, 20, 30, 40, 50]}', '$.p') AS t(a, b) WHERE t.b::INT >= 20 ORDER BY t.rowid DESC LIMIT 3",
    )
    check(
        "json_tree rowid with path and group by",
        "SELECT rowid % 3 AS g, count(rowid), min(rowid), max(rowid) FROM json_tree('{\"p\": [10, [20, 30], {\"x\": 40}]}', '$.p') GROUP BY rowid % 3 ORDER BY g",
    )
    check(
        "json_each rowid with column alias named rowid",
        "SELECT t.rowid, t.b FROM json_each('[10, 20, 30]') AS t(rowid, b) ORDER BY t.b::INT",
    )
    check(
        "json_each rowid beside table with rowid column",
        "SELECT x.rowid AS xr, e.rowid AS er, e.value FROM (VALUES (100, '[10, 20]'), (200, '[30]')) x(rowid, j), json_each(x.j) e ORDER BY xr, er",
    )
    check(
        "json_each ambiguous rowid beside table with rowid",
        "SELECT rowid FROM (VALUES (100, '[10, 20]')) x(rowid, j), json_each(x.j) e",
        expect_err=True,
    )
    check(
        "json_each star hides rowid",
        "SELECT * FROM json_each('[10, 20]') ORDER BY key",
    )
    check(
        "json_each rowid with star",
        "SELECT rowid, * FROM json_each('[10, 20]') ORDER BY rowid",
    )

    print(f"seed={SEED} count={COUNT}: {checked} checks, {bad} failed")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
