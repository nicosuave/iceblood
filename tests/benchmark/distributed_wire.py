#!/usr/bin/env -S uv run --script
# /// script
# dependencies = ["pyarrow"]
# ///
"""Check the CLI's HTTP Arrow reader against iceblood serve.

    uv run tests/benchmark/distributed_wire.py ./iceblood
"""
import argparse
from contextlib import closing
from decimal import Decimal
import http.client
import http.server
import json
import os
from pathlib import Path
import secrets
import subprocess
import tempfile
import threading
import time

import pyarrow as pa

from distributed import invoke, reap_engines, server


# The first 65,536-row batch needs only signed low words. Both signs of
# the first high words must survive the next batch and the CLI's CSV writer.
NARROW = 65_536
WIDE = "123456789012345678901234567890123456.78"
EOS = b"\xff\xff\xff\xff\x00\x00\x00\x00"
SELECT = "select id, amount from peer.t"


def control(address, auth, method, path):
    with closing(http.client.HTTPConnection(address, timeout=5)) as conn:
        conn.request(method, path, headers={"Authorization": auth})
        reply = conn.getresponse()
        return reply.status, reply.read()


def cancel_running(address, auth, path):
    # Wait for registration, not a sleep measured from CLI process startup.
    deadline = time.monotonic() + 10
    while True:
        code, body = control(address, auth, "GET", path)
        if code == 200 and json.loads(body)["state"] == "running":
            break
        if code != 404 or time.monotonic() >= deadline:
            raise RuntimeError(f"query did not enter running: {code} {body!r}")
        time.sleep(0.01)
    if control(address, auth, "DELETE", path)[0] != 204:
        raise RuntimeError("server refused cancellation")


def check_arrow(data, empty):
    if not data.endswith(EOS):
        raise RuntimeError("upstream result already missing its end marker")
    stream = pa.ipc.open_stream(data)
    if stream.schema.names != ["id", "amount"] or stream.schema.field(1).type != pa.decimal128(38, 2):
        raise RuntimeError(f"unexpected Arrow schema: {stream.schema}")
    batches = list(stream)
    rows = sum(b.num_rows for b in batches)
    if empty:
        if rows:
            raise RuntimeError(f"empty result returned {rows} rows")
        return
    if rows != NARROW + 2 or not 0 < batches[0].num_rows <= NARROW:
        raise RuntimeError(f"expected wide values after the first batch: {[b.num_rows for b in batches]}")
    amount = pa.Table.from_batches(batches).column(1)
    if amount.slice(NARROW).to_pylist() != [Decimal(WIDE), Decimal("-" + WIDE)]:
        raise RuntimeError("server lost high words in a later batch")


def check(a, env, address, token, case, sql):
    posts, lookups, errors = [], [], []

    class Gate(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def forward(self):
            body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            query = self.command == "POST" and self.path == "/v1/query"
            if query:
                path = "/v1/query/" + self.headers["Iceblood-Query-Id"]
                posts.append(path)
            elif self.command == "GET" and self.path.startswith("/v1/query/"):
                lookups.append(self.path)
            with closing(http.client.HTTPConnection(address, timeout=20)) as conn:
                conn.request(self.command, self.path, body, dict(self.headers))
                if query and case == "cancel":
                    cancel_running(address, self.headers["Authorization"], path)
                response = conn.getresponse()
                data = response.read()
            if query:
                if case == "cancel":
                    if response.status != 499 or json.loads(data)["error"]["sqlstate"] != "57014":
                        raise RuntimeError(f"unexpected cancellation: {response.status} {data[:200]!r}")
                else:
                    if response.status != 200 or response.headers["Iceblood-Streams"] != "1":
                        raise RuntimeError(f"expected one Arrow stream: {response.status} {data[:200]!r}")
                    if response.headers["Iceblood-Query-Id"] != self.headers["Iceblood-Query-Id"]:
                        raise RuntimeError("server returned another query's result")
                    rows = response.headers.get("Iceblood-Rows")
                    if rows is not None and int(rows) != (0 if case == "empty" else NARROW + 2):
                        raise RuntimeError(f"wrong advertised row count: {rows}")
                    check_arrow(data, case == "empty")
                    if case == "truncate":
                        # Keep HTTP complete. Even every advertised row is present.
                        data = data[:-len(EOS)]
            self.send_response(response.status)
            for name, value in response.getheaders():
                if name.lower() not in ("connection", "content-length", "transfer-encoding"):
                    self.send_header(name, value)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def relay(self):
            try:
                self.forward()
            except Exception as exc:
                errors.append(exc)
                self.close_connection = True

        do_GET = do_POST = do_DELETE = relay

        def log_message(self, *args):
            pass

    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Gate) as proxy:
        thread = threading.Thread(target=proxy.serve_forever, args=(0.02,))
        thread.start()
        try:
            attach = f"attach 'http://127.0.0.1:{proxy.server_port}' as peer (type iceblood, token '{token}'); "
            cmd = [a.binary, "--no-init", "--workers", "1", "--mode", "csv", attach + sql]
            run = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=30)
        finally:
            proxy.shutdown()
            thread.join()
    if errors:
        raise errors[0]
    if len(posts) != 1:
        raise RuntimeError(f"{case}: expected one query attempt, got {posts}: {run.stderr}")
    code, state = control(address, "Bearer " + token, "GET", posts[0])
    expected = "cancelled" if case == "cancel" else "done"
    if code != 200 or json.loads(state)["state"] != expected:
        raise RuntimeError(f"{case}: {code} {state!r}")
    if case in ("truncate", "cancel"):
        reason = "broke off" if case == "truncate" else "interrupted"
        if run.returncode != 1 or run.stdout or reason not in run.stderr.lower():
            raise RuntimeError(f"{case}: exit {run.returncode}, stdout {run.stdout[:100]!r}, stderr {run.stderr}")
        if case == "truncate" and lookups != posts:
            raise RuntimeError(f"client did not check the truncated query's status: {lookups}")
    else:
        lines = run.stdout.splitlines()
        rows = 0 if case == "empty" else NARROW + 2
        if run.returncode or len(lines) != rows + 1 or lines[0] != "id,amount":
            raise RuntimeError(f"{case}: exit {run.returncode}, {len(lines)} lines {lines[:3]}, stderr {run.stderr}")
        for i, line in enumerate(lines[1:]):
            value = "1.23" if i < NARROW else WIDE if i == NARROW else "-" + WIDE
            if line != f"{i},{value}":
                raise RuntimeError(f"{case}: row {i} missing, duplicated or wrong: {line}")
    print("ok", case, expected, "exit", run.returncode)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    a = parser.parse_args()
    a.binary = a.binary.resolve(strict=True)
    a.workers = 2
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ICEBERG_CATALOG_", "ICEBLOOD_", "OTEL_"))}
    token = secrets.token_hex(24)
    with reap_engines(), tempfile.TemporaryDirectory() as folder:
        invoke(a.binary, env, f"""create table t(id bigint, amount decimal(38,2));
            insert into t select i, 1.23 from range({NARROW}) r(i);
            insert into t values ({NARROW}, '{WIDE}'::decimal(38,2)),
                                 ({NARROW + 1}, '-{WIDE}'::decimal(38,2))""", 1, folder=folder)
        with server(a, dict(env, ICEBLOOD_TOKEN=token), extra=["--folder", folder]) as (url, _):
            address = url.removeprefix("http://")
            for case, sql in [
                ("wide", SELECT + " order by id"),
                ("truncate", SELECT + " order by id"),
                ("cancel", "select count(*) from peer.t a, peer.t b where (a.id * 7 + b.id * 13) % 999983 = 1"),
                ("empty", SELECT + " where id < 0"),
            ]:
                check(a, env, address, token, case, sql)


if __name__ == "__main__":
    main()
