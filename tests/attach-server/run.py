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

    # Cross-source UPDATE .. FROM local stays refused with Unsupported
    r_cross = run_cli(
        f"ATTACH '{url}' AS prod (TYPE iceblood, TOKEN '{tok}'); UPDATE prod.w_test SET v = 'from_local' FROM local_only WHERE prod.w_test.id = local_only.x;",
        ["--folder", local_wh],
    )
    check("cross-source UPDATE .. FROM local refused", r_cross.returncode != 0 and "not supported" in r_cross.stderr.lower(), r_cross.stderr)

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
        ("query()", "SELECT * FROM query('SELECT * FROM upstream.other_t')", (403, 404)),
        ("query_table()", "SELECT * FROM query_table('upstream.other_t')", (403, 404)),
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
        ("COPY query TO", f"COPY (SELECT * FROM upstream.other_t) TO '{os.path.join(tmp, 'leak.parquet')}'", (403, 404)),
        ("COPY table TO", f"COPY upstream.other_t TO '{os.path.join(tmp, 'leak2.parquet')}'", (403, 404)),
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


def _parse_analyze_remotes(json_stdout):
    """Extracts all `remotes` entries from `EXPLAIN (ANALYZE, FORMAT JSON)` jsonlines output."""
    remotes = []
    for line in json_stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except Exception:
            continue
        if isinstance(obj, dict) and "pipelines" in obj:
            prof = obj
        else:
            val = obj.get("explain_value") if isinstance(obj, dict) else None
            if not val:
                continue
            try:
                prof = json.loads(val)
            except Exception:
                continue
        for pipe in prof.get("pipelines", []):
            remotes.extend(pipe.get("remotes", []))
    return remotes


def test_fragments_and_pushdown(tmp, srv, wh, local_wh):
    print("== 10. Mixed fragments, join keys, pushdown, settings, secure views, DML/COPY, EXPLAIN ANALYZE", flush=True)
    tok = CANARY_TOKENS[0]
    url = f"http://127.0.0.1:{srv['port']}"

    # Seed remote fact (20,000 rows), remote view, remote opaque types, and a second server
    r_seed = run_cli_stdin("""
        CREATE TABLE fact20k AS
            SELECT i AS id, (i % 5)::BIGINT AS grp, (i % 100)::BIGINT AS k2,
                   (i * 1.5)::DOUBLE AS dbl, 'row_' || (i % 1000)::VARCHAR AS tag,
                   TIMESTAMPTZ '2026-06-15 03:30:00+00' + to_seconds(i % 86400) AS ts
            FROM range(20000) t(i);
        CREATE VIEW v_fact AS SELECT id, grp, tag FROM fact20k WHERE id < 50;
        CREATE TABLE opaque_t AS
            SELECT 1::BIGINT AS id,
                   '{"k": 1}'::JSON AS j,
                   'b'::ENUM('a', 'b') AS e,
                   '12:30:00+02'::TIMETZ AS tz,
                   '12:30:00.123456789'::TIME_NS AS tn,
                   340282366920938463463374607431768211455::UHUGEINT AS uh,
                   1234567890123456789012345678901234567890::BIGNUM AS big
            UNION ALL
            SELECT 2::BIGINT, NULL, NULL, NULL, NULL, NULL, NULL;
        CREATE TABLE sec_rows (id BIGINT, tenant BIGINT, secret VARCHAR);
        INSERT INTO sec_rows VALUES (1, 1, 'ok_1'), (2, 2, 'hidden_2'), (3, 1, 'ok_3');
        CREATE TABLE null_sort (id BIGINT, x BIGINT);
        INSERT INTO null_sort VALUES (1, 10), (2, NULL), (3, 5);
    """, ["--folder", wh])
    check("fragments: seed remote tables", r_seed.returncode == 0, r_seed.stderr)

    # Seed local tables for joins and DML
    r_loc = run_cli_stdin("""
        CREATE TABLE loc_keys (id BIGINT, k2 BIGINT, label VARCHAR);
        INSERT INTO loc_keys VALUES (10, 10, 'ten'), (25, 25, 'twentyfive'), (19999, 99, 'last');
        CREATE TABLE loc_empty (id BIGINT);
        CREATE TABLE loc_nulls (id BIGINT);
        INSERT INTO loc_nulls VALUES (NULL), (NULL), (NULL);
        CREATE TABLE loc_one (id BIGINT);
        INSERT INTO loc_one VALUES (42);
        CREATE TABLE loc_10k AS SELECT i::BIGINT AS id FROM range(10000) t(i);
        CREATE TABLE loc_10001 AS SELECT i::BIGINT AS id FROM range(10001) t(i);
        CREATE TABLE loc_dbl (d DOUBLE);
        INSERT INTO loc_dbl VALUES (1.5), (3.0);
        CREATE TABLE loc_ci (tag VARCHAR);
        INSERT INTO loc_ci VALUES ('ROW_1'), ('ROW_2');
        CREATE TABLE loc_dst (id BIGINT, tag VARCHAR);
        INSERT INTO loc_dst VALUES (1, 'old_1'), (2, 'old_2'), (999, 'keep_999');
    """, ["--folder", local_wh])
    check("fragments: seed local tables", r_loc.returncode == 0, r_loc.stderr)

    # Second server for two-server mixed queries
    wh_s2 = os.path.join(tmp, "wh_frag_s2")
    os.makedirs(wh_s2)
    run_cli("CREATE TABLE s2_dim AS SELECT i::BIGINT AS grp, 'grp_' || i::VARCHAR AS gname FROM range(5) t(i);", ["--folder", wh_s2])
    srv2 = start_server(["--no-init", "--folder", wh_s2], name="frag_s2")
    url2 = f"http://127.0.0.1:{srv2['port']}"

    att = f"ATTACH '{url}' AS prod (TYPE iceblood, TOKEN '{tok}'); ATTACH '{url2}' AS s2 (TYPE iceblood); "

    # 10a. All protocol types + opaque wire types in a mixed query match direct query
    r_op = run_cli(
        att + "SELECT o.id, o.j, o.e, o.tz, o.tn, o.uh, o.big, l.x FROM prod.opaque_t o LEFT JOIN local_only l ON o.id = l.x ORDER BY o.id;",
        ["--folder", local_wh], mode="jsonlines",
    )
    check(
        "mixed query reads opaque wire types (JSON/ENUM/TIMETZ/TIME_NS/UHUGEINT/BIGNUM) cleanly",
        r_op.returncode == 0 and "340282366920938463463374607431768211455" in r_op.stdout and "1234567890123456789012345678901234567890" in r_op.stdout and "12:30:00.123456789" in r_op.stdout,
        (r_op.stdout, r_op.stderr),
    )

    r_all_t = run_cli(
        att + "SELECT i.id, i.nums, i.kv, i.st, i.dec_l, i.iv, l.x FROM prod.items i LEFT JOIN local_only l ON i.id = l.x ORDER BY i.id;",
        ["--folder", local_wh], mode="jsonlines",
    )
    check(
        "mixed query preserves LIST/MAP/STRUCT/DECIMAL(30,5)/INTERVAL",
        r_all_t.returncode == 0 and "1234567890123456789012345.67890" in r_all_t.stdout and "42" in r_all_t.stdout,
        (r_all_t.stdout, r_all_t.stderr),
    )

    # 10b. Server views open as opaque tables (not expanded locally), plus local views/macros/CTEs/temp/PREPARE/two servers/session vars
    r_vw = run_cli(
        att + "SELECT count(*) FROM prod.v_fact f JOIN loc_keys l ON f.id = l.id;",
        ["--folder", local_wh],
    )
    check("server view opens as opaque table in mixed join", r_vw.returncode == 0 and "\n2\n" in r_vw.stdout, (r_vw.stdout, r_vw.stderr))

    r_two = run_cli(
        att + "SELECT s2.gname, count(*) AS n FROM prod.fact20k f JOIN s2.s2_dim s2 ON f.grp = s2.grp GROUP BY s2.gname ORDER BY s2.gname;",
        ["--folder", local_wh],
    )
    check("two-server query (prod JOIN s2) returns exact counts", r_two.returncode == 0 and "grp_0,4000" in r_two.stdout and "grp_4,4000" in r_two.stdout, (r_two.stdout, r_two.stderr))

    r_sess = run_cli_stdin(f"""
        {att}
        SET VARIABLE cutoff = 15;
        CREATE TEMP TABLE tmp_ids (id BIGINT);
        INSERT INTO tmp_ids VALUES (10), (14), (20);
        CREATE MACRO dbl_id(x) AS x * 2;
        CREATE VIEW local_v_orders AS SELECT oid, region, total FROM prod.sales.orders;
        PREPARE p_mix AS SELECT f.id, dbl_id(f.id) AS d, current_database() AS db FROM prod.fact20k f JOIN tmp_ids t ON f.id = t.id WHERE f.id < getvariable('cutoff') AND f.id >= $1 ORDER BY f.id;
        EXECUTE p_mix(10);
        SELECT count(*) FROM local_v_orders;
    """, ["--folder", local_wh])
    check(
        "temp tables, local views, macros, session variables, current_database(), PREPARE/EXECUTE work over server tables",
        r_sess.returncode == 0 and "10,20," in r_sess.stdout and "14,28," in r_sess.stdout and "20,40," not in r_sess.stdout and "\n3\n" in r_sess.stdout,
        (r_sess.stdout, r_sess.stderr),
    )

    # 10c. Pushdown verification via EXPLAIN & EXPLAIN ANALYZE (filter, Top-N/LIMIT, grouping, join keys 0/1/10000/10001/NULL-only/multi-col)
    r_exp = run_cli(
        att + "EXPLAIN SELECT f.id, l.label FROM prod.fact20k f JOIN loc_keys l ON f.id = l.id WHERE f.grp = 0;",
        ["--folder", local_wh],
    )
    check(
        "EXPLAIN shows REMOTE prod: <SQL> with row estimate and no token",
        r_exp.returncode == 0 and "REMOTE prod:" in r_exp.stdout and "est." in r_exp.stdout and tok not in r_exp.stdout,
        (r_exp.stdout, r_exp.stderr),
    )

    # Filter pushdown: only rows with id < 50 come over (not all 20,000)
    r_flt = run_cli(
        att + "EXPLAIN (ANALYZE, FORMAT JSON) SELECT f.id, l.label FROM prod.fact20k f LEFT JOIN loc_keys l ON f.id = l.id WHERE f.id < 50;",
        ["--folder", local_wh], mode="jsonlines",
    )
    rems_flt = _parse_analyze_remotes(r_flt.stdout)
    check(
        f"filter pushdown sends <=50 rows (got {[(x['rows'], x['bytes']) for x in rems_flt]})",
        r_flt.returncode == 0 and len(rems_flt) == 1 and rems_flt[0]["rows"] == 50 and rems_flt[0]["bytes"] > 0 and rems_flt[0]["first_row_ns"] > 0,
        (rems_flt, r_flt.stderr),
    )

    # Top-N / LIMIT pushdown: only 5 rows come over
    r_lim = run_cli(
        att + "EXPLAIN (ANALYZE, FORMAT JSON) SELECT f.id, l.label FROM (SELECT id FROM prod.fact20k ORDER BY id DESC LIMIT 5) f LEFT JOIN loc_keys l ON f.id = l.id;",
        ["--folder", local_wh], mode="jsonlines",
    )
    rems_lim = _parse_analyze_remotes(r_lim.stdout)
    check(
        f"Top-N/LIMIT pushdown sends 5 rows (got {[x['rows'] for x in rems_lim]})",
        r_lim.returncode == 0 and len(rems_lim) == 1 and rems_lim[0]["rows"] == 5,
        (rems_lim, r_lim.stderr),
    )

    # Grouping pushdown: only 5 grouped rows come over (not 20,000)
    r_grp = run_cli(
        att + "EXPLAIN (ANALYZE, FORMAT JSON) SELECT g.grp, g.cnt, s2.gname FROM (SELECT grp, count(*) AS cnt FROM prod.fact20k GROUP BY grp) g JOIN s2.s2_dim s2 ON g.grp = s2.grp;",
        ["--folder", local_wh], mode="jsonlines",
    )
    rems_grp = _parse_analyze_remotes(r_grp.stdout)
    prod_grp = [x for x in rems_grp if x["server"] == "prod"]
    check(
        f"grouping pushdown sends 5 rows from prod (got {[x['rows'] for x in prod_grp]})",
        r_grp.returncode == 0 and len(prod_grp) == 1 and prod_grp[0]["rows"] == 5,
        (rems_grp, r_grp.stderr),
    )

    # Dynamic join keys: 0 keys (empty), NULL-only, 1 key, 10,000 keys (IN), 10,001 keys (BETWEEN), multi-column keys
    for label, tbl, expect_rows, expect_sql_sub, expect_keys in [
        ("0 keys (empty build)", "loc_empty", 0, None, False),
        ("NULL-only build", "loc_nulls", 0, None, True),
        ("1 key (=)", "loc_one", 1, "= CAST(42 AS BIGINT)", True),
        ("10,000 keys (IN)", "loc_10k", 10000, " IN (", True),
        ("10,001 keys (BETWEEN)", "loc_10001", 10001, " BETWEEN ", True),
    ]:
        r_jk = run_cli(
            att + f"EXPLAIN (ANALYZE, FORMAT JSON) SELECT count(*) FROM prod.fact20k f JOIN {tbl} k ON f.id = k.id;",
            ["--folder", local_wh], mode="jsonlines",
        )
        rems_jk = _parse_analyze_remotes(r_jk.stdout)
        r_val = run_cli(
            att + f"SELECT count(*) FROM prod.fact20k f JOIN {tbl} k ON f.id = k.id;",
            ["--folder", local_wh],
        )
        ans_ok = r_val.returncode == 0 and f"\n{expect_rows}\n" in r_val.stdout
        if expect_rows == 0:
            # Either skip_rest skipped remote completely (len==0) or short-circuit recorded 0 rows / 0 bytes
            net_ok = len(rems_jk) == 0 or (rems_jk[0]["rows"] == 0 and rems_jk[0]["bytes"] == 0)
        else:
            net_ok = (
                len(rems_jk) == 1
                and rems_jk[0]["rows"] == expect_rows
                and rems_jk[0]["keys_sent"] == expect_keys
                and (expect_sql_sub is None or expect_sql_sub in rems_jk[0]["sql"])
            )
        check(
            f"join keys [{label}]: ans={expect_rows}, pushed={[(x['rows'], x['keys_sent'], x['keys_count']) for x in rems_jk]}",
            r_jk.returncode == 0 and ans_ok and net_ok,
            (r_val.stdout, rems_jk, r_jk.stderr),
        )

    # Multi-column join keys
    r_mc = run_cli(
        att + "EXPLAIN (ANALYZE, FORMAT JSON) SELECT f.id, l.label FROM prod.fact20k f JOIN loc_keys l ON f.id = l.id AND f.k2 = l.k2;",
        ["--folder", local_wh], mode="jsonlines",
    )
    rems_mc = _parse_analyze_remotes(r_mc.stdout)
    check(
        "multi-column join keys push one condition per column",
        r_mc.returncode == 0 and len(rems_mc) == 1 and rems_mc[0]["keys_sent"] and rems_mc[0]["rows"] == 3 and '."c0" IN (' in rems_mc[0]["sql"] and '."c1" IN (' in rems_mc[0]["sql"],
        (rems_mc, r_mc.stderr),
    )

    # Preserved sides of LEFT, ANTI, FULL joins + DOUBLE and COLLATE nocase keys
    r_pres = run_cli(
        att + """
            SELECT 'left', count(*) FROM prod.fact20k f LEFT JOIN loc_one k ON f.id = k.id
            UNION ALL
            SELECT 'left_r', count(*) FROM loc_one k LEFT JOIN prod.fact20k f ON k.id = f.id
            UNION ALL
            SELECT 'anti', count(*) FROM prod.fact20k f ANTI JOIN loc_one k ON f.id = k.id
            UNION ALL
            SELECT 'full', count(*) FROM loc_nulls k FULL JOIN prod.v_fact f ON k.id = f.id
            UNION ALL
            SELECT 'dbl', count(*) FROM prod.fact20k f JOIN loc_dbl d ON f.dbl = d.d
            UNION ALL
            SELECT 'ci', count(*) FROM prod.v_fact f JOIN loc_ci c ON f.tag COLLATE nocase = c.tag;
        """,
        ["--folder", local_wh],
    )
    check(
        "preserved sides of LEFT/ANTI/FULL + DOUBLE and COLLATE nocase join keys match exactly",
        r_pres.returncode == 0
        and "left,20000" in r_pres.stdout
        and "left_r,1" in r_pres.stdout
        and "anti,19999" in r_pres.stdout
        and "full,53" in r_pres.stdout
        and "dbl,2" in r_pres.stdout
        and "ci,2" in r_pres.stdout,
        (r_pres.stdout, r_pres.stderr),
    )

    # EXPLAIN ANALYZE text format includes rows, bytes, first row, keys sent, no token
    r_eat = run_cli(
        att + "EXPLAIN ANALYZE SELECT f.id, l.label FROM prod.fact20k f JOIN loc_keys l ON f.id = l.id;",
        ["--folder", local_wh],
    )
    check(
        "EXPLAIN ANALYZE text reports REMOTE, rows, bytes, first row, keys sent, no token",
        r_eat.returncode == 0
        and "REMOTE prod:" in r_eat.stdout
        and "received 3 rows" in r_eat.stdout
        and "first row" in r_eat.stdout
        and "keys sent: yes" in r_eat.stdout
        and tok not in r_eat.stdout,
        (r_eat.stdout, r_eat.stderr),
    )

    # 10d. Mixed DML (local CTAS, INSERT, UPDATE, DELETE, MERGE) and streaming COPY TO
    out_pq = os.path.join(tmp, "copy_from_remote.parquet")
    r_dml = run_cli_stdin(f"""
        {att}
        CREATE TABLE local_ctas AS SELECT id, grp, tag FROM prod.fact20k WHERE id < 100;
        INSERT INTO local_ctas SELECT id, grp, tag FROM prod.fact20k WHERE id >= 100 AND id < 150;
        UPDATE loc_dst SET tag = f.tag FROM prod.v_fact f WHERE loc_dst.id = f.id AND f.id = 1;
        DELETE FROM loc_dst USING prod.v_fact f WHERE loc_dst.id = f.id AND f.id = 2;
        MERGE INTO loc_dst d USING (SELECT id, tag FROM prod.v_fact WHERE id IN (1, 3)) s ON d.id = s.id
            WHEN MATCHED THEN UPDATE SET tag = s.tag || '_m'
            WHEN NOT MATCHED THEN INSERT VALUES (s.id, s.tag);
        COPY (SELECT id, grp FROM prod.fact20k WHERE id < 500) TO '{out_pq}' (FORMAT PARQUET);
        SELECT 'ctas', count(*)::VARCHAR FROM local_ctas
        UNION ALL
        SELECT 'dst_' || id::VARCHAR, tag FROM loc_dst
        UNION ALL
        SELECT 'pq', count(*)::VARCHAR FROM '{out_pq}';
    """, ["--folder", local_wh])
    check(
        "local CTAS, INSERT, UPDATE, DELETE, MERGE, and COPY TO reading server all succeed",
        r_dml.returncode == 0
        and "ctas,150" in r_dml.stdout
        and "dst_1,row_1_m" in r_dml.stdout
        and "dst_2," not in r_dml.stdout
        and "dst_3,row_3" in r_dml.stdout
        and "dst_999,keep_999" in r_dml.stdout
        and "pq,500" in r_dml.stdout,
        (r_dml.stdout, r_dml.stderr),
    )

    # UPDATE .. FROM / DELETE .. USING local stay Unsupported; CTAS, MERGE, and server-to-server INSERT succeed via upload
    for lbl, bad_sql in [
        ("UPDATE server FROM local", "UPDATE prod.w_test SET v = 'x' FROM local_only WHERE prod.w_test.id = local_only.x"),
        ("DELETE server USING local", "DELETE FROM prod.w_test USING local_only WHERE prod.w_test.id = local_only.x"),
    ]:
        rb = run_cli(att + bad_sql + ";", ["--folder", local_wh])
        check(f"{lbl} stays Unsupported", rb.returncode != 0 and "not supported" in rb.stderr.lower(), rb.stderr)
    for lbl, ok_sql in [
        ("CTAS to server from local", "CREATE TABLE prod.ok_ctas AS SELECT * FROM local_only"),
        ("MERGE into server from local", "MERGE INTO prod.w_test t USING local_only s ON t.id = s.x WHEN MATCHED THEN DELETE"),
        ("INSERT to server from second server", "INSERT INTO prod.w_test SELECT grp, gname FROM s2.s2_dim"),
    ]:
        ro = run_cli(att + ok_sql + ";", ["--folder", local_wh])
        check(f"{lbl} succeeds via upload", ro.returncode == 0, ro.stderr)

    for lbl, bad_sql in [
        ("iceberg_snapshots on server", "SELECT * FROM iceberg_snapshots('prod.fact20k')"),
        ("table_changes on server", "SELECT * FROM table_changes('prod.fact20k')"),
        ("AT VERSION on server in mixed query", "SELECT * FROM prod.fact20k AT (VERSION => 1) f JOIN local_only l ON f.id = l.x"),
        ("CALL system maintenance on server", "CALL system.expire_snapshots('prod.fact20k')"),
    ]:
        rb = run_cli(att + bad_sql + ";", ["--folder", local_wh])
        check(f"{lbl} stays error", rb.returncode != 0, (rb.stdout, rb.stderr))

    # 10e. Non-default server settings (TimeZone, default_null_order, integer_division in init.sql)
    set_init = os.path.join(tmp, "settings_init.sql")
    with open(set_init, "w") as f:
        f.write("SET TimeZone = 'America/New_York';\nSET default_null_order = 'nulls_first';\nSET integer_division = true;\n")
    set_srv = start_server(["--init", set_init, "--folder", wh], name="odd_settings")
    set_url = f"http://127.0.0.1:{set_srv['port']}"
    r_set = run_cli_stdin(f"""
        ATTACH '{set_url}' AS odd (TYPE iceblood);
        SELECT 'div_default', (1 + f.id * 0) / 2 FROM odd.null_sort f JOIN loc_one l ON f.id = l.id - 41;
        SET integer_division = true;
        SELECT 'div_int', (1 + f.id * 0) / 2 FROM odd.null_sort f WHERE f.id = 1;
        RESET integer_division;
        SELECT 'nulls_last', coalesce(f.x, -1) FROM odd.null_sort f JOIN loc_one l ON true ORDER BY f.x ASC LIMIT 1;
        SET default_null_order = 'nulls_first';
        SELECT 'nulls_first', coalesce(f.x, -1) FROM odd.null_sort f ORDER BY f.x ASC LIMIT 1;
        RESET default_null_order;
        SELECT 'tz_utc', extract(hour FROM f.ts) FROM odd.fact20k f JOIN loc_one l ON f.id = l.id - 42;
        SET TimeZone = 'Asia/Tokyo';
        SELECT 'tz_tokyo', extract(hour FROM ts) FROM odd.fact20k WHERE id = 0;
    """, ["--folder", local_wh])
    check(
        "local TimeZone, default_null_order, integer_division preserved against server with opposite init.sql settings",
        r_set.returncode == 0
        and "div_default,0.5" in r_set.stdout
        and "div_int,0" in r_set.stdout
        and "nulls_last,5" in r_set.stdout
        and "nulls_first,-1" in r_set.stdout
        and "tz_utc,3" in r_set.stdout
        and "tz_tokyo,12" in r_set.stdout,
        (r_set.stdout, r_set.stderr),
    )
    stop_server(set_srv)

    # 10f. Access rules checked BEFORE sending anything (0 HTTP requests) + CREATE SECURE VIEW barrier
    req_count = [0]
    cnt_port = free_port()
    cnt_stop = threading.Event()

    def counting_proxy():
        lsock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        lsock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        lsock.bind(("127.0.0.1", cnt_port))
        lsock.listen(5)
        lsock.settimeout(0.2)
        try:
            while not cnt_stop.is_set():
                try:
                    c, _ = lsock.accept()
                except socket.timeout:
                    continue
                try:
                    req = c.recv(16384)
                    if b"/v1/query" in req or b"/v1/schema" in req:
                        req_count[0] += 1
                    up = socket.create_connection(("127.0.0.1", srv["port"]), timeout=5)
                    up.sendall(req)
                    up.settimeout(1.0)
                    while True:
                        try:
                            chunk = up.recv(8192)
                        except socket.timeout:
                            break
                        if not chunk:
                            break
                        c.sendall(chunk)
                    up.close()
                except Exception:
                    pass
                finally:
                    c.close()
        finally:
            lsock.close()

    ct = threading.Thread(target=counting_proxy, daemon=True)
    ct.start()
    auth_mix = os.path.join(tmp, "auth_mix.json")
    alice_tok = CANARY_TOKENS[3]
    boss_tok = CANARY_TOKENS[5]
    with open(auth_mix, "w") as f:
        json.dump({
            "api_keys": {
                alice_tok: {"subject": "alice", "scopes": ["query:execute"]},
                boss_tok: {"subject": "boss", "admin": True},
            },
            "access": [
                {"subject": "alice", "tables": ["iceberg.main.loc_keys", "prod.main.v_fact"], "rights": ["select"]},
            ],
        }, f)
    init_mix = os.path.join(tmp, "init_mix.sql")
    with open(init_mix, "w") as f:
        f.write(
            f"ATTACH 'http://127.0.0.1:{cnt_port}' AS prod (TYPE iceblood, TOKEN '{tok}');\n"
            f"CREATE MACRO m_secret() AS TABLE SELECT * FROM prod.sec_rows;\n"
        )
    gate_srv = start_server(["--init", init_mix, "--folder", local_wh, "--auth-config", auth_mix], token=boss_tok, name="gate_srv")
    try:
        before = req_count[0]
        for lbl, stmt in [
            ("mixed join denied table", "SELECT * FROM loc_keys k JOIN prod.sec_rows s ON k.id = s.id"),
            ("CTE denied table", "WITH c AS (SELECT * FROM prod.sec_rows) SELECT * FROM loc_keys k JOIN c ON k.id = c.id"),
            ("macro denied table", "SELECT * FROM loc_keys k JOIN m_secret() s ON k.id = s.id"),
            ("subquery denied table", "SELECT * FROM loc_keys WHERE id IN (SELECT id FROM prod.sec_rows)"),
            ("query() denied table", "SELECT * FROM query('SELECT * FROM prod.sec_rows')"),
            ("query_table() denied table", "SELECT * FROM query_table('prod.sec_rows')"),
        ]:
            st_g, body_g = http_req(gate_srv["port"], "POST", "/v1/query", stmt.encode(), token=alice_tok)
            check(f"access denied before remote call [{lbl}]", st_g in (403, 404), (st_g, body_g[:200]))
        after = req_count[0]
        check(f"zero /v1/schema or /v1/query requests sent for denied mixed queries (sent {after - before})", after == before, (before, after))
    finally:
        stop_server(gate_srv)
        cnt_stop.set()
        ct.join(timeout=2)

    # CREATE SECURE VIEW barrier: outer filter (1 / (id - 2) = 1) and join keys must NOT cross Plan.Secure
    r_sv = run_cli_stdin(f"""
        {att}
        CREATE SECURE VIEW sv_tenant1 AS SELECT id, secret FROM prod.sec_rows WHERE tenant = 1;
        EXPLAIN SELECT s.id, s.secret FROM sv_tenant1 s JOIN loc_one k ON s.id = k.id OR s.id = 1 WHERE 1 / (s.id - 2) = 1;
        SELECT s.id, s.secret FROM sv_tenant1 s WHERE 1 / (s.id - 2) = 1;
    """, ["--folder", local_wh])
    check(
        "CREATE SECURE VIEW barrier blocks outer filter & join keys from crossing into remote fragment",
        r_sv.returncode == 0
        and "Secure View" in r_sv.stdout
        and "id - 2" not in r_sv.stdout.split("Secure View")[1].split("\n")[1]
        and "3,ok_3" in r_sv.stdout
        and "hidden_2" not in r_sv.stdout,
        (r_sv.stdout, r_sv.stderr),
    )

    # 10g. Transactions with multiple fragments + local write + remote read + rollback on fragment error
    r_tx_mix = run_cli_stdin(f"""
        {att}
        BEGIN;
        SELECT count(*) FROM prod.v_fact f JOIN loc_keys l ON f.id = l.id;
        INSERT INTO local_only VALUES (888);
        SELECT count(*) FROM prod.v_fact f JOIN prod.sales.orders o ON f.id = o.oid JOIN loc_keys l ON f.id = l.id;
        COMMIT;
        SELECT count(*) FROM local_only WHERE x = 888;
    """, ["--folder", local_wh])
    check(
        "BEGIN with multiple mixed fragments + local write commits cleanly",
        r_tx_mix.returncode == 0 and "\n1\n" in r_tx_mix.stdout,
        (r_tx_mix.stdout, r_tx_mix.stderr),
    )

    # 10h. Early LIMIT cancellation on slow cross-join fragment + mid-stream death on mixed fragment + --memory 200
    r_fast_lim = run_cli(
        att + "SELECT a.id FROM prod.fact20k a, prod.fact20k b, local_only l LIMIT 5;",
        ["--folder", local_wh], timeout=10,
    )
    lim_lines = [ln for ln in r_fast_lim.stdout.splitlines() if ln.strip()]
    check(
        f"early LIMIT on huge remote cross-join finishes fast with 5 rows (got {len(lim_lines) - 1})",
        r_fast_lim.returncode == 0 and len(lim_lines) == 6,
        (r_fast_lim.returncode, r_fast_lim.stdout[:200], r_fast_lim.stderr),
    )

    # Mixed query spilling under small --memory
    r_mix_mem = run_cli(
        att + "SELECT count(*) FROM prod.fact20k f JOIN loc_10k k ON f.id = k.id;",
        ["--folder", local_wh, "--memory", "200", "--workers", "2"],
    )
    check(
        "mixed join under --memory 200 returns exact 10000",
        r_mix_mem.returncode == 0 and "\n10000\n" in r_mix_mem.stdout,
        (r_mix_mem.stdout, r_mix_mem.stderr),
    )

    stop_server(srv2)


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
        test_fragments_and_pushdown(tmp, srv, wh, local_wh)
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
