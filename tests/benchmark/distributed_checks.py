#!/usr/bin/env python3
"""Exercise concurrent dispatch and partial failure outside the timed benchmark.

    python3 tests/benchmark/distributed_checks.py ./iceblood
"""
import argparse
from contextlib import contextmanager
import http.client
import http.server
import os
from pathlib import Path
import re
import secrets
import tempfile
import threading

from distributed import compare, invoke, make_table, reap_engines, server


@contextmanager
def gateway(address, arrivals, requests, truncate=False):
    """Hold the first query until both arrive. Forward to an actual engine."""
    class Gate(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def forward(self):
            body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            query = self.path == "/v1/query" and self.command == "POST"
            if query:
                requests.append((self.headers["Iceblood-Query-Id"], body))
                if len(requests) == 1:
                    arrivals.wait()
            conn = http.client.HTTPConnection(address.removeprefix("http://"), timeout=10)
            try:
                conn.request(self.command, self.path, body=body, headers=dict(self.headers))
                response = conn.getresponse()
                data = response.read()
            finally:
                conn.close()
            self.send_response(response.status)
            for k, v in response.getheaders():
                if k.lower() not in ("content-length", "connection", "transfer-encoding"):
                    self.send_header(k, v)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            if query and truncate and len(requests) == 1 and response.status == 200:
                self.close_connection = True
                data = data[:-10]
            self.wfile.write(data)

        do_GET = do_POST = do_DELETE = forward

        def log_message(self, *args):
            pass

    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Gate) as proxy:
        thread = threading.Thread(target=proxy.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{proxy.server_port}"
        finally:
            proxy.shutdown()
            thread.join()


def check(a, folder):
    token = secrets.token_hex(24)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ICEBERG_CATALOG_", "ICEBLOOD_", "OTEL_"))}
    client = dict(env, ICEBLOOD_WORKER_TOKEN=token)
    host = dict(env, ICEBLOOD_TOKEN=token)
    table, files = make_table(a, env, folder)
    source = f"FROM {table} WHERE z >= 512 AND z <= 1756"
    having = f"SELECT k,count(*),sum(x) {source} GROUP BY k HAVING count(*)>10 ORDER BY k"
    with server(a, host) as (left, _), server(a, host) as (right, _):
        endpoints = (left, right)
        scalar = f"SELECT count(*) {source}"
        denied, _ = invoke(a.binary, dict(client, ICEBLOOD_WORKER_TOKEN="wrong"), scalar, a.workers, endpoints, loss=True)
        if "invalid bearer token" not in denied.stderr:
            raise RuntimeError(denied.stderr)
        print("ok invalid worker token rejected without partial output")
        compare(a, client, endpoints[::-1], "reversed workers", scalar)
        compare(a, client, endpoints, "join reduced to a filter", f"SELECT count(*) FROM {table} a JOIN (SELECT 2 AS x UNION ALL SELECT 3) b ON a.z=b.x")
        compare(a, client, endpoints, "wide AVG and all-null group",
                f"SELECT k,avg(x),sum(x),count(x),avg(z) {source} GROUP BY k ORDER BY k")
        compare(a, client, endpoints, "empty average",
                f"SELECT avg(x),count(*) FROM {table} WHERE z=513")
        compare(a, client, endpoints, "mixed multiplicity above scan budget",
                f"SELECT count(DISTINCT k),sum(x) {source}", distributed=False)
        compare(a, client, endpoints, "multiple keys", f"SELECT k,z,min(x),count(x) {source} GROUP BY k,z ORDER BY k,z")
        compare(a, client, endpoints, "residual filter", f"SELECT k,count(*) {source} AND x < z GROUP BY k ORDER BY k")
        compare(a, client, endpoints, "empty groups", f"SELECT k,count(*) FROM {table} WHERE z=513 GROUP BY k ORDER BY k")
        failed, _ = invoke(a.binary, client, f"SELECT x,count(*) {source} GROUP BY x", a.workers, endpoints, loss=True)
        if "exceeds 65536 groups" not in failed.stderr:
            raise RuntimeError(failed.stderr)
        print("ok oversized gather rejected without partial output")

        arrivals = threading.Barrier(2, timeout=10)
        first, second = [], []
        with gateway(left, arrivals, first, truncate=True) as x, gateway(right, arrivals, second) as y:
            compare(a, client, (x, y), "HAVING after retry", having)
        if arrivals.broken or len(first) != 2 or len(second) != 1:
            raise RuntimeError("expected concurrent requests and a retry only for the truncated response")
        if not all(k for k, _ in first) or first[0][0] == first[1][0] or first[0][1] != first[1][1]:
            raise RuntimeError("retry must have a fresh query ID and the same SQL")
        paths = [re.findall(rb"'([^']+\.parquet)'", results[0][1]) for results in (first, second)]
        assigned = paths[0] + paths[1]
        expected = {os.fsencode(p) for p in (folder / "t" / "data").glob("*.parquet")}
        if not all(paths) or len(assigned) != files or set(assigned) != expected:
            raise RuntimeError("worker batches must cover every data file exactly once")
        print("ok concurrent dispatch, disjoint file coverage and one retry with a fresh ID")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("binary", type=Path)
    parser.set_defaults(workers=4, files=4, rows=250000)
    args = parser.parse_args()
    args.binary = args.binary.resolve(strict=True)
    with reap_engines(), tempfile.TemporaryDirectory() as directory:
        check(args, Path(directory).resolve())
