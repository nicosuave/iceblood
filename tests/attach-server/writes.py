#!/usr/bin/env python3
"""End-to-end integration tests for Part F: writing to an attached iceblood server from local tables/files.

Usage: python3 tests/attach-server/writes.py /path/to/iceblood
"""
import atexit
import http.client
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time

if len(sys.argv) < 2:
    sys.exit("usage: python3 tests/attach-server/writes.py ICEBLOOD_BINARY")

BIN = os.path.abspath(sys.argv[1])
CANARY_TOKENS = [
    "canary_up_main_7a8b9c0d1e2f",
    "canary_up_ro_3c4d5e6f7a8b",
    "canary_up_svc_9e8d7c6b5a4f",
    "canary_up_alice_1b2c3d4e5f6a",
    "canary_up_bob_6f5e4d3c2b1a",
]
CAPTURED_OUTPUTS = []
SERVERS = []
FAILED = 0


def check(label, ok, detail=""):
    global FAILED
    if not ok:
        FAILED += 1
    status = "ok    " if ok else "FAIL  "
    print(f"{status}{label}" + ("" if ok else f": {str(detail)[:700]}"), flush=True)


def record_output(tag, text):
    if text:
        CAPTURED_OUTPUTS.append((tag, text))


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start_server(args, env=None, token=None, name="server", port=None):
    merged_env = os.environ.copy()
    merged_env.pop("ICEBLOOD_TOKEN", None)
    if env:
        merged_env.update(env)
    if port is None:
        port = free_port()
    cmd = [BIN, "serve", "--listen", f"127.0.0.1:{port}"] + args
    log_file = tempfile.TemporaryFile(mode="w+b")
    proc = subprocess.Popen(cmd, env=merged_env, stdout=log_file, stderr=subprocess.STDOUT)
    entry = {"proc": proc, "port": port, "log": log_file, "name": name}
    SERVERS.append(entry)
    deadline = time.monotonic() + 15.0
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            log_file.seek(0)
            out = log_file.read().decode(errors="replace")
            raise RuntimeError(f"{name} exited early ({proc.returncode}): {out}")
        try:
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


def stop_server(entry, kill=False):
    proc = entry["proc"]
    if proc.poll() is None:
        if kill:
            proc.kill()
        else:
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


def run_cli(sql, extra_args=None, env=None, timeout=60, mode="csv"):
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


def http_req(port, method, path, body=b"", token=None, headers=None, timeout=30):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    hdrs = dict(headers or {})
    if token:
        hdrs["Authorization"] = f"Bearer {token}"
    conn.request(method, path, body=body, headers=hdrs)
    resp = conn.getresponse()
    data = resp.read()
    rh = dict(resp.getheaders())
    conn.close()
    return resp.status, rh, data


def count_upload_files(temp_dir):
    """Counts leftover files under server temp dir's upload staging directories."""
    total = 0
    if not os.path.isdir(temp_dir):
        return 0
    for root, dirs, files in os.walk(temp_dir):
        for f in files:
            # Parts are TEMP/iceblood-serve-*/ENGINE/u-*/ID/N.
            if f"{os.sep}u-" in root:
                total += 1
    return total


def wait_no_upload_files(temp_dir, timeout=3.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        n = count_upload_files(temp_dir)
        if n == 0:
            return 0
        time.sleep(0.05)
    return count_upload_files(temp_dir)


class FaultProxy:
    """TCP/HTTP reverse proxy counting requests and injecting fault modes."""

    def __init__(self, target_port):
        self.target_port = target_port
        self.port = free_port()
        self.requests = []
        self.lock = threading.Lock()
        self.mode = None  # None, "cut_before_part0", "cut_inside_part0", "cut_after_part0", "inject_409_503", "cut_commit", "kill_on_part1"
        self.fault_fired = 0
        self.kill_cb = None
        self._stop = threading.Event()
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("127.0.0.1", self.port))
        self._sock.listen(64)
        self._sock.settimeout(0.2)
        self._thread = threading.Thread(target=self._accept_loop, daemon=True)
        self._thread.start()

    def url(self): return f"http://127.0.0.1:{self.port}"

    def reset(self, mode=None, kill_cb=None):
        with self.lock:
            self.requests = []
            self.mode = mode
            self.fault_fired = 0
            self.kill_cb = kill_cb

    def count(self):
        with self.lock:
            return len(self.requests)

    def saw_upload(self):
        with self.lock:
            return any(m == "POST" and "/v1/upload/" in p for m, p, _ in self.requests)

    def stop(self):
        self._stop.set()
        try:
            self._sock.close()
        except Exception:
            pass
        self._thread.join(timeout=2)

    def _accept_loop(self):
        while not self._stop.is_set():
            try:
                client_sock, _ = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            t = threading.Thread(target=self._handle_conn, args=(client_sock,), daemon=True)
            t.start()

    def _read_http_req(self, sock):
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = sock.recv(65536)
            if not chunk:
                return None, None, None, None
            buf += chunk
        head_raw, rest = buf.split(b"\r\n\r\n", 1)
        lines = head_raw.decode("latin-1").split("\r\n")
        parts = lines[0].split(" ")
        method, path = parts[0], parts[1]
        hdrs = {}
        for ln in lines[1:]:
            if ":" in ln:
                k, v = ln.split(":", 1)
                hdrs[k.strip().lower()] = v.strip()
        clen = int(hdrs.get("content-length", "0"))
        body = rest
        while len(body) < clen:
            chunk = sock.recv(min(65536, clen - len(body)))
            if not chunk:
                break
            body += chunk
        return method, path, head_raw + b"\r\n\r\n", body[:clen]

    def _forward_once(self, raw_req):
        up = socket.create_connection(("127.0.0.1", self.target_port), timeout=30)
        try:
            try:
                up.sendall(raw_req)
            except (BrokenPipeError, ConnectionResetError, OSError):
                # Server may send an early error response (e.g. 404/413/503) and close before reading a large body.
                pass
            buf = b""
            while b"\r\n\r\n" not in buf:
                chunk = up.recv(65536)
                if not chunk:
                    return buf
                buf += chunk
            head_raw, rest = buf.split(b"\r\n\r\n", 1)
            lines = head_raw.decode("latin-1").split("\r\n")
            hdrs = {}
            for ln in lines[1:]:
                if ":" in ln:
                    k, v = ln.split(":", 1)
                    hdrs[k.strip().lower()] = v.strip()
            if "content-length" in hdrs:
                clen = int(hdrs["content-length"])
                while len(rest) < clen:
                    chunk = up.recv(65536)
                    if not chunk:
                        break
                    rest += chunk
                return head_raw + b"\r\n\r\n" + rest[:clen]
            if hdrs.get("transfer-encoding", "").lower() == "chunked":
                while b"\r\n0\r\n\r\n" not in rest and not rest.startswith(b"0\r\n\r\n"):
                    chunk = up.recv(65536)
                    if not chunk:
                        break
                    rest += chunk
                return head_raw + b"\r\n\r\n" + rest
            while True:
                chunk = up.recv(65536)
                if not chunk:
                    break
                rest += chunk
            return head_raw + b"\r\n\r\n" + rest
        finally:
            up.close()

    def _handle_conn(self, sock):
        sock.settimeout(30.0)
        try:
            while not self._stop.is_set():
                method, path, head_bytes, body = self._read_http_req(sock)
                if method is None:
                    break
                with self.lock:
                    self.requests.append((method, path, len(body)))
                    mode = self.mode
                    fired = self.fault_fired
                    kill_cb = self.kill_cb

                is_part0 = method == "POST" and "/v1/upload/" in path and path.endswith("/0")
                is_part1 = method == "POST" and "/v1/upload/" in path and path.endswith("/1")
                is_commit = method == "POST" and path == "/v1/transaction/commit"

                if mode == "cut_before_part0" and is_part0 and fired == 0:
                    with self.lock:
                        self.fault_fired += 1
                    # Drop connection without forwarding to server.
                    return

                if mode == "cut_inside_part0" and is_part0 and fired == 0:
                    with self.lock:
                        self.fault_fired += 1
                    # Forward only half of body to server, then drop both sockets.
                    up = socket.create_connection(("127.0.0.1", self.target_port), timeout=5)
                    up.sendall(head_bytes + body[: max(1, len(body) // 2)])
                    up.close()
                    return

                if mode == "cut_after_part0" and is_part0 and fired == 0:
                    with self.lock:
                        self.fault_fired += 1
                    # Forward full request to server (server accepts part 0!), then drop client socket before sending reply.
                    _ = self._forward_once(head_bytes + body)
                    return

                if mode == "inject_409_503" and is_part0 and fired < 2:
                    with self.lock:
                        self.fault_fired += 1
                        step = self.fault_fired
                    if step == 1:
                        payload = json.dumps({"error": {"message": "busy", "sqlstate": "55006"}}).encode()
                        resp = (
                            f"HTTP/1.1 409 Conflict\r\nContent-Type: application/json\r\n"
                            f"Content-Length: {len(payload)}\r\nConnection: close\r\n\r\n"
                        ).encode() + payload
                    else:
                        payload = json.dumps({"error": {"message": "overloaded", "sqlstate": "53300"}}).encode()
                        resp = (
                            f"HTTP/1.1 503 Service Unavailable\r\nContent-Type: application/json\r\n"
                            f"Content-Length: {len(payload)}\r\nConnection: close\r\n\r\n"
                        ).encode() + payload
                    sock.sendall(resp)
                    return

                if mode == "stall" and method == "POST" and path == "/v1/query":
                    time.sleep(24)

                if mode == "cut_write" and method == "POST" and path == "/v1/query" and fired == 0:
                    # The server makes the change, and its answer gets lost.
                    with self.lock:
                        self.fault_fired += 1
                    _ = self._forward_once(head_bytes + body)
                    return

                if is_commit and mode and mode.startswith("cut_commit"):
                    # Forward commit to server (so server commits once!), then cut connection so client gets 08007.
                    with self.lock:
                        self.fault_fired += 1
                    if fired == 0:
                        _ = self._forward_once(head_bytes + body)
                    elif mode != "cut_commit":
                        # Later requests get an answer that says nothing about the first.
                        status, sqlstate = mode.split()[1:]
                        payload = json.dumps({"error": {"message": "refused", "sqlstate": sqlstate}}).encode()
                        sock.sendall(f"HTTP/1.1 {status} Refused\r\nContent-Type: application/json\r\nContent-Length: {len(payload)}\r\nConnection: close\r\n\r\n".encode() + payload)
                    return

                if mode == "kill_on_part1" and is_part1 and fired == 0:
                    with self.lock:
                        self.fault_fired += 1
                    if kill_cb:
                        kill_cb()
                    return

                resp = self._forward_once(head_bytes + body)
                if not resp:
                    return
                sock.sendall(resp)
                if b"connection: close" in resp.split(b"\r\n\r\n", 1)[0].lower():
                    return
        except Exception:
            pass
        finally:
            try:
                sock.close()
            except Exception:
                pass


class OldServerStandIn:
    """Minimal HTTP server returning /v1/server without a `features` key."""

    def __init__(self):
        self.port = free_port()
        self.paths = []
        self._stop = threading.Event()
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("127.0.0.1", self.port))
        self._sock.listen(16)
        self._sock.settimeout(0.2)
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        try:
            self._sock.close()
        except Exception:
            pass
        self._thread.join(timeout=2)

    def _run(self):
        while not self._stop.is_set():
            try:
                s, _ = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                s.settimeout(5.0)
                data = s.recv(4096).decode("latin-1", errors="replace")
                first = data.split("\r\n", 1)[0]
                parts = first.split(" ")
                path = parts[1] if len(parts) > 1 else "/"
                self.paths.append((parts[0] if parts else "", path))
                if path == "/v1/server":
                    body = json.dumps({
                        "name": "iceblood",
                        "version": "0.1.0-old",
                        "protocol": 1,
                        "max_streams": 4,
                        "parameters": True,
                        "transactions": True,
                    }).encode()
                    s.sendall(
                        f"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode()
                        + body
                    )
                else:
                    body = json.dumps({"error": {"message": "not found", "sqlstate": "0A000"}}).encode()
                    s.sendall(
                        f"HTTP/1.1 404 Not Found\r\nContent-Type: application/json\r\nContent-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode()
                        + body
                    )
            except Exception:
                pass
            finally:
                s.close()


def test_forms_and_local_parity(tmp, srv, local_dir):
    print("== 1. Forms vs local parity (INSERT, CTAS, COPY FROM, MERGE, ON CONFLICT, RETURNING, BY NAME, defaults/generated/partitioned)", flush=True)
    url = f"http://127.0.0.1:{srv['port']}"

    # Prepare local files: CSV (with leading zeros, dates, decimals, bools), JSON, Parquet
    csv_path = os.path.join(tmp, "items.csv")
    with open(csv_path, "w") as f:
        f.write("code,dt,amt,flag\n007,2025-03-14,12.50,true\n0042,2025-03-15,99.95,false\n000,2025-03-16,0.00,true\n")
    json_path = os.path.join(tmp, "items.json")
    with open(json_path, "w") as f:
        f.write('{"id": 1, "name": "alpha"}\n{"id": 2, "name": "beta"}\n')
    pq1 = os.path.join(tmp, "p1.parquet")
    pq2 = os.path.join(tmp, "p2.parquet")
    r = run_cli_stdin(f"""
        COPY (SELECT i AS id, 'p1_' || i::VARCHAR AS tag FROM range(1, 4) t(i)) TO '{pq1}';
        COPY (SELECT i AS id, 'p2_' || i::VARCHAR AS tag FROM range(4, 7) t(i)) TO '{pq2}';
    """, ["--folder", local_dir])
    check("generate local parquet files", r.returncode == 0, r.stderr)

    # Seed local source tables and matching remote+local target tables
    r = run_cli_stdin(f"""
        ATTACH '{url}' AS prod (TYPE iceblood);
        CREATE SCHEMA prod.sales;
        CREATE SCHEMA sales;

        CREATE TABLE local_src (id BIGINT, region VARCHAR, amt DECIMAL(10, 2));
        INSERT INTO local_src VALUES (1, 'us', 10.50), (2, 'eu', 20.25), (3, 'ap', 30.00);

        CREATE TABLE prod.sales.dim (id BIGINT, mult BIGINT);
        INSERT INTO prod.sales.dim VALUES (1, 2), (2, 3), (3, 4);
        CREATE TABLE sales.dim (id BIGINT, mult BIGINT);
        INSERT INTO sales.dim VALUES (1, 2), (2, 3), (3, 4);

        CREATE TABLE prod.sales.orders (id BIGINT, region VARCHAR, total DECIMAL(10, 2));
        CREATE TABLE sales.orders (id BIGINT, region VARCHAR, total DECIMAL(10, 2));

        -- INSERT joining local + prod
        INSERT INTO prod.sales.orders SELECT l.id, l.region, l.amt * d.mult FROM local_src l JOIN prod.sales.dim d ON l.id = d.id;
        INSERT INTO sales.orders      SELECT l.id, l.region, l.amt * d.mult FROM local_src l JOIN sales.dim d      ON l.id = d.id;

        -- INSERT from parquet glob
        CREATE TABLE prod.pq_t (id BIGINT, tag VARCHAR);
        CREATE TABLE pq_t      (id BIGINT, tag VARCHAR);
        INSERT INTO prod.pq_t SELECT * FROM read_parquet('{tmp}/p*.parquet');
        INSERT INTO pq_t      SELECT * FROM read_parquet('{tmp}/p*.parquet');

        -- CTAS (populated and WITH NO DATA)
        CREATE TABLE prod.sales.ctas_t AS SELECT id, region, amt FROM local_src WHERE id >= 2;
        CREATE TABLE sales.ctas_t      AS SELECT id, region, amt FROM local_src WHERE id >= 2;
        CREATE TABLE prod.sales.ctas_empty AS SELECT id, region, amt FROM local_src WITH NO DATA;
        CREATE TABLE sales.ctas_empty      AS SELECT id, region, amt FROM local_src WITH NO DATA;

        -- COPY FROM CSV (target column types must preserve leading zeros as VARCHAR, DATE, DECIMAL, BOOLEAN)
        CREATE TABLE prod.csv_t (code VARCHAR, dt DATE, amt DECIMAL(10, 2), flag BOOLEAN);
        CREATE TABLE csv_t      (code VARCHAR, dt DATE, amt DECIMAL(10, 2), flag BOOLEAN);
        COPY prod.csv_t FROM '{csv_path}' (HEADER true);
        COPY csv_t      FROM '{csv_path}' (HEADER true);

        -- COPY FROM JSON
        CREATE TABLE prod.json_t (id BIGINT, name VARCHAR);
        CREATE TABLE json_t      (id BIGINT, name VARCHAR);
        COPY prod.json_t FROM '{json_path}';
        COPY json_t      FROM '{json_path}';

        -- BY NAME + column list + defaults + generated columns + partitioned target
        CREATE TABLE prod.rich (
            id BIGINT,
            label VARCHAR DEFAULT 'def_lbl',
            k INT,
            doubled BIGINT GENERATED ALWAYS AS (id * 2)
        ) PARTITIONED BY (k);
        CREATE TABLE rich (
            id BIGINT,
            label VARCHAR DEFAULT 'def_lbl',
            k INT,
            doubled BIGINT GENERATED ALWAYS AS (id * 2)
        ) PARTITIONED BY (k);
        INSERT INTO prod.rich (id, k) SELECT id, (id % 2)::INT FROM local_src;
        INSERT INTO rich      (id, k) SELECT id, (id % 2)::INT FROM local_src;
        INSERT INTO prod.rich BY NAME SELECT (id + 10) AS id, region AS label, 1::INT AS k FROM local_src WHERE id = 1;
        INSERT INTO rich      BY NAME SELECT (id + 10) AS id, region AS label, 1::INT AS k FROM local_src WHERE id = 1;

        -- ON CONFLICT + RETURNING
        CREATE TABLE prod.kv (k BIGINT PRIMARY KEY, v VARCHAR);
        CREATE TABLE kv      (k BIGINT PRIMARY KEY, v VARCHAR);
        INSERT INTO prod.kv VALUES (1, 'old1'), (2, 'old2');
        INSERT INTO kv      VALUES (1, 'old1'), (2, 'old2');
        CREATE TABLE local_kv (k BIGINT, v VARCHAR);
        INSERT INTO local_kv VALUES (2, 'new2'), (3, 'new3');

        -- MERGE (implicit table alias, explicit alias, target-name collision, qualified source ref)
        CREATE TABLE prod.mg (id BIGINT, v VARCHAR);
        CREATE TABLE mg      (id BIGINT, v VARCHAR);
        INSERT INTO prod.mg VALUES (1, 'a'), (2, 'b');
        INSERT INTO mg      VALUES (1, 'a'), (2, 'b');
        CREATE TABLE local_mg (id BIGINT, v VARCHAR);
        INSERT INTO local_mg VALUES (2, 'B2'), (3, 'C3');
        MERGE INTO prod.mg USING local_mg ON prod.mg.id = local_mg.id
            WHEN MATCHED THEN UPDATE SET v = local_mg.v
            WHEN NOT MATCHED THEN INSERT (id, v) VALUES (local_mg.id, local_mg.v);
        MERGE INTO mg USING local_mg ON mg.id = local_mg.id
            WHEN MATCHED THEN UPDATE SET v = local_mg.v
            WHEN NOT MATCHED THEN INSERT (id, v) VALUES (local_mg.id, local_mg.v);

        -- Target-name collision MERGE (`MERGE INTO prod.mg USING mg ...` where local `mg` has same base name)
        MERGE INTO prod.mg USING iceberg.mg ON prod.mg.id = iceberg.mg.id
            WHEN MATCHED AND iceberg.mg.id = 3 THEN UPDATE SET v = 'C3_collided';

        -- INSERT OVERWRITE
        INSERT OVERWRITE prod.pq_t SELECT id, tag FROM pq_t WHERE id <= 3;
        INSERT OVERWRITE pq_t      SELECT id, tag FROM pq_t WHERE id <= 3;

        -- Source reading target itself + local table
        INSERT INTO prod.sales.orders SELECT o.id + 100, l.region, o.total + 1 FROM prod.sales.orders o JOIN local_src l ON o.id = l.id WHERE l.id = 1;
        INSERT INTO sales.orders      SELECT o.id + 100, l.region, o.total + 1 FROM sales.orders o      JOIN local_src l ON o.id = l.id WHERE l.id = 1;
    """, ["--folder", local_dir])
    check("forms setup + upload execution", r.returncode == 0, r.stderr)

    # Compare ON CONFLICT + RETURNING output between prod and local
    r_p = run_cli_stdin(f"""
        ATTACH '{url}' AS prod (TYPE iceblood);
        INSERT INTO prod.kv SELECT * FROM local_kv ON CONFLICT (k) DO UPDATE SET v = excluded.v RETURNING k, v;
    """, ["--folder", local_dir])
    r_l = run_cli_stdin("""
        INSERT INTO kv SELECT * FROM local_kv ON CONFLICT (k) DO UPDATE SET v = excluded.v RETURNING k, v;
    """, ["--folder", local_dir])
    check("ON CONFLICT DO UPDATE RETURNING matches local", r_p.returncode == 0 and sorted(r_p.stdout.splitlines()) == sorted(r_l.stdout.splitlines()), (r_p.stdout, r_l.stdout, r_p.stderr))

    # Compare contents and column types across all target tables
    for tbl in ["sales.orders", "pq_t", "sales.ctas_t", "sales.ctas_empty", "csv_t", "json_t", "rich", "kv"]:
        rc = run_cli_stdin(f"""
            ATTACH '{url}' AS prod (TYPE iceblood);
            SELECT count(*) FROM (SELECT * FROM prod.{tbl} EXCEPT ALL SELECT * FROM {tbl})
            UNION ALL
            SELECT count(*) FROM (SELECT * FROM {tbl} EXCEPT ALL SELECT * FROM prod.{tbl});
        """, ["--folder", local_dir])
        lines = [ln.strip() for ln in rc.stdout.splitlines() if ln.strip() and not ln.startswith("count")]
        check(f"contents parity for {tbl}", rc.returncode == 0 and lines == ["0", "0"], (rc.stdout, rc.stderr))
        rd = run_cli_stdin(f"""
            ATTACH '{url}' AS prod (TYPE iceblood);
            SELECT column_name, column_type FROM (DESCRIBE prod.{tbl}) EXCEPT ALL SELECT column_name, column_type FROM (DESCRIBE {tbl});
        """, ["--folder", local_dir])
        dlines = [ln.strip() for ln in rd.stdout.splitlines() if ln.strip() and not ln.startswith("column_name")]
        check(f"schema parity for {tbl}", rd.returncode == 0 and len(dlines) == 0, (rd.stdout, rd.stderr))

    # Verify MERGE collision updated id=3 to C3_collided
    rm = run_cli(f"ATTACH '{url}' AS prod (TYPE iceblood); SELECT id, v FROM prod.mg ORDER BY id;")
    check("MERGE + target-name collision result", rm.returncode == 0 and "1,a" in rm.stdout and "2,B2" in rm.stdout and "3,C3_collided" in rm.stdout, (rm.stdout, rm.stderr))


def test_session_features(tmp, srv, local_dir):
    print("== 2. WITH, variables, timezone, macros, VALUES(getvariable()), 0 rows, 1 row", flush=True)
    url = f"http://127.0.0.1:{srv['port']}"
    r = run_cli_stdin(f"""
        ATTACH '{url}' AS prod (TYPE iceblood);
        CREATE TABLE prod.sess (id BIGINT, val BIGINT, tz_hr INT, note VARCHAR);
        CREATE TABLE prod.one_row (a INT);
        CREATE MACRO triple(x) AS x * 3;
        SET VARIABLE tag = 'hello_var';
        SET VARIABLE num = 7;
        SET timezone = 'America/New_York';

        -- WITH + macro + variable + timezone
        WITH cte AS (SELECT i AS id FROM range(1, 4) t(i))
        INSERT INTO prod.sess
        SELECT id, triple(id) + getvariable('num'), extract('hour' FROM TIMESTAMPTZ '2025-01-15 17:00:00+00')::INT, getvariable('tag')
        FROM cte;

        -- VALUES with getvariable()
        INSERT INTO prod.sess VALUES (10, getvariable('num'), 1, getvariable('tag'));

        -- 0 rows INSERT and 0 rows CTAS
        INSERT INTO prod.sess SELECT id, val, tz_hr, note FROM prod.sess WHERE false;
        CREATE TABLE prod.zero_ctas AS SELECT 1::BIGINT AS a, 'x'::VARCHAR AS b WHERE false;

        -- 1 row INSERT
        INSERT INTO prod.one_row VALUES (getvariable('num')::INT);
    """, ["--folder", local_dir])
    check("session features (WITH/macro/var/tz/0-row/1-row)", r.returncode == 0, r.stderr)

    rq = run_cli(f"ATTACH '{url}' AS prod (TYPE iceblood); SELECT id, val, tz_hr, note FROM prod.sess ORDER BY id;")
    # 17:00 UTC in America/New_York (EST = UTC-5) is hour 12!
    expected = ["1,10,12,hello_var", "2,13,12,hello_var", "3,16,12,hello_var", "10,7,1,hello_var"]
    got = [ln.strip() for ln in rq.stdout.splitlines() if ln.strip() and not ln.startswith("id,")]
    check("session upload rows & timezone value exact", got == expected, (got, expected))

    rz = run_cli(f"ATTACH '{url}' AS prod (TYPE iceblood); SELECT count(*) FROM prod.zero_ctas; SELECT column_name, column_type FROM (DESCRIBE prod.zero_ctas);")
    check("0-row CTAS created empty table with right types", rz.returncode == 0 and "0\n" in rz.stdout and "a,BIGINT" in rz.stdout and "b,VARCHAR" in rz.stdout, (rz.stdout, rz.stderr))


def test_every_type_and_scale(tmp, srv, local_dir):
    print("== 3. Every type top-level & nested, NULLs, 1M rows, >16 MB batch split, >16 MB single row error", flush=True)
    url = f"http://127.0.0.1:{srv['port']}"
    r = run_cli_stdin(f"""
        ATTACH '{url}' AS prod (TYPE iceblood);
        CREATE TYPE mood AS ENUM ('ok', 'sad', 'great');

        CREATE TABLE local_types AS
        SELECT
            true AS c_bool,
            1::TINYINT AS c_i8,
            2::SMALLINT AS c_i16,
            3::INTEGER AS c_i32,
            4::BIGINT AS c_i64,
            5::UTINYINT AS c_u8,
            6::USMALLINT AS c_u16,
            7::UINTEGER AS c_u32,
            8::UBIGINT AS c_u64,
            99999999999999999999999999999999999999::HUGEINT AS c_h,
            340282366920938463463374607431768211455::UHUGEINT AS c_uh,
            123456789012345678901234567890123456789012::BIGNUM AS c_bn,
            1.5::FLOAT AS c_f32,
            2.25::DOUBLE AS c_f64,
            12345.678::DECIMAL(18, 3) AS c_dec,
            'hello'::VARCHAR AS c_str,
            '\\xDE\\xAD'::BLOB AS c_blob,
            DATE '2025-05-01' AS c_date,
            TIME '12:34:56.789012' AS c_time,
            TIMETZ '12:34:56+02:00' AS c_timetz,
            TIME_NS '12:34:56.123456789' AS c_timens,
            TIMESTAMP '2025-05-01 12:34:56.123456' AS c_ts,
            TIMESTAMPTZ '2025-05-01 12:34:56.123456+00' AS c_tstz,
            TIMESTAMP_S '2025-05-01 12:34:56' AS c_tss,
            TIMESTAMP_MS '2025-05-01 12:34:56.123' AS c_tsms,
            TIMESTAMP_NS '2025-05-01 12:34:56.123456789' AS c_tsns,
            INTERVAL '1 year 2 days 3 hours' AS c_iv,
            UUID '12345678-1234-5678-1234-567812345678' AS c_uuid,
            '{{"a":1}}'::JSON AS c_json,
            '10110'::BIT AS c_bit,
            'great'::mood AS c_enum,
            {{'k': 42}}::VARIANT AS c_var,
            union_value(a := 99)::UNION(a INTEGER, b VARCHAR) AS c_uni,
            ST_GeomFromText('POINT(1 2)') AS c_geom,
            [1, 2, 3]::INTEGER[3] AS c_arr,
            [[1, 2], [3, 4]]::INTEGER[2][2] AS c_arr2d,
            [10, NULL, 30] AS c_list,
            {{'x': 1, 'y': 'two'}} AS c_struct,
            MAP {{'k1': 10, 'k2': 20}} AS c_map,
            [{{'arr': [1, 2]::INTEGER[2], 'u': union_value(b := 'hi')::UNION(a INTEGER, b VARCHAR)}}] AS c_nested
        UNION ALL
        SELECT
            NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL,
            NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL,
            NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL,
            NULL, NULL, NULL, NULL;

        CREATE TABLE prod.all_types AS SELECT * FROM local_types;
    """, ["--folder", local_dir])
    check("all types CTAS upload succeeded", r.returncode == 0, r.stderr)

    # Verify column types on server preserved ENUM, TIMETZ, TIME_NS, UHUGEINT, BIGNUM, VARIANT, UNION, GEOMETRY, INTEGER[3], INTEGER[2][2]
    rd = run_cli_stdin(f"""
        ATTACH '{url}' AS prod (TYPE iceblood);
        SELECT column_name, column_type FROM (DESCRIBE prod.all_types);
    """, ["--folder", local_dir])
    dtypes = {}
    for ln in rd.stdout.splitlines():
        if "," in ln and not ln.startswith("column_name,"):
            k, v = ln.split(",", 1)
            dtypes[k.strip()] = v.strip().strip('"')
    want_types = {
        "c_uh": "UHUGEINT",
        "c_bn": "BIGNUM",
        "c_timetz": "TIME WITH TIME ZONE",
        "c_timens": "TIME_NS",
        "c_enum": "ENUM('ok', 'sad', 'great')",
        "c_var": "VARIANT",
        "c_arr": "INTEGER[3]",
        "c_arr2d": "INTEGER[2][2]",
    }
    for col, wt in want_types.items():
        got = dtypes.get(col, "")
        check(f"type preserved for {col} ({wt})", got.upper() == wt.upper(), (col, got, wt))
    check("GEOMETRY type preserved", dtypes.get("c_geom", "").upper().startswith("GEOMETRY"), dtypes.get("c_geom"))
    check("UNION type preserved", "UNION" in dtypes.get("c_uni", "").upper(), dtypes.get("c_uni"))
    check("nested union preserved", "UNION" in dtypes.get("c_nested", "").upper(), dtypes.get("c_nested"))
    rd_diff = run_cli_stdin(f"""
        ATTACH '{url}' AS prod (TYPE iceblood);
        SELECT column_name, column_type FROM (DESCRIBE prod.all_types) EXCEPT ALL SELECT column_name, column_type FROM (DESCRIBE local_types);
    """, ["--folder", local_dir])
    diff_lines = [ln.strip() for ln in rd_diff.stdout.splitlines() if ln.strip() and not ln.startswith("column_name")]
    check("all_types schema matches local_types exactly", rd_diff.returncode == 0 and len(diff_lines) == 0, (diff_lines, rd_diff.stderr))

    # Verify exact row parity (including NULL row)
    rc = run_cli_stdin(f"""
        ATTACH '{url}' AS prod (TYPE iceblood);
        SELECT count(*) FROM prod.all_types;
        SELECT count(*) FROM prod.all_types WHERE c_bool IS NULL AND c_enum IS NULL AND c_arr IS NULL;
        SELECT c_uh, c_bn, c_timetz, c_timens, c_enum, c_arr, ST_AsText(c_geom) FROM prod.all_types WHERE c_bool IS NOT NULL;
    """, ["--folder", local_dir])
    check("all_types values & NULL row intact", rc.returncode == 0 and "2\n" in rc.stdout and "1\n" in rc.stdout and "340282366920938463463374607431768211455" in rc.stdout and "123456789012345678901234567890123456789012" in rc.stdout and "great" in rc.stdout and "POINT (1 2)" in rc.stdout, (rc.stdout, rc.stderr))

    # 1M rows upload (uses local session variable so it routes via Route.Upload, not Remote!)
    t0 = time.monotonic()
    r1m = run_cli_stdin(f"""
        ATTACH '{url}' AS prod (TYPE iceblood);
        SET VARIABLE off1m = 0;
        CREATE TABLE prod.one_m AS SELECT i + getvariable('off1m') AS i, i * 2 AS j FROM range(1000000) t(i);
        SELECT count(*), sum(i), sum(j) FROM prod.one_m;
    """, ["--folder", local_dir])
    dt1m = time.monotonic() - t0
    check(f"1M rows upload ({dt1m:.2f}s)", r1m.returncode == 0 and "1000000,499999500000,999999000000" in r1m.stdout, (r1m.stdout, r1m.stderr))

    # > 16 MB of text in a single batch (30 rows x 700 KB = ~21 MB -> forces batch splitting & multi-part upload)
    rbig = run_cli_stdin(f"""
        ATTACH '{url}' AS prod (TYPE iceblood);
        SET VARIABLE pad = 'A';
        CREATE TABLE prod.big_text AS SELECT i, repeat(getvariable('pad'), 700000) AS payload FROM range(30) t(i);
        SELECT count(*), sum(length(payload)) FROM prod.big_text;
    """, ["--folder", local_dir])
    check(">16 MB text batch splits across parts", rbig.returncode == 0 and "30,21000000" in rbig.stdout, (rbig.stdout, rbig.stderr))

    # Single row > 16 MB fails with clear error
    rover = run_cli_stdin(f"""
        ATTACH '{url}' AS prod (TYPE iceblood);
        SET VARIABLE bigx = 'X';
        CREATE TABLE prod.too_big AS SELECT repeat(getvariable('bigx'), 17000000) AS payload;
    """, ["--folder", local_dir])
    check("single row > 16 MB fails cleanly", rover.returncode != 0 and ("16 MB" in rover.stderr or "exceeds" in rover.stderr or "limit" in rover.stderr), rover.stderr)


def test_transactions(tmp, srv, srv2, temp_dir, local_dir):
    print("== 4. BEGIN: multi-upload, read-your-writes, upload cleanup before COMMIT, ROLLBACK, 2nd written DB refused with 0 reqs", flush=True)
    url1 = f"http://127.0.0.1:{srv['port']}"
    proxy2 = FaultProxy(srv2["port"])
    try:
        url2 = f"http://127.0.0.1:{proxy2.port}"
        r = run_cli_stdin(f"""
            ATTACH '{url1}' AS prod (TYPE iceblood);
            CREATE TABLE prod.tx_t (id BIGINT, src VARCHAR);
            CREATE TABLE local_a (id BIGINT, src VARCHAR);
            INSERT INTO local_a VALUES (1, 'r1'), (2, 'r2');

            BEGIN;
            INSERT INTO prod.tx_t SELECT id, src FROM local_a;
            -- Read-your-writes inside BEGIN (source joins prod.tx_t modified in same tx!)
            INSERT INTO prod.tx_t SELECT p.id + 10, p.src || '_ry' FROM prod.tx_t p JOIN local_a l ON p.id = l.id;
            SELECT count(*) FROM prod.tx_t;
            COMMIT;
        """, ["--folder", local_dir])
        check("BEGIN multi-upload + read-your-writes + COMMIT", r.returncode == 0 and "4\n" in r.stdout, (r.stdout, r.stderr))
        check("no upload files left after COMMIT", wait_no_upload_files(temp_dir) == 0, count_upload_files(temp_dir))

        # Verify ROLLBACK leaves nothing and cleans up upload files
        r_rb = run_cli_stdin(f"""
            ATTACH '{url1}' AS prod (TYPE iceblood);
            BEGIN;
            INSERT INTO prod.tx_t SELECT id + 100, 'rolled' FROM local_a;
            SELECT count(*) FROM prod.tx_t;
            ROLLBACK;
            SELECT count(*) FROM prod.tx_t;
        """, ["--folder", local_dir])
        lines = [ln.strip() for ln in r_rb.stdout.splitlines() if ln.strip().isdigit()]
        check("ROLLBACK reverts upload", r_rb.returncode == 0 and lines[-2:] == ["6", "4"], (r_rb.stdout, r_rb.stderr))
        check("no upload files left after ROLLBACK", wait_no_upload_files(temp_dir) == 0, count_upload_files(temp_dir))

        # A source that reads the same server through a view, which the statement's text doesn't show
        r_v = run_cli_stdin(f"""
            ATTACH '{url1}' AS prod (TYPE iceblood);
            CREATE TABLE prod.tx_v AS SELECT i AS id, md5(i::VARCHAR) AS s FROM range(500000) t(i);
            CREATE TABLE one_row AS SELECT 1 AS k;
            CREATE TEMP VIEW over_prod AS SELECT * FROM prod.tx_v;
            BEGIN;
            CREATE TABLE prod.tx_w AS SELECT v.id, v.s, o.k FROM over_prod v, one_row o;
            COMMIT;
            SELECT count(*), sum(id) FROM prod.tx_w;
        """, ["--folder", local_dir])
        check("BEGIN with a source that reads the server through a view", r_v.returncode == 0 and "500000,124999750000" in r_v.stdout, (r_v.stdout, r_v.stderr))

        # Second written database inside BEGIN refused BEFORE sending anything to server 2
        proxy2.reset()
        r_2db = run_cli_stdin(f"""
            ATTACH '{url1}' AS prod (TYPE iceblood);
            ATTACH '{url2}' AS prod2 (TYPE iceblood);
            BEGIN;
            INSERT INTO prod.tx_t SELECT id + 200, 'first' FROM local_a;
            INSERT INTO prod2.other SELECT id, src FROM local_a;
            COMMIT;
        """, ["--folder", local_dir])
        check("2nd written server refused in BEGIN", r_2db.returncode != 0 and "only one database can be written" in r_2db.stderr, r_2db.stderr)
        check("2nd server got 0 requests on refusal", proxy2.count() == 0, proxy2.requests)

        # Local write then server write in BEGIN refused with 0 requests to server 2
        proxy2.reset()
        r_loc2 = run_cli_stdin(f"""
            ATTACH '{url2}' AS prod2 (TYPE iceblood);
            BEGIN;
            INSERT INTO local_a VALUES (99, 'loc');
            INSERT INTO prod2.other SELECT id, src FROM local_a;
            COMMIT;
        """, ["--folder", local_dir])
        check("local write then server upload refused in BEGIN", r_loc2.returncode != 0 and "only one database can be written" in r_loc2.stderr, r_loc2.stderr)
        check("server got 0 requests after local write in BEGIN", proxy2.count() == 0, proxy2.requests)
    finally:
        proxy2.stop()


def test_refusals_explain_describe(tmp, srv, local_dir):
    print("== 5. Refusals (0 proxy requests), EXPLAIN (0 proxy requests), EXPLAIN ANALYZE, /v1/schema", flush=True)
    proxy = FaultProxy(srv["port"])
    try:
        url = f"http://127.0.0.1:{proxy.port}"
        refusals = [
            ("UPDATE .. FROM local", "UPDATE prod.tx_t SET src = l.src FROM local_a l WHERE prod.tx_t.id = l.id;"),
            ("DELETE .. USING local", "DELETE FROM prod.tx_t USING local_a l WHERE prod.tx_t.id = l.id;"),
            ("local subquery in ON CONFLICT", "INSERT INTO prod.kv SELECT * FROM local_kv ON CONFLICT (k) DO UPDATE SET v = (SELECT max(src) FROM local_a);"),
            ("local macro in RETURNING", "CREATE MACRO m(x) AS x; INSERT INTO prod.tx_t SELECT * FROM local_a RETURNING m(id);"),
            ("getvariable in RETURNING", "SET VARIABLE gv = 1; INSERT INTO prod.tx_t SELECT * FROM local_a RETURNING getvariable('gv');"),
            ("timezone with RETURNING", "SET timezone = 'America/New_York'; INSERT INTO prod.tx_t SELECT * FROM local_a RETURNING id;"),
            ("timezone with MERGE", "SET timezone = 'America/New_York'; MERGE INTO prod.mg USING local_mg ON mg.id = local_mg.id WHEN MATCHED THEN DELETE;"),
            ("DEFAULT in VALUES", "SET VARIABLE gv = 1; INSERT INTO prod.rich VALUES (getvariable('gv'), DEFAULT, 1);"),
            ("missing local source table", "INSERT INTO prod.tx_t SELECT * FROM no_such_local_table;"),
            ("runtime local error (bad cast) before part 0", "INSERT INTO prod.tx_t SELECT CAST('not_a_num' AS BIGINT), 'x' FROM local_a;"),
        ]
        for label, stmt in refusals:
            proxy.reset()
            r = run_cli_stdin(f"ATTACH '{url}' AS prod (TYPE iceblood);\n{stmt}\n", ["--folder", local_dir])
            check(f"refused ({label}) with 0 server requests", r.returncode != 0 and proxy.count() == 0, (r.returncode, proxy.requests, r.stderr))

        # READ_ONLY attach refused with 0 server requests
        proxy.reset()
        r_ro = run_cli_stdin(f"ATTACH '{url}' AS prod (TYPE iceblood, READ_ONLY);\nINSERT INTO prod.tx_t SELECT * FROM local_a;\n", ["--folder", local_dir])
        check("READ_ONLY mount upload refused with 0 requests", r_ro.returncode != 0 and proxy.count() == 0, (r_ro.returncode, proxy.requests, r_ro.stderr))

        # EXPLAIN sends 0 requests and shows Remote Query (prod) + sent SQL + local plan
        proxy.reset()
        r_ex = run_cli_stdin(f"ATTACH '{url}' AS prod (TYPE iceblood);\nEXPLAIN INSERT INTO prod.tx_t SELECT id, src FROM local_a;\n", ["--folder", local_dir], mode="box")
        check("EXPLAIN shows Remote Query (prod) + local plan with 0 requests", r_ex.returncode == 0 and proxy.count() == 0 and "Remote Query (prod)" in r_ex.stdout and "iceblood_upload" in r_ex.stdout and "scan 0" in r_ex.stdout, (proxy.requests, r_ex.stdout, r_ex.stderr))

        # EXPLAIN ANALYZE actually runs the upload
        r_ea = run_cli_stdin(f"""
            ATTACH '{url}' AS prod (TYPE iceblood);
            CREATE TABLE prod.ea_t (id BIGINT, src VARCHAR);
            EXPLAIN ANALYZE INSERT INTO prod.ea_t SELECT id, src FROM local_a;
            SELECT count(*) FROM prod.ea_t;
        """, ["--folder", local_dir])
        check("EXPLAIN ANALYZE runs upload and inserts rows", r_ea.returncode == 0 and "Remote Query (prod)" in r_ea.stdout and "\n2\n" in r_ea.stdout, (r_ea.stdout, r_ea.stderr))
    finally:
        proxy.stop()


def test_access_and_chained_server(tmp, local_dir):
    print("== 6. Access control, chained iceblood serve, /v1/schema describe, token non-leak", flush=True)
    wh_b = os.path.join(tmp, "wh_acc_b")
    os.makedirs(wh_b)
    run_cli_stdin("""
        CREATE TABLE pub (id BIGINT, note VARCHAR);
        CREATE TABLE secret_t (id BIGINT, note VARCHAR);
        INSERT INTO secret_t VALUES (1, 'top_secret_row');
        CREATE TABLE filt_base (id BIGINT, owner VARCHAR, note VARCHAR);
        INSERT INTO filt_base VALUES (1, 'alice', 'a_row'), (2, 'bob', 'b_row');
        CREATE SECURE VIEW v_filt AS SELECT id, note FROM filt_base WHERE owner = iceblood_principal_subject();
    """, ["--folder", wh_b])

    ro_tok = CANARY_TOKENS[1]
    svc_tok = CANARY_TOKENS[2]
    alice_tok = CANARY_TOKENS[3]
    bob_tok = CANARY_TOKENS[4]

    auth_b = os.path.join(tmp, "auth_b.json")
    with open(auth_b, "w") as f:
        json.dump({
            "api_keys": {
                svc_tok: {"subject": "alice", "scopes": ["query:execute", "query:mutate", "transaction:manage"]},
                ro_tok: {"subject": "reader", "scopes": ["query:execute"]},
            },
            "access": [
                {"subject": "alice", "tables": ["iceberg.main.pub", "iceberg.main.filt_base", "iceberg.main.v_filt"], "rights": ["select", "insert"]},
                {"subject": "reader", "tables": ["iceberg.main.pub", "iceberg.main.filt_base", "iceberg.main.v_filt"], "rights": ["select"]},
            ],
        }, f)
    srv_b = start_server(["--no-init", "--folder", wh_b, "--allow-writes", "--auth-config", auth_b], token=svc_tok, name="acc_b")
    url_b = f"http://127.0.0.1:{srv_b['port']}"

    # Read-only token on server cannot upload
    r_ro = run_cli_stdin(f"""
        ATTACH '{url_b}' AS prod (TYPE iceblood, TOKEN '{ro_tok}');
        INSERT INTO prod.pub SELECT id, src FROM local_a;
    """, ["--folder", local_dir])
    check("read-only server token refused on upload", r_ro.returncode != 0 and ro_tok not in r_ro.stderr, r_ro.stderr)

    # Local --read-only refused before touching server
    r_lro = run_cli_stdin(f"""
        ATTACH '{url_b}' AS prod (TYPE iceblood, TOKEN '{svc_tok}');
        INSERT INTO prod.pub SELECT id, src FROM local_a;
    """, ["--folder", local_dir, "--read-only"])
    check("local --read-only refused on upload", r_lro.returncode != 0, r_lro.stderr)

    # Chained server A attaches B + local folder with its own access rules and --allow-writes
    wh_a = os.path.join(tmp, "wh_acc_a")
    os.makedirs(wh_a)
    run_cli_stdin("""
        CREATE TABLE loc_items (id BIGINT, owner VARCHAR, note VARCHAR);
        INSERT INTO loc_items VALUES (10, 'alice', 'from_alice'), (20, 'bob', 'from_bob');
        CREATE SECURE VIEW v_loc AS SELECT id, note FROM loc_items WHERE owner = iceblood_principal_subject();
        CREATE TABLE loc_forbidden (id BIGINT, note VARCHAR);
        INSERT INTO loc_forbidden VALUES (99, 'nope');
    """, ["--folder", wh_a])

    init_a = os.path.join(tmp, "init_a.sql")
    with open(init_a, "w") as f:
        f.write(
            f"CREATE SECRET s_b (TYPE iceblood, TOKEN '{svc_tok}', SCOPE '{url_b}');\n"
            f"ATTACH '{url_b}' AS upstream (TYPE iceblood, SECRET s_b);\n"
        )
    auth_a = os.path.join(tmp, "auth_a.json")
    with open(auth_a, "w") as f:
        json.dump({
            "api_keys": {
                alice_tok: {"subject": "alice", "scopes": ["query:execute", "query:mutate", "transaction:manage"]},
                bob_tok: {"subject": "bob", "scopes": ["query:execute"]},
            },
            "access": [
                {"subject": "alice", "tables": ["iceberg.main.loc_items", "iceberg.main.v_loc", "upstream.main.pub", "upstream.main.v_filt"], "rights": ["select", "insert"]},
                {"subject": "bob", "tables": ["iceberg.main.loc_items", "iceberg.main.v_loc", "upstream.main.pub"], "rights": ["select"]},
            ],
        }, f)
    srv_a = start_server(["--init", init_a, "--folder", wh_a, "--allow-writes", "--auth-config", auth_a], token=alice_tok, name="acc_a")

    # /v1/schema on chained server A describes INSERT and INSERT RETURNING without running/uploading!
    st1, _, b1 = http_req(srv_a["port"], "POST", "/v1/schema", b"INSERT INTO upstream.pub SELECT id, note FROM v_loc", token=alice_tok, headers={"Content-Type": "text/plain"})
    st2, _, b2 = http_req(srv_a["port"], "POST", "/v1/schema", b"INSERT INTO upstream.pub SELECT id, note FROM v_loc RETURNING id, note", token=alice_tok, headers={"Content-Type": "text/plain"})
    r_cnt0 = run_cli(f"ATTACH '{url_b}' AS prod (TYPE iceblood, TOKEN '{svc_tok}'); SELECT count(*) FROM prod.pub;")
    check("/v1/schema describes upload + RETURNING without uploading", st1 == 200 and st2 == 200 and "\n0\n" in r_cnt0.stdout, (st1, b1[:200], st2, b2[:200], r_cnt0.stdout))

    # Alice uploads through local row-filtered view v_loc + remote row-filtered view upstream.v_filt into upstream.pub -> only alice's rows arrive!
    st_ok, _, b_ok = http_req(srv_a["port"], "POST", "/v1/query", b"INSERT INTO upstream.pub SELECT id, note FROM v_loc", token=alice_tok, headers={"Content-Type": "text/plain"})
    st_ok2, _, b_ok2 = http_req(srv_a["port"], "POST", "/v1/query", b"INSERT INTO upstream.pub SELECT l.id + r.id, l.note || ':' || r.note FROM v_loc l JOIN upstream.v_filt r ON true", token=alice_tok, headers={"Content-Type": "text/plain"})
    r_cnt1 = run_cli(f"ATTACH '{url_b}' AS prod (TYPE iceblood, TOKEN '{svc_tok}'); SELECT id, note FROM prod.pub ORDER BY id;")
    check("chained serve upload enforces row-filtered views on both sides", st_ok == 200 and st_ok2 == 200 and "10,from_alice" in r_cnt1.stdout and "11,from_alice:a_row" in r_cnt1.stdout and "from_bob" not in r_cnt1.stdout and "b_row" not in r_cnt1.stdout, (st_ok, b_ok[:200], st_ok2, b_ok2[:200], r_cnt1.stdout))

    # Alice cannot read forbidden local table or write forbidden remote table (403 or 404 hidden table)
    st_fl, _, _ = http_req(srv_a["port"], "POST", "/v1/query", b"INSERT INTO upstream.pub SELECT id, note FROM loc_forbidden", token=alice_tok, headers={"Content-Type": "text/plain"})
    st_fr, _, _ = http_req(srv_a["port"], "POST", "/v1/query", b"INSERT INTO upstream.secret_t SELECT id, note FROM v_loc", token=alice_tok, headers={"Content-Type": "text/plain"})
    # Bob has read-only role on server A -> cannot upload to upstream.pub
    st_bro, _, _ = http_req(srv_a["port"], "POST", "/v1/query", b"INSERT INTO upstream.pub SELECT id, note FROM v_loc", token=bob_tok, headers={"Content-Type": "text/plain"})
    check("forbidden local, forbidden remote, and read-only role refused", st_fl in (403, 404) and st_fr in (403, 404) and st_bro == 403, (st_fl, st_fr, st_bro))

    stop_server(srv_a)
    stop_server(srv_b)


def test_faults_limits_cancel_oldserver(tmp, local_dir):
    print("== 7. Cutting proxy (before/inside/after part, 409/503, COMMIT 08007), kill mid-upload, 413/503 limits, cancel, old server", flush=True)
    wh = os.path.join(tmp, "wh_fault")
    tdir = os.path.join(tmp, "tmp_fault")
    os.makedirs(wh)
    os.makedirs(tdir)
    srv = start_server(["--no-init", "--folder", wh, "--allow-writes", "--temp", tdir], name="fault_srv")
    proxy = FaultProxy(srv["port"])
    try:
        purl = f"http://127.0.0.1:{proxy.port}"
        durl = f"http://127.0.0.1:{srv['port']}"
        run_cli(f"ATTACH '{durl}' AS prod (TYPE iceblood); CREATE TABLE prod.fp (id BIGINT, txt VARCHAR);")

        for mode_name, base_id in [
            ("cut_before_part0", 100),
            ("cut_inside_part0", 200),
            ("cut_after_part0", 300),
            ("inject_409_503", 400),
        ]:
            proxy.reset(mode=mode_name)
            r = run_cli_stdin(f"""
                ATTACH '{purl}' AS prod (TYPE iceblood);
                SET VARIABLE base_id = {base_id};
                INSERT INTO prod.fp SELECT i + getvariable('base_id'), 'v_' || i::VARCHAR FROM range(50) t(i);
            """, ["--folder", local_dir])
            rc = run_cli(f"ATTACH '{durl}' AS prod (TYPE iceblood); SELECT count(*) FROM prod.fp WHERE id >= {base_id} AND id < {base_id + 50};")
            check(f"cutting proxy ({mode_name}) retries cleanly with exact rows", r.returncode == 0 and proxy.saw_upload() and "\n50\n" in rc.stdout, (proxy.requests, r.stderr, rc.stdout))

        # Cut on COMMIT -> client gets 08007 (unknown outcome) and rows appear ONCE (never twice!)
        unknown = "may or may not have been changed"
        for n, mode_name in enumerate(["cut_commit", "cut_commit 409 55006", "cut_commit 503 55006", "cut_commit 401 28000", "cut_commit 403 42501", "cut_commit 429 53300"]):
            for begin, end in (("", ""), ("BEGIN;", "COMMIT;")):
                base_id = 900 + 100 * n + (50 if begin else 0)
                proxy.reset(mode=mode_name)
                r_cm = run_cli_stdin(f"""
                    ATTACH '{purl}' AS prod (TYPE iceblood);
                    SET VARIABLE base_cm = {base_id};
                    {begin}
                    INSERT INTO prod.fp SELECT i + getvariable('base_cm'), 'once' FROM range(20) t(i);
                    {end}
                """, ["--folder", local_dir])
                rc_cm = run_cli(f"ATTACH '{durl}' AS prod (TYPE iceblood); SELECT count(*) FROM prod.fp WHERE id >= {base_id} AND id < {base_id + 20};")
                check(f"{mode_name} {begin} reports unknown outcome and never duplicates rows", r_cm.returncode != 0 and proxy.saw_upload() and unknown in r_cm.stderr and "\n20\n" in rc_cm.stdout, (proxy.requests, r_cm.stderr, rc_cm.stdout))

        # A source that gives no row for 24 s: the open transaction gets a statement meanwhile, or it could be evicted as idle.
        run_cli(f"ATTACH '{durl}' AS prod (TYPE iceblood); CREATE TABLE prod.slow AS SELECT i AS id FROM range(1, 4) t(i); CREATE TABLE prod.ka (kind VARCHAR, id BIGINT);")
        source, slow_runs = FaultProxy(srv["port"]), []
        source.reset(mode="stall")
        for kind, where in (("other server", ""), ("same server too", "WHERE id NOT IN (SELECT id FROM prod.ka WHERE kind = 'same server too')")):
            target = FaultProxy(srv["port"])
            p_slow = subprocess.Popen([BIN, "--no-init"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            p_slow.stdin.write(f"""
                ATTACH '{target.url()}' AS prod (TYPE iceblood);
                ATTACH '{source.url()}' AS source (TYPE iceblood, READ_ONLY);
                BEGIN;
                INSERT INTO prod.ka VALUES ('{kind}', 0);
                INSERT INTO prod.ka SELECT '{kind}', id FROM source.slow {where};
                COMMIT;
            """)
            p_slow.stdin.close()
            p_slow.stdin = None
            slow_runs.append((kind, target, p_slow))
        for kind, target, p_slow in slow_runs:
            _, err = p_slow.communicate(timeout=120)
            rows = run_cli(f"ATTACH '{durl}' AS prod (TYPE iceblood); SELECT sum(id + 1) FROM prod.ka WHERE kind = '{kind}';").stdout
            first_part = next((i for i, (_, path, _) in enumerate(target.requests) if "/v1/upload/" in path), 0)
            check(f"a transaction is kept alive before the first part ({kind})", p_slow.returncode == 0 and ("POST", "/v1/query", len("SELECT 1")) in target.requests[:first_part] and "\n10\n" in rows, (target.requests, err, rows))
            target.stop()
        source.stop()

        # A write that commits by itself
        proxy.reset(mode="cut_write")
        r_cw = run_cli_stdin(f"ATTACH '{purl}' AS prod (TYPE iceblood);\nINSERT INTO prod.fp VALUES (5000, 'once');\n", ["--folder", local_dir])
        rc_cw = run_cli(f"ATTACH '{durl}' AS prod (TYPE iceblood); SELECT count(*) FROM prod.fp WHERE id = 5000;")
        check("cut on a write without a transaction reports unknown outcome", r_cw.returncode != 0 and unknown in r_cw.stderr and "\n1\n" in rc_cw.stdout, (proxy.requests, r_cw.stderr, rc_cw.stdout))
        check("no upload files left after cutting proxy tests", wait_no_upload_files(tdir) == 0, count_upload_files(tdir))

        # Kill server mid-upload (multi-part upload > 16 MB so batch splits and part 1 triggers SIGKILL).
        # Restart server on a fresh port (same --folder and --temp) and point proxy to it so retry gets
        # 404 25P01 (lost transaction) immediately and orphaned part files are cleaned up on startup.
        restarted = []
        def kill_and_restart():
            stop_server(srv, kill=True)
            new_srv = start_server(["--no-init", "--folder", wh, "--allow-writes", "--temp", tdir], name="fault_srv_re")
            restarted.append(new_srv)
            proxy.target_port = new_srv["port"]
        proxy.reset(mode="kill_on_part1", kill_cb=kill_and_restart)
        r_kill = run_cli_stdin(f"""
            ATTACH '{purl}' AS prod (TYPE iceblood);
            SET VARIABLE zch = 'Z';
            INSERT INTO prod.fp SELECT i, repeat(getvariable('zch'), 500000) FROM range(40) t(i);
        """, ["--folder", local_dir], timeout=30)
        check("killed server mid-upload fails cleanly", r_kill.returncode != 0 and proxy.saw_upload() and proxy.fault_fired >= 1, (proxy.requests, proxy.fault_fired, r_kill.stderr))
        if not restarted:
            restarted.append(start_server(["--no-init", "--folder", wh, "--allow-writes", "--temp", tdir], name="fault_srv_re"))
        check("restarted server clears orphaned upload files", wait_no_upload_files(tdir) == 0, count_upload_files(tdir))
        stop_server(restarted[0])
    finally:
        proxy.stop()

    # Upload limits: --max-upload-bytes (413 54000) and --max-uploads-total (503 53100)
    wh_lim = os.path.join(tmp, "wh_lim")
    tdir_lim = os.path.join(tmp, "tmp_lim")
    os.makedirs(wh_lim)
    os.makedirs(tdir_lim)
    srv_lim = start_server(["--no-init", "--folder", wh_lim, "--allow-writes", "--temp", tdir_lim, "--max-upload-bytes", "65536", "--max-uploads-total", "65536"], name="lim_srv")
    lurl = f"http://127.0.0.1:{srv_lim['port']}"
    run_cli(f"ATTACH '{lurl}' AS prod (TYPE iceblood); CREATE TABLE prod.t (s VARCHAR);")
    r413 = run_cli_stdin(f"""
        ATTACH '{lurl}' AS prod (TYPE iceblood);
        SET VARIABLE qch = 'Q';
        INSERT INTO prod.t SELECT repeat(getvariable('qch'), 100000) FROM range(2);
    """, ["--folder", local_dir])
    check("413 54000 names --max-upload-bytes", r413.returncode != 0 and "--max-upload-bytes" in r413.stderr, r413.stderr)
    check("no upload files left after 413", wait_no_upload_files(tdir_lim) == 0, count_upload_files(tdir_lim))
    stop_server(srv_lim)

    # --max-uploads-total < --max-upload-bytes -> 503 53100 naming --max-uploads-total
    wh_tot = os.path.join(tmp, "wh_tot")
    tdir_tot = os.path.join(tmp, "tmp_tot")
    os.makedirs(wh_tot)
    os.makedirs(tdir_tot)
    srv_tot = start_server(["--no-init", "--folder", wh_tot, "--allow-writes", "--temp", tdir_tot, "--max-upload-bytes", "1048576", "--max-uploads-total", "32768"], name="tot_srv")
    turl = f"http://127.0.0.1:{srv_tot['port']}"
    run_cli(f"ATTACH '{turl}' AS prod (TYPE iceblood); CREATE TABLE prod.t (s VARCHAR);")
    r503 = run_cli_stdin(f"""
        ATTACH '{turl}' AS prod (TYPE iceblood);
        SET VARIABLE rch = 'R';
        INSERT INTO prod.t SELECT repeat(getvariable('rch'), 80000) FROM range(2);
    """, ["--folder", local_dir])
    check("503 53100 names --max-uploads-total", r503.returncode != 0 and "--max-uploads-total" in r503.stderr, r503.stderr)
    check("no upload files left after 503", wait_no_upload_files(tdir_tot) == 0, count_upload_files(tdir_tot))
    stop_server(srv_tot)

    # SIGINT cancellation during heavy local upload stops promptly (~100 ms + 1 RTT) and rolls back
    wh_can = os.path.join(tmp, "wh_can")
    tdir_can = os.path.join(tmp, "tmp_can")
    os.makedirs(wh_can)
    os.makedirs(tdir_can)
    srv_can = start_server(["--no-init", "--folder", wh_can, "--allow-writes", "--temp", tdir_can], name="can_srv")
    curl = f"http://127.0.0.1:{srv_can['port']}"
    run_cli(f"ATTACH '{curl}' AS prod (TYPE iceblood); CREATE TABLE prod.t (s VARCHAR);")
    p_can = subprocess.Popen(
        [BIN, "--no-init", "--folder", local_dir,
         f"ATTACH '{curl}' AS prod (TYPE iceblood); SET VARIABLE salt = 's'; INSERT INTO prod.t SELECT sha256(getvariable('salt') || i::VARCHAR) FROM range(50000000) t(i);"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    time.sleep(0.35)
    t_sig = time.monotonic()
    p_can.send_signal(signal.SIGINT)
    out_c, err_c = p_can.communicate(timeout=10)
    dt_sig_ms = (time.monotonic() - t_sig) * 1000.0
    rc_can = run_cli(f"ATTACH '{curl}' AS prod (TYPE iceblood); SELECT count(*) FROM prod.t;")
    check(f"SIGINT cancels upload promptly ({dt_sig_ms:.0f} ms) with 0 rows", p_can.returncode != 0 and dt_sig_ms < 1000.0 and "\n0\n" in rc_can.stdout, (dt_sig_ms, p_can.returncode, err_c, rc_can.stdout))
    check("no upload files left after SIGINT cancel", wait_no_upload_files(tdir_can) == 0, count_upload_files(tdir_can))

    # The same for a script on stdin, once parts are on the server
    p_in = subprocess.Popen([BIN, "--no-init", "--folder", local_dir], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    p_in.stdin.write(f"ATTACH '{curl}' AS prod (TYPE iceblood); SET VARIABLE salt = 's'; INSERT INTO prod.t SELECT sha256(getvariable('salt') || i::VARCHAR) FROM range(50000000) t(i); SELECT 'not reached';")
    p_in.stdin.close()
    p_in.stdin = None
    deadline = time.monotonic() + 20
    while count_upload_files(tdir_can) < 2 and time.monotonic() < deadline:
        time.sleep(0.02)
    held = count_upload_files(tdir_can)
    p_in.send_signal(signal.SIGINT)
    out_i, err_i = p_in.communicate(timeout=10)
    check("SIGINT ends a script by the signal, and says so once", held >= 2 and p_in.returncode == -signal.SIGINT and err_i.count("interrupted") == 1 and "not reached" not in out_i, (held, p_in.returncode, out_i, err_i))
    check("no upload files left after SIGINT in a script", wait_no_upload_files(tdir_can) == 0, count_upload_files(tdir_can))

    # --query-timeout 1 cancellation via chained iceblood serve stops promptly with 499/57014 and 0 rows
    init_qt = os.path.join(tmp, "init_qt.sql")
    with open(init_qt, "w") as f:
        f.write(f"ATTACH '{curl}' AS upstream (TYPE iceblood);\n")
    srv_qt = start_server(["--init", init_qt, "--folder", local_dir, "--allow-writes", "--trials", "0", "--query-timeout", "1"], name="qt_srv")
    t_qt = time.monotonic()
    st_qt, _, b_qt = http_req(
        srv_qt["port"], "POST", "/v1/query",
        b"INSERT INTO upstream.t SELECT sha256(a.src || i::VARCHAR) FROM local_a a, range(50000000) t(i)",
        headers={"Content-Type": "text/plain"}, timeout=15,
    )
    dt_qt = time.monotonic() - t_qt
    rc_qt = run_cli(f"ATTACH '{curl}' AS prod (TYPE iceblood); SELECT count(*) FROM prod.t;")
    check(f"--query-timeout 1 cancels upload promptly ({dt_qt:.2f}s) with 0 rows", st_qt == 499 and b"57014" in b_qt and dt_qt < 4.0 and "\n0\n" in rc_qt.stdout, (st_qt, dt_qt, b_qt[:300], rc_qt.stdout))
    check("no upload files left after --query-timeout cancel", wait_no_upload_files(tdir_can) == 0, count_upload_files(tdir_can))
    stop_server(srv_qt)
    stop_server(srv_can)

    # Stand-in older server without `features` in /v1/server
    old = OldServerStandIn()
    try:
        r_old = run_cli_stdin(f"""
            ATTACH 'http://127.0.0.1:{old.port}' AS old (TYPE iceblood);
            INSERT INTO old.t SELECT id, src FROM local_a;
        """, ["--folder", local_dir])
        no_tx_or_up = all(p not in ("/v1/transaction",) and not p.startswith("/v1/upload") for _, p in old.paths)
        check("old server without features refused with clear message and no tx/upload", r_old.returncode != 0 and "--allow-writes" in r_old.stderr and no_tx_or_up, (r_old.stderr, old.paths))
    finally:
        old.stop()


def main():
    t_start = time.monotonic()
    tmp = tempfile.mkdtemp(prefix="iceblood-attach-writes-")
    try:
        wh1 = os.path.join(tmp, "wh1")
        tdir1 = os.path.join(tmp, "tmp1")
        wh2 = os.path.join(tmp, "wh2")
        tdir2 = os.path.join(tmp, "tmp2")
        local_dir = os.path.join(tmp, "local")
        for d in (wh1, tdir1, wh2, tdir2, local_dir):
            os.makedirs(d)

        srv1 = start_server(["--no-init", "--folder", wh1, "--allow-writes", "--temp", tdir1], name="srv1")
        srv2 = start_server(["--no-init", "--folder", wh2, "--allow-writes", "--temp", tdir2], name="srv2")

        test_forms_and_local_parity(tmp, srv1, local_dir)
        test_session_features(tmp, srv1, local_dir)
        test_every_type_and_scale(tmp, srv1, local_dir)
        test_transactions(tmp, srv1, srv2, tdir1, local_dir)
        test_refusals_explain_describe(tmp, srv1, local_dir)
        test_access_and_chained_server(tmp, local_dir)
        test_faults_limits_cancel_oldserver(tmp, local_dir)

        stop_server(srv1)
        stop_server(srv2)

        # Verify no canary token leaked anywhere
        leaked = []
        for tag, text in CAPTURED_OUTPUTS:
            for tok in CANARY_TOKENS:
                if tok in text:
                    leaked.append((tag, tok))
        check("no canary token leaked in any output or log", len(leaked) == 0, leaked)

        elapsed = time.monotonic() - t_start
        print(f"done in {elapsed:.1f}s, {FAILED} failed", flush=True)
        sys.exit(1 if FAILED else 0)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
