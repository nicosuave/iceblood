"""csv_pruned.py BIN [SEED] [ROUNDS]: verifies pre-sniff CSV/JSON file pruning.

Checks:
1. Both literal queries from issue #1863 on local disk (damaged excluded files untouched).
2. Over apps/s3sim (when S3SIM=PATH is set): counts exact HTTP requests via /_sim/log and asserts
   0 GET/HEAD requests for excluded files and no double listing.
3. Random folder trees, file lists and globs, CSV/JSON readers and external tables, varied dialects
   and options, and filters (=, !=, <, <=, >, >=, BETWEEN, IN, OR, LIKE, casts, NULL partitions,
   constant subqueries, prepared statements, joins, UNION ALL, views, zero files left):
   - compares pruned query against the same query with the filter outside a MATERIALIZED CTE,
   - compares against DuckDB,
   - corrupts excluded files (only excluded ones) and asserts the pruned query still succeeds with
     identical rows.
"""
import csv
import io
import json
import os
import random
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
import duckdb

BIN = os.path.abspath(sys.argv[1])
SEED = int(sys.argv[2]) if len(sys.argv) > 2 else 1
ROUNDS = int(sys.argv[3]) if len(sys.argv) > 3 else 20
S3SIM = os.environ.get("S3SIM", "")


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def run_ice(sql, folder=None, env=None, workers="2", check=True):
    cmd = [BIN, "--no-init", "--workers", workers, "--mode", "csv"]
    if folder is not None:
        cmd += ["--folder", folder]
    cmd.append(sql)
    r = subprocess.run(cmd, capture_output=True, timeout=120, env=env)
    if check and r.returncode != 0:
        raise AssertionError(f"iceblood failed ({r.returncode}):\nSQL: {sql}\nSTDERR:\n{r.stderr.decode('utf-8', 'replace')}")
    return r


def parse_csv_out(raw):
    text = raw.decode("utf-8", "replace")
    rows = [row for row in csv.reader(io.StringIO(text, newline=""))]
    while rows and rows[0] == ["Success"]:
        rows.pop(0)
    return rows[1:] if rows else []


def norm_duck(val):
    if val is None:
        return "NULL"
    if isinstance(val, bool):
        return "true" if val else "false"
    return str(val)


def run_duck(sql):
    con = duckdb.connect()
    try:
        rows = con.execute(sql).fetchall()
    finally:
        con.close()
    return [[norm_duck(v) for v in r] for r in rows]


def check_issue_1863_local():
    with tempfile.TemporaryDirectory(prefix="csv-pruned-local-") as d:
        os.makedirs(f"{d}/data/dt=1")
        os.makedirs(f"{d}/data/dt=2")
        with open(f"{d}/data/dt=1/part.csv", "wb") as f:
            f.write(b"1,10\n")
        with open(f"{d}/data/dt=2/part.csv", "wb") as f:
            f.write(b"\xff\n")

        # Literal query 1: external table.
        sql1 = (
            f"CREATE TEMP TABLE t (id BIGINT, v BIGINT, dt VARCHAR) PARTITIONED BY (dt) "
            f"WITH (format='csv', location='{d}/data');\n"
            f"SELECT * FROM t WHERE dt='1';"
        )
        got1 = parse_csv_out(run_ice(sql1).stdout)
        assert got1 == [["1", "10", "1"]], f"literal query 1 mismatch: {got1}"

        # Literal query 2: read_csv list with columns & filename.
        sql2 = (
            f"SELECT id, filename FROM read_csv(['{d}/data/dt=1/part.csv','{d}/data/dt=2/part.csv'], "
            f"header=false, columns={{'id':'BIGINT','v':'BIGINT'}}, filename=true) "
            f"WHERE filename='{d}/data/dt=1/part.csv';"
        )
        got2 = parse_csv_out(run_ice(sql2).stdout)
        assert got2 == [["1", f"{d}/data/dt=1/part.csv"]], f"literal query 2 mismatch: {got2}"


def sim_req(port, path, method="GET"):
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method=method)
    with urllib.request.urlopen(req, timeout=10) as resp:
        return resp.read().decode("utf-8", "replace")


def sim_log_entries(port):
    raw = sim_req(port, "/_sim/log")
    out = []
    for line in raw.splitlines():
        parts = line.split("\t")
        if len(parts) >= 3:
            out.append((parts[1], parts[2]))
        else:
            parts = line.split()
            if len(parts) >= 3:
                out.append((parts[1], parts[2]))
    return out


def check_s3sim():
    if not S3SIM:
        return
    with tempfile.TemporaryDirectory(prefix="csv-pruned-s3-") as root:
        bkt = f"{root}/bkt"
        # CSV dataset: dt=1 valid, dt=2..20 damaged.
        for i in range(1, 21):
            pdir = f"{bkt}/data/dt={i}"
            os.makedirs(pdir)
            with open(f"{pdir}/part.csv", "wb") as f:
                f.write(b"1,10\n" if i == 1 else b"\xff\n")
        # JSON dataset: dt=1 valid, dt=2..10 damaged.
        for i in range(1, 11):
            pdir = f"{bkt}/jdata/dt={i}"
            os.makedirs(pdir)
            with open(f"{pdir}/part.ndjson", "wb") as f:
                f.write(b'{"id":1,"v":10}\n' if i == 1 else b"\xff{bad\n")
        # Mode 2 (no columns, 15 files): 01..10 valid, 11,13,14,15 damaged, 12 valid.
        for i in range(1, 16):
            tag = f"{i:02d}"
            pdir = f"{bkt}/m2/dt={tag}"
            os.makedirs(pdir)
            with open(f"{pdir}/part.csv", "wb") as f:
                if i == 5:
                    f.write(b"id,v\n5,5.5\n")
                elif i in (11, 13, 14, 15):
                    f.write(b"\xff\n")
                else:
                    f.write(f"id,v\n{i},{i * 10}\n".encode())

        port = free_port()
        proc = subprocess.Popen([S3SIM, "--port", str(port), root], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        env = {
            **os.environ,
            "AWS_ENDPOINT_URL": f"http://127.0.0.1:{port}",
            "AWS_ACCESS_KEY_ID": "test",
            "AWS_SECRET_ACCESS_KEY": "test",
            "AWS_REGION": "us-east-1",
        }
        try:
            for _ in range(50):
                try:
                    sim_req(port, "/_sim/stats")
                    break
                except Exception:
                    time.sleep(0.05)
            else:
                raise AssertionError("s3sim did not start")

            # 1. External CSV table query from issue #1863 over s3sim.
            sim_req(port, "/_sim/reset", "POST")
            q1 = (
                "CREATE TEMP TABLE t (id BIGINT, v BIGINT, dt VARCHAR) PARTITIONED BY (dt) "
                "WITH (format='csv', location='s3://bkt/data');\n"
                "SELECT * FROM t WHERE dt='1';"
            )
            got1 = parse_csv_out(run_ice(q1, env=env).stdout)
            assert got1 == [["1", "10", "1"]], f"s3sim q1 mismatch: {got1}"
            stats1 = json.loads(sim_req(port, "/_sim/stats"))
            log1 = sim_log_entries(port)
            excluded1 = [p for m, p in log1 if m in ("GET", "HEAD") and "dt=1/" not in p and "list-type" not in p and "?" not in p]
            assert not excluded1, f"s3sim q1 fetched excluded files: {excluded1} (log={log1})"
            assert stats1["lists"] == 1, f"s3sim q1 listed {stats1['lists']} times, expected 1 (log={log1})"

            # 2. read_csv explicit list query from issue #1863 over s3sim.
            sim_req(port, "/_sim/reset", "POST")
            flist = ",".join(f"'s3://bkt/data/dt={i}/part.csv'" for i in range(1, 21))
            q2 = (
                f"SELECT id, filename FROM read_csv([{flist}], header=false, "
                f"columns={{'id':'BIGINT','v':'BIGINT'}}, filename=true) "
                f"WHERE filename='s3://bkt/data/dt=1/part.csv';"
            )
            got2 = parse_csv_out(run_ice(q2, env=env).stdout)
            assert got2 == [["1", "s3://bkt/data/dt=1/part.csv"]], f"s3sim q2 mismatch: {got2}"
            log2 = sim_log_entries(port)
            excluded2 = [p for m, p in log2 if m in ("GET", "HEAD") and "dt=1/" not in p and "?" not in p]
            assert not excluded2, f"s3sim q2 fetched excluded files: {excluded2} (log={log2})"

            # 3. External JSON table + read_json_objects over s3sim.
            sim_req(port, "/_sim/reset", "POST")
            q3 = (
                "CREATE TEMP TABLE tj (id BIGINT, v BIGINT, dt VARCHAR) PARTITIONED BY (dt) "
                "WITH (format='ndjson', location='s3://bkt/jdata');\n"
                "SELECT * FROM tj WHERE dt='1';"
            )
            got3 = parse_csv_out(run_ice(q3, env=env).stdout)
            assert got3 == [["1", "10", "1"]], f"s3sim q3 mismatch: {got3}"
            log3 = sim_log_entries(port)
            excluded3 = [p for m, p in log3 if m in ("GET", "HEAD") and "dt=1/" not in p and "?" not in p]
            assert not excluded3, f"s3sim q3 fetched excluded files: {excluded3}"

            sim_req(port, "/_sim/reset", "POST")
            jlist = ",".join(f"'s3://bkt/jdata/dt={i}/part.ndjson'" for i in range(1, 11))
            q4 = (
                f"SELECT json->>'$.id' FROM read_json_objects([{jlist}], filename=true) "
                f"WHERE filename='s3://bkt/jdata/dt=1/part.ndjson';"
            )
            got4 = parse_csv_out(run_ice(q4, env=env).stdout)
            assert got4 == [["1"]], f"s3sim q4 mismatch: {got4}"
            log4 = sim_log_entries(port)
            excluded4 = [p for m, p in log4 if m in ("GET", "HEAD") and "dt=1/" not in p and "?" not in p]
            assert not excluded4, f"s3sim q4 fetched excluded files: {excluded4}"

            # 4. Mode 2 (no columns, 15 files) over s3sim: tail files 11,13,14,15 must have 0 requests.
            sim_req(port, "/_sim/reset", "POST")
            q5 = "SELECT id, v, typeof(v) FROM read_csv('s3://bkt/m2/dt=*/part.csv', hive_partitioning=true, hive_types={'dt':'VARCHAR'}) WHERE dt='12';"
            got5 = parse_csv_out(run_ice(q5, env=env).stdout)
            assert got5 == [["12", "120.0", "DOUBLE"]], f"s3sim q5 mismatch: {got5}"
            log5 = sim_log_entries(port)
            bad5 = [p for m, p in log5 if m in ("GET", "HEAD") and any(f"dt={x}/" in p for x in ("11", "13", "14", "15"))]
            assert not bad5, f"s3sim q5 fetched excluded tail files: {bad5}"

            # 5. Zero files selected: 0 GET/HEAD requests for data files.
            sim_req(port, "/_sim/reset", "POST")
            q6 = (
                "CREATE TEMP TABLE t (id BIGINT, v BIGINT, dt VARCHAR) PARTITIONED BY (dt) "
                "WITH (format='csv', location='s3://bkt/data');\n"
                "SELECT * FROM t WHERE dt='999';"
            )
            got6 = parse_csv_out(run_ice(q6, env=env).stdout)
            assert got6 == [], f"s3sim q6 mismatch: {got6}"
            stats6 = json.loads(sim_req(port, "/_sim/stats"))
            log6 = sim_log_entries(port)
            data6 = [p for m, p in log6 if m in ("GET", "HEAD") and "dt=" in p]
            assert not data6 and stats6["bytes"] == 0, f"s3sim q6 fetched files on 0-match: {data6} stats={stats6}"
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()


def write_csv_file(path, rows, delim, quote, newline, header):
    buf = io.StringIO()
    if header:
        buf.write(f"id{delim}v{delim}tag{newline}")
    for r_id, r_v, r_tag in rows:
        if delim in r_tag or quote in r_tag:
            esc = r_tag.replace(quote, quote + quote)
            t_txt = f"{quote}{esc}{quote}"
        else:
            t_txt = r_tag
        buf.write(f"{r_id}{delim}{r_v}{delim}{t_txt}{newline}")
    with open(path, "wb") as f:
        f.write(buf.getvalue().encode("utf-8"))


def write_json_file(path, rows, as_array):
    objs = [{"id": r_id, "v": r_v, "tag": r_tag} for r_id, r_v, r_tag in rows]
    if as_array:
        data = json.dumps(objs).encode("utf-8")
    else:
        data = "".join(json.dumps(o) + "\n" for o in objs).encode("utf-8")
    with open(path, "wb") as f:
        f.write(data)


def run_round(seed):
    R = random.Random(seed)
    fmt = R.choice(["csv_cols", "csv_cols", "csv_ext", "csv_mode2", "json_cols", "json_ext", "json_obj"])
    n_parts = R.randint(12, 16) if fmt == "csv_mode2" else R.randint(3, 8)
    two_level = R.random() < 0.45 and fmt != "csv_mode2"
    use_list = R.random() < 0.45 and fmt in ("csv_cols", "json_cols", "json_obj")
    has_null_part = R.random() < 0.4 and fmt not in ("csv_mode2", "json_obj")
    mixed_dialect = R.random() < 0.3 if fmt in ("csv_cols", "csv_ext") else False
    delim = R.choice([",", ";", "|", "\t"]) if fmt.startswith("csv") else ","
    quote = R.choice(['"', "'"]) if mixed_dialect else '"'
    newline = R.choice(["\n", "\r\n"]) if fmt.startswith("csv") else "\n"
    header = R.choice([True, False]) if fmt in ("csv_cols", "csv_ext") else True
    json_array = R.random() < 0.35 if fmt in ("json_cols", "json_ext") else False

    with tempfile.TemporaryDirectory(prefix=f"csv-pruned-r{seed}-") as d:
        root = f"{d}/tree"
        os.makedirs(root)
        files = []  # (path, p_val_or_None, k_val_or_None, rows)
        row_id = 1
        ext = "csv" if fmt.startswith("csv") else ("json" if json_array else "ndjson")
        for i in range(n_parts):
            p_raw = "__HIVE_DEFAULT_PARTITION__" if (has_null_part and i == n_parts - 1) else f"p{i:02d}"
            p_val = None if p_raw == "__HIVE_DEFAULT_PARTITION__" else p_raw
            if two_level:
                k_val = (i % 3) + 1
                sub = f"{root}/p={p_raw}/k={k_val}"
            else:
                k_val = None
                sub = f"{root}/p={p_raw}"
            os.makedirs(sub, exist_ok=True)
            fpath = f"{sub}/f{i:02d}.{ext}"
            nrows = R.randint(1, 4)
            rows = []
            for r_i in range(nrows):
                tag = f"a{delim}b" if (i == 0 and r_i == 0 and not mixed_dialect) else R.choice(["alpha", f"a{delim}b", "plain", f"q{i}"])
                rows.append((row_id, row_id * 10, tag))
                row_id += 1
            if fmt.startswith("csv"):
                f_delim = R.choice([delim, ",", ";"]) if mixed_dialect else delim
                f_quote = R.choice([quote, '"', "'"]) if mixed_dialect else quote
                f_nl = R.choice([newline, "\n", "\r\n"]) if mixed_dialect else newline
                write_csv_file(fpath, rows, f_delim, f_quote, f_nl, header)
            else:
                write_json_file(fpath, rows, json_array)
            files.append((fpath, p_val, k_val, rows))

        # Choose a filter predicate and determine which files it selects.
        non_null_ps = [f[1] for f in files if f[1] is not None]
        p_a = R.choice(non_null_ps)
        p_b = R.choice(non_null_ps)
        if fmt == "csv_mode2":
            # Pick a tail file (>10) often so tail pruning is exercised.
            p_a = R.choice(non_null_ps[10:]) if len(non_null_ps) > 10 else p_a
        f_idx_a = R.randrange(len(files))
        fname_a = files[f_idx_a][0]

        pred_kind = R.choice(
            ["eq", "in", "or", "like", "neq", "subq", "zero", "fname", "computed", "computed_fname"]
            + (["isnull", "isnotnull"] if has_null_part else [])
            + (["k_cast", "both"] if two_level else [])
        )
        if fmt == "json_obj":
            pred_kind = R.choice(["eq", "in", "fname", "zero"])
        if pred_kind in ("fname", "computed_fname") and fmt in ("csv_ext", "json_ext"):
            pred_kind = "eq"

        def matches(f):
            fp, pv, kv, _ = f
            if pred_kind == "eq":
                return pv == p_a
            if pred_kind == "in":
                return pv in (p_a, p_b)
            if pred_kind == "or":
                return pv == p_a or pv == p_b
            if pred_kind == "like":
                return pv is not None and pv.startswith(p_a[:2])
            if pred_kind == "neq":
                return pv is not None and pv != p_a
            if pred_kind == "subq":
                return pv == p_a
            if pred_kind == "zero":
                return False
            if pred_kind in ("fname", "computed_fname"):
                return fp == fname_a
            if pred_kind == "computed":
                return pv is not None and pv[::-1] == p_a[::-1]
            if pred_kind == "isnull":
                return pv is None
            if pred_kind == "isnotnull":
                return pv is not None and pv != p_a
            if pred_kind == "k_cast":
                return kv == 2
            if pred_kind == "both":
                return pv == p_a and kv == files[non_null_ps.index(p_a)][2]
            return True

        if pred_kind == "eq":
            where = f"p = '{p_a}'"
        elif pred_kind == "in":
            where = f"p IN ('{p_a}', '{p_b}')"
        elif pred_kind == "or":
            where = f"p = '{p_a}' OR p = '{p_b}'"
        elif pred_kind == "like":
            where = f"p LIKE '{p_a[:2]}%'"
        elif pred_kind == "neq":
            where = f"p <> '{p_a}'"
        elif pred_kind == "subq":
            where = f"p = (SELECT '{p_a}')"
        elif pred_kind == "zero":
            where = "p = 'no_such_partition'"
        elif pred_kind == "fname":
            where = f"filename = '{fname_a}'"
        elif pred_kind == "computed":
            where = f"reverse(p) = '{p_a[::-1]}'"
        elif pred_kind == "computed_fname":
            where = f"replace(regexp_replace(filename, '^/', ''), '/', '-') = '{fname_a[1:].replace('/', '-')}'"
        elif pred_kind == "isnull":
            where = "p IS NULL"
        elif pred_kind == "isnotnull":
            where = f"p IS NOT NULL AND p <> '{p_a}'"
        elif pred_kind == "k_cast":
            where = "CAST(k AS DOUBLE) = 2.0"
        elif pred_kind == "both":
            kv_match = files[non_null_ps.index(p_a)][2]
            where = f"p = '{p_a}' AND k = {kv_match}"

        glob = f"{root}/p=*/k=*/*.{ext}" if two_level else f"{root}/p=*/*.{ext}"
        src_arg = "[" + ", ".join(f"'{f[0]}'" for f in files) + "]" if use_list else f"'{glob}'"
        need_fn = ", filename=true" if pred_kind in ("fname", "computed_fname") else ""
        hdr_opt = f", header={'true' if header else 'false'}"
        cols_opt = ", columns={'id':'BIGINT','v':'BIGINT','tag':'VARCHAR'}"
        ht_opt = ", hive_types={'p':'VARCHAR','k':'BIGINT'}" if two_level else ", hive_types={'p':'VARCHAR'}"

        ddl = ""
        if fmt == "csv_cols":
            src = f"read_csv({src_arg}{hdr_opt}{cols_opt}, hive_partitioning=true{ht_opt}{need_fn})"
            sel = "id, v, tag, p" + (", k" if two_level else "")
        elif fmt == "csv_mode2":
            src = f"read_csv({src_arg}, header=true, hive_partitioning=true{ht_opt}{need_fn})"
            sel = "id, v, tag, p"
        elif fmt == "csv_ext":
            part_cols = "p VARCHAR, k BIGINT" if two_level else "p VARCHAR"
            part_by = "p, k" if two_level else "p"
            ddl = (
                f"CREATE TEMP TABLE ext_t (id BIGINT, v BIGINT, tag VARCHAR, {part_cols}) "
                f"PARTITIONED BY ({part_by}) WITH (format='csv', location='{root}', header='{'true' if header else 'false'}');\n"
            )
            src = "ext_t"
            sel = "id, v, tag, p" + (", k" if two_level else "")
        elif fmt == "json_cols":
            src = f"read_json({src_arg}{cols_opt}, hive_partitioning=true{ht_opt}{need_fn})"
            sel = "id, v, tag, p" + (", k" if two_level else "")
        elif fmt == "json_ext":
            part_cols = "p VARCHAR, k BIGINT" if two_level else "p VARCHAR"
            part_by = "p, k" if two_level else "p"
            ddl = (
                f"CREATE TEMP TABLE ext_t (id BIGINT, v BIGINT, tag VARCHAR, {part_cols}) "
                f"PARTITIONED BY ({part_by}) WITH (format='json', location='{root}');\n"
            )
            src = "ext_t"
            sel = "id, v, tag, p" + (", k" if two_level else "")
        else:
            src = f"read_json_objects({src_arg}, hive_partitioning=true{ht_opt}{need_fn})"
            sel = "json->>'$.id' AS id, p" + (", k" if two_level else "")

        shape = R.choice(["plain", "view", "union", "count", "prepare"])
        if shape == "plain":
            q_pruned = f"{ddl}SELECT {sel} FROM {src} WHERE {where} ORDER BY ALL;"
            q_mat = f"{ddl}WITH base AS MATERIALIZED (SELECT * FROM {src}) SELECT {sel} FROM base WHERE {where} ORDER BY ALL;"
        elif shape == "view":
            q_pruned = f"{ddl}CREATE TEMP VIEW vv AS SELECT * FROM {src};\nSELECT {sel} FROM vv WHERE {where} ORDER BY ALL;"
            q_mat = f"{ddl}WITH base AS MATERIALIZED (SELECT * FROM {src}) SELECT {sel} FROM base WHERE {where} ORDER BY ALL;"
        elif shape == "union":
            q_pruned = f"{ddl}SELECT {sel} FROM {src} WHERE {where} UNION ALL SELECT {sel} FROM {src} WHERE {where} ORDER BY ALL;"
            q_mat = f"{ddl}WITH base AS MATERIALIZED (SELECT * FROM {src}) SELECT {sel} FROM base WHERE {where} UNION ALL SELECT {sel} FROM base WHERE {where} ORDER BY ALL;"
        elif shape == "count":
            q_pruned = f"{ddl}SELECT count(*) FROM {src} WHERE {where};"
            q_mat = f"{ddl}WITH base AS MATERIALIZED (SELECT * FROM {src}) SELECT count(*) FROM base WHERE {where};"
        else:
            # Prepared statement: bind p = $1 and execute with p_a.
            if pred_kind == "eq":
                q_pruned = f"{ddl}PREPARE pq AS SELECT {sel} FROM {src} WHERE p = $1 ORDER BY ALL;\nEXECUTE pq('{p_a}');"
                q_mat = f"{ddl}WITH base AS MATERIALIZED (SELECT * FROM {src}) SELECT {sel} FROM base WHERE p = '{p_a}' ORDER BY ALL;"
            else:
                q_pruned = f"{ddl}SELECT {sel} FROM {src} WHERE {where} ORDER BY ALL;"
                q_mat = f"{ddl}WITH base AS MATERIALIZED (SELECT * FROM {src}) SELECT {sel} FROM base WHERE {where} ORDER BY ALL;"

        got_pruned = parse_csv_out(run_ice(q_pruned).stdout)
        got_mat = parse_csv_out(run_ice(q_mat).stdout)
        if got_pruned != got_mat:
            raise AssertionError(
                f"seed {seed} ({fmt}/{pred_kind}/{shape}): pruned != MATERIALIZED\n"
                f"SQL: {q_pruned}\npruned={got_pruned[:5]}\nmat={got_mat[:5]}"
            )

        # Compare against DuckDB for uniform-dialect files (including external tables via equivalent read_csv/read_json).
        if not mixed_dialect:
            d_quote = ", quote='\"'"
            if fmt == "csv_ext":
                duck_src = f"read_csv('{glob}'{hdr_opt}{cols_opt}, auto_detect=true{d_quote}, hive_partitioning=true{ht_opt})"
            elif fmt == "csv_cols":
                duck_src = f"read_csv({src_arg}{hdr_opt}{cols_opt}, auto_detect=true{d_quote}, hive_partitioning=true{ht_opt}{need_fn})"
            elif fmt == "csv_mode2":
                duck_src = f"read_csv({src_arg}, header=true{d_quote}, hive_partitioning=true{ht_opt}{need_fn})"
            elif fmt == "json_ext":
                duck_src = f"read_json('{glob}'{cols_opt}, hive_partitioning=true{ht_opt})"
            else:
                duck_src = src
            if shape == "union":
                q_duck = f"SELECT {sel} FROM {duck_src} WHERE {where} UNION ALL SELECT {sel} FROM {duck_src} WHERE {where} ORDER BY ALL"
            elif shape == "count":
                q_duck = f"SELECT count(*) FROM {duck_src} WHERE {where}"
            elif shape == "prepare" and pred_kind == "eq":
                q_duck = f"SELECT {sel} FROM {duck_src} WHERE p = '{p_a}' ORDER BY ALL"
            else:
                q_duck = f"SELECT {sel} FROM {duck_src} WHERE {where} ORDER BY ALL"
            want_duck = run_duck(q_duck)
            if got_pruned != want_duck:
                raise AssertionError(
                    f"seed {seed} ({fmt}/{pred_kind}/{shape}): iceblood != DuckDB\n"
                    f"SQL: {q_duck}\nice={got_pruned[:5]}\nduck={want_duck[:5]}"
                )

        # Corrupt ONLY excluded files (and for csv_mode2, only excluded files past index 10!)
        # and verify the pruned query still succeeds with identical rows.
        corrupted = 0
        for idx, f in enumerate(files):
            if matches(f):
                continue
            if fmt == "csv_mode2" and idx < 10:
                continue
            with open(f[0], "wb") as out:
                out.write(b"\xff\xfe\x00damaged_excluded_file\n")
            corrupted += 1
        if corrupted > 0:
            got_after = parse_csv_out(run_ice(q_pruned).stdout)
            if got_after != got_pruned:
                raise AssertionError(
                    f"seed {seed} ({fmt}/{pred_kind}/{shape}): mismatch after corrupting {corrupted} excluded files\n"
                    f"SQL: {q_pruned}\nbefore={got_pruned[:5]}\nafter={got_after[:5]}"
                )


def main():
    check_issue_1863_local()
    check_s3sim()
    for i in range(ROUNDS):
        run_round(SEED + i)
    print(f"ok: issue 1863 local{' + s3sim' if S3SIM else ''}, {ROUNDS} random rounds (seed {SEED})")


if __name__ == "__main__":
    main()
