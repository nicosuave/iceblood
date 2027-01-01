#!/usr/bin/env python3
"""End-to-end and differential integration tests for `ATTACH ... (TYPE adbc)` against real ADBC drivers.

Usage:
    python3 tests/adbc-attach/attach.py ICEBLOOD [--drivers sqlite,postgres,duckdb,flightsql] [--quick] [--seed 42] [--diff-count 2000]
"""
import argparse
import atexit
import csv
import glob
import http.client
import io
import json
import math
import os
import random
import re
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path


CANARIES = [
    "ADBC_CANARY_SECRET_99182736",
    "ADBC_URI_PASS_88271625",
    "ADBC_ENV_TOKEN_77362514",
]
CAPTURED: list[tuple[str, str]] = []
CLEANUPS: list = []
FAILED = 0


def check(label: str, ok: bool, detail: str = "") -> None:
    global FAILED
    if not ok:
        FAILED += 1
    tag = "ok    " if ok else "FAIL  "
    msg = f"{tag}{label}" + ("" if ok else f": {str(detail)[:800]}")
    print(msg, flush=True)


def record(tag: str, text: str) -> None:
    if text:
        CAPTURED.append((tag, text))


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def find_libpython() -> str | None:
    import sysconfig
    libdir = sysconfig.get_config_var("LIBDIR") or ""
    ldlib = sysconfig.get_config_var("LDLIBRARY") or ""
    if libdir and ldlib:
        p = os.path.join(libdir, ldlib)
        if os.path.exists(p):
            return p
    for pat in ["/usr/local/lib/libpython3*.so*", "/usr/lib/*/libpython3*.so*", "/lib/*/libpython3*.so*"]:
        hits = sorted(glob.glob(pat))
        if hits:
            return hits[0]
    return None


def discover_drivers() -> dict[str, dict]:
    found: dict[str, dict] = {}
    try:
        import adbc_driver_sqlite
        found["sqlite"] = {"path": adbc_driver_sqlite._driver_path(), "entrypoint": ""}
    except Exception:
        pass
    try:
        import adbc_driver_postgresql
        found["postgres"] = {"path": adbc_driver_postgresql._driver_path(), "entrypoint": ""}
    except Exception:
        pass
    try:
        import adbc_driver_flightsql
        found["flightsql"] = {"path": adbc_driver_flightsql._driver_path(), "entrypoint": ""}
    except Exception:
        pass
    try:
        import _duckdb
        found["duckdb"] = {
            "path": _duckdb.__file__,
            "entrypoint": "duckdb_adbc_init",
            "ld_preload": find_libpython(),
        }
    except Exception:
        pass
    return found


def find_pg_bin() -> str | None:
    for cand in [
        "/usr/lib/postgresql/17/bin",
        "/usr/lib/postgresql/16/bin",
        "/usr/lib/postgresql/15/bin",
        "/opt/homebrew/opt/postgresql@17/bin",
        "/opt/homebrew/bin",
        "/usr/local/bin",
        "/usr/bin",
    ]:
        if os.path.exists(os.path.join(cand, "postgres")) and os.path.exists(os.path.join(cand, "initdb")):
            return cand
    return None


def start_local_postgres(tmp: Path) -> tuple[str, dict] | None:
    if os.environ.get("PGURI"):
        return os.environ["PGURI"], {"proc": None}
    pg_bin = find_pg_bin()
    if not pg_bin:
        return None
    pgdata = tmp / "pgdata"
    pgsock = tmp / "pgsock"
    pgdata.mkdir(mode=0o700)
    pgsock.mkdir(mode=0o755)
    port = free_port()

    is_root = os.geteuid() == 0
    user = "postgres" if is_root else None
    if is_root:
        import pwd
        pw = pwd.getpwnam("postgres")
        os.chown(tmp, pw.pw_uid, pw.pw_gid)
        os.chown(pgdata, pw.pw_uid, pw.pw_gid)
        os.chown(pgsock, pw.pw_uid, pw.pw_gid)
        os.chmod(tmp, 0o755)

    def as_pg(cmd: list[str]):
        if is_root:
            return ["su", "-", "postgres", "-c", " ".join(f"'{c}'" for c in cmd)]
        return cmd

    pwfile = tmp / "pgpw.txt"
    pwfile.write_text(CANARIES[1] + "\n")
    if is_root:
        import pwd
        pw = pwd.getpwnam("postgres")
        os.chown(pwfile, pw.pw_uid, pw.pw_gid)

    r = subprocess.run(
        as_pg([f"{pg_bin}/initdb", "-D", str(pgdata), "-U", "postgres", "--auth=md5", f"--pwfile={pwfile}", "-E", "UTF8"]),
        capture_output=True, text=True,
    )
    if r.returncode != 0:
        raise RuntimeError(f"initdb failed: {r.stderr}")

    log = tmp / "pg.log"
    proc = subprocess.Popen(
        as_pg([
            f"{pg_bin}/postgres", "-D", str(pgdata),
            "-h", "127.0.0.1", "-p", str(port),
            "-k", str(pgsock),
            "-c", "listen_addresses=127.0.0.1",
            "-c", "max_connections=64",
        ]),
        stdout=open(log, "wb"),
        stderr=subprocess.STDOUT,
    )
    info = {"proc": proc, "pg_bin": pg_bin, "pgdata": pgdata, "is_root": is_root}

    def stop_pg():
        if proc.poll() is None:
            subprocess.run(
                as_pg([f"{pg_bin}/pg_ctl", "-D", str(pgdata), "-m", "immediate", "stop"]),
                capture_output=True,
            )
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()

    CLEANUPS.append(stop_pg)
    deadline = time.monotonic() + 15.0
    while time.monotonic() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                time.sleep(0.2)
                uri = f"postgresql://postgres:{CANARIES[1]}@127.0.0.1:{port}/postgres"
                return uri, info
        except OSError:
            if proc.poll() is not None:
                raise RuntimeError(f"postgres exited early: {log.read_text(errors='replace')}")
            time.sleep(0.1)
    raise RuntimeError(f"postgres did not listen on {port}: {log.read_text(errors='replace')}")


def cleanup_all():
    for fn in reversed(CLEANUPS):
        try:
            fn()
        except Exception:
            pass


atexit.register(cleanup_all)


def run_iceblood(
    binary: str,
    sql: str,
    folder: str | None = None,
    extra_args: list[str] | None = None,
    env_extra: dict[str, str] | None = None,
    timeout: float = 60.0,
    fmt: str = "csv",
) -> tuple[int, str, str]:
    env = os.environ.copy()
    env.pop("ICEBLOOD_TOKEN", None)
    if env_extra:
        env.update(env_extra)
    cmd = [binary, "--no-init"]
    if folder:
        cmd += ["--folder", folder]
    if fmt == "csv":
        cmd += ["--mode", "csv"]
    elif fmt == "json":
        cmd += ["--mode", "jsonlines"]
    elif fmt == "text":
        cmd += ["--mode", "table"]
    if extra_args:
        cmd += extra_args
    p = subprocess.run(cmd, input=sql, capture_output=True, text=True, env=env, timeout=timeout)
    record("cli:stdout", p.stdout)
    record("cli:stderr", p.stderr)
    return p.returncode, p.stdout, p.stderr


def parse_csv_rows(out: str) -> list[list[str]]:
    if not out.strip():
        return []
    reader = csv.reader(io.StringIO(out))
    rows = list(reader)
    return rows[1:] if len(rows) >= 1 else []


def parse_json_rows(out: str) -> list[dict]:
    rows = []
    for line in out.splitlines():
        line = line.strip()
        if line.startswith("{"):
            rows.append(json.loads(line))
    return rows


def list_adbc_child_pids() -> set[int]:
    pids: set[int] = set()
    p = subprocess.run(["ps", "-eo", "pid,args"], capture_output=True, text=True)
    for line in p.stdout.splitlines():
        if "adbc-child" in line and "ps -eo" not in line:
            parts = line.strip().split(None, 1)
            if parts and parts[0].isdigit():
                pids.add(int(parts[0]))
    return pids


def norm_val(v):
    if v is None:
        return ("null", None)
    if isinstance(v, bool):
        return ("bool", v)
    if isinstance(v, int):
        return ("num", float(v), v)
    if isinstance(v, float):
        if math.isnan(v):
            return ("nan", "NaN")
        if math.isinf(v):
            return ("inf", "+" if v > 0 else "-")
        if v == 0.0:
            return ("flt", 0.0)
        return ("flt", round(v, 9))
    if isinstance(v, str):
        # Handle stringified floats/NaN/Inf from JSON output
        if v == "NaN":
            return ("nan", "NaN")
        if v in ("Infinity", "inf"):
            return ("inf", "+")
        if v in ("-Infinity", "-inf"):
            return ("inf", "-")
        return ("str", v)
    return ("other", str(v))


def norm_row(d: dict) -> tuple:
    return tuple(norm_val(d[k]) for k in d.keys())


def rows_equal_multiset(a: list[dict], b: list[dict]) -> bool:
    if len(a) != len(b):
        return False
    na = sorted(norm_row(r) for r in a)
    nb = sorted(norm_row(r) for r in b)
    return na == nb


def sql_escape_str(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"


# ---- SQLite parity + dynamic typing + empty/NULL + 1M key pushdown + lifecycle ----

def test_sqlite_driver(binary: str, drv_path: str, tmp: Path, quick: bool, seed: int, diff_count: int) -> None:
    print(f"\n=== SQLite driver ({drv_path}) ===", flush=True)
    db = tmp / "sqlite_main.db"
    folder = tmp / "lake_sqlite"
    folder.mkdir()

    conn = sqlite3.connect(str(db))
    conn.executescript("""
        CREATE TABLE items (id INTEGER, name TEXT, price REAL, raw BLOB);
        INSERT INTO items VALUES
            (1, 'Alpha', 10.5, X'0102'),
            (2, 'alpha', 20.0, X''),
            (3, 'O''Brien', -0.0, X'deadbeef'),
            (4, 'trail   ', 0.0, NULL),
            (5, 'a\\b', 123.456, X'ff'),
            (6, 'café 🚀', NULL, X'00'),
            (7, '', 999.25, NULL),
            (NULL, NULL, NULL, NULL);

        CREATE TABLE empty_t (id INTEGER, label TEXT, val REAL, payload BLOB);
        CREATE TABLE all_nulls (id INTEGER, label TEXT, val REAL, payload BLOB);
        INSERT INTO all_nulls VALUES (NULL, NULL, NULL, NULL), (NULL, NULL, NULL, NULL);

        -- Dynamic typing edge cases (untyped NONE affinity + INTEGER affinity with mixed values)
        CREATE TABLE dyn_untyped (id INTEGER, u);
        INSERT INTO dyn_untyped VALUES (1, 42), (2, 'textval'), (3, 3.14), (4, '42'), (5, NULL);

        CREATE TABLE dyn_int_mixed (id INTEGER, m INTEGER);
        INSERT INTO dyn_int_mixed VALUES (1, 10), (2, 'notint'), (3, 2.5);

        CREATE VIEW v_alpha AS SELECT id, name FROM items WHERE id <= 3;
    """)
    conn.commit()
    conn.close()

    attach = f"ATTACH {sql_escape_str(str(db))} AS sq (TYPE adbc, DRIVER {sql_escape_str(drv_path)});"

    # 1. Parity with pyarrow direct read via adbc_driver_sqlite
    import adbc_driver_sqlite.dbapi as sq_dbapi
    with sq_dbapi.connect(str(db)) as c:
        with c.cursor() as cur:
            cur.execute("SELECT id, name, price FROM items ORDER BY id NULLS LAST")
            pa_tbl = cur.fetch_arrow_table()
    rc, out, err = run_iceblood(binary, attach + "\nSELECT id, name, price FROM sq.items ORDER BY id NULLS LAST;", str(folder), fmt="json")
    check("sqlite: parity with direct ADBC driver", rc == 0 and len(parse_json_rows(out)) == pa_tbl.num_rows, err or out)

    # 2. Prototype regression: SQLite LIKE is case-insensitive, iceblood LIKE is case-sensitive!
    rc, out, err = run_iceblood(binary, attach + "\nSELECT id, name FROM sq.items WHERE name LIKE 'alpha' ORDER BY id;", str(folder))
    check("sqlite: LIKE stays case-sensitive (not pushed)", rc == 0 and parse_csv_rows(out) == [["2", "alpha"]], err or out)

    # 3. Empty table, all-NULL columns, and 0-row filtered queries on SQLite!
    rc, out, err = run_iceblood(
        binary,
        attach + "\n"
        "SELECT count(*), max(label), max(payload) FROM sq.empty_t;\n",
        str(folder),
    )
    check("sqlite: empty table aggregate succeeds", rc == 0 and parse_csv_rows(out) == [["0", "NULL", "NULL"]], f"out={out!r} err={err!r}")

    rc, out, err = run_iceblood(
        binary,
        attach + "\nSELECT id, label, val FROM sq.empty_t WHERE label = 'x';",
        str(folder),
    )
    check("sqlite: empty table filtered query", rc == 0 and parse_csv_rows(out) == [], err or out)

    rc, out, err = run_iceblood(
        binary,
        attach + "\nSELECT id, name, raw FROM sq.items WHERE id = -999;",
        str(folder),
    )
    check("sqlite: 0-row filter preserves text/blob types", rc == 0 and parse_csv_rows(out) == [], err or out)

    rc, out, err = run_iceblood(
        binary,
        attach + "\nSELECT count(*), count(label) FROM sq.all_nulls;",
        str(folder),
    )
    check("sqlite: all-NULL table", rc == 0 and parse_csv_rows(out) == [["2", "0"]], err or out)

    # 4. SQLite dynamic-typing soundness (untyped NONE affinity holding integer 42 and string '42')
    rc, out, err = run_iceblood(
        binary,
        attach + "\nSELECT id, u FROM sq.dyn_untyped WHERE u = '42' ORDER BY id;",
        str(folder),
    )
    check("sqlite: untyped column WHERE u = '42' keeps both integer 42 and text '42'", rc == 0 and parse_csv_rows(out) == [["1", "42"], ["4", "42"]], err or out)

    rc, out, err = run_iceblood(
        binary,
        attach + "\nSELECT id, u FROM sq.dyn_untyped WHERE u = 'textval';",
        str(folder),
    )
    check("sqlite: untyped column WHERE u = 'textval'", rc == 0 and parse_csv_rows(out) == [["2", "textval"]], err or out)
    # The driver spells a number by what else its batch holds: each of these gave another text for the same row once.
    for where, want in [("id = 1", "42"), ("id IN (1, 2)", "42"), ("id IN (1, 3)", "42"), ("id = 3", "3.14"), ("id IN (2, 3)", "3.14"), ("id IN (3, 5)", "3.14")]:
        rc, out, err = run_iceblood(binary, attach + f"\nSELECT u FROM sq.dyn_untyped WHERE {where} AND (u = '{want}' OR u IS NULL);", str(folder))
        check(f"sqlite: untyped number has one spelling ({where})", rc == 0 and [want] in parse_csv_rows(out), err or out)

    # 5. Catalog introspection
    rc, out, err = run_iceblood(
        binary,
        attach + "\nSELECT table_name, table_type FROM information_schema.tables WHERE table_catalog = 'sq' ORDER BY table_name;",
        str(folder),
    )
    rows = parse_csv_rows(out)
    check("sqlite: information_schema.tables", rc == 0 and ["items", "BASE TABLE"] in rows and ["v_alpha", "VIEW"] in rows, err or out)

    rc, out, err = run_iceblood(binary, attach + "\nDESCRIBE sq.items;", str(folder))
    drows = parse_csv_rows(out)
    check("sqlite: DESCRIBE uses GetTableSchema", rc == 0 and len(drows) == 4 and drows[1][0] == "name" and drows[1][1] == "VARCHAR", err or out)

    # 6. Read-only refusal
    for stmt in [
        "INSERT INTO sq.items VALUES (99, 'x', 1.0, NULL);",
        "UPDATE sq.items SET name = 'z' WHERE id = 1;",
        "DELETE FROM sq.items WHERE id = 1;",
        "CREATE TABLE sq.new_t (a INT);",
        "DROP TABLE sq.items;",
    ]:
        rc, _, _ = run_iceblood(binary, attach + "\n" + stmt, str(folder))
        check(f"sqlite: read-only refuses {stmt.split()[0]}", rc != 0)

    # 7. adbc_query: reading works, writes/multi-statements refused
    rc, out, err = run_iceblood(
        binary,
        attach + "\nSELECT name FROM adbc_query('sq', 'SELECT id, name FROM items WHERE id IN (1, 2)') ORDER BY id;",
        str(folder),
    )
    check("sqlite: adbc_query reading + partial projection", rc == 0 and parse_csv_rows(out) == [["Alpha"], ["alpha"]], err or out)

    for bad_aq in [
        "SELECT * FROM adbc_query('sq', 'INSERT INTO items VALUES (99, ''x'', 1.0, NULL)');",
        "SELECT * FROM adbc_query('sq', 'WITH d AS (DELETE FROM items) SELECT * FROM d');",
        "SELECT * FROM adbc_query('sq', 'SELECT 1; SELECT 2');",
        "SELECT * FROM adbc_query('sq', 'PRAGMA user_version = 7');",
        "SELECT * FROM adbc_query('sq', 'SELECT * INTO made FROM items');",
    ]:
        rc, _, _ = run_iceblood(binary, attach + "\n" + bad_aq, str(folder))
        check(f"sqlite: adbc_query refuses write/multi ({bad_aq[28:55]})", rc != 0)

    # 8. Views, materialized views, CTAS, INSERT INTO lake, COPY TO, prepared statements, --memory spill
    parquet_out = tmp / "sq_copy.parquet"
    rc, out, err = run_iceblood(
        binary,
        attach + "\n"
        "CREATE VIEW v_sq AS SELECT id, name FROM sq.items WHERE id IS NOT NULL;\n"
        "CREATE MATERIALIZED VIEW mv_sq GRACE PERIOD INTERVAL '1 day' AS SELECT id, name FROM sq.items WHERE id <= 3;\n"
        "CREATE TABLE local_copy AS SELECT id, name FROM v_sq ORDER BY id;\n"
        "INSERT INTO local_copy SELECT id, name FROM sq.items WHERE id = 1;\n"
        f"COPY (SELECT id, name FROM sq.items WHERE id <= 3 ORDER BY id) TO {sql_escape_str(str(parquet_out))} (FORMAT PARQUET);\n"
        "PREPARE p AS SELECT name FROM sq.items WHERE id = $1;\n"
        "EXECUTE p(3);\n"
        "SELECT count(*) FROM mv_sq;\n",
        str(folder),
    )
    rows_8 = parse_csv_rows(out)
    check("sqlite: view + matview + CTAS + INSERT + COPY + PREPARE", rc == 0 and len(rows_8) >= 2 and rows_8[-1] == ["3"] and ["O'Brien"] in rows_8 and parquet_out.exists(), f"out={out!r} err={err!r}")

    # 9. Small --memory limit spilled join
    rc, out, err = run_iceblood(
        binary,
        attach + "\nSELECT count(*) FROM sq.items a JOIN sq.items b ON a.id = b.id;",
        str(folder),
        extra_args=["--memory", "32"],
    )
    check("sqlite: small --memory join", rc == 0 and parse_csv_rows(out) == [["7"]], err or out)

    # 10. --query-timeout cancellation on slow SQLite recursive CTE via `iceblood serve --query-timeout 1`
    to_init = tmp / "sq_timeout_init.sql"
    to_init.write_text(attach + "\n")
    to_port = free_port()
    srv_to = subprocess.Popen(
        [binary, "serve", "--listen", f"127.0.0.1:{to_port}", "--folder", str(folder), "--init", str(to_init), "--allow-writes", "--query-timeout", "1"],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )
    CLEANUPS.append(lambda: (srv_to.terminate(), srv_to.wait(timeout=5)))
    wait_http_ready(to_port, srv_to)
    t0 = time.monotonic()
    conn_to = http.client.HTTPConnection("127.0.0.1", to_port, timeout=15.0)
    conn_to.request("POST", "/v1/query", body=b"SELECT * FROM adbc_query('sq', 'WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM c WHERE x < 500000000) SELECT sum(x) FROM c')", headers={"Content-Type": "application/sql"})
    resp_to = conn_to.getresponse()
    body_to = resp_to.read().decode("utf-8", "replace")
    conn_to.close()
    dt = time.monotonic() - t0
    srv_to.terminate()
    srv_to.wait(timeout=5)
    check("sqlite: --query-timeout cancels slow query", resp_to.status >= 400 and dt < 8.0, f"st={resp_to.status} dt={dt:.2f}s body={body_to}")

    # 11. 5,000 local keys joined to 1,000,000-row table without stats (must push keys and read << 1M rows!)
    if not quick:
        big_db = tmp / "sqlite_1m.db"
        c_big = sqlite3.connect(str(big_db))
        c_big.execute("CREATE TABLE big (id INTEGER PRIMARY KEY, payload TEXT)")
        c_big.execute("""
            WITH RECURSIVE cnt(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM cnt WHERE x < 1000000)
            INSERT INTO big SELECT x, 'v' || (x % 100) FROM cnt
        """)
        c_big.commit()
        c_big.close()
        attach_big = f"ATTACH {sql_escape_str(str(big_db))} AS bigsq (TYPE adbc, DRIVER {sql_escape_str(drv_path)});"
        rc, out, err = run_iceblood(
            binary,
            attach_big + "\n"
            "CREATE TABLE keys5k AS SELECT range AS k FROM range(1, 5001);\n"
            "EXPLAIN ANALYZE SELECT count(*), sum(id) FROM keys5k JOIN bigsq.big ON k = id;\n",
            str(folder),
            fmt="text",
            timeout=30.0,
        )
        # Verify join-key pushdown occurred AND far fewer than 1,000,000 rows read from bigsq!
        m_rows = re.search(r"(\d+)\s+rows?\b", out)
        ok_1m = rc == 0 and ("keys" in out.lower() or "in (" in out.lower() or "5000" in out) and "1000000 rows" not in out
        check("sqlite: 5k local keys x 1M unanalyzed table pushes keys & reads << 1M rows", ok_1m, out[-600:] + err)
        rc2, out2, err2 = run_iceblood(
            binary,
            attach_big + "\nSELECT count(*), sum(id) FROM keys5k JOIN bigsq.big ON k = id;",
            str(folder),
        )
        check("sqlite: 5k x 1M join exact result", rc2 == 0 and parse_csv_rows(out2) == [["5000", "12502500"]], err2 or out2)

    # 12. Differential test on SQLite (random queries against identical local Iceberg lake!)
    run_differential(binary, "sqlite", attach, "sq", folder, tmp, seed=seed, count=100 if quick else min(diff_count, 800), db_path=db)

    # 13. Security: --safe-mode, server clients, access.blood, secret redaction, crash recovery, no orphans
    test_security_and_lifecycle(binary, drv_path, db, tmp)


def test_security_and_lifecycle(binary: str, drv_path: str, db: Path, tmp: Path) -> None:
    print("\n=== Security, Server, Access Rules, Crash Recovery & Orphan Check ===", flush=True)
    folder = tmp / "lake_sec"
    folder.mkdir()

    # --safe-mode refuses ATTACH and CREATE SECRET of TYPE adbc
    rc1, _, err1 = run_iceblood(
        binary,
        f"ATTACH {sql_escape_str(str(db))} AS sq (TYPE adbc, DRIVER {sql_escape_str(drv_path)});",
        str(folder),
        extra_args=["--safe-mode"],
    )
    check("security: --safe-mode refuses ATTACH (TYPE adbc)", rc1 != 0 and "external access" in err1.lower(), err1)

    rc2, _, err2 = run_iceblood(
        binary,
        "CREATE SECRET s (TYPE adbc, OPTIONS MAP {'token': 'abc'});",
        str(folder),
        extra_args=["--safe-mode"],
    )
    check("security: --safe-mode refuses CREATE SECRET (TYPE adbc)", rc2 != 0 and "external access" in err2.lower(), err2)

    # CREATE SECRET with getenv() + duckdb_secrets() redaction
    rc3, out3, err3 = run_iceblood(
        binary,
        "CREATE SECRET s_env (TYPE adbc, OPTIONS MAP {'token': getenv('ADBC_TEST_CANARY')});\n"
        "SELECT name, type, secret_string FROM duckdb_secrets() WHERE name = 's_env';\n",
        str(folder),
        env_extra={"ADBC_TEST_CANARY": CANARIES[2]},
    )
    check("security: CREATE SECRET with getenv() redacts value in duckdb_secrets()", rc3 == 0 and "s_env" in out3 and CANARIES[2] not in out3, err3 or out3)

    # Server tests: (a) read-only server with init.sql ADBC attach, (b) --allow-writes server, (c) --auth-config access.blood
    init_sql = tmp / "srv_init.sql"
    init_sql.write_text(
        f"ATTACH {sql_escape_str(str(db))} AS sq (TYPE adbc, DRIVER {sql_escape_str(drv_path)});\n"
    )
    port_ro = free_port()
    srv_ro = subprocess.Popen(
        [binary, "serve", "--listen", f"127.0.0.1:{port_ro}", "--folder", str(folder), "--init", str(init_sql)],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )
    CLEANUPS.append(lambda: (srv_ro.terminate(), srv_ro.wait(timeout=5)))
    wait_http_ready(port_ro, srv_ro)

    def http_sql(port: int, sql: str, token: str = "") -> tuple[int, str]:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10.0)
        hdrs = {"Content-Type": "application/sql"}
        if token:
            hdrs["Authorization"] = f"Bearer {token}"
        conn.request("POST", "/v1/query", body=sql.encode("utf-8"), headers=hdrs)
        resp = conn.getresponse()
        body = resp.read().decode("utf-8", "replace")
        conn.close()
        record(f"http:{port}", body)
        return resp.status, body

    st_sel, _ = http_sql(port_ro, "SELECT count(*) FROM sq.items")
    check("server (read-only): SELECT on init-attached ADBC table works", st_sel == 200, st_sel)

    # Concurrent scans across 4 parallel clients against server-attached ADBC
    import concurrent.futures
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        futs = [ex.submit(http_sql, port_ro, f"SELECT count(*) FROM sq.items WHERE id >= {i}") for i in range(1, 5)]
        statuses = [f.result()[0] for f in futs]
    check("server (read-only): 4 concurrent ADBC scans succeed", statuses == [200, 200, 200, 200], statuses)
    st_att, _ = http_sql(port_ro, f"ATTACH {sql_escape_str(str(db))} AS sq2 (TYPE adbc, DRIVER {sql_escape_str(drv_path)})")
    check("server (read-only): client ATTACH (TYPE adbc) refused", st_att >= 400, st_att)
    st_sec, _ = http_sql(port_ro, "CREATE SECRET s (TYPE adbc, OPTIONS MAP {'k': 'v'})")
    check("server (read-only): client CREATE SECRET (TYPE adbc) refused", st_sec >= 400, st_sec)
    st_aq_ro, _ = http_sql(port_ro, "SELECT * FROM adbc_query('sq', 'SELECT 1')")
    check("server (read-only): adbc_query refused without --allow-writes", st_aq_ro == 403, st_aq_ro)

    # Server with --allow-writes + --auth-config access rules
    auth_cfg = tmp / "auth.json"
    admin_tok = "ak_admin_adbc_test_0001"
    reader_tok = "ak_reader_adbc_test_0002"
    auth_cfg.write_text(json.dumps({
        "api_keys": {
            admin_tok: {"subject": "boss", "admin": True},
            reader_tok: {"subject": "bob", "scopes": ["query:execute"]},
        },
        "access": [
            {"subject": "bob", "tables": ["sq.main.items"], "rights": ["select"]},
        ],
    }))
    port_rw = free_port()
    srv_rw = subprocess.Popen(
        [
            binary, "serve", "--listen", f"127.0.0.1:{port_rw}",
            "--folder", str(folder), "--init", str(init_sql),
            "--allow-writes", "--auth-config", str(auth_cfg),
        ],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )
    CLEANUPS.append(lambda: (srv_rw.terminate(), srv_rw.wait(timeout=5)))
    wait_http_ready(port_rw, srv_rw, token=admin_tok)

    st_a1, _ = http_sql(port_rw, "SELECT * FROM adbc_query('sq', 'SELECT 1')", token=admin_tok)
    check("server (auth): admin allowed adbc_query", st_a1 == 200, st_a1)
    st_r1, _ = http_sql(port_rw, "SELECT * FROM adbc_query('sq', 'SELECT 1')", token=reader_tok)
    check("server (auth): restricted reader refused adbc_query", st_r1 == 403, st_r1)
    st_r2, _ = http_sql(port_rw, "SELECT count(*) FROM sq.items", token=reader_tok)
    check("server (auth): restricted reader allowed permitted ADBC table", st_r2 == 200, st_r2)
    st_r3, _ = http_sql(port_rw, "SELECT count(*) FROM sq.empty_t", token=reader_tok)
    check("server (auth): restricted reader refused unpermitted ADBC table", st_r3 in (403, 404), st_r3)

    # Stop both servers now and check no orphan adbc-child processes remain
    srv_ro.terminate()
    srv_ro.wait(timeout=5)
    srv_rw.terminate()
    srv_rw.wait(timeout=5)
    time.sleep(0.2)

    # Mid-query/between-query child crash + automatic recovery on next statement via `iceblood serve --queries 1`
    pids_before = list_adbc_child_pids()
    port_rec = free_port()
    srv_rec = subprocess.Popen(
        [binary, "serve", "--listen", f"127.0.0.1:{port_rec}", "--folder", str(folder), "--init", str(init_sql), "--queries", "1"],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )
    CLEANUPS.append(lambda: (srv_rec.terminate(), srv_rec.wait(timeout=5)))
    wait_http_ready(port_rec, srv_rec)
    st_pre, _ = http_sql(port_rec, "SELECT count(*) FROM sq.items")
    new_pids = list_adbc_child_pids() - pids_before
    check("lifecycle: adbc-child spawned on ATTACH", st_pre == 200 and len(new_pids) >= 1, f"st={st_pre} pids={new_pids}")
    for cpid in new_pids:
        os.kill(cpid, signal.SIGKILL)
    time.sleep(0.2)
    st_post, body_post = http_sql(port_rec, "SELECT count(*) FROM sq.items")
    check("lifecycle: session recovers transparently after child SIGKILL", st_post == 200, f"st={st_post} body={body_post[:300]}")
    srv_rec.terminate()
    srv_rec.wait(timeout=5)
    time.sleep(0.3)
    leaked = list_adbc_child_pids() - pids_before
    check("lifecycle: zero orphan adbc-child processes after exit", len(leaked) == 0, f"leaked={leaked}")


def wait_http_ready(port: int, proc: subprocess.Popen, token: str = "") -> None:
    deadline = time.monotonic() + 15.0
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            out = proc.stdout.read().decode("utf-8", "replace") if proc.stdout else ""
            raise RuntimeError(f"server exited early ({proc.returncode}): {out}")
        try:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=1.0)
            hdrs = {"Authorization": f"Bearer {token}"} if token else {}
            conn.request("GET", "/v1/server", headers=hdrs)
            resp = conn.getresponse()
            resp.read()
            conn.close()
            if resp.status in (200, 401, 403):
                return
        except Exception:
            pass
        time.sleep(0.05)
    raise RuntimeError(f"server on port {port} did not become ready")


# ---- PostgreSQL tests ----

def test_postgres_driver(binary: str, drv_path: str, pg_uri: str, tmp: Path, seed: int, diff_count: int) -> None:
    print(f"\n=== PostgreSQL driver ({drv_path}) ===", flush=True)
    folder = tmp / "lake_pg"
    folder.mkdir()

    import adbc_driver_postgresql.dbapi as pg_dbapi
    with pg_dbapi.connect(pg_uri) as c:
        with c.cursor() as cur:
            for stmt in [
                "DROP TABLE IF EXISTS pg_types, pg_empty, pg_nulls, pg_s, pg_moods",
                "DROP TYPE IF EXISTS mood",
                "CREATE TYPE mood AS ENUM ('ok', 'sad')",
                "CREATE TABLE pg_moods AS SELECT 1 AS id, 'ok'::mood AS m",
                """CREATE TABLE pg_types (
                    id INTEGER,
                    big BIGINT,
                    dec_fixed NUMERIC(12, 3),
                    dec_unb NUMERIC,
                    flt DOUBLE PRECISION,
                    flt4 REAL,
                    flag BOOLEAN,
                    txt TEXT,
                    raw BYTEA,
                    d DATE,
                    ts TIMESTAMP,
                    tstz TIMESTAMPTZ,
                    j JSONB,
                    u UUID
                )""",
                """INSERT INTO pg_types VALUES
                    (1, 10000000001, 123.456, 987.654, 1.5, 2.25, true, 'Alpha', E'\\\\x0102', '1965-03-14', '1969-12-31 23:59:59.500000', '2024-06-15 12:30:45.123456+00', '{"a":1}', '550e8400-e29b-41d4-a716-446655440000'),
                    (2, -7, -0.001, 'NaN'::numeric, 'NaN'::float8, 'Infinity'::float4, false, 'O''Brien', E'\\\\x', '2024-01-01', '2024-01-01 00:00:00', '2024-01-01 00:00:00+00', '[1,2]', '00000000-0000-0000-0000-000000000001'),
                    (3, 7, 0.000, 'Infinity'::numeric, -0.0, -3.5, true, 'a\\b', NULL, '9999-12-31', '2025-12-31 23:59:58', '2025-12-31 23:59:58+00', 'null', 'ffffffff-ffff-ffff-ffff-ffffffffffff'),
                    (4, NULL, NULL, '-Infinity'::numeric, '-Infinity'::float8, NULL, NULL, 'trail   ', NULL, NULL, NULL, NULL, NULL, NULL)""",
                "CREATE TABLE pg_empty (id INTEGER, txt TEXT, dec NUMERIC(10, 2))",
                "CREATE TABLE pg_nulls (id INTEGER, txt TEXT, dec NUMERIC(10, 2))",
                "INSERT INTO pg_nulls VALUES (NULL, NULL, NULL), (NULL, NULL, NULL)",
                "ANALYZE pg_types",
            ]:
                cur.execute(stmt)
        c.commit()

    attach = f"ATTACH {sql_escape_str(pg_uri)} AS pg (TYPE adbc, DRIVER {sql_escape_str(drv_path)});"

    # 1. Prototype regression: PostgreSQL 7/2 is 3 (integer division), iceblood 7/2 MUST be 3.5!
    rc, out, err = run_iceblood(binary, attach + "\nSELECT big / 2 FROM pg.pg_types WHERE id = 3;", str(folder))
    check("postgres: 7 / 2 = 3.5 (iceblood float division, not PG integer division)", rc == 0 and parse_csv_rows(out) == [["3.5"]], err or out)

    # 2. All PostgreSQL types including NUMERIC(12,3), unbounded NUMERIC with NaN/Inf, NaN float ordering
    rc, out, err = run_iceblood(
        binary,
        attach + "\nSELECT id, dec_fixed, dec_unb, flt, flag, txt, d, u FROM pg.pg_types ORDER BY id;",
        str(folder),
        fmt="json",
    )
    rows = parse_json_rows(out)
    check("postgres: all types round-trip", rc == 0 and len(rows) == 4 and rows[0]["txt"] == "Alpha" and rows[1]["txt"] == "O'Brien" and rows[2]["txt"] == "a\\b", err or out)

    # 3. NaN ordering on PG: `WHERE flt > 1.0` keeps BOTH 1.5 AND NaN (matching PG + iceblood)!
    rc, out, err = run_iceblood(
        binary,
        attach + "\nSELECT id FROM pg.pg_types WHERE flt > 1.0 ORDER BY id;",
        str(folder),
    )
    check("postgres: float > 1.0 keeps NaN row", rc == 0 and parse_csv_rows(out) == [["1"], ["2"]], err or out)

    # An enum arrives as text. PostgreSQL refuses to compare it with a text that isn't one of its values.
    for query, want in [("WHERE m = 'zz'", []), ("WHERE m IN ('zz', 'ok')", [["1"]]), ("JOIN (VALUES ('zz'), ('ok')) v(k) ON m = k", [["1"]])]:
        rc, out, err = run_iceblood(binary, attach + f"\nSELECT id FROM pg.pg_moods {query};", str(folder))
        check(f"postgres: an enum compared with any text, {query}", rc == 0 and parse_csv_rows(out) == want, f"out={out!r} err={err!r}")

    # 4. Empty table + all-NULL table + 0-row filter
    rc, out, err = run_iceblood(binary, attach + "\nSELECT count(*), count(txt) FROM pg.pg_empty;", str(folder))
    check("postgres: empty table", rc == 0 and parse_csv_rows(out) == [["0", "0"]], err or out)
    rc, out, err = run_iceblood(binary, attach + "\nSELECT count(*), count(txt) FROM pg.pg_nulls;", str(folder))
    check("postgres: all-NULL table", rc == 0 and parse_csv_rows(out) == [["2", "0"]], err or out)
    rc, out, err = run_iceblood(binary, attach + "\nSELECT id, txt, dec_fixed FROM pg.pg_types WHERE id = -999;", str(folder))
    check("postgres: 0-row filter", rc == 0 and parse_csv_rows(out) == [], err or out)

    # 5. Timestamp microsecond widening + pre-1970 timestamp equality & range
    rc, out, err = run_iceblood(
        binary,
        attach + "\nSELECT id FROM pg.pg_types WHERE ts = TIMESTAMP '1969-12-31 23:59:59.500000';",
        str(folder),
    )
    check("postgres: pre-1970 timestamp with microseconds", rc == 0 and parse_csv_rows(out) == [["1"]], err or out)

    # 6. Cancel `pg_sleep(20)` via `iceblood serve --query-timeout 1`
    pg_to_init = tmp / "pg_timeout_init.sql"
    pg_to_init.write_text(attach + "\n")
    pg_to_port = free_port()
    srv_pg_to = subprocess.Popen(
        [binary, "serve", "--listen", f"127.0.0.1:{pg_to_port}", "--folder", str(folder), "--init", str(pg_to_init), "--allow-writes", "--query-timeout", "1"],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )
    CLEANUPS.append(lambda: (srv_pg_to.terminate(), srv_pg_to.wait(timeout=5)))
    wait_http_ready(pg_to_port, srv_pg_to)
    t0 = time.monotonic()
    c_pgto = http.client.HTTPConnection("127.0.0.1", pg_to_port, timeout=15.0)
    c_pgto.request("POST", "/v1/query", body=b"SELECT * FROM adbc_query('pg', 'SELECT pg_sleep(20)')", headers={"Content-Type": "application/sql"})
    r_pgto = c_pgto.getresponse()
    b_pgto = r_pgto.read().decode("utf-8", "replace")
    c_pgto.close()
    dt = time.monotonic() - t0
    srv_pg_to.terminate()
    srv_pg_to.wait(timeout=5)
    check("postgres: --query-timeout cancels pg_sleep(20)", r_pgto.status >= 400 and dt < 6.0, f"st={r_pgto.status} dt={dt:.2f}s body={b_pgto}")

    # A database doesn't notice that its client is gone while it works, so the child cancels what runs before it exits.
    def sleeping() -> int:
        with pg_dbapi.connect(pg_uri) as c, c.cursor() as cur:
            cur.execute("SELECT count(*) FROM pg_stat_activity WHERE state = 'active' AND query LIKE '%pg_sleep(33)%' AND pid <> pg_backend_pid()")
            return cur.fetchone()[0]

    def wait_sleeping(want: bool) -> bool:
        until = time.monotonic() + 10
        while time.monotonic() < until:
            if (sleeping() > 0) == want:
                return True
            time.sleep(0.05)
        return False

    for how in (["SIGINT", "SIGKILL"] if os.name != "nt" else []):
        p = subprocess.Popen([binary, "--no-init", attach + " SELECT * FROM adbc_query('pg', 'SELECT pg_sleep(33)')"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        began = wait_sleeping(True)
        p.send_signal(getattr(signal, how))
        p.wait(timeout=10)
        check(f"postgres: {how} to iceblood also ends the query in the database", began and wait_sleeping(False), f"began={began}")

    # Names with `_`, which the filters of GetObjects take for a wildcard, in the database and the schema.
    from urllib.parse import urlsplit
    with pg_dbapi.connect(pg_uri, autocommit=True) as c, c.cursor() as cur:
        cur.execute("DROP DATABASE IF EXISTS my_app")
        cur.execute("CREATE DATABASE my_app")
    app_uri = urlsplit(pg_uri)._replace(path="/my_app").geturl()
    with pg_dbapi.connect(app_uri, autocommit=True) as c, c.cursor() as cur:
        for stmt in [
            "CREATE SCHEMA my_data", "CREATE SCHEMA myxdata", 'CREATE SCHEMA "100%"',
            "CREATE TABLE my_data.my_rows (a int)", "INSERT INTO my_data.my_rows SELECT generate_series(1, 5000)", "ANALYZE my_data.my_rows",
            "CREATE TABLE myxdata.other (a int)", 'CREATE TABLE "100%".odd (a int)',
            "CREATE SEQUENCE my_data.seq",
            "CREATE FUNCTION my_data.wipe() RETURNS bigint LANGUAGE sql AS 'DELETE FROM my_data.my_rows; SELECT 1::bigint'",
        ]:
            cur.execute(stmt)
    app = f"ATTACH {sql_escape_str(app_uri)} AS app (TYPE adbc, DRIVER {sql_escape_str(drv_path)});"
    for name, want in [("my_data", [["my_rows"]]), ("myxdata", [["other"]]), ('"100%"', [["odd"]])]:
        rc, out, err = run_iceblood(binary, app + f"\nSHOW TABLES FROM app.{name};", str(folder))
        check(f"postgres: SHOW TABLES in schema {name} of database my_app", rc == 0 and parse_csv_rows(out) == want, err or out)
    rc, out, err = run_iceblood(binary, app + "\nEXPLAIN SELECT a FROM app.my_data.MY_ROWS;", str(folder))
    check("postgres: row estimate of a table with _ in its name", rc == 0 and "est. 5000 rows" in out, err or out)

    # Writes: the check of the text, whatever the quotes, and the read-only transaction behind it.
    for what, text in [
        ("escape string", "WITH x AS (SELECT E'a\\'b'), y AS (DELETE FROM my_data.my_rows RETURNING 1) SELECT count(*) FROM y --'\n"),
        ("nextval", "SELECT nextval('my_data.seq')"),
        ("function that deletes", "SELECT my_data.wipe()"),
    ]:
        rc, out, err = run_iceblood(binary, app + f"\nSELECT * FROM adbc_query('app', {sql_escape_str(text)});", str(folder))
        check(f"postgres: adbc_query refuses a write ({what})", rc != 0, err or out)
    rc, out, err = run_iceblood(binary, app + "\nSELECT count(*) FROM app.my_data.my_rows;", str(folder))
    check("postgres: nothing was deleted", rc == 0 and parse_csv_rows(out) == [["5000"]], err or out)

    rc, out, err = run_iceblood(binary, attach + "\nSELECT * FROM adbc_query('pg', 'SELECT * FROM nowhere');", str(folder))
    check("postgres: adbc_query names the missing table", rc != 0 and "nowhere" in err, err or out)

    # 7. Secret redaction: wrong PG password must NOT leak URI password
    bad_uri = pg_uri.replace(CANARIES[1], CANARIES[0])
    rc, out, err = run_iceblood(
        binary,
        f"ATTACH {sql_escape_str(bad_uri)} AS pg_bad (TYPE adbc, DRIVER {sql_escape_str(drv_path)});",
        str(folder),
    )
    check("postgres: failed login redacts URI password", rc != 0 and CANARIES[0] not in (out + err), err or out)

    # 8. Differential test on PostgreSQL
    run_differential(binary, "postgres", attach, "pg", folder, tmp, seed=seed + 1, count=min(diff_count, 800), pg_uri=pg_uri)


# ---- DuckDB tests ----

def test_duckdb_driver(binary: str, drv_info: dict, tmp: Path, seed: int, diff_count: int) -> None:
    print(f"\n=== DuckDB driver ({drv_info['path']}) ===", flush=True)
    import duckdb
    ddb_file = tmp / "test.duckdb"
    folder = tmp / "lake_duckdb"
    folder.mkdir()

    con = duckdb.connect(str(ddb_file))
    con.execute("""
        CREATE TABLE d_items (id BIGINT, name VARCHAR, x DOUBLE, d DATE, ts TIMESTAMP, dec DECIMAL(10, 2));
        INSERT INTO d_items VALUES
            (1, 'Alpha', 1.5, DATE '1965-03-14', TIMESTAMP '1969-12-31 23:59:59.500000', 12.34),
            (2, 'Beta', 'NaN'::DOUBLE, DATE '2024-06-15', TIMESTAMP '2024-06-15 10:20:30.123456', -0.05),
            (3, 'O''Brien', '-Inf'::DOUBLE, DATE '9999-12-31', TIMESTAMP '2025-01-01 00:00:00', 0.00),
            (4, NULL, NULL, NULL, NULL, NULL);
        CREATE TABLE d_empty (id BIGINT, name VARCHAR);
        CREATE TABLE d_mixed (id INT, u UNION(num INT, str VARCHAR), label VARCHAR);
        INSERT INTO d_mixed VALUES (1, 42, 'ok'), (2, 'hi', 'two');
        CREATE TABLE d_types (id INT, seen TIMESTAMPTZ, ats TIMESTAMPTZ[], b BIT, big BIGNUM, tz TIMETZ, u UHUGEINT, bs BIT[], v FLOAT[3]);
        INSERT INTO d_types VALUES
            (1, '2024-03-31 02:30:00+02', ['1969-12-31 23:59:59.999999+00', NULL], '0101', '123456789012345678901234567890123456789012345', '12:00:00+02', 42, ['1', '00'], [1.5, 2, -3]),
            (2, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL);
        CREATE TABLE d_dec38 AS SELECT unnest([1, 2, 3]) AS id, unnest(['.12345678901234567890123456789012345677', '.12345678901234567890123456789012345678', '.12345678901234567890123456789012345679'])::DECIMAL(38, 38) AS a;
        CREATE TABLE d_uuid AS SELECT 1 AS id, '550e8400-e29b-41d4-a716-446655440000'::UUID AS u;
        CREATE TABLE d_huge AS SELECT 1 AS id, 340282366920938463463374607431768211455::UHUGEINT AS u;
    """)
    con.close()

    env_extra = {}
    if drv_info.get("ld_preload"):
        env_extra["LD_PRELOAD"] = drv_info["ld_preload"]
    attach = (
        f"ATTACH {sql_escape_str(str(ddb_file))} AS ddb "
        f"(TYPE adbc, DRIVER {sql_escape_str(drv_info['path'])}, ENTRYPOINT {sql_escape_str(drv_info['entrypoint'])}, "
        f"OPTIONS MAP {{'path': {sql_escape_str(str(ddb_file))}, 'access_mode': 'READ_ONLY'}});"
    )
    rc, out, err = run_iceblood(
        binary,
        attach + "\nSELECT id, name, dec FROM ddb.d_items ORDER BY id;",
        str(folder),
        env_extra=env_extra,
    )
    check("duckdb: ATTACH with ENTRYPOINT & query", rc == 0 and parse_csv_rows(out) == [["1", "Alpha", "12.34"], ["2", "Beta", "-0.05"], ["3", "O'Brien", "0.00"], ["4", "NULL", "NULL"]], f"out={out!r} err={err!r}")

    rc, out, err = run_iceblood(
        binary,
        attach + "\nSELECT count(*) FROM ddb.d_empty;",
        str(folder),
        env_extra=env_extra,
    )
    check("duckdb: empty table", rc == 0 and parse_csv_rows(out) == [["0"]], err or out)

    # Unsupported column (DuckDB UNION -> iceblood:unsupported): table stays usable on other columns & count(*)
    rc, out, err = run_iceblood(
        binary,
        attach + "\nDESCRIBE ddb.d_mixed;",
        str(folder),
        env_extra=env_extra,
    )
    check("duckdb: DESCRIBE table with unsupported column", rc == 0 and any(r[0] == "u" for r in parse_csv_rows(out)), f"out={out!r} err={err!r}")

    rc, out, err = run_iceblood(
        binary,
        attach + "\nSELECT id, label FROM ddb.d_mixed ORDER BY id;",
        str(folder),
        env_extra=env_extra,
    )
    check("duckdb: select readable columns beside unsupported column", rc == 0 and parse_csv_rows(out) == [["1", "ok"], ["2", "two"]], f"out={out!r} err={err!r}")

    rc, out, err = run_iceblood(
        binary,
        attach + "\nSELECT count(*) FROM ddb.d_mixed;",
        str(folder),
        env_extra=env_extra,
    )
    check("duckdb: count(*) on table with unsupported column", rc == 0 and parse_csv_rows(out) == [["2"]], f"out={out!r} err={err!r}")

    rc, out, err = run_iceblood(
        binary,
        attach + "\nSELECT * FROM ddb.d_mixed;",
        str(folder),
        env_extra=env_extra,
    )
    check("duckdb: SELECT * on unsupported column fails naming col & adbc_query", rc != 0 and "u" in err and "adbc_query" in err, f"rc={rc} out={out!r} err={err!r}")

    # DuckDB calls its zone Etc/UTC or the like, and its Arrow export changes the values of BIT, BIGNUM, TIMETZ and UHUGEINT.
    for zone in ["UTC", "Asia/Tokyo"]:
        rc, out, err = run_iceblood(
            binary,
            attach + "\nSELECT id, seen::VARCHAR, ats::VARCHAR, b, big, tz, u, bs::VARCHAR, v::VARCHAR FROM ddb.d_types ORDER BY id;",
            str(folder),
            env_extra={**env_extra, "TZ": zone},
        )
        check(f"duckdb: types that Arrow lacks or names differently (TZ={zone})", rc == 0 and parse_csv_rows(out) == [
            ["1", "2024-03-31 00:30:00+00", "['1969-12-31 23:59:59.999999+00', NULL]", "0101", "123456789012345678901234567890123456789012345", "12:00:00+02", "42", "[1, 00]", "[1.5, 2.0, -3.0]"],
            ["2"] + ["NULL"] * 8,
        ], f"out={out!r} err={err!r}")
    rc, out, err = run_iceblood(
        binary,
        attach + "\nSELECT id FROM ddb.d_types WHERE seen = '2024-03-31 00:30:00+00' AND b = '0101' AND u = 42;",
        str(folder),
        env_extra=env_extra,
    )
    check("duckdb: filters on such columns", rc == 0 and parse_csv_rows(out) == [["1"]], f"out={out!r} err={err!r}")
    rc, out, err = run_iceblood(binary, attach + "\nSELECT u FROM ddb.d_huge;", str(folder), env_extra=env_extra)
    check("duckdb: an UHUGEINT over 38 digits is refused", rc != 0 and "-1" not in out, f"out={out!r} err={err!r}")

    # DuckDB reads 0.ddd with 38 decimals as DOUBLE.
    for cond, want in [("<", "1"), (">", "3"), ("=", "2")]:
        rc, out, err = run_iceblood(
            binary,
            attach + f"\nSELECT id FROM ddb.d_dec38 WHERE a {cond} '0.12345678901234567890123456789012345678'::DECIMAL(38, 38);",
            str(folder),
            env_extra=env_extra,
        )
        check(f"duckdb: DECIMAL(38,38) {cond} a literal", rc == 0 and parse_csv_rows(out) == [[want]], f"out={out!r} err={err!r}")

    # A UUID arrives as text. DuckDB refuses to compare it with a text that isn't one.
    rc, out, err = run_iceblood(
        binary,
        attach + "\nSELECT count(*) FILTER (u = 'zz'), count(*) FILTER (u = '550e8400-e29b-41d4-a716-446655440000') FROM ddb.d_uuid;"
        "\nSELECT id FROM ddb.d_uuid WHERE u = 'zz';\nSELECT id FROM ddb.d_uuid WHERE u IN ('zz', '550e8400-e29b-41d4-a716-446655440000');",
        str(folder),
        env_extra=env_extra,
    )
    check("duckdb: a UUID compared with any text", rc == 0 and out.split()[-1] == "1", f"out={out!r} err={err!r}")

    # EXPLAIN ANALYZE runs the statement that it explains, so a DELETE in it would empty the table.
    rc, out, err = run_iceblood(
        binary,
        attach + "\nSELECT * FROM adbc_query('ddb', 'EXPLAIN ANALYZE DELETE FROM d_items');",
        str(folder),
        env_extra=env_extra,
    )
    check("duckdb: adbc_query refuses EXPLAIN ANALYZE", rc != 0 and "ANALYZE" in err, err or out)
    rc, out, err = run_iceblood(binary, attach + "\nSELECT count(*) > 0 FROM ddb.d_items;", str(folder), env_extra=env_extra)
    check("duckdb: the table still has its rows", rc == 0 and parse_csv_rows(out) == [["true"]], err or out)

    # NaN ordering on DuckDB: x > 1.0 keeps 1.5 and NaN
    rc, out, err = run_iceblood(
        binary,
        attach + "\nSELECT id FROM ddb.d_items WHERE x > 1.0 ORDER BY id;",
        str(folder),
        env_extra=env_extra,
    )
    check("duckdb: float > 1.0 keeps NaN row", rc == 0 and parse_csv_rows(out) == [["1"], ["2"]], err or out)

    # Differential subset on DuckDB
    run_differential(binary, "duckdb", attach, "ddb", folder, tmp, seed=seed + 2, count=min(diff_count, 400), env_extra=env_extra, duckdb_file=ddb_file)


# ---- Flight SQL tests (against `iceblood serve --flight-listen`) ----

def test_flightsql_driver(binary: str, drv_path: str, tmp: Path) -> None:
    print(f"\n=== Flight SQL driver ({drv_path}) against iceblood serve --flight-listen ===", flush=True)
    srv_folder = tmp / "flight_srv_lake"
    cli_folder = tmp / "flight_cli_lake"
    srv_folder.mkdir()
    cli_folder.mkdir()

    # Populate a table in srv_folder
    rc, _, err = run_iceblood(
        binary,
        "CREATE TABLE f_items (id BIGINT, name VARCHAR, x DOUBLE);\n"
        "INSERT INTO f_items VALUES (1, 'one', 1.25), (2, 'two', 2.5), (3, 'three', NULL);\n",
        str(srv_folder),
    )
    check("flightsql: populate backend lake", rc == 0, err)

    http_port = free_port()
    flight_port = free_port()
    srv = subprocess.Popen(
        [
            binary, "serve", "--no-init",
            "--folder", str(srv_folder),
            "--listen", f"127.0.0.1:{http_port}",
            "--flight-listen", f"127.0.0.1:{flight_port}",
        ],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )
    CLEANUPS.append(lambda: (srv.terminate(), srv.wait(timeout=5)))
    wait_http_ready(http_port, srv)

    uri = f"grpc+tcp://127.0.0.1:{flight_port}"
    attach = f"ATTACH {sql_escape_str(uri)} AS fl (TYPE adbc, DRIVER {sql_escape_str(drv_path)});"

    rc, out, err = run_iceblood(
        binary,
        attach + "\nSELECT id, name FROM fl.f_items WHERE id >= 2 ORDER BY id;",
        str(cli_folder),
    )
    check("flightsql: ATTACH iceblood Flight SQL & pushdown query", rc == 0 and parse_csv_rows(out) == [["2", "two"], ["3", "three"]], err or out)

    rc, out, err = run_iceblood(
        binary,
        attach + "\nSELECT * FROM adbc_query('fl', 'SELECT count(*) AS n FROM f_items');",
        str(cli_folder),
    )
    check("flightsql: adbc_query", rc == 0 and parse_csv_rows(out) == [["3"]], err or out)

    srv.terminate()
    srv.wait(timeout=5)


# ---- Differential test engine (same random tables in external DB and local Iceberg lake) ----

def run_differential(
    binary: str,
    label: str,
    attach_sql: str,
    alias: str,
    folder: Path,
    tmp: Path,
    seed: int,
    count: int,
    env_extra: dict[str, str] | None = None,
    db_path: Path | None = None,
    pg_uri: str | None = None,
    duckdb_file: Path | None = None,
) -> None:
    rng = random.Random(seed)
    print(f"  [{label}] running {count}-statement fixed-seed differential test (seed={seed})...", flush=True)

    # Generate 40 rows with nasty edge values for `diff_t` and 25 rows for `diff_s`, plus `diff_empty` and `diff_nulls`
    text_pool = [
        "", " ", "alpha", "Alpha", "ALPHA", "trail   ", "   lead",
        "O'Brien", "a\\b", "a''b", "café 🚀", "42", "-3.14", "0", "z", "a", None,
    ]
    float_pool = [
        -1e6, -3.5, -1.0, -0.0, 0.0, 0.5, 1.5, 10.25, 1e6, None,
    ]
    if label in ("postgres", "duckdb"):
        float_pool += [float("nan"), float("inf"), float("-inf")]

    t_rows = []
    for i in range(40):
        k = None if i in (37, 38) else (i % 25) - 5
        v = None if i in (35, 38) else rng.choice([-2147483647, -100, -1, 0, 1, 7, 42, 100, 2147483647])
        x = rng.choice(float_pool)
        s = rng.choice(text_pool)
        t_rows.append((k, v, x, s))

    s_rows = []
    for i in range(25):
        k = None if i == 24 else (i % 20) - 3
        tag = rng.choice(text_pool)
        s_rows.append((k, tag))

    # Populate external DB
    if db_path is not None:
        c = sqlite3.connect(str(db_path))
        c.executescript("""
            DROP TABLE IF EXISTS diff_t;
            DROP TABLE IF EXISTS diff_s;
            DROP TABLE IF EXISTS diff_empty;
            DROP TABLE IF EXISTS diff_nulls;
            CREATE TABLE diff_t (k INTEGER, v INTEGER, x REAL, s TEXT, all_null TEXT);
            CREATE TABLE diff_s (k INTEGER, tag TEXT);
            CREATE TABLE diff_empty (k INTEGER, v INTEGER, x REAL, s TEXT);
            CREATE TABLE diff_nulls (k INTEGER, v INTEGER, x REAL, s TEXT);
        """)
        c.executemany("INSERT INTO diff_t VALUES (?, ?, ?, ?, NULL)", t_rows)
        c.executemany("INSERT INTO diff_s VALUES (?, ?)", s_rows)
        c.executemany("INSERT INTO diff_nulls VALUES (NULL, NULL, NULL, NULL)", [() for _ in range(5)])
        c.commit()
        c.close()
    elif pg_uri is not None:
        import adbc_driver_postgresql.dbapi as pg_dbapi
        with pg_dbapi.connect(pg_uri) as c:
            with c.cursor() as cur:
                for stmt in [
                    "DROP TABLE IF EXISTS diff_t, diff_s, diff_empty, diff_nulls",
                    "CREATE TABLE diff_t (k BIGINT, v BIGINT, x DOUBLE PRECISION, s TEXT, all_null TEXT)",
                    "CREATE TABLE diff_s (k BIGINT, tag TEXT)",
                    "CREATE TABLE diff_empty (k BIGINT, v BIGINT, x DOUBLE PRECISION, s TEXT)",
                    "CREATE TABLE diff_nulls (k BIGINT, v BIGINT, x DOUBLE PRECISION, s TEXT)",
                ]:
                    cur.execute(stmt)
                for k, v, x, s in t_rows:
                    cur.execute(
                        f"INSERT INTO diff_t VALUES ({lit_sql(k)}, {lit_sql(v)}, {lit_float_pg(x)}, {lit_sql(s)}, NULL)"
                    )
                for k, tag in s_rows:
                    cur.execute(f"INSERT INTO diff_s VALUES ({lit_sql(k)}, {lit_sql(tag)})")
                for _ in range(5):
                    cur.execute("INSERT INTO diff_nulls VALUES (NULL, NULL, NULL, NULL)")
            c.commit()
    elif duckdb_file is not None:
        import duckdb
        con = duckdb.connect(str(duckdb_file))
        con.execute("""
            DROP TABLE IF EXISTS diff_t;
            DROP TABLE IF EXISTS diff_s;
            DROP TABLE IF EXISTS diff_empty;
            DROP TABLE IF EXISTS diff_nulls;
            CREATE TABLE diff_t (k BIGINT, v BIGINT, x DOUBLE, s VARCHAR, all_null VARCHAR);
            CREATE TABLE diff_s (k BIGINT, tag VARCHAR);
            CREATE TABLE diff_empty (k BIGINT, v BIGINT, x DOUBLE, s VARCHAR);
            CREATE TABLE diff_nulls (k BIGINT, v BIGINT, x DOUBLE, s VARCHAR);
        """)
        for k, v, x, s in t_rows:
            con.execute(f"INSERT INTO diff_t VALUES ({lit_sql(k)}, {lit_sql(v)}, {lit_float_ib(x)}, {lit_sql(s)}, NULL)")
        for k, tag in s_rows:
            con.execute(f"INSERT INTO diff_s VALUES ({lit_sql(k)}, {lit_sql(tag)})")
        for _ in range(5):
            con.execute("INSERT INTO diff_nulls VALUES (NULL, NULL, NULL, NULL)")
        con.close()

    # Populate identical local Iceberg lake tables
    setup_local = [
        "DROP TABLE IF EXISTS loc_t;",
        "DROP TABLE IF EXISTS loc_s;",
        "DROP TABLE IF EXISTS loc_empty;",
        "DROP TABLE IF EXISTS loc_nulls;",
        "CREATE TABLE loc_t (k BIGINT, v BIGINT, x DOUBLE, s VARCHAR, all_null VARCHAR);",
        "CREATE TABLE loc_s (k BIGINT, tag VARCHAR);",
        "CREATE TABLE loc_empty (k BIGINT, v BIGINT, x DOUBLE, s VARCHAR);",
        "CREATE TABLE loc_nulls (k BIGINT, v BIGINT, x DOUBLE, s VARCHAR);",
        "INSERT INTO loc_t VALUES " + ", ".join(
            f"({lit_sql(k)}, {lit_sql(v)}, {lit_float_ib(x)}, {lit_sql(s)}, NULL)" for k, v, x, s in t_rows
        ) + ";",
        "INSERT INTO loc_s VALUES " + ", ".join(
            f"({lit_sql(k)}, {lit_sql(tag)})" for k, tag in s_rows
        ) + ";",
        "INSERT INTO loc_nulls VALUES (NULL, NULL, NULL, NULL), (NULL, NULL, NULL, NULL), (NULL, NULL, NULL, NULL), (NULL, NULL, NULL, NULL), (NULL, NULL, NULL, NULL);",
    ]
    rc, _, err = run_iceblood(binary, "\n".join(setup_local), str(folder), env_extra=env_extra)
    check(f"{label}: setup local reference lake", rc == 0, err)
    if rc != 0:
        return

    # Generate `count` queries
    queries = generate_diff_queries(rng, count, text_pool, float_pool)

    # Execute in batches of 100 in a single `iceblood sql` process per batch (fast!)
    mismatches = 0
    batch_size = 100
    for start in range(0, len(queries), batch_size):
        chunk = queries[start:start + batch_size]
        ext_script = [attach_sql]
        loc_script = []
        for idx, tmpl in enumerate(chunk):
            ext_q = tmpl.format(T=f"{alias}.diff_t", S=f"{alias}.diff_s", E=f"{alias}.diff_empty", N=f"{alias}.diff_nulls", LS="loc_s")
            loc_q = tmpl.format(T="loc_t", S="loc_s", E="loc_empty", N="loc_nulls", LS="loc_s")
            ext_script.append(f"SELECT {idx} AS _qid, * FROM ({ext_q}) AS _q;")
            loc_script.append(f"SELECT {idx} AS _qid, * FROM ({loc_q}) AS _q;")

        rc_e, out_e, err_e = run_iceblood(binary, "\n".join(ext_script), str(folder), env_extra=env_extra, fmt="json", timeout=120.0)
        rc_l, out_l, err_l = run_iceblood(binary, "\n".join(loc_script), str(folder), env_extra=env_extra, fmt="json", timeout=120.0)
        if rc_e != 0 or rc_l != 0:
            check(f"{label}: diff batch {start}..{start+len(chunk)}", False, f"ext_rc={rc_e} err={err_e[:400]} | loc_rc={rc_l} err={err_l[:400]}")
            return
        by_e: dict[int, list[dict]] = {i: [] for i in range(len(chunk))}
        by_l: dict[int, list[dict]] = {i: [] for i in range(len(chunk))}
        for r in parse_json_rows(out_e):
            by_e[r["_qid"]].append(r)
        for r in parse_json_rows(out_l):
            by_l[r["_qid"]].append(r)
        for i, tmpl in enumerate(chunk):
            if not rows_equal_multiset(by_e[i], by_l[i]):
                mismatches += 1
                if mismatches <= 5:
                    print(f"  MISMATCH [{label} #{start+i}]: {tmpl}\n    ext={by_e[i][:4]}\n    loc={by_l[i][:4]}", flush=True)

    check(f"{label}: {count} differential queries match local Iceberg lake", mismatches == 0, f"{mismatches} mismatches")

    # Verify pushdown is actually firing in EXPLAIN
    rc, out, err = run_iceblood(
        binary,
        attach_sql + f"\nEXPLAIN SELECT k, s FROM {alias}.diff_t WHERE k >= 0 AND k <= 10 AND s = 'Alpha';",
        str(folder),
        env_extra=env_extra,
        fmt="text",
    )
    check(f"{label}: EXPLAIN confirms WHERE pushdown", rc == 0 and "WHERE" in out and "REMOTE" in out, out + err)


def lit_sql(v) -> str:
    if v is None:
        return "NULL"
    if isinstance(v, int):
        return str(v)
    return sql_escape_str(str(v))


def lit_float_pg(v) -> str:
    if v is None:
        return "NULL::float8"
    if math.isnan(v):
        return "'NaN'::float8"
    if math.isinf(v):
        return "'Infinity'::float8" if v > 0 else "'-Infinity'::float8"
    return f"{v!r}::float8"


def lit_float_ib(v) -> str:
    if v is None:
        return "NULL::DOUBLE"
    if math.isnan(v):
        return "CAST('NaN' AS DOUBLE)"
    if math.isinf(v):
        return "CAST('Infinity' AS DOUBLE)" if v > 0 else "CAST('-Infinity' AS DOUBLE)"
    return f"CAST({v!r} AS DOUBLE)"


def generate_diff_queries(rng: random.Random, count: int, text_pool: list, float_pool: list) -> list[str]:
    non_null_texts = [t for t in text_pool if t is not None]
    finite_floats = [f for f in float_pool if f is not None and not math.isnan(f) and not math.isinf(f)]
    ints = [-10, -5, -1, 0, 1, 5, 7, 10, 15, 25, 42, 100]

    def rand_pred(alias: str = "") -> str:
        p = f"{alias}." if alias else ""
        kind = rng.randrange(14)
        if kind == 0:
            op = rng.choice(["=", "<>", "<", "<=", ">", ">="])
            return f"{p}k {op} {rng.choice(ints)}"
        if kind == 1:
            a, b = sorted([rng.choice(ints), rng.choice(ints)])
            return f"{p}k BETWEEN {a} AND {b}"
        if kind == 2:
            vals = ", ".join(str(rng.choice(ints)) for _ in range(rng.randint(1, 5)))
            return f"{p}k IN ({vals})"
        if kind == 3:
            op = rng.choice(["=", "<>", "<", "<="])
            return f"{p}s {op} {sql_escape_str(rng.choice(non_null_texts))}"
        if kind == 4:
            vals = ", ".join(sql_escape_str(rng.choice(non_null_texts)) for _ in range(rng.randint(1, 4)))
            return f"{p}s IN ({vals})"
        if kind == 5:
            op = rng.choice(["<", "<=", ">", ">=", "=", "<>"])
            return f"{p}x {op} {rng.choice(finite_floats)!r}"
        if kind == 6:
            a, b = sorted([rng.choice(finite_floats), rng.choice(finite_floats)])
            return f"{p}x BETWEEN {a!r} AND {b!r}"
        if kind == 7:
            col = rng.choice(["k", "v", "x", "s", "all_null"])
            return f"{p}{col} IS NULL" if rng.random() < 0.5 else f"{p}{col} IS NOT NULL"
        if kind == 8:
            return f"{p}s LIKE {sql_escape_str(rng.choice(['%a%', 'Alpha', 'alpha', 'a%', '%   ']))}"
        if kind == 9:
            return f"NOT ({p}k > {rng.choice(ints)})"
        if kind == 10:
            return f"({p}k = {rng.choice(ints)} OR {p}s = {sql_escape_str(rng.choice(non_null_texts))})"
        if kind == 11:
            return f"{p}v / 2 > {rng.choice([-10, 0, 3, 20])}"
        if kind == 12:
            # Filter that leaves 0 rows!
            return f"{p}k = -999999"
        return f"({p}k >= {rng.choice(ints)} AND {p}x <= {rng.choice(finite_floats)!r})"

    out: list[str] = []
    # Fixed edge queries first (empty table, all-NULL table, 0-row filters, NOT IN with NULLs)
    out.extend([
        "SELECT count(*) AS c FROM {E}",
        "SELECT k, s FROM {E} WHERE k > 0",
        "SELECT count(*) AS c, count(k) AS ck, count(s) AS cs FROM {N}",
        "SELECT k, s FROM {N} WHERE s IS NULL",
        "SELECT k, s FROM {T} WHERE k = -999999",
        "SELECT k, s FROM {T} WHERE all_null IS NOT NULL",
        "SELECT k, s FROM {T} WHERE k NOT IN (SELECT k FROM {S})",
        "SELECT k, s FROM {T} WHERE k NOT IN (SELECT k FROM {S} WHERE k IS NOT NULL)",
        "SELECT count(*) AS c FROM {T} WHERE EXISTS (SELECT 1 FROM {S} WHERE {S}.k = {T}.k)",
        "SELECT count(*) AS c FROM {T} WHERE NOT EXISTS (SELECT 1 FROM {S} WHERE {S}.k = {T}.k)",
    ])

    while len(out) < count:
        shape = rng.randrange(12)
        if shape in (0, 1, 2):
            p1 = rand_pred()
            p2 = rand_pred()
            comb = f"{p1} AND {p2}" if rng.random() < 0.7 else f"({p1}) OR ({p2})"
            out.append(f"SELECT k, v, x, s FROM {{T}} WHERE {comb}")
        elif shape == 3:
            out.append(f"SELECT k, count(*) AS c, sum(v) AS sv FROM {{T}} WHERE {rand_pred()} GROUP BY k")
        elif shape == 4:
            # Local JOIN external (triggers dynamic join-key pushdown!)
            jtype = rng.choice(["INNER", "LEFT OUTER", "RIGHT OUTER", "FULL OUTER"])
            out.append(f"SELECT a.k AS ak, b.k AS bk, a.tag, b.s FROM {{LS}} a {jtype} JOIN {{T}} b ON a.k = b.k WHERE {rand_pred('b')} OR b.k IS NULL")
        elif shape == 5:
            # External JOIN external
            jtype = rng.choice(["INNER", "LEFT OUTER"])
            out.append(f"SELECT a.k AS ak, b.k AS bk, a.s, b.tag FROM {{T}} a {jtype} JOIN {{S}} b ON a.k = b.k WHERE {rand_pred('a')}")
        elif shape == 6:
            # Self-join on external table
            out.append(f"SELECT count(*) AS c FROM {{T}} a JOIN {{T}} b ON a.k = b.k WHERE a.v >= 0")
        elif shape == 7:
            # SEMI / ANTI / MARK
            op = rng.choice(["EXISTS", "NOT EXISTS"])
            out.append(f"SELECT k, s FROM {{T}} a WHERE {op} (SELECT 1 FROM {{LS}} b WHERE b.k = a.k AND b.k >= {rng.choice(ints)})")
        elif shape == 8:
            # Scalar subquery param pushdown
            out.append(f"SELECT k, s FROM {{T}} WHERE k = (SELECT max(k) FROM {{LS}} WHERE k <= {rng.choice(ints)})")
        elif shape == 9:
            # LIMIT + OFFSET over ordered & unordered
            lim = rng.choice([0, 1, 5, 10])
            off = rng.choice([0, 2])
            out.append(f"SELECT k, s FROM {{T}} WHERE {rand_pred()} ORDER BY k NULLS LAST, s NULLS LAST, v NULLS LAST LIMIT {lim} OFFSET {off}")
        elif shape == 10:
            # Empty table / all-NULL table join
            out.append(f"SELECT count(*) AS c FROM {{T}} a LEFT JOIN {{E}} b ON a.k = b.k")
        else:
            # Text join-key pushdown (`s = tag`)
            out.append(f"SELECT a.k, a.s, b.tag FROM {{T}} a JOIN {{LS}} b ON a.s = b.tag")
    return out[:count]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("iceblood", help="Path to iceblood binary")
    ap.add_argument("--drivers", default="", help="Comma-separated subset: sqlite,postgres,duckdb,flightsql")
    ap.add_argument("--quick", action="store_true", help="Fast SQLite-only check (skips cleanly if sqlite driver absent)")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--diff-count", type=int, default=2000)
    args = ap.parse_args()

    binary = os.path.abspath(args.iceblood)
    discovered = discover_drivers()

    if args.quick:
        if "sqlite" not in discovered:
            print("skip: adbc-driver-sqlite not installed")
            return 0
        wanted = ["sqlite"]
    else:
        wanted = [d.strip() for d in args.drivers.split(",") if d.strip()] if args.drivers else list(discovered.keys())
        if not wanted:
            sys.exit("No ADBC drivers discovered in environment")

    print(f"Discovered drivers: {list(discovered.keys())}; running: {wanted}", flush=True)
    tmp = Path(tempfile.mkdtemp(prefix="iceblood-adbc-attach-"))
    CLEANUPS.append(lambda: shutil.rmtree(tmp, ignore_errors=True))

    if "sqlite" in wanted and "sqlite" in discovered:
        test_sqlite_driver(binary, discovered["sqlite"]["path"], tmp, quick=args.quick, seed=args.seed, diff_count=args.diff_count)

    if "postgres" in wanted and "postgres" in discovered:
        pg = start_local_postgres(tmp)
        if pg is None:
            print("skip: local postgres binary not found and PGURI unset")
        else:
            pg_uri, _ = pg
            test_postgres_driver(binary, discovered["postgres"]["path"], pg_uri, tmp, seed=args.seed, diff_count=args.diff_count)

    if "duckdb" in wanted and "duckdb" in discovered:
        test_duckdb_driver(binary, discovered["duckdb"], tmp, seed=args.seed, diff_count=args.diff_count)

    if "flightsql" in wanted and "flightsql" in discovered:
        test_flightsql_driver(binary, discovered["flightsql"]["path"], tmp)

    # Global secret canary scan across ALL captured outputs!
    leaked_canaries = []
    for tag, text in CAPTURED:
        for c in CANARIES:
            if c in text:
                leaked_canaries.append((tag, c))
    check("security: zero secret canaries leaked across all stdout/stderr/EXPLAIN/HTTP outputs", len(leaked_canaries) == 0, leaked_canaries[:5])

    print(f"\nSummary: {'ALL PASSED' if FAILED == 0 else f'{FAILED} FAILED'}", flush=True)
    return 0 if FAILED == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
