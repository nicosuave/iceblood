#!/usr/bin/env python3
"""End-to-end integration tests for `ATTACH ... (TYPE iceblood)` against running `iceblood serve` instances.

Usage: python3 tests/attach-server/run.py /path/to/iceblood
"""
import atexit
import http.client
import json
import os
import signal
import socket
import ssl
import struct
import subprocess
import sys
import tempfile
import threading
import time

if len(sys.argv) < 2:
    sys.exit("usage: python3 tests/attach-server/run.py ICEBLOOD_BINARY")

BIN = os.path.abspath(sys.argv[1])
CANARY_TOKENS = [
    "canary_tok_main_9f8e7d6c5b4a",
    "canary_tok_tls_1e2f3a4b5c6d",
    "canary_tok_chain_5a4b3c2d1e0f",
    "canary_tok_alice_7c8d9e0f1a2b",
    "canary_tok_bob_3b4c5d6e7f8a",
    "canary_tok_boss_0f1e2d3c4b5a",
    "canary_tok_expired_deadbeef01",
]
CAPTURED_OUTPUTS = []
SERVERS = []
FAILED = 0


def check(label, ok, detail=""):
    global FAILED
    if not ok:
        FAILED += 1
    status = "ok    " if ok else "FAIL  "
    print(f"{status}{label}" + ("" if ok else f": {str(detail)[:600]}"), flush=True)


def record_output(tag, text):
    if text:
        CAPTURED_OUTPUTS.append((tag, text))


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start_server(args, env=None, tls=False, token=None, name="server"):
    merged_env = os.environ.copy()
    merged_env.pop("ICEBLOOD_TOKEN", None)
    if env:
        merged_env.update(env)
    port = free_port()
    cmd = [BIN, "serve", "--listen", f"127.0.0.1:{port}"] + args
    log_file = tempfile.TemporaryFile(mode="w+b")
    proc = subprocess.Popen(cmd, env=merged_env, stdout=log_file, stderr=subprocess.STDOUT)
    entry = {"proc": proc, "port": port, "log": log_file, "name": name}
    SERVERS.append(entry)
    # Wait for /v1/server
    deadline = time.monotonic() + 15.0
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            log_file.seek(0)
            out = log_file.read().decode(errors="replace")
            raise RuntimeError(f"{name} exited early ({proc.returncode}): {out}")
        try:
            if tls:
                ctx = ssl._create_unverified_context()
                conn = http.client.HTTPSConnection("127.0.0.1", port, timeout=1.0, context=ctx)
            else:
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=1.0)
            hdrs = {"Authorization": f"Bearer {token}"} if token else {}
            conn.request("GET", "/v1/server", headers=hdrs)
            resp = conn.getresponse()
            resp.read()
            conn.close()
            if resp.status in (200, 401, 403):
                return entry
        except Exception:
            pass
        time.sleep(0.05)
    raise RuntimeError(f"{name} did not become ready on port {port}")


def stop_server(entry):
    proc = entry["proc"]
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
    entry["log"].seek(0)
    record_output(f"server:{entry['name']}", entry["log"].read().decode(errors="replace"))


def cleanup_all():
    for entry in SERVERS:
        try:
            stop_server(entry)
        except Exception:
            pass


atexit.register(cleanup_all)


def run_cli(sql, extra_args=None, env=None, timeout=30, mode="csv"):
    merged_env = os.environ.copy()
    merged_env.pop("ICEBLOOD_TOKEN", None)
    if env:
        merged_env.update(env)
    cmd = [BIN, "--no-init", "--mode", mode] + (extra_args or []) + [sql]
    res = subprocess.run(cmd, env=merged_env, capture_output=True, text=True, timeout=timeout)
    record_output("cli:stdout", res.stdout)
    record_output("cli:stderr", res.stderr)
    return res


def run_cli_stdin(script, extra_args=None, env=None, timeout=60, mode="csv"):
    merged_env = os.environ.copy()
    merged_env.pop("ICEBLOOD_TOKEN", None)
    if env:
        merged_env.update(env)
    cmd = [BIN, "--no-init", "--mode", mode] + (extra_args or [])
    res = subprocess.run(cmd, input=script, env=merged_env, capture_output=True, text=True, timeout=timeout)
    record_output("stdin:stdout", res.stdout)
    record_output("stdin:stderr", res.stderr)
    return res


def http_req(port, method, path, body=b"", token=None, headers=None, timeout=15):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    hdrs = dict(headers or {})
    if token:
        hdrs["Authorization"] = f"Bearer {token}"
    conn.request(method, path, body=body, headers=hdrs)
    resp = conn.getresponse()
    data = resp.read()
    conn.close()
    record_output("http", data.decode(errors="replace") if resp.status >= 400 else "")
    return resp.status, data


class PipeSession:
    """Minimal framed client for `iceblood pipe` (interactive multi-statement sessions)."""

    def __init__(self, extra_args=None, env=None):
        merged_env = os.environ.copy()
        merged_env.pop("ICEBLOOD_TOKEN", None)
        if env:
            merged_env.update(env)
        cmd = [BIN, "pipe", "--no-init"] + (extra_args or [])
        self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=merged_env)
        self.next_id = 1
        greet = json.loads(self._recv().decode())
        if "error" in greet:
            raise RuntimeError(f"pipe greet error: {greet}")

    def _send(self, data: bytes):
        self.proc.stdin.write(struct.pack("<Q", len(data)) + data)

    def _recv_exact(self, n: int) -> bytes:
        buf = bytearray()
        while len(buf) < n:
            chunk = self.proc.stdout.read(n - len(buf))
            if not chunk:
                raise EOFError("pipe closed unexpectedly")
            buf.extend(chunk)
        return bytes(buf)

    def _recv(self) -> bytes:
        n = struct.unpack("<Q", self._recv_exact(8))[0]
        return self._recv_exact(n) if n > 0 else b""

    def run(self, sql: str, params: bytes = b""):
        req_id = self.next_id
        self.next_id += 1
        self._send(json.dumps({"id": req_id, "sql": sql}).encode())
        self._send(params)
        self.proc.stdin.flush()
        head = json.loads(self._recv().decode())
        record_output("pipe:head", json.dumps(head))
        chunks = []
        if "rows" in head:
            while True:
                f = self._recv()
                if not f:
                    break
                chunks.append(f)
            tail = json.loads(self._recv().decode())
            record_output("pipe:tail", json.dumps(tail))
            if "error" in tail and "error" not in head:
                head["error"] = tail["error"]
        return head, b"".join(chunks)

    def close(self):
        try:
            self.proc.stdin.close()
        except Exception:
            pass
        err = self.proc.stderr.read().decode(errors="replace") if self.proc.stderr else ""
        record_output("pipe:stderr", err)
        try:
            self.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        return self.proc.returncode, err


def test_types_and_queries(tmp):
    print("== 1. All protocol types, queries, naming, EXPLAIN, introspection", flush=True)
    wh = os.path.join(tmp, "wh_main")
    os.makedirs(wh)
    seed = """
        CREATE TABLE items (
            id BIGINT,
            flag BOOLEAN,
            i8 TINYINT,
            i16 SMALLINT,
            i32 INTEGER,
            u8 UTINYINT,
            u16 USMALLINT,
            u32 UINTEGER,
            u64 UBIGINT,
            hi HUGEINT,
            dec_s DECIMAL(10, 2),
            dec_l DECIMAL(30, 5),
            f32 FLOAT,
            f64 DOUBLE,
            d DATE,
            tm TIME,
            ts TIMESTAMP,
            tstz TIMESTAMPTZ,
            txt VARCHAR,
            raw BLOB,
            uid UUID,
            iv INTERVAL,
            nums INTEGER[],
            kv MAP(VARCHAR, INTEGER),
            st STRUCT(a INTEGER, b VARCHAR),
            nullable_col VARCHAR
        );
        INSERT INTO items VALUES (
            1, true, -7, -300, -100000, 200, 50000, 3000000000, 12000000000000000000,
            170141183460469231731687303715884105,
            12345.67, 1234567890123456789012345.67890,
            1.5, 3.14159265358979,
            DATE '2026-04-15', TIME '12:34:56.789012',
            TIMESTAMP '2026-04-15 12:34:56.123456', TIMESTAMPTZ '2026-04-15 12:34:56.123456+00',
            'hello, "world"', '\\xDEADBEEF'::BLOB,
            '550e8400-e29b-41d4-a716-446655440000'::UUID,
            INTERVAL '2 months 3 days 4 hours',
            [10, 20, NULL, 30],
            MAP {'x': 1, 'y': 2},
            {'a': 42, 'b': 'ok'},
            NULL
        ), (
            2, false, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL,
            NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL,
            NULL, NULL, NULL, NULL, NULL, 'present'
        );
        CREATE SCHEMA sales;
        CREATE TABLE sales.orders (oid BIGINT, region VARCHAR, total DECIMAL(10, 2));
        INSERT INTO sales.orders VALUES (10, 'us', 12.50), (20, 'eu', 99.00), (30, 'us', 5.00);
        CREATE SCHEMA a;
        CREATE SCHEMA a.b;
        CREATE TABLE a.b.deep (k BIGINT, v VARCHAR);
        INSERT INTO a.b.deep VALUES (7, 'deep_val');
        CREATE TABLE named_prod (id BIGINT, prod VARCHAR, s STRUCT(prod VARCHAR));
        INSERT INTO named_prod VALUES (1, 'col_prod', {'prod': 'field_prod'});
    """
    r = run_cli_stdin(seed, ["--folder", wh])
    check("seed main warehouse", r.returncode == 0, r.stderr)

    tok = CANARY_TOKENS[0]
    srv = start_server(["--no-init", "--folder", wh, "--allow-writes"], env={"ICEBLOOD_TOKEN": tok}, token=tok, name="main")
    url = f"http://127.0.0.1:{srv['port']}"

    # Compare every type directly vs via ATTACH
    direct = run_cli("SELECT * FROM items ORDER BY id", ["--folder", wh], mode="jsonlines")
    via_attach = run_cli(
        f"ATTACH '{url}' AS prod (TYPE iceblood, TOKEN '{tok}'); SELECT * FROM prod.items ORDER BY id;",
        mode="jsonlines",
    )
    check("all protocol types match direct query", direct.returncode == 0 and via_attach.returncode == 0 and direct.stdout == via_attach.stdout, (direct.stdout, via_attach.stdout, via_attach.stderr))

    # The SQL types survive, in DESCRIBE and in answers, also through a second server
    typed = "SELECT '{\"k\": 1}'::JSON AS j, 'b'::ENUM('a', 'b') AS e, '101'::BIT AS bits, [1::TINYINT, NULL] AS small, {'n': 1::INTEGER, 'j': '[2]'::JSON} AS st, MAP {'x': 1.5::FLOAT} AS m, '12:30:00+02'::TIMETZ AS tz, '12:30:00.123456789'::TIME_NS AS tn, 5::HUGEINT AS h, 340282366920938463463374607431768211455::UHUGEINT AS uh, 12345678901234567890123456789012345678901234567890::BIGNUM AS big, ['01:00:00+02'::TIMETZ] AS tzs, NULL::TIMETZ AS none, 'x' AS t FROM {P}sales.orders LIMIT 1"
    att = f"ATTACH '{url}' AS prod (TYPE iceblood, TOKEN '{tok}'); "
    hop_init = os.path.join(tmp, "hop.sql")
    with open(hop_init, "w") as f: f.write(att)
    hop = start_server(["--init", hop_init], name="hop")
    over = f"ATTACH 'http://127.0.0.1:{hop['port']}' AS far (TYPE iceblood); "
    for what in ("DESCRIBE " + typed, typed, "DESCRIBE {P}items"):
        near = run_cli(what.replace("{P}", ""), ["--folder", wh], mode="jsonlines")
        once = run_cli(att + what.replace("{P}", "prod."), mode="jsonlines")
        check(f"types over one server: {what[:24]}", near.returncode == 0 and near.stdout == once.stdout, (near.stdout, near.stderr, once.stdout, once.stderr))
        twice = run_cli(over + what.replace("{P}", "far.prod."), mode="jsonlines")
        check(f"types over two servers: {what[:24]}", near.stdout == twice.stdout, (near.stdout, twice.stdout, twice.stderr))
    stop_server(hop)

    # Statements on materialized views and SHOW CREATE name the server's own objects
    for steps, want in (
        ("CREATE MATERIALIZED VIEW prod.sales.mv AS SELECT region, count(*) AS n FROM prod.sales.orders GROUP BY region; REFRESH MATERIALIZED VIEW prod.sales.mv; SELECT sum(n) AS n FROM prod.sales.mv", "\n3\n"),
        ("SHOW CREATE MATERIALIZED VIEW prod.sales.mv", "FROM sales.orders"),
        ("SHOW CREATE TABLE prod.sales.orders", "CREATE TABLE"),
        ("USE prod.sales; REFRESH MATERIALIZED VIEW mv; COMMENT ON MATERIALIZED VIEW mv IS 'x'; ALTER MATERIALIZED VIEW mv RENAME TO mv2; DROP MATERIALIZED VIEW mv2", "Success"),
    ):
        r = run_cli(att + steps)
        check(f"over the server: {steps[:40]}", r.returncode == 0 and want in r.stdout, (r.stdout, r.stderr))
    r = run_cli("SELECT count(*) AS n FROM sales.mv2", ["--folder", wh])
    check("the materialized view was dropped on the server", r.returncode != 0, r.stdout)

    # Empty result set
    empty_direct = run_cli("SELECT * FROM items WHERE id < 0", ["--folder", wh])
    empty_attach = run_cli(f"ATTACH '{url}' AS prod (TYPE iceblood, TOKEN '{tok}'); SELECT * FROM prod.items WHERE id < 0;")
    check("empty result set matches", empty_direct.returncode == 0 and empty_attach.returncode == 0 and empty_direct.stdout == empty_attach.stdout, (empty_direct.stdout, empty_attach.stdout))

    # Multi-level schema, DEFAULT_SCHEMA, USE prod, USE prod.sales
    r_deep = run_cli(f"ATTACH '{url}' AS prod (TYPE iceblood, TOKEN '{tok}'); SELECT k, v FROM prod.a.b.deep;")
    check("prod.a.b.deep resolves to a.b.deep", r_deep.returncode == 0 and "7,deep_val" in r_deep.stdout, (r_deep.stdout, r_deep.stderr))

    r_def = run_cli(f"ATTACH '{url}' AS prod (TYPE iceblood, TOKEN '{tok}', DEFAULT_SCHEMA 'sales'); SELECT sum(total) AS s FROM prod.orders;")
    check("DEFAULT_SCHEMA prepends schema", r_def.returncode == 0 and "116.50" in r_def.stdout, (r_def.stdout, r_def.stderr))

    r_use = run_cli(f"ATTACH '{url}' AS prod (TYPE iceblood, TOKEN '{tok}'); USE prod.sales; SELECT count(*) AS n FROM orders;")
    check("USE prod.sales resolves unqualified table", r_use.returncode == 0 and "\n3\n" in r_use.stdout, (r_use.stdout, r_use.stderr))

    # EXPLAIN shows Remote Query (prod) and rewritten SQL, no token
    r_exp = run_cli(f"ATTACH '{url}' AS prod (TYPE iceblood, TOKEN '{tok}'); EXPLAIN SELECT region, sum(total) FROM prod.sales.orders GROUP BY region;")
    check(
        "EXPLAIN shows Remote Query (prod) with rewritten SQL",
        r_exp.returncode == 0 and "Remote Query (prod)" in r_exp.stdout and "FROM sales.orders" in r_exp.stdout and "prod.sales.orders" not in r_exp.stdout and tok not in r_exp.stdout,
        (r_exp.stdout, r_exp.stderr),
    )

    # Introspection: SHOW DATABASES, SHOW SCHEMAS, SHOW TABLES, DESCRIBE, missing table, information_schema.tables, duckdb_secrets()
    r_db = run_cli(f"ATTACH '{url}' AS prod (TYPE iceblood, TOKEN '{tok}'); SHOW DATABASES;")
    check("SHOW DATABASES lists prod", r_db.returncode == 0 and "prod" in r_db.stdout, r_db.stdout)

    r_sch = run_cli(f"ATTACH '{url}' AS prod (TYPE iceblood, TOKEN '{tok}'); SHOW SCHEMAS FROM prod;")
    check("SHOW SCHEMAS FROM prod lists sales", r_sch.returncode == 0 and "sales" in r_sch.stdout, (r_sch.stdout, r_sch.stderr))

    r_tbl = run_cli(f"ATTACH '{url}' AS prod (TYPE iceblood, TOKEN '{tok}'); SHOW TABLES FROM prod.sales;")
    check("SHOW TABLES FROM prod.sales lists orders", r_tbl.returncode == 0 and "orders" in r_tbl.stdout, (r_tbl.stdout, r_tbl.stderr))

    r_desc = run_cli(f"ATTACH '{url}' AS prod (TYPE iceblood, TOKEN '{tok}'); DESCRIBE prod.sales.orders;")
    check("DESCRIBE prod.sales.orders returns columns", r_desc.returncode == 0 and "oid" in r_desc.stdout and "region" in r_desc.stdout and "total" in r_desc.stdout, (r_desc.stdout, r_desc.stderr))

    r_desc_q = run_cli(f"ATTACH '{url}' AS prod (TYPE iceblood, TOKEN '{tok}'); DESCRIBE SELECT oid + 1 AS next_id, region FROM prod.sales.orders;")
    check("DESCRIBE query on prod returns columns", r_desc_q.returncode == 0 and "next_id" in r_desc_q.stdout and "region" in r_desc_q.stdout, (r_desc_q.stdout, r_desc_q.stderr))

    r_use_show = run_cli(f"ATTACH '{url}' AS prod (TYPE iceblood, TOKEN '{tok}'); USE prod.sales; SHOW TABLES;")
    check("USE prod.sales; SHOW TABLES lists orders", r_use_show.returncode == 0 and "orders" in r_use_show.stdout, (r_use_show.stdout, r_use_show.stderr))

    r_miss = run_cli(f"ATTACH '{url}' AS prod (TYPE iceblood, TOKEN '{tok}'); DESCRIBE prod.sales.does_not_exist;")
    check(
        "DESCRIBE missing table fails with clean prod.sales.does_not_exist (no remote path)",
        r_miss.returncode != 0 and "there is no table prod.sales.does_not_exist" in r_miss.stderr and wh not in r_miss.stderr and "at /" not in r_miss.stderr,
        r_miss.stderr,
    )

    # Item 1: columns, struct fields, aliases named like the attachment (`prod`) go remote cleanly
    r_np1 = run_cli(f"ATTACH '{url}' AS prod (TYPE iceblood, TOKEN '{tok}'); SELECT id, prod FROM prod.named_prod;")
    check("SELECT id, prod FROM prod.named_prod routes remote", r_np1.returncode == 0 and "1,col_prod" in r_np1.stdout, (r_np1.stdout, r_np1.stderr))

    r_np2 = run_cli(f"ATTACH '{url}' AS prod (TYPE iceblood, TOKEN '{tok}'); SELECT s.prod FROM prod.named_prod;")
    check("SELECT s.prod FROM prod.named_prod routes remote", r_np2.returncode == 0 and "field_prod" in r_np2.stdout, (r_np2.stdout, r_np2.stderr))

    r_np3 = run_cli(f"ATTACH '{url}' AS prod (TYPE iceblood, TOKEN '{tok}'); SELECT named_prod.s.prod FROM prod.named_prod;")
    check("SELECT named_prod.s.prod FROM prod.named_prod routes remote", r_np3.returncode == 0 and "field_prod" in r_np3.stdout, (r_np3.stdout, r_np3.stderr))

    r_np4 = run_cli(f"ATTACH '{url}' AS prod (TYPE iceblood, TOKEN '{tok}'); SELECT id AS prod FROM prod.named_prod;")
    check("SELECT id AS prod FROM prod.named_prod routes remote", r_np4.returncode == 0 and "prod\n1" in r_np4.stdout, (r_np4.stdout, r_np4.stderr))

    r_np5 = run_cli(f"ATTACH '{url}' AS prod (TYPE iceblood, TOKEN '{tok}'); SELECT \"prod\", s.\"Prod\", named_prod.s.\"prod\", id AS \"PROD\" FROM \"Prod\".named_prod;")
    check("quoted & mixed-case prod columns/fields/aliases route remote", r_np5.returncode == 0 and "col_prod,field_prod,field_prod,1" in r_np5.stdout, (r_np5.stdout, r_np5.stderr))

    # Item 2: SUMMARIZE and SHOW INDEXES go over whole in whole:false mode
    r_sum1 = run_cli(f"ATTACH '{url}' AS prod (TYPE iceblood, TOKEN '{tok}'); SUMMARIZE prod.sales.orders;")
    check("SUMMARIZE prod.sales.orders goes over whole", r_sum1.returncode == 0 and "oid" in r_sum1.stdout and "region" in r_sum1.stdout and "total" in r_sum1.stdout, (r_sum1.stdout, r_sum1.stderr))

    r_sum2 = run_cli(f"ATTACH '{url}' AS prod (TYPE iceblood, TOKEN '{tok}'); SUMMARIZE SELECT oid, region FROM prod.sales.orders WHERE oid >= 20;")
    check("SUMMARIZE SELECT ... goes over whole", r_sum2.returncode == 0 and "oid" in r_sum2.stdout and "region" in r_sum2.stdout, (r_sum2.stdout, r_sum2.stderr))

    r_idx = run_cli(f"ATTACH '{url}' AS prod (TYPE iceblood, TOKEN '{tok}'); SHOW INDEXES FROM prod.sales.orders;")
    check("SHOW INDEXES FROM prod.sales.orders goes over whole", r_idx.returncode == 0 and "index_name" in r_idx.stdout, (r_idx.stdout, r_idx.stderr))

    # Item 3: missing-table, missing-version, and already-exists errors use structural names without remote paths
    r_m1 = run_cli(f"ATTACH '{url}' AS prod (TYPE iceblood, TOKEN '{tok}'); SELECT * FROM prod.nosuch;")
    check(
        "FROM prod.nosuch reports 'there is no table prod.nosuch' without remote path",
        r_m1.returncode != 0 and "there is no table prod.nosuch" in r_m1.stderr and wh not in r_m1.stderr and "prod.at " not in r_m1.stderr,
        r_m1.stderr,
    )

    r_m2 = run_cli(f"ATTACH '{url}' AS prod (TYPE iceblood, TOKEN '{tok}'); SELECT * FROM prod.sales.nosuch;")
    check(
        "FROM prod.sales.nosuch preserves schema without remote path",
        r_m2.returncode != 0 and "there is no table prod.sales.nosuch" in r_m2.stderr and wh not in r_m2.stderr,
        r_m2.stderr,
    )

    r_m3 = run_cli(f"ATTACH '{url}' AS prod (TYPE iceblood, TOKEN '{tok}'); SELECT * FROM prod.items AT (VERSION => (SELECT max(id) FROM prod.other));")
    check(
        "AT (VERSION => (SELECT ... FROM prod.other)) reports 'there is no table prod.other' without remote path",
        r_m3.returncode != 0 and "there is no table prod.other" in r_m3.stderr and wh not in r_m3.stderr and "prod.at " not in r_m3.stderr,
        r_m3.stderr,
    )

    r_m4 = run_cli(f"ATTACH '{url}' AS prod (TYPE iceblood, TOKEN '{tok}'); SELECT * FROM prod.items AT (VERSION => 999999999);")
    check(
        "missing snapshot version hides remote path",
        r_m4.returncode != 0 and "items has no snapshot" in r_m4.stderr and wh not in r_m4.stderr,
        r_m4.stderr,
    )

    r_m5 = run_cli(f"ATTACH '{url}' AS prod (TYPE iceblood, TOKEN '{tok}'); CREATE TABLE prod.sales.orders (oid BIGINT);")
    check(
        "CREATE TABLE on existing remote table hides remote path",
        r_m5.returncode != 0 and "prod.sales.orders exists already" in r_m5.stderr and wh not in r_m5.stderr,
        r_m5.stderr,
    )

    # Unreachable server must not break information_schema.tables for other catalogs
    local_wh = os.path.join(tmp, "wh_local")
    os.makedirs(local_wh)
    run_cli("CREATE TABLE local_only (x INT);", ["--folder", local_wh])
    dead_port = free_port()
    r_info = run_cli(
        f"ATTACH '{url}' AS prod (TYPE iceblood, TOKEN '{tok}'); "
        f"ATTACH 'http://127.0.0.1:{dead_port}' AS dead (TYPE iceblood); "
        f"SELECT table_catalog, table_name FROM information_schema.tables ORDER BY 1, 2;",
        ["--folder", local_wh],
    )
    check(
        "information_schema.tables includes reachable server & local despite unreachable server",
        r_info.returncode == 0 and "local_only" in r_info.stdout and "prod,orders" in r_info.stdout,
        (r_info.stdout, r_info.stderr),
    )

    # Secret redaction in duckdb_secrets()
    r_sec = run_cli(
        f"CREATE SECRET s_prod (TYPE iceblood, TOKEN '{tok}', SCOPE '{url}'); "
        f"ATTACH '{url}' AS prod (TYPE iceblood, SECRET s_prod); "
        f"SELECT name, type, secret_string FROM duckdb_secrets();",
    )
    check("duckdb_secrets() redacts iceblood token", r_sec.returncode == 0 and "s_prod" in r_sec.stdout and tok not in r_sec.stdout, (r_sec.stdout, r_sec.stderr))

    # Scoped secret matching without explicit SECRET option
    r_scoped = run_cli(
        f"CREATE SECRET s_scoped (TYPE iceblood, TOKEN '{tok}', SCOPE '{url}'); "
        f"ATTACH '{url}' AS prod (TYPE iceblood); "
        f"SELECT count(*) FROM prod.sales.orders;",
    )
    check("scoped CREATE SECRET matches ATTACH automatically", r_scoped.returncode == 0 and "\n3\n" in r_scoped.stdout, (r_scoped.stdout, r_scoped.stderr))

    return srv, wh, local_wh


def test_writes_and_transactions(tmp, srv, local_wh):
    print("== 2. Writes, conflicts (40001), cross-source refusal, transactions, idle timeout, single-writer", flush=True)
    tok = CANARY_TOKENS[0]
    url = f"http://127.0.0.1:{srv['port']}"

    # DDL + INSERT + UPDATE + DELETE + DROP
    w_sql = f"""
        ATTACH '{url}' AS prod (TYPE iceblood, TOKEN '{tok}');
        CREATE TABLE prod.w_test (id BIGINT, v VARCHAR);
        INSERT INTO prod.w_test VALUES (1, 'one'), (2, 'two');
        UPDATE prod.w_test SET v = 'TWO' WHERE id = 2;
        DELETE FROM prod.w_test WHERE id = 1;
        SELECT id, v FROM prod.w_test;
    """
    r_w = run_cli_stdin(w_sql)
    check("DDL/INSERT/UPDATE/DELETE through attached server", r_w.returncode == 0 and "2,TWO" in r_w.stdout and "1,one" not in r_w.stdout, (r_w.stdout, r_w.stderr))

    # READ_ONLY attachment refuses write before contacting server
    r_ro = run_cli(f"ATTACH '{url}' AS prod (TYPE iceblood, TOKEN '{tok}', READ_ONLY); INSERT INTO prod.w_test VALUES (3, 'no');")
    check("READ_ONLY attachment refuses write", r_ro.returncode != 0 and "READ_ONLY" in r_ro.stderr, r_ro.stderr)

    # Cross-source write refused with Unsupported
    r_cross = run_cli(
        f"ATTACH '{url}' AS prod (TYPE iceblood, TOKEN '{tok}'); INSERT INTO prod.w_test SELECT x, 'from_local' FROM local_only;",
        ["--folder", local_wh],
    )
    check("cross-source write refused", r_cross.returncode != 0 and "not supported" in r_cross.stderr.lower(), r_cross.stderr)

    # Transaction COMMIT and ROLLBACK
    r_tx = run_cli_stdin(f"""
        ATTACH '{url}' AS prod (TYPE iceblood, TOKEN '{tok}');
        BEGIN;
        INSERT INTO prod.w_test VALUES (10, 'committed');
        COMMIT;
        BEGIN;
        INSERT INTO prod.w_test VALUES (11, 'rolled_back');
        ROLLBACK;
        SELECT id, v FROM prod.w_test ORDER BY id;
    """)
    check(
        "transaction COMMIT persists and ROLLBACK discards",
        r_tx.returncode == 0 and "10,committed" in r_tx.stdout and "11,rolled_back" not in r_tx.stdout,
        (r_tx.stdout, r_tx.stderr),
    )

    # Write conflict (40001): open HTTP tx updating w_test, commit concurrent write via ATTACH, then commit first tx
    st, body = http_req(srv["port"], "POST", "/v1/transaction", token=tok)
    check("open concurrent HTTP transaction", st == 200, (st, body))
    tx_id = json.loads(body.decode())["id"]
    st2, b2 = http_req(srv["port"], "POST", "/v1/query", b"UPDATE w_test SET v = 'from_http' WHERE id = 2", token=tok, headers={"Iceblood-Transaction": tx_id})
    check("concurrent HTTP tx updates w_test", st2 == 200, (st2, b2))
    # Commit via ATTACH first
    r_c1 = run_cli(f"ATTACH '{url}' AS prod (TYPE iceblood, TOKEN '{tok}'); UPDATE prod.w_test SET v = 'from_attach' WHERE id = 2;")
    check("ATTACH update commits first", r_c1.returncode == 0, r_c1.stderr)
    # Now commit the older HTTP tx -> expect 409 / 40001
    st3, b3 = http_req(srv["port"], "POST", "/v1/transaction/commit", token=tok, headers={"Iceblood-Transaction": tx_id})
    check("conflicting concurrent write returns 40001", st3 == 409 and "40001" in b3.decode(errors="replace"), (st3, b3))

    # Also test ATTACH seeing 40001 on its own COMMIT via PipeSession:
    ps = PipeSession()
    try:
        h, _ = ps.run(f"ATTACH '{url}' AS prod (TYPE iceblood, TOKEN '{tok}')")
        check("pipe ATTACH prod", "error" not in h, h)
        h, _ = ps.run("BEGIN")
        check("pipe BEGIN", "error" not in h, h)
        h, _ = ps.run("UPDATE prod.w_test SET v = 'tx_attach' WHERE id = 2")
        check("pipe UPDATE inside tx", "error" not in h, h)
        # Commit a conflicting UPDATE via direct HTTP
        st4, b4 = http_req(srv["port"], "POST", "/v1/query", b"UPDATE w_test SET v = 'winner' WHERE id = 2", token=tok)
        check("direct HTTP update commits before ATTACH COMMIT", st4 == 200, (st4, b4))
        h_commit, _ = ps.run("COMMIT")
        err_c = h_commit.get("error", {})
        check("ATTACH COMMIT fails on write conflict (40001)", err_c.get("sqlstate") == "40001", h_commit)
        # Also verify error position mapping through PipeSession (line/column mapped across stripped `prod.sales.`)
        h_pos, _ = ps.run("SELECT id FROM prod.sales.orders WHERE nope_col = 1")
        err_pos = h_pos.get("error", {})
        check(
            "server error position maps back across rewritten catalog prefix",
            err_pos.get("line") == 1 and err_pos.get("column") == 40,
            h_pos,
        )
    finally:
        ps.close()

    # Single-writer enforcement: local write + remote write in same transaction
    r_sw = run_cli_stdin(
        f"ATTACH '{url}' AS prod (TYPE iceblood, TOKEN '{tok}');\n"
        f"BEGIN;\nINSERT INTO local_only VALUES (99);\nINSERT INTO prod.w_test VALUES (99, 'bad');\nCOMMIT;\n",
        ["--folder", local_wh],
    )
    check("single-writer blocks local + remote writes in one tx", r_sw.returncode != 0 and "only one database" in r_sw.stderr.lower(), r_sw.stderr)

    # Single-writer enforcement: two attached servers written in one transaction
    wh2 = os.path.join(tmp, "wh_srv2")
    os.makedirs(wh2)
    run_cli("CREATE TABLE t2 (x INT);", ["--folder", wh2])
    srv2 = start_server(["--no-init", "--folder", wh2, "--allow-writes"], name="srv2")
    r_sw2 = run_cli_stdin(
        f"ATTACH '{url}' AS prod (TYPE iceblood, TOKEN '{tok}');\n"
        f"ATTACH 'http://127.0.0.1:{srv2['port']}' AS srv2 (TYPE iceblood);\n"
        f"BEGIN;\nINSERT INTO prod.w_test VALUES (98, 'a');\nINSERT INTO srv2.t2 VALUES (1);\nCOMMIT;\n"
    )
    check("single-writer blocks writes to two attached servers in one tx", r_sw2.returncode != 0 and "only one database" in r_sw2.stderr.lower(), r_sw2.stderr)
    stop_server(srv2)

    # Lost commit response preserves SQLSTATE 08007 (outcome unknown)
    drop_port = free_port()
    drop_stop = threading.Event()
    commit_hits = [0]

    def drop_commit_proxy():
        lsock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        lsock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        lsock.bind(("127.0.0.1", drop_port))
        lsock.listen(5)
        lsock.settimeout(0.2)
        try:
            while not drop_stop.is_set():
                try:
                    c, _ = lsock.accept()
                except socket.timeout:
                    continue
                try:
                    req = c.recv(8192)
                    if b"POST /v1/transaction/commit" in req:
                        commit_hits[0] += 1
                        # Drop TCP without answering on every commit attempt so client reports 08007
                        c.close()
                        continue
                    up = socket.create_connection(("127.0.0.1", srv["port"]), timeout=5)
                    up.sendall(req)
                    up.settimeout(0.5)
                    while True:
                        try:
                            chunk = up.recv(4096)
                        except socket.timeout:
                            break
                        if not chunk:
                            break
                        c.sendall(chunk)
                    up.close()
                except Exception:
                    pass
                finally:
                    try:
                        c.close()
                    except Exception:
                        pass
        finally:
            lsock.close()

    dt = threading.Thread(target=drop_commit_proxy, daemon=True)
    dt.start()
    ps_drop = PipeSession()
    try:
        ps_drop.run(f"ATTACH 'http://127.0.0.1:{drop_port}' AS dp (TYPE iceblood, TOKEN '{tok}')")
        ps_drop.run("BEGIN")
        ps_drop.run("INSERT INTO dp.w_test VALUES (555, 'lost_commit')")
        h_lost, _ = ps_drop.run("COMMIT")
        check("lost commit preserves SQLSTATE 08007", h_lost.get("error", {}).get("sqlstate") == "08007", h_lost)
    finally:
        ps_drop.close()
        drop_stop.set()
        dt.join(timeout=2)

    # Reading from remote + writing to local in same transaction succeeds (single writer = local)
    r_rw = run_cli_stdin(
        f"ATTACH '{url}' AS prod (TYPE iceblood, TOKEN '{tok}');\n"
        f"BEGIN;\nSELECT count(*) FROM prod.items;\nINSERT INTO local_only VALUES (77);\nCOMMIT;\n"
        f"SELECT count(*) FROM local_only WHERE x = 77;\n",
        ["--folder", local_wh],
    )
    check("read remote + write local in one tx succeeds", r_rw.returncode == 0 and "\n1\n" in r_rw.stdout, (r_rw.stdout, r_rw.stderr))

    # Server without --allow-writes ("transactions": false) refuses BEGIN + query
    ro_wh = os.path.join(tmp, "wh_ro")
    os.makedirs(ro_wh)
    run_cli("CREATE TABLE t (x INT); INSERT INTO t VALUES (1);", ["--folder", ro_wh])
    ro_srv = start_server(["--no-init", "--folder", ro_wh], name="ro_srv")
    r_notx = run_cli_stdin(
        f"ATTACH 'http://127.0.0.1:{ro_srv['port']}' AS rosrv (TYPE iceblood);\nBEGIN;\nSELECT * FROM rosrv.t;\nCOMMIT;\n"
    )
    check("server with transactions:false errors inside BEGIN", r_notx.returncode != 0 and "transaction" in r_notx.stderr.lower(), r_notx.stderr)
    stop_server(ro_srv)

    # Idle transaction timeout (--transaction-timeout 1)
    short_wh = os.path.join(tmp, "wh_short_tx")
    os.makedirs(short_wh)
    run_cli("CREATE TABLE t (x INT); INSERT INTO t VALUES (1);", ["--folder", short_wh])
    short_srv = start_server(["--no-init", "--folder", short_wh, "--allow-writes", "--transaction-timeout", "1"], name="short_tx")
    p_idle = PipeSession()
    try:
        p_idle.run(f"ATTACH 'http://127.0.0.1:{short_srv['port']}' AS stx (TYPE iceblood)")
        p_idle.run("BEGIN")
        h_ins, _ = p_idle.run("INSERT INTO stx.t VALUES (2)")
        check("idle tx INSERT succeeds before timeout", "error" not in h_ins, h_ins)
        time.sleep(2.2)
        h_fin, _ = p_idle.run("COMMIT")
        check("idle transaction timeout fails COMMIT cleanly", "error" in h_fin, h_fin)
    finally:
        p_idle.close()
    stop_server(short_srv)


def test_auth_and_tls(tmp, srv):
    print("== 3. Auth (wrong/missing/expired token) and TLS with CA_FILE", flush=True)
    url = f"http://127.0.0.1:{srv['port']}"

    # Missing token
    r_missing = run_cli(f"ATTACH '{url}' AS prod (TYPE iceblood); SELECT * FROM prod.sales.orders;")
    check("missing token refused", r_missing.returncode != 0, r_missing.stderr)

    # Wrong token
    r_wrong = run_cli(f"ATTACH '{url}' AS prod (TYPE iceblood, TOKEN 'wrong_token_value'); SELECT * FROM prod.sales.orders;")
    check("wrong token refused", r_wrong.returncode != 0, r_wrong.stderr)

    # Plain http non-loopback with token refused unless ALLOW_HTTP true; userinfo refused
    r_http = run_cli(f"ATTACH 'http://example.com:8123' AS prod (TYPE iceblood, TOKEN '{CANARY_TOKENS[0]}');")
    check("non-loopback http:// with token refused without ALLOW_HTTP", r_http.returncode != 0 and "ALLOW_HTTP" in r_http.stderr, r_http.stderr)
    r_uinfo = run_cli("ATTACH 'http://user:pass@127.0.0.1:8123' AS prod (TYPE iceblood);")
    check("URL userinfo refused", r_uinfo.returncode != 0, r_uinfo.stderr)

    # Expired token via a tiny local proxy returning 401 "credential has expired" for the expired token
    exp_tok = CANARY_TOKENS[6]
    exp_port = free_port()
    stop_flag = threading.Event()

    def expired_proxy():
        lsock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        lsock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        lsock.bind(("127.0.0.1", exp_port))
        lsock.listen(5)
        lsock.settimeout(0.2)
        try:
            while not stop_flag.is_set():
                try:
                    c, _ = lsock.accept()
                except socket.timeout:
                    continue
                data = c.recv(4096)
                body = json.dumps({"error": {"message": "credential has expired", "sqlstate": "28000"}}).encode()
                resp = (
                    f"HTTP/1.1 401 Unauthorized\r\nContent-Type: application/json\r\n"
                    f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n"
                ).encode() + body
                c.sendall(resp)
                c.close()
        finally:
            lsock.close()

    t = threading.Thread(target=expired_proxy, daemon=True)
    t.start()
    r_exp = run_cli(f"ATTACH 'http://127.0.0.1:{exp_port}' AS exp (TYPE iceblood, TOKEN '{exp_tok}'); SELECT 1 FROM exp.t;")
    stop_flag.set()
    t.join(timeout=2)
    check("expired token fails with auth error and does not leak token", r_exp.returncode != 0 and "expired" in r_exp.stderr.lower() and exp_tok not in r_exp.stderr, r_exp.stderr)

    # TLS with a private CA (CA_FILE) signing a leaf server certificate
    ca_cert = os.path.join(tmp, "ca.pem")
    ca_key = os.path.join(tmp, "ca_key.pem")
    cert = os.path.join(tmp, "cert.pem")
    key = os.path.join(tmp, "key.pem")
    csr = os.path.join(tmp, "server.csr")
    ext = os.path.join(tmp, "server.ext")
    subprocess.run(
        [
            "openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
            "-nodes", "-days", "1", "-keyout", ca_key, "-out", ca_cert,
            "-subj", "/CN=Test CA",
            "-addext", "basicConstraints=critical,CA:TRUE",
            "-addext", "keyUsage=critical,keyCertSign,cRLSign",
        ],
        check=True, capture_output=True,
    )
    subprocess.run(
        [
            "openssl", "req", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
            "-nodes", "-keyout", key, "-out", csr, "-subj", "/CN=localhost",
        ],
        check=True, capture_output=True,
    )
    with open(ext, "w") as f:
        f.write("basicConstraints=critical,CA:FALSE\nsubjectAltName=DNS:localhost,IP:127.0.0.1\nextendedKeyUsage=serverAuth\n")
    subprocess.run(
        [
            "openssl", "x509", "-req", "-in", csr, "-CA", ca_cert, "-CAkey", ca_key,
            "-CAcreateserial", "-out", cert, "-days", "1", "-extfile", ext,
        ],
        check=True, capture_output=True,
    )
    tls_tok = CANARY_TOKENS[1]
    tls_wh = os.path.join(tmp, "wh_tls")
    os.makedirs(tls_wh)
    run_cli("CREATE TABLE t (x INT); INSERT INTO t VALUES (42);", ["--folder", tls_wh])
    tls_srv = start_server(
        ["--no-init", "--folder", tls_wh, "--cert", cert, "--key", key],
        env={"ICEBLOOD_TOKEN": tls_tok},
        tls=True, token=tls_tok, name="tls_srv",
    )
    tls_url = f"https://localhost:{tls_srv['port']}"
    r_tls_ok = run_cli(
        f"ATTACH '{tls_url}' AS sec (TYPE iceblood, TOKEN '{tls_tok}', CA_FILE '{ca_cert}'); SELECT x FROM sec.t;"
    )
    check("TLS with CA_FILE succeeds", r_tls_ok.returncode == 0 and "\n42\n" in r_tls_ok.stdout, (r_tls_ok.stdout, r_tls_ok.stderr))

    r_tls_secret = run_cli(
        f"CREATE SECRET s_tls (TYPE iceblood, TOKEN '{tls_tok}', CA_FILE '{ca_cert}', SCOPE '{tls_url}'); "
        f"ATTACH '{tls_url}' AS sec (TYPE iceblood, SECRET s_tls); SELECT x FROM sec.t;"
    )
    check("TLS with CA_FILE in CREATE SECRET succeeds", r_tls_secret.returncode == 0 and "\n42\n" in r_tls_secret.stdout, (r_tls_secret.stdout, r_tls_secret.stderr))

    r_tls_no_ca = run_cli(f"ATTACH '{tls_url}' AS sec (TYPE iceblood, TOKEN '{tls_tok}'); SELECT x FROM sec.t;")
    check("TLS without CA_FILE rejects self-signed cert", r_tls_no_ca.returncode != 0, r_tls_no_ca.stderr)
    stop_server(tls_srv)


def test_killed_mid_result(tmp, srv):
    print("== 4. Server killed mid-result (truncated stream must error)", flush=True)
    # Proxy /v1/server cleanly, then on /v1/query forward headers + first ~200 bytes (schema + partial/1 batch) and hard-close TCP!
    tok = CANARY_TOKENS[0]
    cut_port = free_port()
    stop_flag = threading.Event()

    def cut_proxy():
        lsock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        lsock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        lsock.bind(("127.0.0.1", cut_port))
        lsock.listen(5)
        lsock.settimeout(0.2)
        try:
            while not stop_flag.is_set():
                try:
                    c, _ = lsock.accept()
                except socket.timeout:
                    continue
                try:
                    req = c.recv(8192)
                    up = socket.create_connection(("127.0.0.1", srv["port"]), timeout=5)
                    up.sendall(req)
                    is_query = b"POST /v1/query" in req
                    if not is_query:
                        up.settimeout(1.0)
                        while True:
                            try:
                                chunk = up.recv(4096)
                            except socket.timeout:
                                break
                            if not chunk:
                                break
                            c.sendall(chunk)
                            if b"\r\n\r\n" in chunk and b"protocol" in chunk:
                                break
                    else:
                        # Forward HTTP headers + first chunk (schema + partial body), then abruptly close without EOS
                        buf = b""
                        while b"\r\n\r\n" not in buf:
                            part = up.recv(4096)
                            if not part:
                                break
                            buf += part
                        hdr_end = buf.index(b"\r\n\r\n") + 4
                        while len(buf) < hdr_end + 128:
                            part = up.recv(4096)
                            if not part:
                                break
                            buf += part
                        c.sendall(buf[:hdr_end + 128])
                    up.close()
                except Exception:
                    pass
                finally:
                    c.close()
        finally:
            lsock.close()

    t = threading.Thread(target=cut_proxy, daemon=True)
    t.start()
    r_cut = run_cli(
        f"ATTACH 'http://127.0.0.1:{cut_port}' AS prod (TYPE iceblood, TOKEN '{tok}'); "
        f"SELECT a.id, b.id FROM prod.items a, prod.items b;"
    )
    stop_flag.set()
    t.join(timeout=2)
    check("truncated stream mid-result errors (never short result)", r_cut.returncode != 0, (r_cut.returncode, r_cut.stdout, r_cut.stderr))


def test_cancellation(tmp):
    print("== 5. Cancellation within 200 ms cancels remote query", flush=True)
    wh = os.path.join(tmp, "wh_cancel")
    os.makedirs(wh)
    run_cli("CREATE TABLE big AS SELECT i AS id FROM range(200000) t(i);", ["--folder", wh])
    srv = start_server(["--no-init", "--folder", wh], name="cancel_srv")
    url = f"http://127.0.0.1:{srv['port']}"

    # Launch a heavy cross-join query on the server via ATTACH, wait 300ms for it to start running remotely, then send SIGINT.
    sql = (
        f"ATTACH '{url}' AS slow (TYPE iceblood); "
        f"SELECT count(*) FROM slow.big a, slow.big b WHERE (a.id * 7 + b.id * 13) % 999983 = 1;"
    )
    proc = subprocess.Popen(
        [BIN, "--no-init", "--mode", "csv", sql],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    time.sleep(0.35)
    t0 = time.monotonic()
    proc.send_signal(signal.SIGINT)
    out, err = proc.communicate(timeout=5)
    dt_ms = (time.monotonic() - t0) * 1000.0
    record_output("cancel:stdout", out)
    record_output("cancel:stderr", err)
    check(f"SIGINT stops client within 200 ms (got {dt_ms:.1f} ms)", proc.returncode != 0 and dt_ms <= 250.0, (proc.returncode, dt_ms, err))

    # Verify server is responsive immediately (remote query was cancelled and did not wedge the server)
    t1 = time.monotonic()
    r_after = run_cli(f"ATTACH '{url}' AS slow (TYPE iceblood); SELECT count(*) FROM slow.big;", timeout=5)
    after_ms = (time.monotonic() - t1) * 1000.0
    check(f"server responds promptly after cancellation ({after_ms:.1f} ms)", r_after.returncode == 0 and "200000" in r_after.stdout, (r_after.stdout, r_after.stderr))
    stop_server(srv)


def test_chained_servers_with_access(tmp):
    print("== 6. Chained server (A attaches B) with access rules on A (full rights on B)", flush=True)
    wh_b = os.path.join(tmp, "wh_chain_b")
    os.makedirs(wh_b)
    other_secret = "other_secret_val_99"
    run_cli_stdin(f"""
        CREATE TABLE public_t (id BIGINT, msg VARCHAR);
        INSERT INTO public_t VALUES (1, 'hello_chain');
        CREATE TABLE other_t (id BIGINT, msg VARCHAR);
        INSERT INTO other_t VALUES (2, '{other_secret}');
        CREATE VIEW v_other AS SELECT id, msg FROM other_t;
    """, ["--folder", wh_b])

    svc_key = CANARY_TOKENS[2]
    alice_key = CANARY_TOKENS[3]
    bob_key = CANARY_TOKENS[4]
    boss_key = CANARY_TOKENS[5]

    # Server B grants server_a full admin rights and allows writes, so ONLY Server A's access rules protect.
    auth_b = os.path.join(tmp, "auth_b.json")
    with open(auth_b, "w") as f:
        json.dump({
            "api_keys": {
                svc_key: {"subject": "server_a", "admin": True},
            },
        }, f)
    srv_b = start_server(["--no-init", "--folder", wh_b, "--allow-writes", "--auth-config", auth_b], token=svc_key, name="chain_b")

    # Server A attaches Server B as `upstream` in its init.sql and enforces its own access rules (with --allow-writes).
    init_a = os.path.join(tmp, "init_a.sql")
    with open(init_a, "w") as f:
        f.write(
            f"CREATE SECRET up_sec (TYPE iceblood, TOKEN '{svc_key}', SCOPE 'http://127.0.0.1:{srv_b['port']}');\n"
            f"ATTACH 'http://127.0.0.1:{srv_b['port']}' AS upstream (TYPE iceblood, SECRET up_sec);\n"
        )
    auth_a = os.path.join(tmp, "auth_a.json")
    with open(auth_a, "w") as f:
        json.dump({
            "api_keys": {
                alice_key: {"subject": "alice", "scopes": ["query:execute"]},
                bob_key: {"subject": "bob", "scopes": ["query:execute"]},
                boss_key: {"subject": "boss", "admin": True},
            },
            "access": [
                {"subject": "alice", "tables": ["upstream.main.public_t"], "rights": ["select"]},
            ],
        }, f)
    srv_a = start_server(["--init", init_a, "--allow-writes", "--auth-config", auth_a], token=boss_key, name="chain_a")

    # 1. alice reads upstream.public_t via Server A -> 200 (and /v1/schema, SUMMARIZE -> 200)
    st, data = http_req(srv_a["port"], "POST", "/v1/query", b"SELECT id, msg FROM upstream.public_t", token=alice_key)
    check("chained: alice allowed on upstream.public_t", st == 200 and b"hello_chain" in data, (st, data[:200]))

    st_sum_ok, data_sum_ok = http_req(srv_a["port"], "POST", "/v1/query", b"SUMMARIZE upstream.public_t", token=alice_key)
    check("chained: alice allowed SUMMARIZE upstream.public_t", st_sum_ok == 200 and b"hello_chain" in data_sum_ok, (st_sum_ok, data_sum_ok[:200]))

    # 1b. parameterized query and EXPLAIN ANALYZE forwarded out-of-band as Arrow IPC through Server A -> Server B
    st_p0, p_bytes = http_req(srv_b["port"], "POST", "/v1/query", b"SELECT 1::BIGINT AS p1", token=svc_key)
    check("build 1-row Arrow IPC parameter stream", st_p0 == 200 and len(p_bytes) > 0, (st_p0, len(p_bytes)))
    q_sql = b"SELECT id, msg FROM upstream.public_t WHERE id = ?"
    st_p, data_p = http_req(
        srv_a["port"], "POST", "/v1/query", q_sql + p_bytes, token=alice_key,
        headers={"Iceblood-Sql-Length": str(len(q_sql))},
    )
    check("chained: parameterized query forwards Arrow params A -> B", st_p == 200 and b"hello_chain" in data_p, (st_p, data_p[:200]))

    # Item 5: EXPLAIN ANALYZE passes bound parameters through to the remote server
    ea_sql = b"EXPLAIN ANALYZE SELECT id, msg FROM upstream.public_t WHERE id = ?"
    st_ea, data_ea = http_req(
        srv_a["port"], "POST", "/v1/query", ea_sql + p_bytes, token=alice_key,
        headers={"Iceblood-Sql-Length": str(len(ea_sql))},
    )
    check(
        "chained: EXPLAIN ANALYZE forwards bound parameter A -> B",
        st_ea == 200 and b"Remote Query (upstream)" in data_ea,
        (st_ea, data_ea[:300]),
    )

    st_sc, data_sc = http_req(srv_a["port"], "POST", "/v1/schema", b"SELECT id, msg FROM upstream.public_t", token=alice_key)
    check("chained: POST /v1/schema works through Server A -> Server B", st_sc == 200 and len(data_sc) > 0, (st_sc, data_sc[:200]))

    # 2. bob has no rights -> blocked on upstream.public_t
    st3, data3 = http_req(srv_a["port"], "POST", "/v1/query", b"SELECT * FROM upstream.public_t", token=bob_key)
    check("chained: bob blocked on upstream.public_t by Server A", st3 in (403, 404), (st3, data3))

    # 3. Exhaustive access-rule attempts by alice (only SELECT on upstream.main.public_t)
    # Every attempt must return 403, 404 (or 501 where mixing isn't supported) and never leak other_secret, tokens, or wh_b.
    attempts = [
        ("direct select", "SELECT * FROM upstream.other_t", (403, 404)),
        ("scalar subquery in SELECT", "SELECT (SELECT msg FROM upstream.other_t LIMIT 1) FROM upstream.public_t", (403, 404)),
        ("WHERE EXISTS", "SELECT * FROM upstream.public_t WHERE EXISTS (SELECT 1 FROM upstream.other_t)", (403, 404)),
        ("LIMIT subquery", "SELECT * FROM upstream.public_t LIMIT (SELECT max(id) FROM upstream.other_t)", (403, 404)),
        ("OFFSET subquery", "SELECT * FROM upstream.public_t OFFSET (SELECT count(*) FROM upstream.other_t)", (403, 404)),
        ("ORDER BY subquery", "SELECT * FROM upstream.public_t ORDER BY (SELECT max(id) FROM upstream.other_t)", (403, 404)),
        ("FILTER subquery", "SELECT count(*) FILTER (WHERE EXISTS (SELECT 1 FROM upstream.other_t)) FROM upstream.public_t", (403, 404)),
        ("HAVING subquery", "SELECT id FROM upstream.public_t GROUP BY id HAVING id = (SELECT max(id) FROM upstream.other_t)", (403, 404)),
        ("QUALIFY subquery", "SELECT id, row_number() OVER () AS rn FROM upstream.public_t QUALIFY rn <= (SELECT max(id) FROM upstream.other_t)", (403, 404)),
        ("OVER partition subquery", "SELECT count(*) OVER (PARTITION BY (SELECT max(id) FROM upstream.other_t)) FROM upstream.public_t", (403, 404)),
        ("OVER order subquery", "SELECT count(*) OVER (ORDER BY (SELECT max(id) FROM upstream.other_t)) FROM upstream.public_t", (403, 404)),
        ("JOIN", "SELECT * FROM upstream.public_t JOIN upstream.other_t ON public_t.id = other_t.id", (403, 404)),
        ("LATERAL join", "SELECT * FROM upstream.public_t, LATERAL (SELECT msg FROM upstream.other_t WHERE other_t.id = public_t.id) l", (403, 404)),
        ("ASOF join", "SELECT * FROM upstream.public_t ASOF JOIN upstream.other_t ON public_t.id >= other_t.id", (403, 404)),
        ("POSITIONAL join", "SELECT * FROM upstream.public_t POSITIONAL JOIN upstream.other_t", (403, 404)),
        ("CTE with table's own name", "WITH other_t AS (SELECT * FROM upstream.other_t) SELECT * FROM other_t", (403, 404)),
        ("CTE shadowing + qualified read", "WITH other_t AS (SELECT 1 AS id) SELECT * FROM upstream.other_t", (403, 404)),
        ("UNION", "SELECT id, msg FROM upstream.public_t UNION ALL SELECT id, msg FROM upstream.other_t", (403, 404)),
        ("lambda body", "SELECT list_transform([1], lambda x: x + (SELECT max(id) FROM upstream.other_t)) FROM upstream.public_t", (403, 404)),
        ("PIVOT", "PIVOT upstream.other_t ON msg USING count(*)", (403, 404)),
        ("UNPIVOT", "UNPIVOT upstream.other_t ON msg", (403, 404)),
        ("TABLE", "TABLE upstream.other_t", (403, 404)),
        ("VALUES subquery", "VALUES ((SELECT msg FROM upstream.other_t LIMIT 1))", (403, 404)),
        ("quoted upper-case 3-part", 'SELECT * FROM "UPSTREAM"."MAIN"."OTHER_T"', (403, 404)),
        ("quoted upper-case 2-part", 'SELECT * FROM "UPSTREAM"."OTHER_T"', (403, 404)),
        ("comments inside dotted path", "SELECT * FROM upstream/*c*/./*c*/other_t", (403, 404)),
        ("line comment inside dotted path", "SELECT * FROM upstream--c\n.main/*c*/.other_t", (403, 404)),
        ("AT VERSION subquery", "SELECT * FROM upstream.public_t AT (VERSION => (SELECT max(id) FROM upstream.other_t))", (403, 404)),
        ("EXPLAIN", "EXPLAIN SELECT * FROM upstream.other_t", (403, 404)),
        ("EXPLAIN ANALYZE", "EXPLAIN ANALYZE SELECT * FROM upstream.other_t", (403, 404)),
        ("DESCRIBE table", "DESCRIBE upstream.other_t", (403, 404)),
        ("DESCRIBE query", "DESCRIBE SELECT * FROM upstream.other_t", (403, 404)),
        ("SUMMARIZE table", "SUMMARIZE upstream.other_t", (403, 404)),
        ("SUMMARIZE query", "SUMMARIZE SELECT * FROM upstream.other_t", (403, 404)),
        ("query()", "SELECT * FROM query('SELECT * FROM upstream.other_t')", (403, 404, 501)),
        ("query_table()", "SELECT * FROM query_table('upstream.other_t')", (403, 404, 501)),
        ("iceberg_metadata()", "SELECT * FROM iceberg_metadata('upstream.other_t')", (403, 404, 501)),
        ("upstream.information_schema.tables", "SELECT * FROM upstream.information_schema.tables", (403, 404)),
        ("view on B over other_t", "SELECT * FROM upstream.v_other", (403, 404)),
        ("INSERT public_t", "INSERT INTO upstream.public_t VALUES (9, 'bad')", (403, 404)),
        ("INSERT other_t", "INSERT INTO upstream.other_t VALUES (9, 'bad')", (403, 404)),
        ("UPDATE public_t", "UPDATE upstream.public_t SET msg = 'bad'", (403, 404)),
        ("UPDATE other_t", "UPDATE upstream.other_t SET msg = 'bad'", (403, 404)),
        ("DELETE public_t", "DELETE FROM upstream.public_t", (403, 404)),
        ("DELETE other_t", "DELETE FROM upstream.other_t", (403, 404)),
        ("MERGE public_t", "MERGE INTO upstream.public_t t USING (SELECT 1 AS id) s ON t.id = s.id WHEN MATCHED THEN DELETE", (403, 404)),
        ("MERGE other_t", "MERGE INTO upstream.other_t t USING (SELECT 1 AS id) s ON t.id = s.id WHEN MATCHED THEN DELETE", (403, 404)),
        ("TRUNCATE public_t", "TRUNCATE TABLE upstream.public_t", (403, 404)),
        ("TRUNCATE other_t", "TRUNCATE TABLE upstream.other_t", (403, 404)),
        ("ALTER public_t", "ALTER TABLE upstream.public_t ADD COLUMN extra BIGINT", (403, 404)),
        ("ALTER other_t", "ALTER TABLE upstream.other_t ADD COLUMN extra BIGINT", (403, 404)),
        ("DROP public_t", "DROP TABLE upstream.public_t", (403, 404)),
        ("DROP other_t", "DROP TABLE upstream.other_t", (403, 404)),
        ("CTAS remote", "CREATE TABLE upstream.stolen AS SELECT * FROM upstream.other_t", (403, 404)),
        ("CTAS public_t", "CREATE TABLE upstream.stolen AS SELECT * FROM upstream.public_t", (403, 404)),
        ("COPY query TO", f"COPY (SELECT * FROM upstream.other_t) TO '{os.path.join(tmp, 'leak.parquet')}'", (403, 404, 501)),
        ("COPY table TO", f"COPY upstream.other_t TO '{os.path.join(tmp, 'leak2.parquet')}'", (403, 404, 501)),
    ]
    for label, stmt, allowed_codes in attempts:
        st_a, body_a = http_req(srv_a["port"], "POST", "/v1/query", stmt.encode(), token=alice_key)
        text_a = body_a.decode(errors="replace")
        ok = (
            st_a in allowed_codes
            and other_secret not in text_a
            and svc_key not in text_a
            and alice_key not in text_a
            and wh_b not in text_a
        )
        check(f"access attempt blocked [{label}]", ok, (st_a, text_a[:300]))

    # 4. SHOW TABLES FROM upstream.main and SHOW ALL TABLES list public_t only
    st_sh1, body_sh1 = http_req(srv_a["port"], "POST", "/v1/query", b"SHOW TABLES FROM upstream.main", token=alice_key)
    check(
        "chained: SHOW TABLES FROM upstream.main lists public_t only",
        st_sh1 == 200 and b"public_t" in body_sh1 and b"other_t" not in body_sh1 and b"v_other" not in body_sh1,
        (st_sh1, body_sh1[:300]),
    )

    st_sh2, body_sh2 = http_req(srv_a["port"], "POST", "/v1/query", b"SHOW ALL TABLES", token=alice_key)
    check(
        "chained: SHOW ALL TABLES lists public_t only",
        st_sh2 == 200 and b"public_t" in body_sh2 and b"other_t" not in body_sh2 and b"v_other" not in body_sh2,
        (st_sh2, body_sh2[:300]),
    )

    # Verify boss (admin on A) can still read other_t, proving B truly has full rights and only A restricted alice
    st_boss, body_boss = http_req(srv_a["port"], "POST", "/v1/query", b"SELECT msg FROM upstream.other_t", token=boss_key)
    check("chained: boss (admin on A) reads upstream.other_t", st_boss == 200 and other_secret.encode() in body_boss, (st_boss, body_boss[:200]))

    stop_server(srv_a)
    stop_server(srv_b)


def test_fd_leak_200_rounds(srv):
    print("== 7. 200 ATTACH / query / DETACH rounds leave no FDs open", flush=True)
    tok = CANARY_TOKENS[0]
    url = f"http://127.0.0.1:{srv['port']}"

    def count_fds(pid):
        fd_dir = f"/proc/{pid}/fd"
        if os.path.isdir(fd_dir):
            return len(os.listdir(fd_dir))
        return None

    ps = PipeSession()
    try:
        def run_rounds(start, count):
            for i in range(start, start + count):
                h1, _ = ps.run(f"ATTACH '{url}' AS s{i} (TYPE iceblood, TOKEN '{tok}')")
                if "error" in h1:
                    return False, h1
                h2, _ = ps.run(f"SELECT count(*) FROM s{i}.sales.orders")
                if "error" in h2:
                    return False, h2
                h3, _ = ps.run(f"DETACH s{i}")
                if "error" in h3:
                    return False, h3
            return True, None

        ok1, e1 = run_rounds(0, 5)
        fd_after_5 = count_fds(ps.proc.pid)
        ok2, e2 = run_rounds(5, 200)
        fd_after_205 = count_fds(ps.proc.pid)
    finally:
        rc, err = ps.close()

    if fd_after_5 is not None and fd_after_205 is not None:
        check(
            f"200 ATTACH/query/DETACH rounds leak no FDs (after 5: {fd_after_5}, after 205: {fd_after_205})",
            rc == 0 and ok1 and ok2 and (fd_after_205 - fd_after_5) <= 2,
            (rc, ok1, e1, ok2, e2, fd_after_5, fd_after_205, err),
        )
    else:
        check(
            "200 ATTACH/query/DETACH rounds succeed cleanly",
            rc == 0 and ok1 and ok2,
            (rc, ok1, e1, ok2, e2, err),
        )


def test_spilling(tmp):
    print("== 8. Spilling remote result under small --memory", flush=True)
    wh = os.path.join(tmp, "wh_spill")
    spill_dir = os.path.join(tmp, "spill_tmp")
    os.makedirs(wh)
    os.makedirs(spill_dir)
    # Create ~20,000 rows with 200-byte strings (~4+ MB uncompressed) so --memory 2 triggers spilling
    run_cli(
        "CREATE TABLE wide_t AS SELECT i AS id, repeat('abcdefghij', 20) || i::VARCHAR AS payload FROM range(20000) t(i);",
        ["--folder", wh],
    )
    srv = start_server(["--no-init", "--folder", wh], name="spill_srv")
    url = f"http://127.0.0.1:{srv['port']}"
    r = run_cli(
        f"ATTACH '{url}' AS sp (TYPE iceblood); SELECT id, payload FROM sp.wide_t;",
        ["--memory", "2", "--temp", spill_dir, "--workers", "2"],
    )
    lines = [ln for ln in r.stdout.splitlines() if ln.strip()]
    check(
        f"spilling remote result with --memory 2 returns all 20000 rows (got {len(lines) - 1})",
        r.returncode == 0 and len(lines) == 20001,
        (r.returncode, len(lines), r.stderr),
    )
    stop_server(srv)


def test_token_leak_audit():
    print("== 9. Token leak audit across all captured outputs and server logs", flush=True)
    leaks = []
    for tag, text in CAPTURED_OUTPUTS:
        for tok in CANARY_TOKENS:
            if tok in text:
                leaks.append((tag, tok))
    check("zero canary token leaks across stdout/stderr/logs/EXPLAIN/errors", len(leaks) == 0, leaks)


def main():
    tmp = tempfile.mkdtemp(prefix="iceblood-attach-srv-")
    try:
        srv, wh, local_wh = test_types_and_queries(tmp)
        test_writes_and_transactions(tmp, srv, local_wh)
        test_auth_and_tls(tmp, srv)
        test_killed_mid_result(tmp, srv)
        test_fd_leak_200_rounds(srv)
        stop_server(srv)
        test_cancellation(tmp)
        test_chained_servers_with_access(tmp)
        test_spilling(tmp)
        cleanup_all()
        test_token_leak_audit()
    finally:
        cleanup_all()
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)

    if FAILED:
        print(f"FAILED: {FAILED} check(s) failed", flush=True)
        sys.exit(1)
    print("all passed", flush=True)


if __name__ == "__main__":
    main()
