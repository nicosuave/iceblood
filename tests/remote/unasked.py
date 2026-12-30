#!/usr/bin/env python3
"""Repeated queries over remote stores without redundant metadata validation requests.

usage: unasked.py ICEBLOOD S3SIM

Runs against s3sim at 50 ms latency, counting requests via /_sim/stats:
1. UUID metadata name (5 repeats): 0 requests after first; v1.metadata.json: 1 request each.
2. v1.metadata.json replaced between statements: new rows by default; old or new (never mix/error) under NO_VALIDATION.
3. NO_VALIDATION: 0 requests for v1.metadata.json and single read_parquet; glob, --folder, and REST catalog still see commits.
4. Secret replaced by a refused credential or dropped: next statement asks and fails (SigV4-checking proxy).
5. (5-minute TTL is covered by injected SimClock unit test in pkg/objstore/validate_tests.blood.)
6. DROP and CREATE OR REPLACE in the same session, then query again.
7. Uncached data file deleted from store: error naming it, no hang, no partial result.
8. iceblood serve with 8 concurrent clients: rules 1-3, and an unauthorized user is still refused.
"""
import concurrent.futures
import gzip
import hashlib
import hmac
import http.client
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import pyarrow.ipc as ipc
from pyarrow.lib import ArrowException

BIN = os.path.abspath(sys.argv[1])
S3SIM = os.path.abspath(sys.argv[2])
HERE = os.path.dirname(os.path.abspath(__file__))
LATENCY_US = 50_000
NO_PROXY = urllib.request.build_opener(urllib.request.ProxyHandler({}))

bad = 0


def check(what, got, want):
    global bad
    ok = got == want
    if not ok:
        bad += 1
    print(f"{'ok  ' if ok else 'FAIL'} {what}: {got}" + ("" if ok else f" (want {want})"), flush=True)


def check_true(what, cond, detail=""):
    global bad
    if not cond:
        bad += 1
    print(f"{'ok  ' if cond else 'FAIL'} {what}" + (f": {detail}" if detail else ""), flush=True)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_port(port, timeout=20.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            socket.create_connection(("127.0.0.1", port), timeout=1).close()
            return
        except OSError:
            time.sleep(0.05)
    raise SystemExit(f"nothing listening on 127.0.0.1:{port}")


def sim_stats(port):
    return json.loads(NO_PROXY.open(f"http://127.0.0.1:{port}/_sim/stats", timeout=10).read())


def sim_reset(port):
    NO_PROXY.open(urllib.request.Request(f"http://127.0.0.1:{port}/_sim/reset", data=b"", method="POST"), timeout=10).read()


def sim_reads(stats):
    return stats["gets"] + stats["heads"] + stats["lists"]


def settled(sim_port, wave):
    """Runs `wave` until it sends no request, at most 20 times: which process of the fleet gets a query is chance, so one can still
    be cold after any number of waves. Returns the last wave's answers and requests."""
    for _ in range(20):
        sim_reset(sim_port)
        got = wave()
        reads = sim_reads(sim_stats(sim_port))
        if reads == 0:
            break
    return got, reads


def _read_exact(stream, n):
    buf = bytearray()
    while len(buf) < n:
        chunk = stream.read(n - len(buf))
        if not chunk:
            raise EOFError(f"pipe closed after {len(buf)}/{n} bytes")
        buf.extend(chunk)
    return bytes(buf)


class PipeSession:
    """Stateful single-process session via `iceblood pipe`."""

    def __init__(self, args, env):
        self.proc = subprocess.Popen(
            [BIN, "pipe", "--no-init", *args],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
        )
        self.req_id = 0
        hello = json.loads(self._read_frame())
        if "error" in hello:
            raise RuntimeError(f"pipe startup failed: {hello['error']}")

    def _read_frame(self):
        hdr = _read_exact(self.proc.stdout, 8)
        n = struct.unpack("<Q", hdr)[0]
        return _read_exact(self.proc.stdout, n) if n else b""

    def _write_frame(self, data):
        self.proc.stdin.write(struct.pack("<Q", len(data)))
        if data:
            self.proc.stdin.write(data)

    def run(self, sql):
        """Runs `sql` and returns `(rows, error_msg)`. `rows` is a list of tuples when no error."""
        self.req_id += 1
        req = json.dumps({"id": self.req_id, "sql": sql, "stop": 0}).encode("utf-8")
        self._write_frame(req)
        self._write_frame(b"")
        self.proc.stdin.flush()

        head = json.loads(self._read_frame())
        if "error" in head:
            return None, head["error"].get("message", str(head["error"]))
        if "types" not in head:
            return [], None

        frames = []
        while True:
            f = self._read_frame()
            if not f:
                break
            frames.append(f)
        tail = json.loads(self._read_frame())
        if "error" in tail:
            return None, tail["error"].get("message", str(tail["error"]))
        if not frames:
            return [], None
        stream_bytes = b"".join(frames) + struct.pack("<I", 0)
        tbl = ipc.open_stream(stream_bytes).read_all()
        cols = [tbl.column(i).to_pylist() for i in range(tbl.num_columns)]
        rows = list(zip(*cols)) if cols else []
        return rows, None

    def must(self, sql):
        rows, err = self.run(sql)
        if err is not None:
            raise RuntimeError(f"SQL failed: {sql}\n  error: {err}")
        return rows

    def close(self):
        try:
            if self.proc.stdin:
                self.proc.stdin.close()
            self.proc.wait(timeout=10)
        except Exception:
            self.proc.kill()
            self.proc.wait()


def verify_sigv4(method, path_with_query, headers, body, expected_key, expected_secret):
    """Validates AWS SigV4 Authorization header against expected_key/expected_secret."""
    auth = headers.get("Authorization", "")
    if not auth.startswith("AWS4-HMAC-SHA256 "):
        return False
    m_cred = re.search(r"Credential=([^/]+)/(\d{8})/([^/]+)/([^/]+)/aws4_request", auth)
    m_signed = re.search(r"SignedHeaders=([^,\s]+)", auth)
    m_sig = re.search(r"Signature=([0-9a-f]{64})", auth)
    if not (m_cred and m_signed and m_sig):
        return False
    key_id, date_stamp, region, service = m_cred.groups()
    if key_id != expected_key:
        return False
    signed_headers = m_signed.group(1).split(";")
    parsed = urllib.parse.urlsplit(path_with_query)
    canon_uri = parsed.path or "/"
    q_pairs = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
    q_pairs.sort()
    canon_qs = "&".join(
        f"{urllib.parse.quote(k, safe='-_.~')}={urllib.parse.quote(v, safe='-_.~')}" for k, v in q_pairs
    )
    lower_hdrs = {k.lower(): v.strip() for k, v in headers.items()}
    canon_hdrs = "".join(f"{h}:{re.sub(r' +', ' ', lower_hdrs.get(h, ''))}\n" for h in signed_headers)
    payload_hash = lower_hdrs.get("x-amz-content-sha256") or hashlib.sha256(body).hexdigest()
    canon_req = f"{method}\n{canon_uri}\n{canon_qs}\n{canon_hdrs}\n{';'.join(signed_headers)}\n{payload_hash}"
    amz_date = lower_hdrs.get("x-amz-date", "")
    scope = f"{date_stamp}/{region}/{service}/aws4_request"
    string_to_sign = f"AWS4-HMAC-SHA256\n{amz_date}\n{scope}\n{hashlib.sha256(canon_req.encode()).hexdigest()}"

    def sign(k, msg):
        return hmac.new(k, msg.encode("utf-8"), hashlib.sha256).digest()

    k_date = sign(("AWS4" + expected_secret).encode("utf-8"), date_stamp)
    k_region = sign(k_date, region)
    k_service = sign(k_region, service)
    k_signing = sign(k_service, "aws4_request")
    expected_sig = hmac.new(k_signing, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected_sig, m_sig.group(1))


class SigV4Proxy:
    """Authenticating HTTP proxy in front of s3sim; rejects missing or wrong SigV4 signatures with 403."""

    def __init__(self, target_port, key_id, secret, miss_delay=0.0):
        self.target_port = target_port
        self.key_id = key_id
        self.secret = secret
        self.requests = 0
        self.refused = 0
        self.miss_delay = miss_delay
        self.lock = threading.Lock()
        proxy = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def _handle(self):
                length = int(self.headers.get("Content-Length", "0"))
                body = self.rfile.read(length) if length > 0 else b""
                with proxy.lock:
                    proxy.requests += 1
                if not verify_sigv4(self.command, self.path, self.headers, body, proxy.key_id, proxy.secret):
                    with proxy.lock:
                        proxy.refused += 1
                    err = b"<Error><Code>SignatureDoesNotMatch</Code></Error>"
                    self.send_response(403)
                    self.send_header("Content-Length", str(len(err)))
                    self.end_headers()
                    if self.command != "HEAD":
                        self.wfile.write(err)
                    return
                conn = http.client.HTTPConnection("127.0.0.1", proxy.target_port, timeout=30)
                fwd_headers = {k: v for k, v in self.headers.items() if k.lower() not in ("host", "connection")}
                conn.request(self.command, self.path, body=body if body else None, headers=fwd_headers)
                resp = conn.getresponse()
                resp_body = resp.read()
                if resp.status == 404:
                    time.sleep(proxy.miss_delay)
                self.send_response(resp.status, resp.reason)
                for k, v in resp.getheaders():
                    if k.lower() in ("transfer-encoding", "connection"):
                        continue
                    self.send_header(k, v)
                if not any(k.lower() == "content-length" for k, _ in resp.getheaders()):
                    self.send_header("Content-Length", str(len(resp_body)))
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(resp_body)
                conn.close()

            do_GET = _handle
            do_HEAD = _handle
            do_PUT = _handle
            do_POST = _handle
            do_DELETE = _handle

        class Server(ThreadingHTTPServer):
            daemon_threads = True

            def handle_error(self, *args):
                pass  # The engine hung up.

            allow_reuse_address = True

        self.server = Server(("127.0.0.1", 0), Handler)
        self.port = self.server.server_port
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def cli(args, env):
    r = subprocess.run([BIN, "--no-init", *args], env=env, capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        raise RuntimeError(f"cli failed: {args}\nstderr: {r.stderr}")
    return r.stdout


def latest_metadata_file(table_dir):
    mdir = os.path.join(table_dir, "metadata")
    hint = os.path.join(mdir, "version-hint.text")
    if os.path.isfile(hint):
        v = open(hint).read().strip()
        p = os.path.join(mdir, f"v{v}.metadata.json")
        if os.path.isfile(p):
            return p
    cands = sorted(f for f in os.listdir(mdir) if f.endswith(".metadata.json"))
    if not cands:
        raise RuntimeError(f"no metadata file in {mdir}")
    return os.path.join(mdir, cands[-1])


def http_query(port, sql, token=None):
    hdrs = {}
    if token:
        hdrs["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(f"http://127.0.0.1:{port}/v1/query", data=sql.encode("utf-8"), headers=hdrs)
    try:
        resp = NO_PROXY.open(req, timeout=30)
        body = resp.read()
        if not body:
            return resp.status, []
        tbl = ipc.open_stream(body).read_all()
        cols = [tbl.column(i).to_pylist() for i in range(tbl.num_columns)]
        return resp.status, list(zip(*cols)) if cols else []
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", errors="replace")


def main():
    root = tempfile.mkdtemp(prefix="iceblood-unasked-")
    procs = []
    proxies = []
    try:
        wh = os.path.join(root, "wh")
        os.makedirs(wh, exist_ok=True)
        sim_port = free_port()
        sim = subprocess.Popen(
            [S3SIM, "--port", str(sim_port), "--latency-us", str(LATENCY_US), root],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        procs.append(sim)
        wait_port(sim_port)

        base_env = {
            "PATH": os.environ["PATH"],
            "HOME": root,
            "AWS_ENDPOINT_URL": f"http://127.0.0.1:{sim_port}",
            "AWS_ACCESS_KEY_ID": "testkey",
            "AWS_SECRET_ACCESS_KEY": "testsecret",
            "AWS_REGION": "us-east-1",
            "AWS_EC2_METADATA_DISABLED": "true",
            "NO_PROXY": "127.0.0.1,localhost",
        }

        # Seed tables directly through s3sim.
        cli(["--folder", "s3://wh", "CREATE TABLE u (id INT, v INT); INSERT INTO u VALUES (1, 10), (2, 20), (3, 30)"], base_env)
        u_meta = latest_metadata_file(os.path.join(wh, "u"))
        uuid_v4 = "00001-12345678-1234-4abc-8def-0123456789ab.metadata.json"
        uuid_v7_gz = "00002-018f4b2c-9a10-7def-a123-456789abcdef.metadata.json.gz"
        v1_name = "v1.metadata.json"
        shutil.copyfile(u_meta, os.path.join(wh, "u", "metadata", uuid_v4))
        with open(u_meta, "rb") as src, gzip.open(os.path.join(wh, "u", "metadata", uuid_v7_gz), "wb") as dst:
            dst.write(src.read())
        shutil.copyfile(u_meta, os.path.join(wh, "u", "metadata", v1_name))

        # --- Test 1: UUID name vs v1.metadata.json, 5 repeats in one session ---
        sess = PipeSession(["--folder", "s3://wh"], base_env)
        try:
            q_uuid = f"SELECT sum(v) FROM iceberg_scan('s3://wh/u/metadata/{uuid_v4}')"
            q_uuid_gz = f"SELECT sum(v) FROM iceberg_scan('s3://wh/u/metadata/{uuid_v7_gz}')"
            q_v1 = f"SELECT sum(v) FROM iceberg_scan('s3://wh/u/metadata/{v1_name}')"

            check("1a: UUID v4 first answer", sess.must(q_uuid), [(60,)])
            sim_reset(sim_port)
            t0 = time.monotonic()
            ans = [sess.must(q_uuid) for _ in range(5)]
            dt_ms = (time.monotonic() - t0) * 1000
            st = sim_stats(sim_port)
            check("1a: UUID v4 5 repeats rows", ans, [[(60,)]] * 5)
            check("1a: UUID v4 5 repeats requests", sim_reads(st), 0)
            check_true("1a: UUID v4 5 repeats fast (no 50ms waits)", dt_ms < 200, f"{dt_ms:.1f} ms")

            check("1b: UUID v7 .gz first answer", sess.must(q_uuid_gz), [(60,)])
            sim_reset(sim_port)
            ans_gz = [sess.must(q_uuid_gz) for _ in range(5)]
            check("1b: UUID v7 .gz 5 repeats rows", ans_gz, [[(60,)]] * 5)
            check("1b: UUID v7 .gz 5 repeats requests", sim_reads(sim_stats(sim_port)), 0)

            # Explicit VALIDATE_ALL asks even for UUID metadata; RESET returns to 0 requests.
            sess.must("SET validate_external_file_cache = 'VALIDATE_ALL'")
            sim_reset(sim_port)
            ans_va = [sess.must(q_uuid) for _ in range(3)]
            check("1c: explicit VALIDATE_ALL on UUID asks", sim_reads(sim_stats(sim_port)), 3)
            check("1c: explicit VALIDATE_ALL rows", ans_va, [[(60,)]] * 3)
            sess.must("RESET validate_external_file_cache")
            sim_reset(sim_port)
            ans_rst = [sess.must(q_uuid) for _ in range(3)]
            check("1c: after RESET UUID skips again", sim_reads(sim_stats(sim_port)), 0)
            check("1c: after RESET rows", ans_rst, [[(60,)]] * 3)

            # v1.metadata.json asks 1 request on every repeat by default.
            check("1d: v1.metadata.json first answer", sess.must(q_v1), [(60,)])
            sim_reset(sim_port)
            ans_v1 = [sess.must(q_v1) for _ in range(5)]
            check("1d: v1.metadata.json 5 repeats rows", ans_v1, [[(60,)]] * 5)
            check("1d: v1.metadata.json 5 repeats requests", sim_reads(sim_stats(sim_port)), 5)
        finally:
            sess.close()

        # --- Test 2: v1.metadata.json replaced by another table's file between two statements ---
        cli(["--folder", "s3://wh", "CREATE TABLE t_old (id INT, v INT); INSERT INTO t_old VALUES (1, 10), (2, 20)"], base_env)
        cli(["--folder", "s3://wh", "CREATE TABLE t_new (id INT, v INT); INSERT INTO t_new VALUES (3, 100), (4, 200)"], base_env)
        m_old = latest_metadata_file(os.path.join(wh, "t_old"))
        m_new = latest_metadata_file(os.path.join(wh, "t_new"))
        swap_meta = os.path.join(wh, "swap", "metadata", "v1.metadata.json")
        os.makedirs(os.path.dirname(swap_meta), exist_ok=True)
        shutil.copyfile(m_old, swap_meta)
        q_swap = "SELECT id, v FROM iceberg_scan('s3://wh/swap/metadata/v1.metadata.json') ORDER BY id"

        # Default: sees new rows immediately.
        sess = PipeSession(["--folder", "s3://wh"], base_env)
        try:
            check("2a: default sees old before swap", sess.must(q_swap), [(1, 10), (2, 20)])
            shutil.copyfile(m_new, swap_meta)
            check("2a: default sees new after swap", sess.must(q_swap), [(3, 100), (4, 200)])
        finally:
            sess.close()

        # NO_VALIDATION with cached data: old or new, never mix, never error.
        shutil.copyfile(m_old, swap_meta)
        sess = PipeSession(["--folder", "s3://wh"], base_env)
        try:
            sess.must("SET validate_external_file_cache = 'NO_VALIDATION'")
            check("2b: NO_VALIDATION sees old before swap", sess.must(q_swap), [(1, 10), (2, 20)])
            shutil.copyfile(m_new, swap_meta)
            got, err = sess.run(q_swap)
            check("2b: NO_VALIDATION after swap no error", err, None)
            check_true("2b: NO_VALIDATION old or new, never mix", got in ([(1, 10), (2, 20)], [(3, 100), (4, 200)]), str(got))
        finally:
            sess.close()

        # NO_VALIDATION when old data file is uncached (>500KB, exceeding LONGEST_END=256KB, with --cache-memory 0)
        # and removed after swap: retries once with requests and returns the new rows cleanly.
        cli(["--folder", "s3://wh", "CREATE TABLE t_old2 (id INT, pad VARCHAR); INSERT INTO t_old2 SELECT i::INT, md5(i::VARCHAR) || md5((i * 7 + 1)::VARCHAR) || md5((i * 13 + 3)::VARCHAR) FROM range(20000) t(i)"], base_env)
        cli(["--folder", "s3://wh", "CREATE TABLE t_new2 (id INT, pad VARCHAR); INSERT INTO t_new2 SELECT (i + 50000)::INT, md5((i + 9999)::VARCHAR) FROM range(10) t(i)"], base_env)
        m_old2 = latest_metadata_file(os.path.join(wh, "t_old2"))
        m_new2 = latest_metadata_file(os.path.join(wh, "t_new2"))
        swap2_meta = os.path.join(wh, "swap2", "metadata", "v1.metadata.json")
        os.makedirs(os.path.dirname(swap2_meta), exist_ok=True)
        shutil.copyfile(m_old2, swap2_meta)
        q_swap2 = "SELECT sum(id), count(DISTINCT pad) FROM iceberg_scan('s3://wh/swap2/metadata/v1.metadata.json')"
        sess = PipeSession(["--folder", "s3://wh", "--cache-memory", "0"], base_env)
        try:
            sess.must("SET validate_external_file_cache = 'NO_VALIDATION'")
            check("2c: NO_VALIDATION uncached sees old", sess.must(q_swap2), [(199990000, 20000)])
            shutil.copyfile(m_new2, swap2_meta)
            for fn in os.listdir(os.path.join(wh, "t_old2", "data")):
                os.remove(os.path.join(wh, "t_old2", "data", fn))
            got, err = sess.run(q_swap2)
            check("2c: NO_VALIDATION stale data triggers retry without error", err, None)
            check("2c: NO_VALIDATION stale retry returns new rows", got, [(500045, 10)])
        finally:
            sess.close()

        # --- Test 3: NO_VALIDATION 0 reqs for v1 & single parquet; glob, --folder, REST catalog still see commits ---
        cli(["--folder", "s3://wh", "COPY (SELECT 42 AS x) TO 's3://wh/pq/one.parquet' (FORMAT PARQUET)"], base_env)
        cli(["--folder", "s3://wh", "COPY (SELECT 10 AS x) TO 's3://wh/glob/a.parquet' (FORMAT PARQUET)"], base_env)
        cli(["--folder", "s3://wh", "CREATE TABLE ft (x INT); INSERT INTO ft VALUES (10)"], base_env)

        # Start local REST catalog backed by s3sim.
        cat_port = free_port()
        cat_env = base_env | {"S3_ENDPOINT": f"http://127.0.0.1:{sim_port}"}
        cat_proc = subprocess.Popen(
            [sys.executable, os.path.join(HERE, "..", "writes", "rest_catalog.py"), str(cat_port), f"http://127.0.0.1:{sim_port}", "wh"],
            env=cat_env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        procs.append(cat_proc)
        wait_port(cat_port)
        attach_sql = f"ATTACH '' AS restcat (TYPE iceberg, URI 'http://127.0.0.1:{cat_port}')"
        cli([f"{attach_sql}; CREATE TABLE restcat.default.rt (x INT); INSERT INTO restcat.default.rt VALUES (10)"], base_env)

        sess = PipeSession(["--folder", "s3://wh"], base_env)
        try:
            sess.must("SET validate_external_file_cache = 'NO_VALIDATION'")
            # v1.metadata.json: 0 requests after first.
            check("3a: NO_VALIDATION v1 first", sess.must(q_v1), [(60,)])
            sim_reset(sim_port)
            ans = [sess.must(q_v1) for _ in range(5)]
            check("3a: NO_VALIDATION v1 5 repeats rows", ans, [[(60,)]] * 5)
            check("3a: NO_VALIDATION v1 5 repeats requests", sim_reads(sim_stats(sim_port)), 0)

            # Single read_parquet: 0 requests after first.
            q_pq = "SELECT x FROM read_parquet('s3://wh/pq/one.parquet')"
            check("3b: NO_VALIDATION single parquet first", sess.must(q_pq), [(42,)])
            sim_reset(sim_port)
            ans_pq = [sess.must(q_pq) for _ in range(5)]
            check("3b: NO_VALIDATION single parquet 5 repeats rows", ans_pq, [[(42,)]] * 5)
            check("3b: NO_VALIDATION single parquet 5 repeats requests", sim_reads(sim_stats(sim_port)), 0)

            # Pattern (glob) still sees new file written by another process at once.
            q_glob = "SELECT sum(x) FROM read_parquet('s3://wh/glob/*.parquet')"
            check("3c: glob before commit", sess.must(q_glob), [(10,)])
            cli(["--folder", "s3://wh", "COPY (SELECT 20 AS x) TO 's3://wh/glob/b.parquet' (FORMAT PARQUET)"], base_env)
            check("3c: glob sees new file under NO_VALIDATION", sess.must(q_glob), [(30,)])

            # --folder table still sees commit from another process at once.
            check("3d: folder table before commit", sess.must("SELECT sum(x) FROM ft"), [(10,)])
            cli(["--folder", "s3://wh", "INSERT INTO ft VALUES (20)"], base_env)
            check("3d: folder table sees commit under NO_VALIDATION", sess.must("SELECT sum(x) FROM ft"), [(30,)])

            # REST catalog table still sees commit from another process at once.
            sess.must(attach_sql)
            check("3e: REST catalog before commit", sess.must("SELECT sum(x) FROM restcat.default.rt"), [(10,)])
            cli([f"{attach_sql}; INSERT INTO restcat.default.rt VALUES (20)"], base_env)
            check("3e: REST catalog sees commit under NO_VALIDATION", sess.must("SELECT sum(x) FROM restcat.default.rt"), [(30,)])
        finally:
            sess.close()

        # --- Test 4: Secret replaced by refused one, and secret dropped: asks and fails ---
        proxy = SigV4Proxy(sim_port, "validkey", "validsecret")
        proxies.append(proxy)
        no_aws_env = {
            "PATH": os.environ["PATH"],
            "HOME": root,
            "AWS_EC2_METADATA_DISABLED": "true",
            "NO_PROXY": "127.0.0.1,localhost",
        }
        sess = PipeSession([], no_aws_env)
        try:
            sess.must(
                f"CREATE SECRET s (TYPE s3, KEY_ID 'validkey', SECRET 'validsecret', REGION 'us-east-1', "
                f"ENDPOINT '127.0.0.1:{proxy.port}', USE_SSL false, URL_STYLE 'path')"
            )
            q_uuid = f"SELECT sum(v) FROM iceberg_scan('s3://wh/u/metadata/{uuid_v4}')"
            check("4a: valid secret reads UUID table", sess.must(q_uuid), [(60,)])
            before_req = proxy.requests
            check("4a: repeat with valid secret skips proxy", sess.must(q_uuid), [(60,)])
            check("4a: proxy requests on repeat", proxy.requests - before_req, 0)

            # Replace secret with wrong secret (under both Default and NO_VALIDATION).
            sess.must("SET validate_external_file_cache = 'NO_VALIDATION'")
            sess.must(
                f"CREATE OR REPLACE SECRET s (TYPE s3, KEY_ID 'validkey', SECRET 'wrongsecret', REGION 'us-east-1', "
                f"ENDPOINT '127.0.0.1:{proxy.port}', USE_SSL false, URL_STYLE 'path')"
            )
            before_ref = proxy.refused
            _, err = sess.run(q_uuid)
            check_true("4b: wrong secret asks proxy and fails", err is not None and proxy.refused > before_ref, f"err={err}, refused={proxy.refused - before_ref}")

            # Restore valid secret, confirm, then DROP SECRET -> must ask and fail.
            sess.must(
                f"CREATE OR REPLACE SECRET s (TYPE s3, KEY_ID 'validkey', SECRET 'validsecret', REGION 'us-east-1', "
                f"ENDPOINT '127.0.0.1:{proxy.port}', USE_SSL false, URL_STYLE 'path')"
            )
            check("4c: restored valid secret reads UUID table", sess.must(q_uuid), [(60,)])
            sess.must("DROP SECRET s")
            _, err_drop = sess.run(q_uuid)
            check_true("4d: dropped secret fails instead of serving cached", err_drop is not None, f"err={err_drop}")
        finally:
            sess.close()

        # --- Test 6: DROP and CREATE OR REPLACE in the same session, then query again ---
        sess = PipeSession(["--folder", "s3://wh"], base_env)
        try:
            sess.must("SET validate_external_file_cache = 'NO_VALIDATION'")
            sess.must("CREATE TABLE mut (id INT)")
            sess.must("INSERT INTO mut VALUES (1), (2)")
            check("6a: initial table sum", sess.must("SELECT sum(id) FROM mut"), [(3,)])
            mut_v2 = latest_metadata_file(os.path.join(wh, "mut"))
            mut_rel = os.path.basename(mut_v2)
            check("6a: direct metadata sum", sess.must(f"SELECT sum(id) FROM iceberg_scan('s3://wh/mut/metadata/{mut_rel}')"), [(3,)])

            sess.must("CREATE OR REPLACE TABLE mut AS SELECT 100 AS id")
            check("6b: after CREATE OR REPLACE", sess.must("SELECT sum(id) FROM mut"), [(100,)])

            # Overwrite a single Parquet file via COPY in the same session under NO_VALIDATION.
            sess.must("COPY (SELECT 11 AS x) TO 's3://wh/pq/rw.parquet' (FORMAT PARQUET)")
            check("6c: single parquet before overwrite", sess.must("SELECT x FROM read_parquet('s3://wh/pq/rw.parquet')"), [(11,)])
            sim_reset(sim_port)
            check("6c: single parquet repeat cached", sess.must("SELECT x FROM read_parquet('s3://wh/pq/rw.parquet')"), [(11,)])
            check("6c: single parquet repeat requests", sim_reads(sim_stats(sim_port)), 0)
            sess.must("COPY (SELECT 99 AS x) TO 's3://wh/pq/rw.parquet' (FORMAT PARQUET)")
            check("6c: single parquet after overwrite sees new data", sess.must("SELECT x FROM read_parquet('s3://wh/pq/rw.parquet')"), [(99,)])

            sess.must("DROP TABLE mut")
            _, err_drop = sess.run("SELECT * FROM mut")
            check_true("6d: query after DROP fails", err_drop is not None, str(err_drop))
            sess.must("CREATE TABLE mut (id INT)")
            sess.must("INSERT INTO mut VALUES (7)")
            check("6e: recreated table after DROP", sess.must("SELECT sum(id) FROM mut"), [(7,)])
        finally:
            sess.close()

        # --- Test 7: Uncached data file deleted from store: error naming it, no hang, no partial result ---
        cli(["--folder", "s3://wh", "CREATE TABLE deltbl (id INT, pad VARCHAR); INSERT INTO deltbl VALUES (10, 'keep'), (11, 'keep2')"], base_env)
        before_files = set(os.listdir(os.path.join(wh, "deltbl", "data")))
        cli(["--folder", "s3://wh", "INSERT INTO deltbl SELECT (i + 100)::INT, md5(i::VARCHAR) || md5((i * 5 + 2)::VARCHAR) || md5((i * 11 + 3)::VARCHAR) FROM range(20000) t(i)"], base_env)
        del_meta = latest_metadata_file(os.path.join(wh, "deltbl"))
        del_uuid = "00001-22345678-1234-4abc-8def-0123456789ab.metadata.json"
        shutil.copyfile(del_meta, os.path.join(wh, "deltbl", "metadata", del_uuid))
        del_data_dir = os.path.join(wh, "deltbl", "data")
        new_files = sorted(f for f in os.listdir(del_data_dir) if f.endswith(".parquet") and f not in before_files)
        check_true("7: deltbl has second data file", len(new_files) == 1, str(new_files))

        sess = PipeSession(["--folder", "s3://wh", "--cache-memory", "0"], base_env)
        try:
            q_del_warm = f"SELECT sum(id) FROM iceberg_scan('s3://wh/deltbl/metadata/{del_uuid}') WHERE id < 50"
            q_del_sum = f"SELECT sum(id), count(DISTINCT pad) FROM iceberg_scan('s3://wh/deltbl/metadata/{del_uuid}')"
            q_del_all = f"SELECT id, pad FROM iceberg_scan('s3://wh/deltbl/metadata/{del_uuid}') ORDER BY id"
            check("7a: deltbl warm (prunes second file)", sess.must(q_del_warm), [(21,)])
            victim = new_files[0]
            os.remove(os.path.join(del_data_dir, victim))
            t0 = time.monotonic()
            rows_sum, err_sum = sess.run(q_del_sum)
            rows_all, err_all = sess.run(q_del_all)
            elapsed = time.monotonic() - t0
            check_true("7b: deleted data file fails with name (agg)", rows_sum is None and err_sum is not None and victim in err_sum, f"rows={rows_sum}, err={err_sum}")
            check_true("7c: deleted data file fails with name (scan)", rows_all is None and err_all is not None and victim in err_all, f"rows={rows_all}, err={err_all}")
            check_true("7d: deleted data file does not hang", elapsed < 10.0, f"{elapsed:.2f}s")
        finally:
            sess.close()

        # --- Test 8: iceblood serve with 8 clients: rules 1-3 + unauthorized user refused ---
        cli(["--folder", "s3://wh", "CREATE TABLE secret_tbl (id INT); INSERT INTO secret_tbl VALUES (77)"], base_env)
        cli(["--folder", "s3://wh", "CREATE TABLE public_tbl (id INT); INSERT INTO public_tbl VALUES (5)"], base_env)
        alice_key = "ak_alice_access_key_0001"
        bob_key = "ak_bob_access_key_000002"
        auth_cfg = {
            "api_keys": {
                alice_key: {"subject": "alice", "groups": ["eng"], "scopes": ["query:execute"]},
                bob_key: {"subject": "bob", "groups": ["guest"], "scopes": ["query:execute"]},
            },
            "access": [
                {"subject": "alice", "tables": ["iceberg.main.secret_tbl", "iceberg.main.public_tbl", "iceberg.main.u"], "rights": ["select"]},
                {"subject": "bob", "tables": ["iceberg.main.public_tbl"], "rights": ["select"]},
            ],
        }
        auth_path = os.path.join(root, "auth.json")
        with open(auth_path, "w") as f:
            json.dump(auth_cfg, f)
        nv_init = os.path.join(root, "nv_init.sql")
        with open(nv_init, "w") as f:
            f.write("SET validate_external_file_cache = 'NO_VALIDATION';\n")

        # Server A: default mode with --allow-paths, 8 concurrent clients (rule 1: UUID skips, v1 asks).
        srv_a_port = free_port()
        srv_a = subprocess.Popen(
            [BIN, "serve", "--no-init", "--allow-paths", "--folder", "s3://wh", "--queries", "1", "--trials", "0", "--listen", f"127.0.0.1:{srv_a_port}"],
            env=base_env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        procs.append(srv_a)
        wait_port(srv_a_port)

        q_uuid = f"SELECT sum(v) FROM iceberg_scan('s3://wh/u/metadata/{uuid_v4}')"
        q_v1 = f"SELECT sum(v) FROM iceberg_scan('s3://wh/u/metadata/{v1_name}')"
        q_pq = "SELECT x FROM read_parquet('s3://wh/pq/one.parquet')"

        # Warm all active engines in the fleet concurrently with distinct queries so none stay cold.
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
            list(ex.map(lambda k: http_query(srv_a_port, f"SELECT sum(v) + {k} FROM iceberg_scan('s3://wh/u/metadata/{uuid_v4}')"), range(8)))
            warm_uuid = list(ex.map(lambda _: http_query(srv_a_port, q_uuid), range(8)))
        check("8a: serve warm UUID wave", warm_uuid, [(200, [(60,)])] * 8)
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
            res_uuid, reads = settled(sim_port, lambda: list(ex.map(lambda _: http_query(srv_a_port, q_uuid), range(8))))
        check("8a: 8 clients UUID rows", res_uuid, [(200, [(60,)])] * 8)
        check("8a: 8 clients UUID 0 requests", reads, 0)

        # v1.metadata.json under default mode still asks on serve.
        check("8b: serve warm v1", http_query(srv_a_port, q_v1), (200, [(60,)]))
        sim_reset(sim_port)
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
            res_v1 = list(ex.map(lambda _: http_query(srv_a_port, q_v1), range(8)))
        check("8b: 8 clients default v1 rows", res_v1, [(200, [(60,)])] * 8)
        check_true("8b: 8 clients default v1 still asks", sim_reads(sim_stats(sim_port)) >= 1, str(sim_stats(sim_port)))

        # Server B: NO_VALIDATION configured via --init, 8 concurrent clients (rules 2-3).
        srv_b_port = free_port()
        srv_b = subprocess.Popen(
            [BIN, "serve", "--init", nv_init, "--allow-paths", "--folder", "s3://wh", "--queries", "1", "--trials", "0", "--listen", f"127.0.0.1:{srv_b_port}"],
            env=base_env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        procs.append(srv_b)
        wait_port(srv_b_port)

        # Warm all active engines in the fleet concurrently with distinct queries so none stay cold.
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
            list(ex.map(lambda k: http_query(srv_b_port, f"SELECT sum(v) + {k} FROM iceberg_scan('s3://wh/u/metadata/{v1_name}')"), range(8)))
            warm_nv_v1 = list(ex.map(lambda _: http_query(srv_b_port, q_v1), range(8)))
        check("8c: serve warm NO_VALIDATION v1", warm_nv_v1, [(200, [(60,)])] * 8)
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
            res_nv_v1, reads = settled(sim_port, lambda: list(ex.map(lambda _: http_query(srv_b_port, q_v1), range(8))))
        check("8c: 8 clients NO_VALIDATION v1 rows", res_nv_v1, [(200, [(60,)])] * 8)
        check("8c: 8 clients NO_VALIDATION v1 0 requests", reads, 0)

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
            list(ex.map(lambda k: http_query(srv_b_port, f"SELECT x + {k} FROM read_parquet('s3://wh/pq/one.parquet')"), range(8)))
            warm_nv_pq = list(ex.map(lambda _: http_query(srv_b_port, q_pq), range(8)))
        check("8d: serve warm NO_VALIDATION parquet", warm_nv_pq, [(200, [(42,)])] * 8)
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
            res_nv_pq, reads = settled(sim_port, lambda: list(ex.map(lambda _: http_query(srv_b_port, q_pq), range(8))))
        check("8d: 8 clients NO_VALIDATION parquet rows", res_nv_pq, [(200, [(42,)])] * 8)
        check("8d: 8 clients NO_VALIDATION parquet 0 requests", reads, 0)

        # Folder table on serve still sees commit under NO_VALIDATION.
        check("8e: serve folder before commit", http_query(srv_b_port, "SELECT sum(id) FROM public_tbl"), (200, [(5,)]))
        cli(["--folder", "s3://wh", "INSERT INTO public_tbl VALUES (15)"], base_env)
        check("8e: serve folder sees commit", http_query(srv_b_port, "SELECT sum(id) FROM public_tbl"), (200, [(20,)]))

        # 8g: a table rebuilt with other columns, its old files deleted, while results are streamed under NO_VALIDATION. The
        # first file goes out before the second is missed, so the answer is the new table or an error, never both.
        cli(["--folder", "s3://wh", "CREATE TABLE mix_old (id BIGINT, pad VARCHAR) PARTITIONED BY (truncate(10000, id)); INSERT INTO mix_old SELECT i, md5(i::VARCHAR) || md5((i * 7)::VARCHAR) || md5((i * 11)::VARCHAR) FROM range(600000) t(i)"], base_env)
        cli(["--folder", "s3://wh", "CREATE TABLE mix_new (word VARCHAR); INSERT INTO mix_new VALUES ('new')"], base_env)
        mix_data = os.path.join(wh, "mix_old", "data")
        shutil.copytree(mix_data, os.path.join(root, "mix_kept"))
        outcomes = {"new": 0, "error": 0}
        # What is missing answers later than what is there, so that rows have gone out by then.
        late = SigV4Proxy(sim_port, "testkey", "testsecret", miss_delay=0.3)
        proxies.append(late)
        srv_m_port = free_port()
        srv_m = subprocess.Popen(
            [BIN, "serve", "--init", nv_init, "--allow-paths", "--folder", "s3://wh", "--queries", "1", "--trials", "0", "--cache-memory", "0", "--listen", f"127.0.0.1:{srv_m_port}"],
            env=base_env | {"AWS_ENDPOINT_URL": f"http://127.0.0.1:{late.port}"},
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        procs.append(srv_m)
        wait_port(srv_m_port)
        parts = sorted(os.path.relpath(os.path.join(d, f), mix_data) for d, _, fs in os.walk(mix_data) for f in fs)
        for gone in range(12):
            shutil.copytree(os.path.join(root, "mix_kept"), mix_data, dirs_exist_ok=True)
            mix_meta = os.path.join(wh, f"mix{gone}", "metadata", "v1.metadata.json")
            os.makedirs(os.path.dirname(mix_meta))
            shutil.copyfile(latest_metadata_file(os.path.join(wh, "mix_old")), mix_meta)
            q_mix = f"SELECT * FROM iceberg_scan('s3://wh/mix{gone}/metadata/v1.metadata.json')"
            check("8g: before", http_query(srv_m_port, f"SELECT count(*), count(pad) FROM ({q_mix})"), (200, [(600000, 600000)]))
            for name in parts[len(parts) * (gone + 1) // 13:]:
                os.remove(os.path.join(mix_data, name))
            shutil.copyfile(latest_metadata_file(os.path.join(wh, "mix_new")), mix_meta)
            try:
                code, rows = http_query(srv_m_port, q_mix)
                what = "new" if (code, rows) == (200, [("new",)]) else "error" if code >= 400 else f"code {code}, {len(rows)} rows"
            except (http.client.HTTPException, OSError, ArrowException):
                what = "error"
            outcomes[what] = outcomes.get(what, 0) + 1
            # Whatever that was, the next statement asks.
            if http_query(srv_m_port, q_mix) != (200, [("new",)]):
                outcomes["stale after it"] = outcomes.get("stale after it", 0) + 1
        check_true("8g: rebuilt table while streaming: new rows or an error", set(outcomes) == {"new", "error"}, str(outcomes))

        # Server C: --auth-config access enforcement after authorized user reads & caches table.
        srv_c_port = free_port()
        srv_c_err = open(os.path.join(root, "srv_c.err"), "w")
        srv_c = subprocess.Popen(
            [BIN, "serve", "--init", nv_init, "--folder", "s3://wh", "--queries", "1", "--trials", "0", "--auth-config", auth_path, "--listen", f"127.0.0.1:{srv_c_port}"],
            env=base_env | {"ICEBLOOD_TOKEN": "root-admin-token-0001"},
            stdout=subprocess.DEVNULL,
            stderr=srv_c_err,
        )
        procs.append(srv_c)
        try:
            wait_port(srv_c_port)
        except SystemExit:
            srv_c_err.close()
            raise SystemExit(f"srv_c failed to start:\n{open(os.path.join(root, 'srv_c.err')).read()}")

        check("8f: alice reads secret_tbl", http_query(srv_c_port, "SELECT sum(id) FROM secret_tbl", alice_key), (200, [(77,)]))
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
            bob_res = list(
                ex.map(
                    lambda _: http_query(srv_c_port, "SELECT sum(id) FROM secret_tbl", bob_key),
                    range(8),
                )
            )
        check_true(
            "8f: 8 bob clients refused on just-cached secret_tbl",
            all(code >= 400 and "77" not in str(body) for code, body in bob_res),
            str(bob_res[:2]),
        )
        check("8f: bob still reads public_tbl", http_query(srv_c_port, "SELECT sum(id) FROM public_tbl", bob_key), (200, [(20,)]))

    finally:
        for pr in proxies:
            pr.close()
        for p in reversed(procs):
            try:
                p.terminate()
                p.wait(timeout=5)
            except Exception:
                p.kill()
                p.wait()
        shutil.rmtree(root, ignore_errors=True)

    if bad:
        print(f"\nFAILED: {bad} check(s)", flush=True)
        sys.exit(1)
    print("\nALL PASSED", flush=True)


if __name__ == "__main__":
    main()
