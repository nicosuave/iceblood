"""Randomized differential tests for signed zero (-0.0) in DOUBLE and FLOAT against DuckDB."""
import csv
import io
import math
import os
import random
import shutil
import subprocess
import sys
import tempfile

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

SCALARS = [
    "-0.0", "0.0", "-0.0", "0.0", "-0.0",
    "-1.0", "1.0", "-2.5", "2.5", "0.5", "-0.5",
    "'nan'", "'inf'", "'-inf'", "NULL",
]
FINITE_SCALARS = ["-0.0", "0.0", "-0.0", "0.0", "-1.0", "1.0", "-2.5", "2.5", "NULL"]


def run_iceblood(program, folder, sql, extra_args=()):
    cmd = [program, "--folder", folder, *extra_args, sql]
    p = subprocess.run(cmd, capture_output=True, timeout=120)
    if p.returncode != 0:
        return ("ERR", p.stderr.decode(errors="replace").strip())
    rows = [row for row in csv.reader(io.StringIO(p.stdout.decode(), newline=""))]
    return ("OK", rows[1:] if rows else [])


def fmt_duck(v):
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float):
        if math.isnan(v):
            return "nan"
        if math.isinf(v):
            return "inf" if v > 0 else "-inf"
        if v == 0.0:
            return "-0.0" if math.copysign(1.0, v) < 0 else "0.0"
        return repr(v)
    if isinstance(v, list):
        return "[" + ", ".join(fmt_duck(x) for x in v) + "]"
    return str(v)


def norm_cell(s, strip_zero_sign=False):
    if strip_zero_sign:
        if s == "-0.0":
            return "0.0"
        s = s.replace("[-0.0", "[0.0").replace(" -0.0", " 0.0")
    return s


def same_number_text(a, b, strip_zero_sign=False):
    na = norm_cell(a, strip_zero_sign)
    nb = norm_cell(b, strip_zero_sign)
    if na == nb:
        return True
    try:
        fa, fb = float(na), float(nb)
        if math.isnan(fa) and math.isnan(fb):
            return True
        if fa == 0.0 and fb == 0.0:
            if strip_zero_sign:
                return True
            return math.copysign(1.0, fa) == math.copysign(1.0, fb)
        if math.isfinite(fa) and math.isfinite(fb):
            return math.isclose(fa, fb, rel_tol=1e-12, abs_tol=0.0)
        return fa == fb
    except ValueError:
        return False


def compare_rows(ours, theirs, tie_cols=()):
    if len(ours) != len(theirs):
        return f"row count {len(ours)} != DuckDB {len(theirs)}"
    for ri, (r1, r2) in enumerate(zip(ours, theirs)):
        if len(r1) != len(r2):
            return f"row {ri} width {len(r1)} != DuckDB {len(r2)}"
        for ci, (a, b) in enumerate(zip(r1, r2)):
            if not same_number_text(a, b, strip_zero_sign=(ci in tie_cols)):
                return f"row {ri} col {ci}: got {a!r}, DuckDB {b!r}"
    return None


def make_parquet_tables(db, root, rng):
    """Create plain Parquet files: multi-file, multi-row-group, dict and non-dict, FLOAT/DOUBLE/nested."""
    dir_a = os.path.join(root, "pq_a")
    dir_b = os.path.join(root, "pq_b")
    os.makedirs(dir_a, exist_ok=True)
    os.makedirs(dir_b, exist_ok=True)

    # File 0: ONLY -0.0 in d/f (tests sole -0.0 group & pruning!)
    # File 1: ONLY +0.0 in d/f
    # File 2: mixed -0.0, +0.0, NaN, NULL, small numbers, multiple row groups
    # File 3: wider values (non-dictionary)
    files_a = []
    for fi in range(4):
        path = os.path.join(dir_a, f"part_{fi}.parquet")
        files_a.append(path)
        rows = []
        if fi == 0:
            for j in range(180):
                rows.append((j, -0.0, -0.0, "only_neg", [-0.0, -0.0]))
        elif fi == 1:
            for j in range(180):
                rows.append((1000 + j, 0.0, 0.0, "only_pos", [0.0, 0.0]))
        elif fi == 2:
            for j in range(300):
                d = rng.choice([-0.0, 0.0, -0.0, 0.0, -1.5, 1.5, 2.0, -2.0, float("nan"), float("inf"), float("-inf"), None])
                f = rng.choice([-0.0, 0.0, -0.0, 1.5, -1.5, float("nan"), None])
                g = rng.choice(["mix_a", "mix_b", "mix_c"])
                lst = [rng.choice([-0.0, 0.0, 1.0, -1.0]) for _ in range(rng.randint(1, 3))]
                rows.append((2000 + j, d, f, g, lst))
        else:
            for j in range(300):
                d = -0.0 if j % 7 == 0 else (0.0 if j % 7 == 1 else (j * 0.125 - 10.0))
                f = -0.0 if j % 5 == 0 else (0.0 if j % 5 == 1 else (j * 0.25 - 5.0))
                rows.append((3000 + j, d, f, f"u_{j}", [d]))
        db.execute("CREATE OR REPLACE TEMP TABLE _tmp (id INT, d DOUBLE, f FLOAT, grp VARCHAR, arr DOUBLE[])")
        db.executemany("INSERT INTO _tmp VALUES (?, ?, ?, ?, ?)", rows)
        rg = 64 if fi in (0, 2) else 128
        db.execute(f"COPY _tmp TO '{path}' (FORMAT PARQUET, ROW_GROUP_SIZE {rg})")

    # Build table B for joins (includes both -0.0 and +0.0 and NaN)
    path_b = os.path.join(dir_b, "b.parquet")
    rows_b = []
    for j in range(200):
        d = rng.choice([-0.0, 0.0, -1.5, 1.5, 2.0, float("nan"), None])
        f = rng.choice([-0.0, 0.0, 1.5, -1.5, None])
        rows_b.append((j, d, f, f"b_{j % 5}"))
    db.execute("CREATE OR REPLACE TEMP TABLE _tmp_b (bid INT, bd DOUBLE, bf FLOAT, bgrp VARCHAR)")
    db.executemany("INSERT INTO _tmp_b VALUES (?, ?, ?, ?)", rows_b)
    db.execute(f"COPY _tmp_b TO '{path_b}' (FORMAT PARQUET, ROW_GROUP_SIZE 64)")

    db.execute(f"CREATE OR REPLACE VIEW pq_a AS SELECT * FROM read_parquet('{dir_a}/*.parquet')")
    db.execute(f"CREATE OR REPLACE VIEW pq_b AS SELECT * FROM read_parquet('{dir_b}/*.parquet')")
    return dir_a, dir_b


def check_formats_roundtrip(program, root, db):
    """Verify -0.0 round-trips through Parquet, CSV, JSON, and Iceberg tables."""
    errors = []
    # CSV round-trip
    csv_path = os.path.join(root, "rt.csv")
    with open(csv_path, "w") as f:
        f.write("id,d,f\n1,-0.0,-0.0\n2,0.0,0.0\n3,-0,-0\n4,-1.5,2.25\n")
    sql_csv = f"SELECT id, d, signbit(d), f, signbit(f) FROM read_csv('{csv_path}', columns={{'id':'INT','d':'DOUBLE','f':'FLOAT'}}, header=true) ORDER BY id"
    st, ours = run_iceblood(program, root, sql_csv)
    theirs = [[fmt_duck(v) for v in r] for r in db.sql(sql_csv).fetchall()]
    if st != "OK":
        errors.append(f"CSV read failed: {ours}")
    elif (diff := compare_rows(ours, theirs)):
        errors.append(f"CSV round-trip mismatch: {diff}")

    # JSON round-trip (-0 vs -0.0)
    json_path = os.path.join(root, "rt.json")
    with open(json_path, "w") as f:
        f.write('{"id": 1, "d": -0.0, "f": -0.0}\n')
        f.write('{"id": 2, "d": 0.0, "f": 0.0}\n')
        f.write('{"id": 3, "d": -0, "f": -0}\n')
        f.write('{"id": 4, "d": -1.5, "f": 2.25}\n')
    sql_json = f"SELECT id, d, signbit(d), f, signbit(f) FROM read_json('{json_path}', columns={{'id':'INT','d':'DOUBLE','f':'FLOAT'}}) ORDER BY id"
    st, ours = run_iceblood(program, root, sql_json)
    theirs = [[fmt_duck(v) for v in r] for r in db.sql(sql_json).fetchall()]
    if st != "OK":
        errors.append(f"JSON read failed: {ours}")
    elif (diff := compare_rows(ours, theirs)):
        errors.append(f"JSON round-trip mismatch: {diff}")

    # Parquet write -> read round-trip (with COPY TO Parquet)
    pq_rt = os.path.join(root, "written.parquet")
    st, msg = run_iceblood(
        program, root,
        f"COPY (SELECT 1 AS id, -0.0::DOUBLE AS d, -0.0::FLOAT AS f, [-0.0::DOUBLE, 0.0::DOUBLE] AS a "
        f"UNION ALL SELECT 2, 0.0::DOUBLE, 0.0::FLOAT, [0.0::DOUBLE, -0.0::DOUBLE]) "
        f"TO '{pq_rt}' (FORMAT PARQUET)"
    )
    if st != "OK":
        errors.append(f"Parquet COPY failed: {msg}")
    else:
        sql_pq = f"SELECT id, d, signbit(d), f, signbit(f), a FROM read_parquet('{pq_rt}') ORDER BY id"
        st2, ours2 = run_iceblood(program, root, sql_pq)
        theirs2 = [[fmt_duck(v) for v in r] for r in db.sql(sql_pq).fetchall()]
        if st2 != "OK":
            errors.append(f"Parquet read-back failed: {ours2}")
        elif (diff := compare_rows(ours2, theirs2)):
            errors.append(f"Parquet round-trip mismatch: {diff}")

    # Iceberg table multi-file round-trip (sole -0.0 file + sole +0.0 file + mixed file)
    ice_dir = os.path.join(root, "ice_wh")
    os.makedirs(ice_dir, exist_ok=True)
    for stmt in [
        "CREATE TABLE ice_z (id INT, d DOUBLE, f FLOAT, tag VARCHAR)",
        "INSERT INTO ice_z VALUES (1, -0.0::DOUBLE, -0.0::FLOAT, 'neg'), (2, -0.0::DOUBLE, -0.0::FLOAT, 'neg')",
        "INSERT INTO ice_z VALUES (3, 0.0::DOUBLE, 0.0::FLOAT, 'pos'), (4, 0.0::DOUBLE, 0.0::FLOAT, 'pos')",
        "INSERT INTO ice_z VALUES (5, -0.0::DOUBLE, 0.0::FLOAT, 'mix'), (6, 'nan'::DOUBLE, 'nan'::FLOAT, 'mix'), (7, NULL, NULL, 'mix'), (8, -1.5::DOUBLE, 1.5::FLOAT, 'mix')",
    ]:
        st, msg = run_iceblood(program, ice_dir, stmt)
        if st != "OK":
            errors.append(f"Iceberg setup failed ({stmt}): {msg}")
            return errors

    ice_checks = [
        ("SELECT id, d, signbit(d), f, signbit(f) FROM ice_z WHERE d = 0.0 ORDER BY id",
         [["1", "-0.0", "true", "-0.0", "true"], ["2", "-0.0", "true", "-0.0", "true"],
          ["3", "0.0", "false", "0.0", "false"], ["4", "0.0", "false", "0.0", "false"],
          ["5", "-0.0", "true", "0.0", "false"]]),
        ("SELECT id, d, signbit(d) FROM ice_z WHERE d = -0.0 AND tag = 'neg' ORDER BY id",
         [["1", "-0.0", "true"], ["2", "-0.0", "true"]]),
        ("SELECT tag, d, count(*) FROM ice_z WHERE tag = 'neg' GROUP BY tag, d",
         [["neg", "-0.0", "2"]]),
        ("SELECT tag, f, count(*) FROM ice_z WHERE tag = 'neg' GROUP BY tag, f",
         [["neg", "-0.0", "2"]]),
        ("SELECT count(*), count(DISTINCT d), count(DISTINCT f) FROM ice_z WHERE d = 0.0",
         [["5", "1", "1"]]),
        # Both zeros join each other, so a filter that tells them apart holds for one side only.
        ("SELECT a.id, b.id FROM ice_z a JOIN ice_z b ON a.d = b.d WHERE signbit(a.d) AND a.id = 1 ORDER BY ALL",
         [["1", "1"], ["1", "2"], ["1", "3"], ["1", "4"], ["1", "5"]]),
        ("SELECT a.id, b.id FROM ice_z a JOIN ice_z b ON a.f = b.f WHERE 1 / a.f < 0 AND NOT signbit(b.f) ORDER BY ALL",
         [["1", "3"], ["1", "4"], ["1", "5"], ["2", "3"], ["2", "4"], ["2", "5"]]),
        ("SELECT a.id, b.id FROM ice_z a LEFT JOIN ice_z b ON a.d = b.d AND b.tag = 'pos' WHERE a.d::VARCHAR = '-0.0' ORDER BY ALL",
         [["1", "3"], ["1", "4"], ["2", "3"], ["2", "4"], ["5", "3"], ["5", "4"]]),
        ("SELECT a.id, b.id FROM ice_z a JOIN ice_z b ON a.d = b.d WHERE a.d < 0.0 ORDER BY ALL", [["8", "8"]]),
    ]
    for q, want in ice_checks:
        for extra in (("--workers", "1"), ("--workers", "4")):
            st, got = run_iceblood(program, ice_dir, q, extra)
            if st != "OK":
                errors.append(f"Iceberg query failed {extra}: {got}\n  {q}")
            elif got != want:
                errors.append(f"Iceberg query mismatch {extra}: got {got}, want {want}\n  {q}")
    return errors


def check_spilled(program, root, db):
    """Test --memory 100MB spilled GROUP BY / DISTINCT / JOIN / ORDER BY with many keys and -0.0/+0.0."""
    errors = []
    pq_big = os.path.join(root, "big.parquet")
    db.execute(
        f"COPY ("
        f"  SELECT i % 20000 AS k, "
        f"    CASE WHEN i % 5 = 0 THEN -0.0::DOUBLE WHEN i % 5 = 1 THEN 0.0::DOUBLE ELSE ((i % 20000) - 10000)::DOUBLE END AS d, "
        f"    CASE WHEN i % 4 = 0 THEN -0.0::DOUBLE ELSE -0.0::DOUBLE END AS only_neg, "
        f"    repeat('x', 80) || (i % 20000)::VARCHAR AS pad "
        f"  FROM range(120000) t(i)"
        f") TO '{pq_big}' (FORMAT PARQUET, ROW_GROUP_SIZE 16384)"
    )
    queries = [
        (f"SELECT count(*), count(DISTINCT d), count(DISTINCT only_neg), min(only_neg), max(only_neg) FROM read_parquet('{pq_big}')", ()),
        (f"SELECT only_neg, count(*) FROM read_parquet('{pq_big}') GROUP BY only_neg", ()),
        (f"SELECT d, count(*) FROM read_parquet('{pq_big}') WHERE d = 0.0 GROUP BY d", (0,)),
        (f"SELECT k, d, count(*) FROM read_parquet('{pq_big}') GROUP BY k, d HAVING d = 0.0 ORDER BY k LIMIT 10", (1,)),
        (f"SELECT d, pad FROM read_parquet('{pq_big}') WHERE d = 0.0 ORDER BY d, pad LIMIT 5", (0,)),
    ]
    for q, tie_cols in queries:
        theirs = [[fmt_duck(v) for v in r] for r in db.sql(q).fetchall()]
        st, ours = run_iceblood(program, root, q, ("--workers", "4", "--memory", "100"))
        if st != "OK":
            errors.append(f"Spilled query failed: {ours}\n  {q}")
        elif (diff := compare_rows(ours, theirs, tie_cols=tie_cols)):
            errors.append(f"Spilled query mismatch: {diff}\n  {q}")
    return errors


def fixed_matrix_queries(dir_a, dir_b):
    """Structured queries covering every SQL construct with exact tie-column annotations."""
    pa = f"read_parquet('{dir_a}/*.parquet')"
    pb = f"read_parquet('{dir_b}/*.parquet')"
    return [
        # Sole -0.0 group MUST return -0.0 (no tie normalization!)
        (f"SELECT d, count(*), min(d), max(d), first(d), last(d), mode(d), median(d), quantile_cont(d, 0.5), quantile_disc(d, 0.5), sum(d), avg(d), fsum(d), product(d) FROM {pa} WHERE grp = 'only_neg' GROUP BY d", ()),
        (f"SELECT f, count(*), min(f), max(f), sum(f), avg(f) FROM {pa} WHERE grp = 'only_neg' GROUP BY f", ()),
        (f"SELECT DISTINCT d FROM {pa} WHERE grp = 'only_neg'", ()),
        (f"SELECT DISTINCT f FROM {pa} WHERE grp = 'only_neg'", ()),
        (f"SELECT product(DISTINCT d), sum(DISTINCT d), count(DISTINCT d) FROM {pa} WHERE grp = 'only_neg'", ()),
        # Mixed -0.0 and +0.0 group: group key / min / max sign is a valid tie member
        (f"SELECT d, count(*), sum(d), avg(d), fsum(d), count(DISTINCT id) FROM {pa} GROUP BY d ORDER BY d", (0,)),
        (f"SELECT f, count(*), sum(f), avg(f) FROM {pa} GROUP BY f ORDER BY f", (0,)),
        (f"SELECT grp, d, count(*), min(d), max(d), sum(d) FROM {pa} GROUP BY grp, d ORDER BY grp, d", (1, 3, 4)),
        (f"SELECT grp, d, grouping(grp, d), count(*) FROM {pa} GROUP BY ROLLUP (grp, d) ORDER BY grouping(grp, d), grp NULLS LAST, d NULLS LAST", (1,)),
        (f"SELECT grp, d, grouping(grp, d), count(*) FROM {pa} GROUP BY GROUPING SETS ((grp, d), (d), (grp), ()) ORDER BY grouping(grp, d), grp NULLS LAST, d NULLS LAST", (1,)),
        # Distinct and set ops
        (f"SELECT count(DISTINCT d), count(DISTINCT f), sum(DISTINCT d), count(DISTINCT arr) FROM {pa}", ()),
        (f"SELECT grp, count(DISTINCT d), count(DISTINCT f) FROM {pa} GROUP BY grp ORDER BY grp", ()),
        (f"SELECT count(*) FROM (SELECT d FROM {pa} WHERE grp = 'only_neg' UNION SELECT d FROM {pa} WHERE grp = 'only_pos') t", ()),
        (f"SELECT count(*) FROM (SELECT d FROM {pa} WHERE grp = 'only_neg' INTERSECT SELECT d FROM {pa} WHERE grp = 'only_pos') t", ()),
        (f"SELECT count(*) FROM (SELECT d FROM {pa} WHERE grp = 'only_neg' EXCEPT SELECT d FROM {pa} WHERE grp = 'only_pos') t", ()),
        # Joins on DOUBLE and FLOAT
        (f"SELECT count(*), sum(a.id + b.bid) FROM {pa} a JOIN {pb} b ON a.d = b.bd", ()),
        (f"SELECT count(*), sum(a.id) FROM {pa} a LEFT JOIN {pb} b ON a.d = b.bd", ()),
        (f"SELECT count(*) FROM {pa} a WHERE EXISTS (SELECT 1 FROM {pb} b WHERE a.d = b.bd)", ()),
        (f"SELECT count(*) FROM {pa} a WHERE NOT EXISTS (SELECT 1 FROM {pb} b WHERE a.d = b.bd)", ()),
        (f"SELECT count(*) FROM {pa} a JOIN {pb} b ON a.d IS NOT DISTINCT FROM b.bd", ()),
        (f"SELECT count(*) FROM {pa} a JOIN {pb} b ON a.f = b.bf", ()),
        # Filters, IN, CASE, SWITCH, hash, signbit
        (f"SELECT count(*), sum(CASE WHEN signbit(d) THEN 1 ELSE 0 END) FROM {pa} WHERE d = 0.0", ()),
        (f"SELECT count(*), sum(CASE WHEN signbit(d) THEN 1 ELSE 0 END) FROM {pa} WHERE d = -0.0", ()),
        (f"SELECT count(*) FROM {pa} WHERE d < 0.0", ()),
        (f"SELECT count(*) FROM {pa} WHERE d <= 0.0", ()),
        (f"SELECT count(*) FROM {pa} WHERE d > -0.0", ()),
        (f"SELECT count(*) FROM {pa} WHERE d >= -0.0", ()),
        (f"SELECT count(*) FROM {pa} WHERE d IN (0.0::DOUBLE, 1.5::DOUBLE)", ()),
        (f"SELECT count(*) FROM {pa} WHERE d IN (-0.0::DOUBLE, 1.5::DOUBLE, -1.5::DOUBLE, 2.0::DOUBLE, -2.0::DOUBLE, 3.0::DOUBLE, 4.0::DOUBLE, 5.0::DOUBLE, 6.0::DOUBLE, 7.0::DOUBLE)", ()),
        (f"SELECT count(*) FROM {pa} WHERE hash(d) = hash(0.0::DOUBLE)", ()),
        (f"SELECT count(*) FROM {pa} WHERE hash(f) = hash(0.0::FLOAT)", ()),
        # Ordering & tie-breakers
        (f"SELECT id, d, signbit(d) FROM {pa} WHERE d = 0.0 ORDER BY d, id LIMIT 20", ()),
        (f"SELECT id, d, signbit(d) FROM {pa} WHERE d = 0.0 ORDER BY d DESC, id LIMIT 20", ()),
        (f"SELECT grp, arg_min(id, d ORDER BY id), arg_max(id, d ORDER BY id DESC) FROM {pa} WHERE d IS NOT NULL GROUP BY grp ORDER BY grp", ()),
        # Windows
        (f"SELECT id, rank() OVER (ORDER BY d), dense_rank() OVER (ORDER BY d), count(*) OVER (PARTITION BY d), sum(d) OVER (PARTITION BY grp ORDER BY id ROWS BETWEEN CURRENT ROW AND CURRENT ROW) FROM {pa} WHERE grp IN ('only_neg', 'only_pos') ORDER BY id LIMIT 20", ()),
        (f"SELECT id, sum(d) OVER (ORDER BY id ROWS BETWEEN 1 PRECEDING AND CURRENT ROW), min(d) OVER (ORDER BY id ROWS BETWEEN 1 PRECEDING AND CURRENT ROW), max(d) OVER (ORDER BY id ROWS BETWEEN 1 PRECEDING AND CURRENT ROW) FROM {pa} WHERE grp = 'only_neg' ORDER BY id LIMIT 10", ()),
        # Nested types
        (f"SELECT count(*) FROM {pa} WHERE list_contains(arr, 0.0::DOUBLE)", ()),
        (f"SELECT id, list_sort(arr), list_sort(list_distinct(arr)) FROM {pa} WHERE grp IN ('only_neg', 'mix_a') ORDER BY id LIMIT 20", (2,)),
        (f"SELECT count(*) FROM {pa} WHERE arr = [-0.0::DOUBLE, -0.0::DOUBLE]", ()),
        # Ordered/windowed LIST(DISTINCT double) deduplicates -0.0 and +0.0 while keeping first-seen sign
        ("SELECT k, list(DISTINCT d) OVER (ORDER BY k) FROM (VALUES (1, -0.0::DOUBLE), (2, 0.0::DOUBLE), (3, 1.0::DOUBLE), (4, -0.0::DOUBLE)) t(k, d) ORDER BY k", ()),
    ]


def check_multi_distinct(program, root, db, rng, rounds):
    """Randomized multi-DISTINCT queries mixing bitmap-eligible and float/double/struct states."""
    errors = []
    asked = 0
    md_dir = os.path.join(root, "multi_distinct")
    os.makedirs(md_dir, exist_ok=True)

    # Create 4 Parquet files spanning row group sizes from 200 to 20,000 rows.
    # Even row groups contain only -0.0 (no +0.0) and odd row groups only +0.0 (no -0.0)
    # so parallel workers reliably hold opposite zero signs before merging in DistinctSets.
    rg_sizes = [200, 1000, 5000, 20000]
    paths = []
    for idx, rgs in enumerate(rg_sizes):
        p = os.path.join(md_dir, f"rg_{rgs}_{idx}.parquet")
        paths.append(p)
        n = 16000 if rgs <= 1000 else 40000
        ks = list(range(n))
        g1s = [i % 4 for i in ks]
        g2s = [f"g{i % 3}" for i in ks]
        small_is = [rng.randrange(5) for _ in ks]
        short_ss = [chr(97 + rng.randrange(5)) for _ in ks]
        ds = []
        fs = []
        sts = []
        for i in ks:
            zero = -0.0 if (i // rgs) % 2 == 0 else 0.0
            r_d = rng.random()
            if r_d < 0.25:
                dv = zero
            elif r_d < 0.27:
                dv = None
            elif r_d < 0.28:
                dv = float("nan")
            else:
                v = rng.randrange(1, 200) * 0.5
                dv = -v if rng.random() < 0.5 else v
            ds.append(dv)

            r_f = rng.random()
            if r_f < 0.25:
                fv = zero
            elif r_f < 0.27:
                fv = None
            else:
                v = rng.randrange(1, 100) * 0.5
                fv = -v if rng.random() < 0.5 else v
            fs.append(fv)

            sv = zero if rng.random() < 0.25 else (rng.randrange(1, 40) * 0.5)
            sts.append({"tag": chr(120 + rng.randrange(3)), "val": sv})

        tbl = pa.table({
            "k": pa.array(ks, type=pa.int64()),
            "g1": pa.array(g1s, type=pa.int64()),
            "g2": pa.array(g2s, type=pa.string()),
            "small_i": pa.array(small_is, type=pa.int64()),
            "short_s": pa.array(short_ss, type=pa.string()),
            "d": pa.array(ds, type=pa.float64()),
            "f": pa.array(fs, type=pa.float32()),
            "st": pa.array(sts, type=pa.struct([("tag", pa.string()), ("val", pa.float64())])),
        })
        pq.write_table(tbl, p, row_group_size=rgs)

    bitmap_aggs = [
        ("count(DISTINCT small_i)", False),
        ("count(DISTINCT short_s)", False),
    ]
    real_aggs = [
        ("count(DISTINCT d)", False),
        ("sum(DISTINCT d)", False),
        ("count(DISTINCT f)", False),
        ("sum(DISTINCT f)", False),
        ("count(DISTINCT st)", False),
        ("count(DISTINCT {'x': small_i % 2, 'y': d})", False),
        ("list_sort(list(DISTINCT d))", True),
    ]
    all_aggs = bitmap_aggs + real_aggs
    n_queries = max(rounds // 2, 24)

    for qi in range(n_queries):
        src = f"read_parquet('{md_dir}/*.parquet')" if qi % 6 == 5 else f"read_parquet('{paths[qi % len(paths)]}')"
        k_aggs = rng.choice([2, 3, 4])
        if qi < 8 or rng.random() < 0.75:
            chosen = [rng.choice(bitmap_aggs), rng.choice(real_aggs)]
            pool = [a for a in all_aggs if a not in chosen]
            while len(chosen) < k_aggs and pool:
                pick = rng.choice(pool)
                pool.remove(pick)
                chosen.append(pick)
            if qi >= 4:
                rng.shuffle(chosen)
        else:
            chosen = rng.sample(all_aggs, k_aggs)

        where_clause = rng.choice(["", " WHERE sign(d) = 0", " WHERE d IS NOT NULL", " WHERE k % 2 = 0"])
        if qi in (0, 1, 2, 3):
            # Explicitly exercise bitmap-first + real/float/struct + sign(d)=0 across 1/2/4/8 workers.
            chosen = [bitmap_aggs[qi % 2], real_aggs[qi % 5]]
            where_clause = " WHERE sign(d) = 0"

        agg_sql = ", ".join(e for e, _ in chosen)
        mode = [1, 1, 2, 3, 0, 1, 2, 3][qi] if qi < 8 else rng.randrange(4)
        if mode == 0:
            q = f"SELECT {agg_sql} FROM {src}{where_clause}"
            tie_cols = tuple(i for i, (_, t) in enumerate(chosen) if t)
        elif mode == 1:
            q = f"SELECT g1, {agg_sql} FROM {src}{where_clause} GROUP BY g1 ORDER BY g1"
            tie_cols = tuple(i + 1 for i, (_, t) in enumerate(chosen) if t)
        elif mode == 2:
            q = f"SELECT g1, g2, {agg_sql} FROM {src}{where_clause} GROUP BY g1, g2 ORDER BY g1, g2"
            tie_cols = tuple(i + 2 for i, (_, t) in enumerate(chosen) if t)
        else:
            gs_chosen = [c for c in chosen if not c[0].startswith("list_sort")]
            if len(gs_chosen) < 2:
                gs_chosen = [bitmap_aggs[0], real_aggs[0]]
            gs_sql = ", ".join(e for e, _ in gs_chosen)
            q = (
                f"SELECT grouping(g1, g2) AS gs, g1, g2, {gs_sql} FROM {src}{where_clause} "
                f"GROUP BY GROUPING SETS ((g1, g2), (g1), ()) ORDER BY gs, g1 NULLS LAST, g2 NULLS LAST"
            )
            tie_cols = tuple(i + 3 for i, (_, t) in enumerate(gs_chosen) if t)

        workers = ["4", "8", "2", "1"][qi % 4] if qi < 8 else rng.choice(["1", "2", "4", "8"])
        extra = ["--workers", workers]
        if qi % 3 == 2:
            extra.extend(["--memory", "60"])

        theirs = [[fmt_duck(v) for v in r] for r in db.sql(q).fetchall()]
        asked += 1
        st, ours = run_iceblood(program, root, q, tuple(extra))
        if st != "OK":
            errors.append(f"multi_distinct {' '.join(extra)} failed: {ours}\n  {q}")
        elif (diff := compare_rows(ours, theirs, tie_cols=tie_cols)):
            errors.append(f"multi_distinct {' '.join(extra)} mismatch: {diff}\n  {q}")

    return asked, errors


def random_query(rng, dir_a, dir_b):
    pa = f"read_parquet('{dir_a}/*.parquet')"
    pb = f"read_parquet('{dir_b}/*.parquet')"
    kind = rng.randrange(9)
    z = rng.choice(["0.0::DOUBLE", "-0.0::DOUBLE"])
    v2 = rng.choice(["-1.5::DOUBLE", "1.5::DOUBLE", "2.0::DOUBLE", "'nan'::DOUBLE"])
    if kind == 0:
        # Random expression over scalars including math/rounding/signbit/hash
        a, b = rng.choice(SCALARS) + "::DOUBLE", rng.choice(SCALARS) + "::DOUBLE"
        fn = rng.choice([
            f"signbit({a})", f"sign({a})", f"abs({a})", f"round({a})", f"round_even({a}, 0)",
            f"ceil({a})", f"floor({a})", f"trunc({a})", f"even({a})", f"sqrt({a})",
            f"cbrt({a})", f"sin({a})", f"tan({a})", f"atan({a})", f"sinh({a})", f"tanh({a})",
            f"atan2({a}, {b})", f"nextafter({a}, {b})", f"fmod({a}, {b})", f"({a}) % ({b})",
            f"hash({a}) = hash({b})", f"({a}) IS NOT DISTINCT FROM ({b})",
            f"({a}) = ({b})", f"({a}) < ({b})", f"({a}) <= ({b})",
            f"format('{{}}', {a})", f"to_json({a})", f"CAST({a} AS BOOLEAN)",
        ])
        return f"SELECT {fn}", ()
    if kind == 1:
        op = rng.choice(["=", "<>", "<", "<=", ">", ">=", "IS NOT DISTINCT FROM", "IS DISTINCT FROM"])
        return f"SELECT count(*), sum(CASE WHEN signbit(d) THEN 1 ELSE 0 END) FROM {pa} WHERE d {op} {z}", ()
    if kind == 2:
        agg = rng.choice(["sum(d)", "avg(d)", "fsum(d)", "count(DISTINCT d)", "count(*)"])
        return f"SELECT grp, {agg} FROM {pa} GROUP BY grp ORDER BY grp", ()
    if kind == 3:
        agg = rng.choice(["min(d)", "max(d)", "first(d ORDER BY id)", "last(d ORDER BY id)", "median(d)", "quantile_disc(d, 0.5)", "quantile_cont(d, 0.5)"])
        tie = (1,) if agg in ("min(d)", "max(d)", "median(d)", "quantile_disc(d, 0.5)", "quantile_cont(d, 0.5)") else ()
        return f"SELECT grp, {agg} FROM {pa} WHERE grp IN ('only_neg', 'only_pos', 'mix_a') GROUP BY grp ORDER BY grp", tie
    if kind == 4:
        return f"SELECT d, count(*) FROM {pa} WHERE d IN ({z}, {v2}) GROUP BY d ORDER BY d", (0,)
    if kind == 5:
        jtype = rng.choice(["INNER", "LEFT"])
        return f"SELECT count(*), coalesce(sum(a.id), 0) FROM {pa} a {jtype} JOIN {pb} b ON a.d = b.bd AND a.id % 5 = b.bid % 5", ()
    if kind == 6:
        direc = rng.choice(["ASC", "DESC"])
        return f"SELECT id, d, signbit(d) FROM {pa} WHERE d IS NOT NULL ORDER BY d {direc}, id LIMIT 15", ()
    if kind == 7:
        a, b = rng.choice(FINITE_SCALARS) + "::DOUBLE", rng.choice(FINITE_SCALARS) + "::DOUBLE"
        return f"SELECT list_sort([{a}, {b}]), list_sort(list_distinct([{a}, {b}])), [{a}] = [{b}], list_contains([[{a}]], [{b}])", (1,)
    # Window query
    return f"SELECT id, rank() OVER (ORDER BY d), count(*) OVER (PARTITION BY d) FROM {pa} WHERE id < 2050 ORDER BY id LIMIT 25", ()


def check_lazy_switch(program, root, db, rng):
    """Exercise lazy -0.0 activation: last RG, first RG, probe-only join, single-worker part, 1/2 keys, direct ranges, spill."""
    errors = []
    asked = 0
    sw_dir = os.path.join(root, "lazy_switch")
    os.makedirs(sw_dir, exist_ok=True)

    # 8 row groups of 4,000 rows each = 32,000 rows (plus a larger 70k-row build table for wide index).
    rgs = 4000
    n_rg = 8
    n = rgs * n_rg

    def write_variant(name, neg_rg):
        path = os.path.join(sw_dir, f"{name}.parquet")
        ks = list(range(n))
        # Direct-sized double keys: 0.0 (with -0.0 in neg_rg) plus small integer-valued doubles or rising doubles.
        d_small = []
        d_rise = []
        d_mix = []
        f_small = []
        i_small = []
        i_wide = []
        pad = []
        for idx in ks:
            rg = idx // rgs
            in_neg = (rg == neg_rg)
            # Only inject -0.0 in the targeted row group; all other row groups have ONLY +0.0.
            z = -0.0 if (in_neg and idx % 7 == 0) else 0.0
            d_small.append(z if idx % 5 == 0 else float(1 + (idx % 3)))
            # Rising key (sorted) except -0.0 appears in the targeted RG.
            d_rise.append(-0.0 if (in_neg and idx == rg * rgs + rgs // 2) else float(idx // 32))
            d_mix.append(z if idx % 11 == 0 else float((idx * 17) % 2500 - 1250))
            f_small.append(z if idx % 5 == 0 else float(idx % 8))
            i_small.append(idx % 16)
            i_wide.append((idx * 13) % 5000)
            pad.append(f"p{idx % 2000:05d}" + "x" * 40)
        tbl = pa.table({
            "id": pa.array(ks, type=pa.int64()),
            "d_small": pa.array(d_small, type=pa.float64()),
            "d_rise": pa.array(d_rise, type=pa.float64()),
            "d_mix": pa.array(d_mix, type=pa.float64()),
            "f_small": pa.array(f_small, type=pa.float32()),
            "i_small": pa.array(i_small, type=pa.int32()),
            "i_wide": pa.array(i_wide, type=pa.int32()),
            "pad": pa.array(pad, type=pa.string()),
        })
        pq.write_table(tbl, path, row_group_size=rgs)
        return path

    p_last = write_variant("neg_last", n_rg - 1)
    p_first = write_variant("neg_first", 0)
    p_mid = write_variant("neg_mid", 3)
    p_none = write_variant("no_neg", -1)

    # Large build side with NO -0.0 at all (70,000 rows -> triggers wide/parallel index build).
    p_build_wide = os.path.join(sw_dir, "build_wide.parquet")
    nb = 70000
    pq.write_table(
        pa.table({
            "bd": pa.array([0.0 if i == 0 else float(i - 10000) for i in range(nb)], type=pa.float64()),
            "bf": pa.array([0.0 if i % 100 == 0 else float(i % 100) for i in range(nb)], type=pa.float32()),
            "bi": pa.array([i % 16 for i in range(nb)], type=pa.int32()),
            "bv": pa.array(list(range(nb)), type=pa.int64()),
        }),
        p_build_wide,
        row_group_size=10000,
    )

    # Direct-sized small build side with NO -0.0 at all (only +0.0, 1.0, 2.0, 3.0).
    p_build_direct = os.path.join(sw_dir, "build_direct.parquet")
    pq.write_table(
        pa.table({
            "bd": pa.array([0.0, 1.0, 2.0, 3.0], type=pa.float64()),
            "bi": pa.array([0, 1, 2, 3], type=pa.int32()),
            "bv": pa.array([10, 20, 30, 40], type=pa.int64()),
        }),
        p_build_direct,
        row_group_size=4,
    )

    # Queries per variant: 1-key direct/rising/mixed, 2-key packed-frozen (float/double + int), top-N count_bins, DISTINCT.
    queries = []
    for path in (p_last, p_first, p_mid):
        t = f"read_parquet('{path}')"
        queries.extend([
            (f"SELECT d_small, count(*), sum(id) FROM {t} GROUP BY d_small ORDER BY d_small", (0,)),
            (f"SELECT d_rise, count(*), sum(id) FROM {t} GROUP BY d_rise ORDER BY d_rise LIMIT 15", (0,)),
            (f"SELECT d_mix, count(*) FROM {t} GROUP BY d_mix ORDER BY d_mix LIMIT 15", (0,)),
            (f"SELECT d_small, i_small, count(*), sum(id) FROM {t} GROUP BY d_small, i_small ORDER BY d_small, i_small", (0,)),
            (f"SELECT f_small, i_small, count(*), sum(id) FROM {t} GROUP BY f_small, i_small ORDER BY f_small, i_small", (0,)),
            (f"SELECT d_mix, i_wide, count(*) c FROM {t} GROUP BY d_mix, i_wide ORDER BY c DESC, d_mix, i_wide LIMIT 10", (0,)),
            (f"SELECT count(DISTINCT d_small), count(DISTINCT d_mix), count(DISTINCT d_rise) FROM {t}", ()),
            (f"SELECT i_small, count(DISTINCT d_small), count(DISTINCT d_mix) FROM {t} GROUP BY i_small ORDER BY i_small", ()),
            (f"SELECT id, d_mix FROM {t} ORDER BY d_mix ASC, id ASC LIMIT 12", ()),
            (f"SELECT id, d_mix FROM {t} ORDER BY d_mix DESC, id ASC LIMIT 12", ()),
        ])

    # Probe-only -0.0 joins against NO--0.0 build tables (both direct-sized and wide hashed).
    for probe in (p_last, p_first):
        tp = f"read_parquet('{probe}')"
        tb_d = f"read_parquet('{p_build_direct}')"
        tb_w = f"read_parquet('{p_build_wide}')"
        queries.extend([
            (f"SELECT count(*), coalesce(sum(b.bv), 0) FROM {tp} a JOIN {tb_d} b ON a.d_small = b.bd", ()),
            (f"SELECT count(*), coalesce(sum(b.bv), 0) FROM {tp} a JOIN {tb_d} b ON a.d_small = b.bd AND a.i_small = b.bi", ()),
            (f"SELECT count(*), coalesce(sum(b.bv), 0) FROM {tp} a LEFT JOIN {tb_d} b ON a.d_small = b.bd", ()),
            (f"SELECT count(*) FROM {tp} a WHERE EXISTS (SELECT 1 FROM {tb_d} b WHERE a.d_small = b.bd)", ()),
            (f"SELECT count(*) FROM {tp} a WHERE NOT EXISTS (SELECT 1 FROM {tb_d} b WHERE a.d_small = b.bd)", ()),
            (f"SELECT count(*), coalesce(sum(b.bv), 0) FROM {tp} a JOIN {tb_w} b ON a.d_mix = b.bd", ()),
            (f"SELECT count(*), coalesce(sum(b.bv), 0) FROM {tp} a JOIN {tb_w} b ON a.d_mix = b.bd AND a.i_small = b.bi", ()),
            (f"SELECT count(*), coalesce(sum(b.bv), 0) FROM {tp} a JOIN {tb_w} b ON a.d_mix IS NOT DISTINCT FROM b.bd", ()),
        ])

    # Also verify first-seen sign on single worker: neg_first must preserve -0.0, no_neg must preserve +0.0.
    st_f, got_f = run_iceblood(program, root, f"SELECT d_small, signbit(d_small), count(*) FROM read_parquet('{p_first}') WHERE d_small = 0.0 GROUP BY d_small", ("--workers", "1"))
    asked += 1
    if st_f != "OK" or got_f != [["-0.0", "true", str(n // 5)]]:
        errors.append(f"lazy_switch neg_first sign mismatch: {st_f} {got_f}")
    st_l, got_l = run_iceblood(program, root, f"SELECT d_small, signbit(d_small), count(*) FROM read_parquet('{p_last}') WHERE d_small = 0.0 GROUP BY d_small", ("--workers", "1"))
    asked += 1
    if st_l != "OK" or got_l != [["0.0", "false", str(n // 5)]]:
        errors.append(f"lazy_switch neg_last sign mismatch: {st_l} {got_l}")
    st_n, got_n = run_iceblood(program, root, f"SELECT d_small, signbit(d_small), count(*) FROM read_parquet('{p_none}') WHERE d_small = 0.0 GROUP BY d_small", ("--workers", "1"))
    asked += 1
    if st_n != "OK" or got_n != [["0.0", "false", str(n // 5)]]:
        errors.append(f"lazy_switch no_neg sign mismatch: {st_n} {got_n}")

    # Run all queries across workers 1, 2, 4, 8 (rotating workers per query + all 4 on key switch cases).
    for qi, (q, tie_cols) in enumerate(queries):
        theirs = [[fmt_duck(v) for v in r] for r in db.sql(q).fetchall()]
        worker_list = ("1", "2", "4", "8") if qi % 5 == 0 else (rng.choice(["1", "2", "4", "8"]),)
        for w in worker_list:
            asked += 1
            st, ours = run_iceblood(program, root, q, ("--workers", w))
            if st != "OK":
                errors.append(f"lazy_switch w={w} failed: {ours}\n  {q}")
            elif (diff := compare_rows(ours, theirs, tie_cols=tie_cols)):
                errors.append(f"lazy_switch w={w} mismatch: {diff}\n  {q}")

    # Spilled (--memory 60) lazy switch: -0.0 only in last row group with wide padding.
    spill_queries = [
        (f"SELECT d_mix, pad, count(*) FROM read_parquet('{p_last}') GROUP BY d_mix, pad HAVING d_mix = 0.0 ORDER BY pad LIMIT 10", (0,)),
        (f"SELECT pad, count(DISTINCT d_mix) FROM read_parquet('{p_last}') GROUP BY pad ORDER BY pad LIMIT 10", ()),
        (f"SELECT d_small, i_wide, count(*) FROM read_parquet('{p_last}') GROUP BY GROUPING SETS ((d_small, i_wide), (d_small), ()) ORDER BY d_small NULLS LAST, i_wide NULLS LAST LIMIT 15", (0,)),
    ]
    for q, tie_cols in spill_queries:
        theirs = [[fmt_duck(v) for v in r] for r in db.sql(q).fetchall()]
        for w in ("1", "4"):
            asked += 1
            st, ours = run_iceblood(program, root, q, ("--workers", w, "--memory", "60"))
            if st != "OK":
                errors.append(f"lazy_switch spill w={w} failed: {ours}\n  {q}")
            elif (diff := compare_rows(ours, theirs, tie_cols=tie_cols)):
                errors.append(f"lazy_switch spill w={w} mismatch: {diff}\n  {q}")

    return asked, errors


def main():
    program = sys.argv[1]
    seed = int(sys.argv[2]) if len(sys.argv) > 2 else 1
    rounds = int(sys.argv[3]) if len(sys.argv) > 3 else 40
    rng = random.Random(seed)
    db = duckdb.connect()
    root = tempfile.mkdtemp(prefix="iceblood-sz-")
    try:
        dir_a, dir_b = make_parquet_tables(db, root, rng)
        errors = []
        asked = 0

        # 1. Format round-trips (CSV, JSON, Parquet, Iceberg)
        errors.extend(check_formats_roundtrip(program, root, db))
        asked += 13

        # 2. Structured matrix on 1 worker and 4 workers
        for q, tie_cols in fixed_matrix_queries(dir_a, dir_b):
            theirs = [[fmt_duck(v) for v in r] for r in db.sql(q).fetchall()]
            for workers in ("1", "4"):
                asked += 1
                st, ours = run_iceblood(program, root, q, ("--workers", workers))
                if st != "OK":
                    errors.append(f"w={workers} failed: {ours}\n  {q}")
                elif (diff := compare_rows(ours, theirs, tie_cols=tie_cols)):
                    errors.append(f"w={workers} mismatch: {diff}\n  {q}")

        # 3. Spilled execution (--memory 100MB)
        errors.extend(check_spilled(program, root, db))
        asked += 5

        # 4. Multi-DISTINCT aggregates across integer/text/double/float/struct, row groups 200..20000, workers 1/2/4/8, --memory 60
        md_asked, md_errors = check_multi_distinct(program, root, db, rng, rounds)
        asked += md_asked
        errors.extend(md_errors)

        # 5. Lazy -0.0 activation switch (last RG, first RG, probe-only join, single-worker part, 1/2 keys, direct ranges, spill)
        sw_asked, sw_errors = check_lazy_switch(program, root, db, rng)
        asked += sw_asked
        errors.extend(sw_errors)

        # 6. Randomized differential rounds
        for _ in range(rounds):
            q, tie_cols = random_query(rng, dir_a, dir_b)
            theirs = [[fmt_duck(v) for v in r] for r in db.sql(q).fetchall()]
            workers = rng.choice(["1", "4"])
            asked += 1
            st, ours = run_iceblood(program, root, q, ("--workers", workers))
            if st != "OK":
                errors.append(f"rand w={workers} failed: {ours}\n  {q}")
            elif (diff := compare_rows(ours, theirs, tie_cols=tie_cols)):
                errors.append(f"rand w={workers} mismatch: {diff}\n  {q}")

        for e in errors[:20]:
            print(f"BAD: {e}")
        print(f"{asked} checks, {len(errors)} failures (seed={seed}, rounds={rounds})")
        return 1 if errors else 0
    finally:
        shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
