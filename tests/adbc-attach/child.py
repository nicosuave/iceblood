#!/usr/bin/env python3
"""End-to-end tests for `iceblood adbc-child` against real ADBC drivers.

Usage:
    python3 tests/adbc-attach/child.py ICEBLOOD [--drivers sqlite,postgres,flightsql,duckdb] [--slow-10m]
"""
import argparse
import concurrent.futures
from decimal import Decimal
import glob
import http.client
import json
import os
import random
import secrets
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

import pyarrow as pa
import pyarrow.ipc as ipc


def find_free_port() -> int:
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
    for pat in ["/usr/local/lib/libpython3*.so*", "/usr/lib/*/libpython3*.so*"]:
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


class ChildClient:
    def __init__(
        self,
        binary: str,
        driver: str,
        options: dict[str, str],
        entrypoint: str = "",
        paths: list[str] | None = None,
        token: str | None = None,
        env_extra: dict[str, str] | None = None,
    ):
        self.binary = binary
        self.token = token or secrets.token_hex(24)
        env = os.environ.copy()
        if env_extra:
            env.update(env_extra)
        self.proc = subprocess.Popen(
            [binary, "adbc-child"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
        )
        cfg = {
            "token": self.token,
            "driver": driver,
            "entrypoint": entrypoint,
            "paths": paths or [],
            "options": options,
        }
        assert self.proc.stdin is not None and self.proc.stdout is not None
        self.proc.stdin.write((json.dumps(cfg) + "\n").encode("utf-8"))
        self.proc.stdin.flush()
        raw_line = self.proc.stdout.readline()
        if not raw_line:
            err = self.proc.stderr.read().decode("utf-8", "replace") if self.proc.stderr else ""
            rc = self.proc.wait(timeout=5)
            raise RuntimeError(f"adbc-child exited {rc} without stdout handshake; stderr={err!r}")
        self.handshake = json.loads(raw_line.decode("utf-8"))
        self.port: int | None = self.handshake.get("port")

    def request(
        self,
        method: str,
        path: str,
        body: bytes = b"",
        headers: dict[str, str] | None = None,
        auth: str | None = None,
        timeout: float = 30.0,
    ) -> tuple[int, dict[str, str], bytes]:
        assert self.port is not None
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        hdrs = {}
        if auth is None:
            hdrs["Authorization"] = f"Bearer {self.token}"
        elif auth != "":
            hdrs["Authorization"] = auth
        if method == "POST":
            hdrs["Content-Length"] = str(len(body))
        if headers:
            hdrs.update(headers)
        try:
            conn.request(method, path, body=body, headers=hdrs)
            resp = conn.getresponse()
            data = resp.read()
            resp_hdrs = {k.lower(): v for k, v in resp.getheaders()}
            return resp.status, resp_hdrs, data
        finally:
            conn.close()

    def query_table(
        self,
        sql: str,
        headers: dict[str, str] | None = None,
        timeout: float = 60.0,
    ) -> tuple[pa.Table, dict[str, str]]:
        status, rh, data = self.request("POST", "/v1/query", sql.encode("utf-8"), headers=headers, timeout=timeout)
        if status != 200:
            raise RuntimeError(f"query failed HTTP {status}: {data.decode('utf-8', 'replace')}")
        reader = ipc.open_stream(data)
        return reader.read_all(), rh

    def close(self) -> None:
        if self.proc.poll() is None:
            try:
                if self.proc.stdin and not self.proc.stdin.closed:
                    self.proc.stdin.close()
            except Exception:
                pass
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=5)


def read_rss_hwm_mb(pid: int) -> float:
    try:
        for line in Path(f"/proc/{pid}/status").read_text().splitlines():
            if line.startswith("VmHWM:"):
                return int(line.split()[1]) / 1024.0
    except Exception:
        pass
    return 0.0


def assert_eq_tables(got: pa.Table, ref: pa.Table, label: str) -> None:
    assert got.num_rows == ref.num_rows, f"{label}: rows {got.num_rows} != {ref.num_rows}"
    assert got.num_columns == ref.num_columns, f"{label}: cols {got.num_columns} != {ref.num_columns}"
    assert got.column_names == ref.column_names, f"{label}: names {got.column_names} != {ref.column_names}"
    for i, name in enumerate(got.column_names):
        g = got.column(i).to_pylist()
        r = ref.column(i).to_pylist()
        assert len(g) == len(r)
        for row_idx, (gv, rv) in enumerate(zip(g, r)):
            if isinstance(gv, float) and isinstance(rv, float) and gv != gv and rv != rv:
                continue
            assert gv == rv, f"{label} col {name} row {row_idx}: got {gv!r} ({type(gv)}), expected {rv!r} ({type(rv)})"


def run_common_contract_checks(child: ChildClient, label: str) -> None:
    # 1. GET /v1/server
    st, _, body = child.request("GET", "/v1/server")
    assert st == 200, f"{label}: /v1/server -> {st} {body}"
    info = json.loads(body)
    assert info["protocol"] == 1
    assert info["max_streams"] == 1
    assert info["transactions"] is False
    assert "types" in info["features"] and "estimates" in info["features"]
    assert "uploads" not in info["features"]

    # 2. Auth rejection (missing & wrong token -> 401)
    st_no, _, _ = child.request("GET", "/v1/server", auth="")
    assert st_no == 401, f"{label}: missing token expected 401, got {st_no}"
    st_bad, _, _ = child.request("GET", "/v1/server", auth="Bearer wrong-token-value")
    assert st_bad == 401, f"{label}: wrong token expected 401, got {st_bad}"

    # 3. Unknown DELETE /v1/query/unknown -> 204
    st_del, _, _ = child.request("DELETE", "/v1/query/no_such_id")
    assert st_del == 204, f"{label}: unknown DELETE expected 204, got {st_del}"

    print(f"  [{label}] common contract & auth checks OK")


def test_sqlite(binary: str, drv_path: str, tmp: Path, run_10m: bool) -> None:
    print("=== Testing SQLite driver ===")
    db_path = tmp / "test.sqlite"
    con = sqlite3.connect(db_path)
    con.execute("CREATE TABLE items (id INTEGER, price REAL, name TEXT, raw BLOB)")
    con.executemany(
        "INSERT INTO items VALUES (?, ?, ?, ?)",
        [
            (1, 12.5, "alpha", b"\x01\x02"),
            (2, None, "beta", None),
            (None, -0.25, None, b""),
            (4, 0.0, "gamma_%", b"\xff"),
        ],
    )
    con.execute('CREATE TABLE "items_special%1" (k INTEGER, v TEXT)')
    con.execute('INSERT INTO "items_special%1" VALUES (10, "ok")')
    # Tables for Review #8 (SQLite affinity, all-NULL/empty column types, late-row type mismatch)
    con.execute(
        "CREATE TABLE sq_aff_empty ("
        "c_int INT, c_txt VARCHAR(20), c_dbl DOUBLE, c_blob BLOB, "
        "c_date DATE, c_time DATETIME, c_num NUMERIC, c_untyped)"
    )
    con.execute(
        "CREATE TABLE sq_aff_nulls ("
        "c_int INT, c_txt VARCHAR(20), c_dbl DOUBLE, c_blob BLOB, "
        "c_date DATE, c_time DATETIME, c_num NUMERIC, c_untyped)"
    )
    con.execute("INSERT INTO sq_aff_nulls VALUES (NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL)")
    con.execute("CREATE TABLE sq_aff_num_int (n NUMERIC)")
    con.execute("INSERT INTO sq_aff_num_int VALUES (42)")
    con.execute("CREATE TABLE sq_aff_wide (a INT, b DOUBLE)")
    con.execute("INSERT INTO sq_aff_wide VALUES (1.5, 'wide_text')")
    con.execute("CREATE TABLE sq_mix (mixed_col BIGINT)")
    con.executemany("INSERT INTO sq_mix VALUES (?)", [(i,) for i in range(1500)] + [("oops",)])
    con.commit()
    con.close()

    child = ChildClient(binary, drv_path, {"uri": str(db_path)})
    try:
        assert child.port is not None
        assert child.handshake["vendor"] == "SQLite", child.handshake
        assert child.handshake["catalog"] == "main", child.handshake
        assert child.handshake["schema"] == "", child.handshake
        run_common_contract_checks(child, "sqlite")

        # Schemas: SQLite has catalog "main", no schema -> null
        st, _, body = child.request("POST", "/v1/adbc/schemas", b"{}")
        assert st == 200, (st, body)
        schemas = json.loads(body)["schemas"]
        assert ["main", None] in schemas, f"SQLite schemas unexpected: {schemas}"

        # Tables
        st, _, body = child.request("POST", "/v1/adbc/tables", json.dumps({"catalog": "main", "schema": None}).encode())
        assert st == 200, (st, body)
        tnames = {t["name"] for t in json.loads(body)["tables"]}
        assert "items" in tnames and "items_special%1" in tnames, tnames

        # Table schema (GetTableSchema) & missing table -> 404 42P01
        st, _, body = child.request("POST", "/v1/adbc/table", json.dumps({"catalog": "main", "schema": None, "name": "items"}).encode())
        assert st == 200, (st, body)
        tbl_schema = ipc.open_stream(body).schema
        assert tbl_schema.names == ["id", "price", "name", "raw"], tbl_schema

        st_miss, _, body_miss = child.request("POST", "/v1/adbc/table", json.dumps({"catalog": "main", "schema": None, "name": "no_such_table"}).encode())
        assert st_miss == 404, (st_miss, body_miss)
        assert json.loads(body_miss)["error"]["sqlstate"] == "42P01", body_miss

        # Compare query results against Python adbc_driver_manager + pyarrow
        import adbc_driver_manager
        pdb = adbc_driver_manager.AdbcDatabase(driver=drv_path, uri=str(db_path))
        pcn = adbc_driver_manager.AdbcConnection(pdb)
        for q_label, sql in [
            ("all_rows", "SELECT id, price, name, raw FROM items ORDER BY id"),
            ("empty", "SELECT id, price, name, raw FROM items WHERE 1 = 0"),
            ("special_table", 'SELECT k, v FROM "items_special%1"'),
        ]:
            got, rh = child.query_table(sql)
            assert rh.get("iceblood-streams") == "1"
            assert rh.get("iceblood-query-id")
            pst = adbc_driver_manager.AdbcStatement(pcn)
            pst.set_sql_query(sql)
            ps, _ = pst.execute_query()
            ref = pa.RecordBatchReader._import_from_c(ps.address).read_all()
            pst.close()
            assert_eq_tables(got, ref, f"sqlite:{q_label}")
        pcn.close()
        pdb.close()

        # POST /v1/schema
        st, _, body = child.request("POST", "/v1/schema", b"SELECT id, name FROM items")
        assert st == 200, (st, body)
        s_reader = ipc.open_stream(body)
        assert s_reader.schema.names == ["id", "name"]
        assert s_reader.read_all().num_rows == 0

        # Review #4: /v1/schema without ExecuteSchema refuses DML & WITH+DML with 0A000 and does not execute them
        for bad_sql in [
            "INSERT INTO items(id) VALUES (9999)",
            "/* comment */ (INSERT INTO items(id) VALUES (9999))",
            "WITH x AS (SELECT 1) INSERT INTO items(id) VALUES (9999)",
            "UPDATE items SET price = 0",
            "DELETE FROM items",
            "SELECT 1; INSERT INTO items(id) VALUES (9999)",
        ]:
            st_ro, _, body_ro = child.request("POST", "/v1/schema", bad_sql.encode("utf-8"))
            assert st_ro >= 400, (bad_sql, st_ro, body_ro)
            assert json.loads(body_ro)["error"]["sqlstate"] == "0A000", (bad_sql, body_ro)
        # Ensure nothing was inserted
        cnt_tbl, _ = child.query_table("SELECT count(*) FROM items WHERE id = 9999")
        assert cnt_tbl.column(0)[0].as_py() == 0, "refused /v1/schema DML executed!"
        # Allowed read-only shapes with comments, parens, and quoted DML words inside WITH still work
        for ok_sql in [
            "/* ok */ -- line\n SELECT id, name FROM items",
            "WITH cte AS (SELECT 'INSERT' AS tag, \"delete\" AS d FROM (SELECT 1 AS \"delete\")) SELECT * FROM cte",
        ]:
            st_ok, _, body_ok = child.request("POST", "/v1/schema", ok_sql.encode("utf-8"))
            assert st_ok == 200, (ok_sql, st_ok, body_ok)
        print("  [sqlite] /v1/schema read-only guard OK")

        # Error before stream starts
        st, _, body = child.request("POST", "/v1/query", b"SELECT * FROM definitely_missing_xyz")
        assert st >= 400, (st, body)
        assert "error" in json.loads(body)

        # Iceblood-Column-Types conversion + exact decimal + empty SQLite typed schema + NaN rejection
        got_dec, _ = child.query_table(
            "SELECT '123.45' AS d, '99.5' AS f",
            headers={"Iceblood-Column-Types": json.dumps(["DECIMAL(10, 2)", "DOUBLE"])},
        )
        assert got_dec.schema.field("d").type == pa.decimal128(10, 2)
        assert got_dec.schema.field("f").type == pa.float64()
        assert str(got_dec.column("d")[0].as_py()) == "123.45"
        assert got_dec.column("f")[0].as_py() == 99.5

        got_empty_typed, _ = child.query_table(
            "SELECT id, price, name, raw, name AS ts FROM items WHERE 1 = 0",
            headers={"Iceblood-Column-Types": json.dumps(["VARCHAR", "DOUBLE", "DATE", "BLOB", "TIMESTAMPTZ"])},
        )
        assert got_empty_typed.num_rows == 0
        assert got_empty_typed.schema.field(0).type == pa.string(), got_empty_typed.schema
        assert got_empty_typed.schema.field(1).type == pa.float64(), got_empty_typed.schema
        assert got_empty_typed.schema.field(2).type == pa.date32(), got_empty_typed.schema
        assert got_empty_typed.schema.field(3).type == pa.binary(), got_empty_typed.schema
        assert got_empty_typed.schema.field(4).type == pa.timestamp("us", tz="UTC"), got_empty_typed.schema

        # Review #8a: SQLite PRAGMA table_xinfo declared affinity combined with GetTableSchema guesses
        for tname in ["sq_aff_empty", "sq_aff_nulls"]:
            st_a, _, b_a = child.request("POST", "/v1/adbc/table", json.dumps({"catalog": "main", "schema": None, "name": tname}).encode())
            assert st_a == 200, (tname, st_a, b_a)
            sch_a = ipc.open_stream(b_a).schema
            assert sch_a.field("c_int").type == pa.int64(), (tname, sch_a)
            assert sch_a.field("c_txt").type == pa.string(), (tname, sch_a)
            assert sch_a.field("c_dbl").type == pa.float64(), (tname, sch_a)
            assert sch_a.field("c_blob").type == pa.binary(), (tname, sch_a)
            assert sch_a.field("c_date").type == pa.string(), (tname, sch_a)
            assert sch_a.field("c_time").type == pa.string(), (tname, sch_a)
            assert sch_a.field("c_num").type == pa.float64(), (tname, sch_a)
            assert sch_a.field("c_untyped").type == pa.int64(), (tname, sch_a)

        st_ni, _, b_ni = child.request("POST", "/v1/adbc/table", json.dumps({"catalog": "main", "schema": None, "name": "sq_aff_num_int"}).encode())
        assert st_ni == 200
        assert ipc.open_stream(b_ni).schema.field("n").type == pa.int64()

        st_w, _, b_w = child.request("POST", "/v1/adbc/table", json.dumps({"catalog": "main", "schema": None, "name": "sq_aff_wide"}).encode())
        assert st_w == 200
        sch_w = ipc.open_stream(b_w).schema
        assert sch_w.field("a").type == pa.float64(), sch_w
        assert sch_w.field("b").type == pa.string(), sch_w

        # Review #8b: Iceblood-Column-Types obeys BLOB, DATE, INTEGER[] on all-NULL columns; unknown -> 0A000 before first byte; unconvertible non-null fails
        got_nulls_typed, _ = child.query_table(
            "SELECT c_blob, c_date, c_int FROM sq_aff_nulls",
            headers={"Iceblood-Column-Types": json.dumps(["BLOB", "DATE", "INTEGER[]"])},
        )
        assert got_nulls_typed.num_rows == 1
        assert got_nulls_typed.schema.field(0).type == pa.binary(), got_nulls_typed.schema
        assert got_nulls_typed.schema.field(1).type == pa.date32(), got_nulls_typed.schema
        assert got_nulls_typed.schema.field(2).type == pa.list_(pa.int32()), got_nulls_typed.schema
        assert got_nulls_typed.column(0)[0].as_py() is None
        assert got_nulls_typed.column(1)[0].as_py() is None
        assert got_nulls_typed.column(2)[0].as_py() is None

        # Unknown type name in Iceblood-Column-Types -> 0A000 before first byte
        st_unk, _, b_unk = child.request(
            "POST",
            "/v1/query",
            b"SELECT 1",
            headers={"Iceblood-Column-Types": json.dumps(["UNKNOWN_SUPER_TYPE"])},
        )
        assert st_unk == 501 and json.loads(b_unk)["error"]["sqlstate"] == "0A000", (st_unk, b_unk)

        # Unconvertible non-null int64 -> BLOB fails cleanly (trailing error)
        qid_unconv = "sqlite_unconv_blob"
        conn_uc = http.client.HTTPConnection("127.0.0.1", child.port, timeout=10)
        conn_uc.request(
            "POST",
            "/v1/query",
            body=b"SELECT 123 AS b",
            headers={
                "Authorization": f"Bearer {child.token}",
                "Iceblood-Query-Id": qid_unconv,
                "Iceblood-Column-Types": json.dumps(["BLOB"]),
                "Content-Length": str(len(b"SELECT 123 AS b")),
            },
        )
        resp_uc = conn_uc.getresponse()
        try:
            raw_uc = resp_uc.read()
            failed_uc = False
            try:
                ipc.open_stream(raw_uc).read_all()
            except Exception:
                failed_uc = True
            assert failed_uc, "expected failure converting non-null int64 to BLOB"
        except http.client.IncompleteRead:
            pass
        finally:
            conn_uc.close()
        st_uc, _, b_uc = child.request("GET", f"/v1/query/{qid_unconv}")
        assert st_uc == 200 and json.loads(b_uc)["state"] == "failed", (st_uc, b_uc)

        # Review #8c: SQLite late-row type mismatch keeps original error + adds column name & adbc_query cast advice
        qid_mix = "sqlite_late_mismatch"
        conn_m = http.client.HTTPConnection("127.0.0.1", child.port, timeout=10)
        conn_m.request(
            "POST",
            "/v1/query",
            body=b"SELECT mixed_col FROM sq_mix",
            headers={
                "Authorization": f"Bearer {child.token}",
                "Iceblood-Query-Id": qid_mix,
                "Content-Length": str(len(b"SELECT mixed_col FROM sq_mix")),
            },
        )
        resp_m = conn_m.getresponse()
        assert resp_m.status == 200
        try:
            raw_m = resp_m.read()
            failed_m = False
            try:
                ipc.open_stream(raw_m).read_all()
            except Exception:
                failed_m = True
            assert failed_m, "expected truncated stream on late-row SQLite type mismatch"
        except http.client.IncompleteRead:
            pass
        finally:
            conn_m.close()
        st_qm, _, b_qm = child.request("GET", f"/v1/query/{qid_mix}")
        assert st_qm == 200, (st_qm, b_qm)
        qm = json.loads(b_qm)
        assert qm["state"] == "failed", qm
        mmsg = qm["error"]["message"]
        assert "Type mismatch in column 0" in mmsg and "mixed_col" in mmsg and "adbc_query" in mmsg, mmsg
        print("  [sqlite] affinity, Iceblood-Column-Types (BLOB/DATE/INTEGER[]/0A000), and type-mismatch enrichment OK")

        # Verify iceblood's own pkg/client attaches cleanly to adbc-child's /v1/server endpoint
        r_attach = subprocess.run(
            [binary, "--no-init", f"ATTACH 'http://127.0.0.1:{child.port}' AS c (TYPE iceblood, TOKEN '{child.token}'); DETACH c;"],
            capture_output=True,
            text=True,
            timeout=15,
        )
        assert r_attach.returncode == 0, f"pkg/client ATTACH failed: {r_attach.stderr!r}"

        # Trailing error mid-stream: bad DECIMAL value (NaN) on row 2 -> stream cuts short, GET /v1/query/ID explains
        qid_bad = "sqlite_trailing_nan"
        conn = http.client.HTTPConnection("127.0.0.1", child.port, timeout=10)
        conn.request(
            "POST",
            "/v1/query",
            body=b"SELECT '1.23' AS d UNION ALL SELECT 'NaN' AS d",
            headers={
                "Authorization": f"Bearer {child.token}",
                "Iceblood-Query-Id": qid_bad,
                "Iceblood-Column-Types": json.dumps(["DECIMAL(10, 2)"]),
                "Content-Length": str(len(b"SELECT '1.23' AS d UNION ALL SELECT 'NaN' AS d")),
            },
        )
        resp = conn.getresponse()
        assert resp.status == 200
        try:
            raw = resp.read()
            # If the server closed without final chunk, http.client raises IncompleteRead, or Arrow stream has no EOS.
            stream_failed = False
            try:
                ipc.open_stream(raw).read_all()
            except Exception:
                stream_failed = True
            assert stream_failed, "expected truncated stream on trailing DECIMAL NaN error"
        except http.client.IncompleteRead:
            pass
        finally:
            conn.close()
        st_q, _, body_q = child.request("GET", f"/v1/query/{qid_bad}")
        assert st_q == 200, (st_q, body_q)
        qinfo = json.loads(body_q)
        assert qinfo["state"] == "failed", qinfo
        assert "NaN" in qinfo["error"]["message"] or "infinity" in qinfo["error"]["message"], qinfo
        assert "d" in qinfo["error"]["message"], qinfo

        # Review #2: 12 open unread queries must not deadlock (pool limit raised to 32 open, 4 idle)
        big_sql = (
            "WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM c WHERE x < 300000) "
            "SELECT x, 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa' AS pad FROM c"
        )
        open_conns: list[http.client.HTTPConnection] = []
        open_resps: list[http.client.HTTPResponse] = []
        try:
            for idx in range(12):
                c12 = http.client.HTTPConnection("127.0.0.1", child.port, timeout=20.0)
                c12.request(
                    "POST",
                    "/v1/query",
                    body=big_sql.encode("utf-8"),
                    headers={
                        "Authorization": f"Bearer {child.token}",
                        "Iceblood-Query-Id": f"open12_{idx}",
                        "Content-Length": str(len(big_sql)),
                    },
                )
                r12 = c12.getresponse()
                assert r12.status == 200, (idx, r12.status)
                open_conns.append(c12)
                open_resps.append(r12)
            # Without reading the first 11 at all, read the 12th completely to its end!
            raw_12 = open_resps[11].read()
            tbl_12 = ipc.open_stream(raw_12).read_all()
            assert tbl_12.num_rows == 300_000, tbl_12.num_rows
        finally:
            for c12 in open_conns:
                try:
                    c12.close()
                except Exception:
                    pass
        # Verify pool remains healthy after closing the 11 unread clients
        tbl_after, _ = child.query_table("SELECT 123 AS ok")
        assert tbl_after.column(0)[0].as_py() == 123
        print("  [sqlite] 12 open unread queries + read 12th to end OK")

        # Review #2b: cancelling a 33rd query waiting at the 32-connection limit stops waiting immediately
        open32: list[http.client.HTTPConnection] = []
        try:
            for idx in range(32):
                c32 = http.client.HTTPConnection("127.0.0.1", child.port, timeout=20.0)
                c32.request(
                    "POST",
                    "/v1/query",
                    body=big_sql.encode("utf-8"),
                    headers={
                        "Authorization": f"Bearer {child.token}",
                        "Iceblood-Query-Id": f"hold32_{idx}",
                        "Content-Length": str(len(big_sql)),
                    },
                )
                r32 = c32.getresponse()
                assert r32.status == 200, (idx, r32.status)
                open32.append(c32)
            q33_res: list[tuple[int, bytes]] = []
            q33_done = threading.Event()
            def run_33():
                st33, _, b33 = child.request(
                    "POST",
                    "/v1/query",
                    b"SELECT 1",
                    headers={"Iceblood-Query-Id": "wait33_cancel"},
                    timeout=15.0,
                )
                q33_res.append((st33, b33))
                q33_done.set()
            t33 = threading.Thread(target=run_33, daemon=True)
            t33.start()
            time.sleep(0.15)
            t0_33 = time.monotonic()
            st_c33, _, _ = child.request("DELETE", "/v1/query/wait33_cancel")
            assert st_c33 == 204
            assert q33_done.wait(timeout=2.0), "cancelled 33rd query kept waiting at pool limit"
            dt33_ms = (time.monotonic() - t0_33) * 1000.0
            assert dt33_ms < 500.0, f"cancelled 33rd query took {dt33_ms:.1f} ms"
            assert q33_res[0][0] == 499 and json.loads(q33_res[0][1])["error"]["sqlstate"] == "57014", q33_res
            print(f"  [sqlite] cancel while waiting at 32-conn limit stopped in {dt33_ms:.1f} ms OK")
        finally:
            for c32 in open32:
                try:
                    c32.close()
                except Exception:
                    pass
            time.sleep(0.1)

        # 8 concurrent SQLite scans at once
        def run_scan(k: int) -> int:
            tbl, _ = child.query_table(
                f"WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM c WHERE x < 50000) SELECT sum(x) + {k} FROM c"
            )
            return tbl.column(0)[0].as_py()

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
            results = list(ex.map(run_scan, range(8)))
        expected_sum = 50000 * 50001 // 2
        assert results == [expected_sum + k for k in range(8)], results
        print("  [sqlite] 8 concurrent scans OK")

        # Cancel long recursive SQLite query within 300 ms (ADBC SQLite lacks StatementCancel,
        # so the child drops the reader at the next batch).
        qid_cancel = "sqlite_cancel_test"
        long_sql = "WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM c WHERE x < 500000000) SELECT x FROM c"
        done_ev = threading.Event()
        cancel_err: list[str] = []

        def run_long():
            conn = http.client.HTTPConnection("127.0.0.1", child.port, timeout=15.0)
            try:
                conn.request(
                    "POST",
                    "/v1/query",
                    body=long_sql.encode("utf-8"),
                    headers={
                        "Authorization": f"Bearer {child.token}",
                        "Iceblood-Query-Id": qid_cancel,
                        "Content-Length": str(len(long_sql)),
                    },
                )
                resp = conn.getresponse()
                while True:
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                cancel_err.append("long query unexpectedly completed without truncation")
            except Exception:
                pass
            finally:
                conn.close()
                done_ev.set()

        t = threading.Thread(target=run_long, daemon=True)
        t.start()
        time.sleep(0.15)
        t0 = time.monotonic()
        st_c, _, _ = child.request("DELETE", f"/v1/query/{qid_cancel}")
        assert st_c == 204
        assert done_ev.wait(timeout=2.0), "cancelled SQLite query did not stop"
        elapsed_ms = (time.monotonic() - t0) * 1000.0
        assert not cancel_err, cancel_err
        assert elapsed_ms < 300.0, f"SQLite cancel took {elapsed_ms:.1f} ms (limit 300 ms)"
        print(f"  [sqlite] cancel completed in {elapsed_ms:.1f} ms OK")

        # 1M rows correctness
        t1m, _ = child.query_table(
            "WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM c WHERE x < 1000000) SELECT x, x * 2 AS y FROM c"
        )
        assert t1m.num_rows == 1_000_000
        assert t1m.column(0)[0].as_py() == 1
        assert t1m.column(0)[999_999].as_py() == 1_000_000
        assert t1m.column(1)[999_999].as_py() == 2_000_000
        print("  [sqlite] 1M rows OK")

        # Backpressure & peak RSS check with slow client reading 10M rows
        if run_10m:
            sql_10m = (
                "WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM c WHERE x < 10000000) "
                "SELECT x, 'payload_0123456789abcdef' AS s FROM c"
            )
            sock = socket.create_connection(("127.0.0.1", child.port), timeout=120)
            req = (
                f"POST /v1/query HTTP/1.1\r\n"
                f"Host: 127.0.0.1:{child.port}\r\n"
                f"Authorization: Bearer {child.token}\r\n"
                f"Content-Length: {len(sql_10m)}\r\n"
                f"Connection: close\r\n\r\n{sql_10m}"
            ).encode()
            sock.sendall(req)
            total_bytes = 0
            reads = 0
            while True:
                chunk = sock.recv(65536)
                if not chunk:
                    break
                total_bytes += len(chunk)
                reads += 1
                if reads % 200 == 0:
                    time.sleep(0.01)
            sock.close()
            peak_mb = read_rss_hwm_mb(child.proc.pid)
            print(f"  [sqlite] 10M rows slow client: {total_bytes / 1e6:.1f} MB streamed, child peak RSS = {peak_mb:.1f} MB")
            assert total_bytes > 200_000_000
            assert peak_mb < 350.0, f"child peak RSS too high under backpressure: {peak_mb:.1f} MB"
    finally:
        child.close()


def test_postgres(binary: str, drv_path: str) -> None:
    print("=== Testing PostgreSQL driver ===")
    pg_uri = os.environ.get("ADBC_TEST_PG_URI", "postgresql://postgres:pgpass@127.0.0.1:5432/postgres")
    # Set up test table via Python driver manager
    import adbc_driver_manager
    pdb = adbc_driver_manager.AdbcDatabase(driver=drv_path, uri=pg_uri)
    pcn = adbc_driver_manager.AdbcConnection(pdb)
    pst = adbc_driver_manager.AdbcStatement(pcn)
    pst.set_sql_query("""
        DROP TABLE IF EXISTS adbc_child_t;
        CREATE TABLE adbc_child_t (
            id INT,
            big BIGINT,
            dec_fixed NUMERIC(12, 3),
            dec_unbounded NUMERIC,
            flt DOUBLE PRECISION,
            flag BOOLEAN,
            txt TEXT,
            raw BYTEA,
            d DATE,
            ts TIMESTAMP,
            tstz TIMESTAMPTZ,
            j JSONB,
            u UUID
        );
        INSERT INTO adbc_child_t VALUES
            (1, 100000000000, 123456.789, 987654.321, 1.5, true, 'hello', E'\\\\xDEADBEEF', DATE '2026-12-01', TIMESTAMP '2026-12-01 10:20:30', TIMESTAMPTZ '2026-12-01 10:20:30+00', '{"a": 1}', '550e8400-e29b-41d4-a716-446655440000'),
            (2, -42, -0.001, 'NaN'::numeric, -3.25, false, '', NULL, DATE '1999-01-01', NULL, NULL, NULL, NULL),
            (NULL, NULL, NULL, 'Infinity'::numeric, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL);
        ANALYZE adbc_child_t;

        DROP TABLE IF EXISTS adbc_pg_types_t;
        DROP TYPE IF EXISTS adbc_mood_enum;
        CREATE TYPE adbc_mood_enum AS ENUM ('ok', 'sad');
        CREATE TABLE adbc_pg_types_t (
            ttz TIMETZ,
            ip INET,
            net CIDR,
            mac MACADDR,
            x XML,
            pt POINT,
            mon MONEY,
            o OID,
            na NUMERIC[],
            b BYTEA,
            u UUID,
            j JSON,
            jb JSONB,
            iv INTERVAL,
            ia INT[],
            ta TEXT[],
            em adbc_mood_enum
        );
        INSERT INTO adbc_pg_types_t VALUES (
            '12:30:00+02'::timetz, '10.0.0.1/24'::inet, '10.0.0.0/24'::cidr, '08:00:2b:01:02:03'::macaddr,
            '<a>1</a>'::xml, '(1,2)'::point, '$12.34'::money, 3000000000::oid,
            ARRAY[1.5::numeric, 2.5::numeric],
            E'\\\\x0102', '550e8400-e29b-41d4-a716-446655440000', '{"a":1}', '{"b":2}',
            '1 day'::interval, ARRAY[1, 2], ARRAY['x', 'y'], 'ok'
        );
    """)
    pst.execute_update()
    pst.close()

    child = ChildClient(binary, drv_path, {"uri": pg_uri})
    try:
        assert child.port is not None
        assert "PostgreSQL" in child.handshake["vendor"], child.handshake
        assert child.handshake["catalog"] == "postgres", child.handshake
        assert child.handshake["schema"] == "public", child.handshake
        run_common_contract_checks(child, "postgres")

        # Schemas: filtered to current PG database ("postgres"), no template0/template1
        st, _, body = child.request("POST", "/v1/adbc/schemas", b"{}")
        assert st == 200, (st, body)
        schemas = json.loads(body)["schemas"]
        assert ["postgres", "public"] in schemas, schemas
        assert all(c == "postgres" for c, _ in schemas), f"unexpected foreign PG catalogs: {schemas}"

        # Tables
        st, _, body = child.request("POST", "/v1/adbc/tables", json.dumps({"catalog": "postgres", "schema": "public"}).encode())
        assert st == 200, (st, body)
        tnames = {t["name"] for t in json.loads(body)["tables"]}
        assert "adbc_child_t" in tnames, tnames

        # Table schema: NUMERIC(12,3) -> Decimal128(12,3), unbounded NUMERIC -> Float64 + iceblood:converted=true,
        # iceblood:source metadata present, Iceblood-Estimated-Rows header present after ANALYZE!
        st, rh, body = child.request(
            "POST",
            "/v1/adbc/table",
            json.dumps({"catalog": "postgres", "schema": "public", "name": "adbc_child_t"}).encode(),
        )
        assert st == 200, (st, body)
        assert rh.get("iceblood-estimated-rows") == "3", f"expected estimated rows 3, got {rh}"
        sch = ipc.open_stream(body).schema
        f_fixed = sch.field("dec_fixed")
        f_unb = sch.field("dec_unbounded")
        assert f_fixed.type == pa.decimal128(12, 3), f_fixed
        assert f_unb.type == pa.float64(), f_unb
        assert f_unb.metadata and f_unb.metadata.get(b"iceblood:converted") == b"true", f_unb.metadata
        assert f_fixed.metadata and f_fixed.metadata.get(b"iceblood:source") == b"numeric", f_fixed.metadata
        assert sch.field("j").metadata and sch.field("j").metadata.get(b"iceblood:type") == b"JSON", sch.field("j").metadata
        assert sch.field("u").metadata and sch.field("u").metadata.get(b"iceblood:type") == b"UUID", sch.field("u").metadata

        # Missing table -> 404 42P01
        st_m, _, body_m = child.request("POST", "/v1/adbc/table", json.dumps({"catalog": "postgres", "schema": "public", "name": "no_such_pg_table"}).encode())
        assert st_m == 404 and json.loads(body_m)["error"]["sqlstate"] == "42P01", (st_m, body_m)

        # Query with Iceblood-Column-Types for NUMERIC(12,3) and DOUBLE
        got, _ = child.query_table(
            "SELECT id, big, dec_fixed, dec_unbounded, flt, flag, txt, raw, d, ts, tstz, j, u FROM adbc_child_t ORDER BY id NULLS LAST",
            headers={
                "Iceblood-Types": "sql",
                "Iceblood-Column-Types": json.dumps([None, None, "DECIMAL(12, 3)", "DOUBLE", None, None, None, None, None, None, None, None, None]),
            },
        )
        assert got.num_rows == 3
        assert got.schema.field("dec_fixed").type == pa.decimal128(12, 3)
        assert str(got.column("dec_fixed")[0].as_py()) == "123456.789"
        assert str(got.column("dec_fixed")[1].as_py()) == "-0.001"
        assert got.column("dec_fixed")[2].as_py() is None
        assert got.schema.field("dec_unbounded").type == pa.float64()
        assert got.column("dec_unbounded")[0].as_py() == 987654.321
        assert got.column("dec_unbounded")[1].as_py() != got.column("dec_unbounded")[1].as_py()  # NaN
        assert got.column("dec_unbounded")[2].as_py() == float("inf")

        # Empty result set
        empty, _ = child.query_table("SELECT id, txt FROM adbc_child_t WHERE false")
        assert empty.num_rows == 0 and empty.column_names == ["id", "txt"]

        # Review #6: PostgreSQL infinities map to engine FAR / -FAR & FAR_DAY / -FAR_DAY; wrapped far-future fails 22008
        t_inf, _ = child.query_table(
            "SELECT 'infinity'::date AS d_pos, '-infinity'::date AS d_neg, "
            "'4713-01-01 BC'::date AS d_bc, "
            "'infinity'::timestamp AS ts_pos, '-infinity'::timestamp AS ts_neg, "
            "'infinity'::timestamptz AS tz_pos, '-infinity'::timestamptz AS tz_neg, "
            "'4713-01-01 00:00:00 BC'::timestamp AS ts_bc"
        )
        assert t_inf.column("d_pos").cast(pa.int32())[0].as_py() == 2_147_483_647
        assert t_inf.column("d_neg").cast(pa.int32())[0].as_py() == -2_147_483_647
        assert t_inf.column("d_bc").cast(pa.int32())[0].as_py() == -2_440_550
        assert t_inf.column("ts_pos").cast(pa.int64())[0].as_py() == 9_223_372_036_854_775_807
        assert t_inf.column("ts_neg").cast(pa.int64())[0].as_py() == -9_223_372_036_854_775_807
        assert t_inf.column("tz_pos").cast(pa.int64())[0].as_py() == 9_223_372_036_854_775_807
        assert t_inf.column("tz_neg").cast(pa.int64())[0].as_py() == -9_223_372_036_854_775_807
        assert t_inf.column("ts_bc").cast(pa.int64())[0].as_py() == -210_863_520_000_000_000

        # Wrapped timestamp ('294276-12-31 23:59:59'::timestamp) must fail with 22008 naming column and row
        qid_wrap = "pg_ts_wrap_22008"
        wrap_sql = "SELECT '294276-12-31 23:59:59'::timestamp AS bad_ts"
        conn_w = http.client.HTTPConnection("127.0.0.1", child.port, timeout=10)
        conn_w.request(
            "POST",
            "/v1/query",
            body=wrap_sql.encode("utf-8"),
            headers={
                "Authorization": f"Bearer {child.token}",
                "Iceblood-Query-Id": qid_wrap,
                "Content-Length": str(len(wrap_sql)),
            },
        )
        resp_w = conn_w.getresponse()
        assert resp_w.status == 200
        try:
            raw_w = resp_w.read()
            failed_w = False
            try:
                ipc.open_stream(raw_w).read_all()
            except Exception:
                failed_w = True
            assert failed_w, "wrapped PG timestamp should never be delivered"
        except http.client.IncompleteRead:
            pass
        finally:
            conn_w.close()
        st_qw, _, b_qw = child.request("GET", f"/v1/query/{qid_wrap}")
        assert st_qw == 200, (st_qw, b_qw)
        qw = json.loads(b_qw)
        assert qw["state"] == "failed" and qw["error"]["sqlstate"] == "22008", qw
        assert "bad_ts" in qw["error"]["message"] and "row 0" in qw["error"]["message"], qw
        print("  [postgres] infinities (DATE/TIMESTAMP/TIMESTAMPTZ) & wrapped overflow 22008 OK")

        # Review #7: PG raw binary opaque types, money, oid, numeric[] advertise iceblood:read in /v1/adbc/table
        st_pt, _, b_pt = child.request(
            "POST",
            "/v1/adbc/table",
            json.dumps({"catalog": "postgres", "schema": "public", "name": "adbc_pg_types_t"}).encode(),
        )
        assert st_pt == 200, (st_pt, b_pt)
        pt_sch = ipc.open_stream(b_pt).schema
        for cname in ["ttz", "ip", "net", "mac", "x", "pt", "mon"]:
            f = pt_sch.field(cname)
            assert f.type == pa.string(), (cname, f)
            assert f.metadata and f.metadata.get(b"iceblood:read") == b"text", (cname, f.metadata)
        f_oid = pt_sch.field("o")
        assert f_oid.type == pa.int64(), f_oid
        assert f_oid.metadata and f_oid.metadata.get(b"iceblood:read") == b"int8", f_oid.metadata
        f_na = pt_sch.field("na")
        assert f_na.type == pa.list_(pa.float64()), f_na
        assert f_na.metadata and f_na.metadata.get(b"iceblood:read") == b"float8[]", f_na.metadata
        for cname in ["b", "u", "j", "jb", "iv", "ia", "ta", "em"]:
            f = pt_sch.field(cname)
            assert not (f.metadata and b"iceblood:read" in f.metadata), (cname, f.metadata)
        # Verify the cast expressions return clean readable values
        t_cast, _ = child.query_table(
            'SELECT CAST("ttz" AS text) AS ttz, CAST("ip" AS text) AS ip, CAST("mon" AS text) AS mon, '
            'CAST("o" AS int8) AS o, CAST("na" AS float8[]) AS na FROM adbc_pg_types_t'
        )
        assert "12:30:00" in t_cast.column("ttz")[0].as_py()
        assert t_cast.column("ip")[0].as_py() == "10.0.0.1/24"
        assert "12.34" in t_cast.column("mon")[0].as_py()
        assert t_cast.column("o")[0].as_py() == 3_000_000_000
        assert t_cast.column("na")[0].as_py() == [1.5, 2.5]
        print("  [postgres] opaque binary / money / oid / numeric[] iceblood:read metadata & casts OK")

        # Cancel SELECT pg_sleep(30) within 300 ms
        qid_pg = "pg_cancel_sleep"
        done_ev = threading.Event()
        def run_sleep():
            try:
                child.query_table("SELECT pg_sleep(30)", headers={"Iceblood-Query-Id": qid_pg}, timeout=20.0)
            except Exception:
                pass
            finally:
                done_ev.set()

        t = threading.Thread(target=run_sleep, daemon=True)
        t.start()
        time.sleep(0.25)
        t0 = time.monotonic()
        st_c, _, _ = child.request("DELETE", f"/v1/query/{qid_pg}")
        assert st_c == 204
        assert done_ev.wait(timeout=3.0), "pg_sleep(30) cancel did not finish"
        elapsed_ms = (time.monotonic() - t0) * 1000.0
        assert elapsed_ms < 300.0, f"PostgreSQL cancel took {elapsed_ms:.1f} ms (limit 300 ms)"
        print(f"  [postgres] cancel pg_sleep(30) completed in {elapsed_ms:.1f} ms OK")

        # Review #3: DELETE right after request, 50 times with random delays 0..5 ms (cancel must never be lost)
        rng = random.Random(42)
        t_race_start = time.monotonic()
        for r_idx in range(50):
            qid_r = f"pg_cancel_race_{r_idx}"
            ev_r = threading.Event()
            completed_sleep: list[bool] = []
            def run_race(q=qid_r, ev=ev_r, comp=completed_sleep):
                try:
                    child.query_table("SELECT pg_sleep(30)", headers={"Iceblood-Query-Id": q}, timeout=10.0)
                    comp.append(True)
                except Exception:
                    pass
                finally:
                    ev.set()
            tr = threading.Thread(target=run_race, daemon=True)
            tr.start()
            delay = rng.uniform(0.0, 0.005)
            if delay > 0:
                time.sleep(delay)
            st_r, _, _ = child.request("DELETE", f"/v1/query/{qid_r}")
            assert st_r == 204
            assert ev_r.wait(timeout=3.0), f"cancel race iteration {r_idx} (delay={delay*1000:.2f}ms) lost cancel!"
            assert not completed_sleep, f"cancel race iteration {r_idx} ran pg_sleep to completion!"
        print(f"  [postgres] 50x random 0..5ms cancel race completed in {time.monotonic() - t_race_start:.2f} s OK")

        # An error after the first rows keeps the database's SQLSTATE, which the C stream itself doesn't carry.
        try:
            child.query_table("SELECT 1 / (900000 - g) AS x FROM generate_series(1, 1000000) g", headers={"Iceblood-Query-Id": "late_error"})
        except (RuntimeError, ValueError, http.client.HTTPException):
            pass  # The answer ends early, and its state says why.
        _, _, b_late = child.request("GET", "/v1/query/late_error")
        assert json.loads(b_late)["error"]["sqlstate"] == "22012", b_late
        print("  [postgres] SQLSTATE of an error in mid-stream OK")

        # Review #1: broken connections evicted after pg_terminate_backend (at most one error, then works)
        t_pre, _ = child.query_table("SELECT 77 AS pre")
        assert t_pre.column(0)[0].as_py() == 77
        pst_kill = adbc_driver_manager.AdbcStatement(pcn)
        pst_kill.set_sql_query(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE pid <> pg_backend_pid() AND datname = current_database()"
        )
        ps_k, _ = pst_kill.execute_query()
        pa.RecordBatchReader._import_from_c(ps_k.address).read_all()
        pst_kill.close()
        errors_after_kill = 0
        succeeded_after_kill = False
        for _ in range(2):
            try:
                t_post, _ = child.query_table("SELECT 88 AS post")
                if t_post.column(0)[0].as_py() == 88:
                    succeeded_after_kill = True
                    break
            except RuntimeError:
                errors_after_kill += 1
        assert succeeded_after_kill and errors_after_kill <= 1, (errors_after_kill, succeeded_after_kill)
        # Follow-up queries must all succeed cleanly too
        for k in range(4):
            t_ok, _ = child.query_table(f"SELECT {k} AS v")
            assert t_ok.column(0)[0].as_py() == k
        print(f"  [postgres] pg_terminate_backend recovery OK (transient errors={errors_after_kill})")

        # 8 concurrent PostgreSQL queries
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
            futs = [ex.submit(child.query_table, f"SELECT sum(i) FROM generate_series(1, 10000) AS s(i) WHERE i > {k}") for k in range(8)]
            vals = [f.result()[0].column(0)[0].as_py() for f in futs]
        assert len(vals) == 8 and vals[0] == 50005000
        print("  [postgres] 8 concurrent queries OK")

        # 1M rows from PostgreSQL
        t1m, _ = child.query_table("SELECT g, g * 3 AS g3 FROM generate_series(1, 1000000) AS g")
        assert t1m.num_rows == 1_000_000
        assert t1m.column(0)[0].as_py() == 1 and t1m.column(1)[999_999].as_py() == 3_000_000
        print("  [postgres] 1M rows OK")

        # Secret redaction for URI password on failed PostgreSQL connection
        uri_secret = "SecretUriPw999xyz"
        bad_uri = f"postgresql://postgres:{uri_secret}@127.0.0.1:5432/postgres"
        c_bad_pg = ChildClient(binary, drv_path, {"uri": bad_uri})
        assert "error" in c_bad_pg.handshake, c_bad_pg.handshake
        out_txt = json.dumps(c_bad_pg.handshake)
        err_txt = c_bad_pg.proc.stderr.read().decode("utf-8", "replace") if c_bad_pg.proc.stderr else ""
        c_bad_pg.proc.wait(timeout=5)
        assert uri_secret not in out_txt and uri_secret not in err_txt, (out_txt, err_txt)
        print("  [postgres] URI password redaction OK")
    finally:
        child.close()
        pcn.close()
        pdb.close()


def test_flightsql(binary: str, drv_path: str) -> None:
    print("=== Testing Flight SQL driver (Go) against `iceblood serve --flight-listen` ===")
    http_port = find_free_port()
    flight_port = find_free_port()
    srv = subprocess.Popen(
        [
            binary, "serve", "--no-init",
            "--listen", f"127.0.0.1:{http_port}",
            "--flight-listen", f"127.0.0.1:{flight_port}",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        # Wait for Flight port to accept TCP
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline:
            try:
                with socket.create_connection(("127.0.0.1", flight_port), timeout=0.2):
                    break
            except OSError:
                time.sleep(0.05)
        else:
            raise RuntimeError("iceblood serve --flight-listen did not start")

        child = ChildClient(binary, drv_path, {"uri": f"grpc+tcp://127.0.0.1:{flight_port}"})
        try:
            assert child.port is not None
            run_common_contract_checks(child, "flightsql")
            tbl, _ = child.query_table("SELECT i, i * 10 AS ten, 'row_' || i::VARCHAR AS label FROM range(100) t(i)")
            assert tbl.num_rows == 100
            assert tbl.column(0)[99].as_py() == 99
            assert tbl.column(1)[99].as_py() == 990
            assert tbl.column(2)[0].as_py() == "row_0"
            print("  [flightsql] Go driver query OK")
        finally:
            child.close()

        # Review #5a: DECIMAL256 ("d:P,S,256") end-to-end via real Go Flight SQL driver + pyarrow.flight
        _test_flightsql_decimal256(binary, drv_path)
    finally:
        srv.terminate()
        try:
            srv.wait(timeout=5)
        except subprocess.TimeoutExpired:
            srv.kill()
            srv.wait(timeout=5)


def _pb_varint(n: int) -> bytes:
    out = bytearray()
    while n >= 0x80:
        out.append((n & 0x7F) | 0x80)
        n >>= 7
    out.append(n)
    return bytes(out)


def _pb_bytes(field_no: int, data: bytes) -> bytes:
    return _pb_varint((field_no << 3) | 2) + _pb_varint(len(data)) + data


def _test_flightsql_decimal256(binary: str, drv_path: str) -> None:
    import pyarrow.flight as fl

    d256_tbl = pa.table(
        {
            "c_narrow": pa.array(
                [Decimal("123456.7890"), Decimal("-0.0005"), None],
                type=pa.decimal256(38, 4),
            ),
            "c_wide": pa.array(
                [Decimal("1234567890123456789012345678901234567890.123456"), Decimal("-2.500000"), None],
                type=pa.decimal256(50, 6),
            ),
        }
    )
    ticket_val = _pb_bytes(1, b"dec256_q")
    ticket_any = (
        _pb_bytes(1, b"type.googleapis.com/arrow.flight.protocol.sql.TicketStatementQuery")
        + _pb_bytes(2, ticket_val)
    )

    class Dec256FlightServer(fl.FlightServerBase):
        def get_flight_info(self, context, descriptor):
            if descriptor.command and b"CommandStatementQuery" not in descriptor.command:
                raise fl.FlightUnimplementedError("only CommandStatementQuery implemented")
            return fl.FlightInfo(
                d256_tbl.schema,
                descriptor,
                [fl.FlightEndpoint(ticket_any, [])],
                d256_tbl.num_rows,
                -1,
            )

        def do_get(self, context, ticket):
            return fl.RecordBatchStream(d256_tbl)

    port = find_free_port()
    srv = Dec256FlightServer(f"grpc+tcp://127.0.0.1:{port}")
    t = threading.Thread(target=srv.serve, daemon=True)
    t.start()
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.1):
                break
        except OSError:
            time.sleep(0.02)
    try:
        child = ChildClient(binary, drv_path, {"uri": f"grpc+tcp://127.0.0.1:{port}"})
        try:
            assert child.port is not None, child.handshake
            got, _ = child.query_table("SELECT 1")
            assert got.num_rows == 3
            f_narrow = got.schema.field("c_narrow")
            f_wide = got.schema.field("c_wide")
            assert f_narrow.type == pa.decimal128(38, 4), f_narrow
            assert not (f_narrow.metadata and b"iceblood:converted" in f_narrow.metadata), f_narrow.metadata
            assert str(got.column("c_narrow")[0].as_py()) == "123456.7890"
            assert str(got.column("c_narrow")[1].as_py()) == "-0.0005"
            assert got.column("c_narrow")[2].as_py() is None

            assert f_wide.type == pa.float64(), f_wide
            assert f_wide.metadata and f_wide.metadata.get(b"iceblood:converted") == b"true", f_wide.metadata
            assert abs(got.column("c_wide")[0].as_py() - 1.2345678901234568e39) / 1.2345678901234568e39 < 1e-12
            assert got.column("c_wide")[1].as_py() == -2.5
            assert got.column("c_wide")[2].as_py() is None
            print("  [flightsql] DECIMAL256 narrow (Decimal128) & wide (DOUBLE + iceblood:converted) OK")
        finally:
            child.close()
    finally:
        srv.shutdown()
        t.join(timeout=5)


def test_duckdb(binary: str, drv_info: dict, tmp: Path) -> None:
    print("=== Testing DuckDB ADBC driver ===")
    import duckdb as _ddb_mod

    ddb_path = tmp / "test.duckdb"
    dcon = _ddb_mod.connect(str(ddb_path))
    dcon.execute("CREATE TABLE t_mixed (id INT, u UNION(num INT, txt VARCHAR), label VARCHAR)")
    dcon.execute("INSERT INTO t_mixed VALUES (1, 42, 'ok')")
    dcon.close()

    env_extra = {}
    if drv_info.get("ld_preload"):
        env_extra["LD_PRELOAD"] = drv_info["ld_preload"]
    child = ChildClient(
        binary,
        drv_info["path"],
        {"path": str(ddb_path)},
        entrypoint=drv_info["entrypoint"],
        env_extra=env_extra,
    )
    try:
        assert child.port is not None
        run_common_contract_checks(child, "duckdb")
        tbl, _ = child.query_table("SELECT 42::BIGINT AS a, 'duck'::VARCHAR AS b, 3.5::DOUBLE AS c, [1, 2, 3] AS lst, {'k': 7} AS st")
        assert tbl.num_rows == 1
        assert tbl.column("a")[0].as_py() == 42
        assert tbl.column("b")[0].as_py() == "duck"
        assert tbl.column("c")[0].as_py() == 3.5
        assert tbl.column("lst")[0].as_py() == [1, 2, 3]
        assert tbl.column("st")[0].as_py() == {"k": 7}
        # Test Map type!
        tbl_m, _ = child.query_table("SELECT MAP {'a': 1, 'b': 2} AS m")
        assert tbl_m.num_rows == 1
        assert dict(tbl_m.column("m")[0].as_py()) == {"a": 1, "b": 2}

        # Test rich scalar & extension types (unsigned, float32, decimal, date, ts, tstz, uuid, interval)
        tbl_types, _ = child.query_table(
            "SELECT 250::UTINYINT AS u8, 65000::USMALLINT AS u16, 4000000000::UINTEGER AS u32, "
            "18000000000000000000::UBIGINT AS u64, 1.25::FLOAT AS f32, 12345.6789::DECIMAL(18, 4) AS dec, "
            "DATE '2026-06-15' AS dt, TIMESTAMP '2026-06-15 12:34:56' AS ts, "
            "TIMESTAMPTZ '2026-06-15 12:34:56+00' AS tstz, "
            "'550e8400-e29b-41d4-a716-446655440000'::UUID AS uid, INTERVAL 2 DAY AS iv",
            headers={"Iceblood-Types": "sql"},
        )
        assert tbl_types.num_rows == 1
        assert tbl_types.column("u8")[0].as_py() == 250
        assert tbl_types.column("u16")[0].as_py() == 65000
        assert tbl_types.column("u32")[0].as_py() == 4000000000
        assert tbl_types.column("u64")[0].as_py() == 18000000000000000000
        assert abs(tbl_types.column("f32")[0].as_py() - 1.25) < 1e-6
        assert str(tbl_types.column("dec")[0].as_py()) == "12345.6789"

        # Test >16 MiB batch splitting: 3000 rows x 10 KB string (~30 MB) must arrive as >= 2 IPC batches
        st_big, _, raw_big = child.request(
            "POST",
            "/v1/query",
            b"SELECT repeat('x', 10000) AS s FROM range(3000)",
            timeout=60.0,
        )
        assert st_big == 200, st_big
        rdr_big = ipc.open_stream(raw_big)
        batches = list(rdr_big)
        assert len(batches) >= 2, f"expected >= 2 split batches for ~30 MB payload, got {len(batches)}"
        total_big_rows = sum(b.num_rows for b in batches)
        assert total_big_rows == 3000, total_big_rows
        assert batches[0].column(0)[0].as_py() == "x" * 10000

        # Test DuckDB metadata endpoints (/v1/adbc/schemas, /v1/adbc/tables)
        st_ds, _, body_ds = child.request("POST", "/v1/adbc/schemas", b"{}")
        assert st_ds == 200, (st_ds, body_ds)
        d_schemas = json.loads(body_ds)["schemas"]
        assert len(d_schemas) >= 1, d_schemas
        st_dt, _, body_dt = child.request(
            "POST", "/v1/adbc/tables", json.dumps({"catalog": d_schemas[0][0], "schema": d_schemas[0][1]}).encode()
        )
        assert st_dt == 200, (st_dt, body_dt)

        # Review #5b: /v1/adbc/table marks unsupported column (DuckDB UNION) as Null + iceblood:unsupported
        st_ut, _, body_ut = child.request(
            "POST",
            "/v1/adbc/table",
            json.dumps({"catalog": d_schemas[0][0], "schema": d_schemas[0][1], "name": "t_mixed"}).encode(),
        )
        assert st_ut == 200, (st_ut, body_ut)
        u_sch = ipc.open_stream(body_ut).schema
        assert u_sch.field("id").type == pa.int32(), u_sch
        assert u_sch.field("label").type == pa.string(), u_sch
        fu = u_sch.field("u")
        assert fu.type == pa.null(), fu
        assert fu.metadata and fu.metadata.get(b"iceblood:unsupported"), fu.metadata
        # Selecting readable columns succeeds; selecting the unsupported column fails 501 / 0A000
        t_good, _ = child.query_table("SELECT id, label FROM t_mixed")
        assert t_good.column("id")[0].as_py() == 1 and t_good.column("label")[0].as_py() == "ok"
        st_bad_u, _, body_bad_u = child.request("POST", "/v1/query", b"SELECT u FROM t_mixed")
        assert st_bad_u == 501 and json.loads(body_bad_u)["error"]["sqlstate"] == "0A000", (st_bad_u, body_bad_u)
        print(f"  [duckdb] DuckDB ADBC query (nested, Map, rich types, {len(batches)} split batches, metadata, unsupported col) OK")
    finally:
        child.close()


def test_lifecycle_and_security(binary: str, sqlite_drv: str, tmp: Path) -> None:
    print("=== Testing lifecycle, manifests, crash, stdin EOF, secrets ===")

    # 1. Driver not found -> names driver, searched dirs, and `dbc install NAME`
    c_miss = ChildClient(binary, "nonexistent_driver_xyz", {}, paths=[str(tmp / "custom_dir")])
    assert "error" in c_miss.handshake, c_miss.handshake
    msg = c_miss.handshake["error"]["message"]
    assert "nonexistent_driver_xyz" in msg
    assert str(tmp / "custom_dir") in msg
    assert "dbc install nonexistent_driver_xyz" in msg
    assert c_miss.proc.wait(timeout=5) == 1
    print("  [lifecycle] driver-not-found message OK")

    # 2. Manifest lookup in ADBC_DRIVER_PATH
    mdir = tmp / "manifests"
    mdir.mkdir()
    (mdir / "my_sqlite.toml").write_text(
        f'manifest_version = 1\n[Driver]\nshared = "{sqlite_drv}"\n'
    )
    c_man = ChildClient(binary, "my_sqlite", {"uri": ":memory:"}, env_extra={"ADBC_DRIVER_PATH": str(mdir)})
    try:
        assert c_man.port is not None
        tbl, _ = c_man.query_table("SELECT 7 AS seven")
        assert tbl.column(0)[0].as_py() == 7
        print("  [lifecycle] ADBC_DRIVER_PATH manifest lookup OK")
    finally:
        c_man.close()

    # 3. Secret redaction: driver error with secret value must redact secret to ***
    secret_pw = "UltraSecretPassword98765"
    c_sec = ChildClient(
        binary,
        sqlite_drv,
        {"uri": ":memory:", "password": secret_pw},
    )
    # SQLite rejects unknown option "password" -> error must NOT leak secret_pw
    if "error" in c_sec.handshake:
        raw_out = json.dumps(c_sec.handshake)
        stderr_txt = c_sec.proc.stderr.read().decode("utf-8", "replace") if c_sec.proc.stderr else ""
        assert secret_pw not in raw_out and secret_pw not in stderr_txt
        c_sec.proc.wait(timeout=5)
    else:
        c_sec.close()
    print("  [lifecycle] secret redaction OK")

    # 4. Stdin closed ends the child while a query is running
    c_eof = ChildClient(binary, sqlite_drv, {"uri": ":memory:"})
    long_sql = "WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM c WHERE x < 500000000) SELECT sum(x) FROM c"
    t = threading.Thread(target=lambda: _swallow(lambda: c_eof.query_table(long_sql, timeout=10.0)), daemon=True)
    t.start()
    time.sleep(0.15)
    assert c_eof.proc.stdin is not None
    c_eof.proc.stdin.close()
    rc = c_eof.proc.wait(timeout=3)
    assert rc == 0, f"expected clean exit 0 on stdin EOF, got {rc}"
    print("  [lifecycle] stdin EOF exits running child cleanly OK")

    # 5. Child killed with SIGSEGV is seen as error by client and leaves no process
    c_crash = ChildClient(binary, sqlite_drv, {"uri": ":memory:"})
    crash_err: list[Exception] = []
    def run_for_crash():
        try:
            c_crash.query_table(long_sql, timeout=10.0)
        except Exception as e:
            crash_err.append(e)

    t2 = threading.Thread(target=run_for_crash, daemon=True)
    t2.start()
    time.sleep(0.15)
    c_crash.proc.send_signal(signal.SIGSEGV)
    rc_crash = c_crash.proc.wait(timeout=5)
    t2.join(timeout=5)
    assert rc_crash == -signal.SIGSEGV or rc_crash == 128 + signal.SIGSEGV, f"unexpected crash rc={rc_crash}"
    assert len(crash_err) == 1, "client did not observe error when child died with SIGSEGV"
    assert c_crash.proc.poll() is not None
    print("  [lifecycle] SIGSEGV crash handling OK")


def _swallow(fn):
    try:
        fn()
    except Exception:
        pass


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("iceblood", help="Path to iceblood binary")
    ap.add_argument("--drivers", default="", help="Comma-separated subset: sqlite,postgres,flightsql,duckdb")
    ap.add_argument("--slow-10m", action="store_true", help="Include 10M-row slow-client backpressure RSS test")
    args = ap.parse_args()

    binary = os.path.abspath(args.iceblood)
    discovered = discover_drivers()
    wanted = [d.strip() for d in args.drivers.split(",") if d.strip()] if args.drivers else list(discovered.keys())
    if not wanted:
        sys.exit("No ADBC drivers discovered in environment")

    print(f"Discovered drivers: {list(discovered.keys())}; running: {wanted}")
    tmp = Path(tempfile.mkdtemp(prefix="adbc-child-test-"))
    try:
        if "sqlite" in wanted and "sqlite" in discovered:
            test_sqlite(binary, discovered["sqlite"]["path"], tmp, run_10m=args.slow_10m)
            test_lifecycle_and_security(binary, discovered["sqlite"]["path"], tmp)
        if "postgres" in wanted and "postgres" in discovered:
            test_postgres(binary, discovered["postgres"]["path"])
        if "flightsql" in wanted and "flightsql" in discovered:
            test_flightsql(binary, discovered["flightsql"]["path"])
        if "duckdb" in wanted and "duckdb" in discovered:
            test_duckdb(binary, discovered["duckdb"], tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("ALL ADBC CHILD TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
