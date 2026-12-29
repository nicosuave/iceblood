#!/usr/bin/env python3
"""Mixed local and HTTP Parquet file lists across 1, 4, 8 and 16 workers, compared with DuckDB.

    python3 mixed_sources.py path/to/iceblood [SEED [ROUNDS]]

Serves Parquet files over a local HTTP range server and queries random mixes of local paths and
HTTP URLs with few (1, 4, 10) and many (40, 64) row groups under a per-query timeout.
"""

import csv
import io
import os
import random
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

TIMEOUT_S = 20
WORKERS = (1, 4, 8, 16)


class RangeServer(ThreadingHTTPServer):
    request_queue_size = 256
    daemon_threads = True

    def handle_error(self, *args):
        pass


def start_server(root):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def _serve(self, send_body):
            name = os.path.basename(self.path.split("?", 1)[0])
            path = os.path.join(root, name)
            if not os.path.isfile(path):
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            size = os.path.getsize(path)
            lo, hi = 0, size - 1
            rng = self.headers.get("Range")
            if rng and rng.startswith("bytes="):
                a, b = rng[6:].split("-", 1)
                if a == "":
                    lo, hi = max(size - int(b), 0), size - 1
                else:
                    lo, hi = int(a), min(int(b) if b else size - 1, size - 1)
                code = 206
            else:
                code = 200
            length = hi - lo + 1
            self.send_response(code)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("ETag", f'"{os.stat(path).st_mtime_ns}-{size}"')
            self.send_header("Content-Length", str(length))
            if code == 206:
                self.send_header("Content-Range", f"bytes {lo}-{hi}/{size}")
            self.end_headers()
            if send_body:
                with open(path, "rb") as f:
                    f.seek(lo)
                    self.wfile.write(f.read(length))

        def do_GET(self):
            self._serve(True)

        def do_HEAD(self):
            self._serve(False)

    srv = RangeServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def write_rg_file(path, rgs, rows_per_rg, offset):
    schema = pa.schema([
        pa.field("g", pa.int64()),
        pa.field("a", pa.int64()),
        pa.field("k", pa.int64()),
        pa.field("s", pa.string()),
    ])
    with pq.ParquetWriter(path, schema, compression="snappy") as w:
        for rg in range(rgs):
            base = offset + rg * rows_per_rg
            batch = pa.table({
                "g": pa.array([rg] * rows_per_rg, type=pa.int64()),
                "a": pa.array([base + j for j in range(rows_per_rg)], type=pa.int64()),
                "k": pa.array([(base + j) % 97 for j in range(rows_per_rg)], type=pa.int64()),
                "s": pa.array([f"v{(base + j) % 23}" for j in range(rows_per_rg)], type=pa.string()),
            }, schema=schema)
            w.write_table(batch, row_group_size=rows_per_rg)


def run_iceblood(binary, sql, workers):
    env = {k: v for k, v in os.environ.items() if k.lower() not in ("http_proxy", "https_proxy", "all_proxy")}
    env.update(NO_PROXY="127.0.0.1", no_proxy="127.0.0.1")
    try:
        p = subprocess.run(
            [binary, "--no-init", "--workers", str(workers), sql],
            capture_output=True, text=True, timeout=TIMEOUT_S, env=env,
        )
    except subprocess.TimeoutExpired:
        return None, f"timed out after {TIMEOUT_S}s (workers={workers})"
    if p.returncode != 0:
        return None, f"exit {p.returncode}: {(p.stderr or p.stdout).strip()[-300:]}"
    rows = list(csv.reader(io.StringIO(p.stdout)))
    if not rows:
        return None, "empty output"
    return sorted(rows[1:]), None


def run_duckdb(con, sql):
    res = con.execute(sql).fetchall()
    return sorted([["" if v is None else str(v) for v in row] for row in res])


def main():
    binary = os.path.abspath(sys.argv[1])
    seed = int(sys.argv[2]) if len(sys.argv) > 2 else 1
    rounds = int(sys.argv[3]) if len(sys.argv) > 3 else 12
    rng = random.Random(seed)
    bad = 0
    total = 0

    with tempfile.TemporaryDirectory(prefix="iceblood-mixed-") as root:
        specs = [("rg1.parquet", 1, 200, 0), ("rg4.parquet", 4, 200, 10_000), ("rg10.parquet", 10, 200, 20_000),
                 ("rg40.parquet", 40, 200, 30_000), ("rg64.parquet", 64, 200, 50_000)]
        for name, rgs, per_rg, off in specs:
            write_rg_file(os.path.join(root, name), rgs, per_rg, off)

        srv = start_server(root)
        port = srv.server_port
        con = duckdb.connect()
        try:
            def local(n): return os.path.join(root, n)
            def http(n): return f"http://127.0.0.1:{port}/{n}"

            cases = []
            # Explicit reproducers: local multi-RG + remote in both orders across all worker counts.
            for w in WORKERS:
                cases.append((w, [("local", "rg40.parquet"), ("http", "rg10.parquet")], "select count(*), sum(a) from {src} where g < 40"))
                cases.append((w, [("http", "rg10.parquet"), ("local", "rg40.parquet")], "select count(*), sum(a) from {src} where g < 40"))
                cases.append((w, [("local", "rg64.parquet"), ("http", "rg4.parquet")], "select count(*), sum(a) from {src} where g < 60"))

            names = [n for n, _, _, _ in specs]
            templates = [
                "select count(*), sum(a) from {src}",
                "select count(*), sum(a) from {src} where g < 40",
                "select count(*), sum(a) from {src} where g between 3 and 25 and k < 50",
                "select g % 7 as b, count(*), sum(a) from {src} group by 1",
                "select s, count(*), min(a), max(a) from {src} where k = 17 group by 1",
                "select g, a, s from {src} where g >= 10 order by a desc limit 10",
            ]
            for i in range(rounds):
                w = WORKERS[i % len(WORKERS)]
                k = rng.randint(2, 4)
                picked = [rng.choice(names) for _ in range(k)]
                # Always include at least one large-RG local file and one HTTP file.
                picked[0] = rng.choice(["rg40.parquet", "rg64.parquet"])
                kinds = ["local", "http"] + [rng.choice(["local", "http"]) for _ in range(k - 2)]
                rng.shuffle(kinds)
                files = list(zip(kinds, picked))
                rng.shuffle(files)
                cases.append((w, files, rng.choice(templates)))

            for w, files, tmpl in cases:
                total += 1
                ours_list = ", ".join(f"'{local(n) if kind == 'local' else http(n)}'" for kind, n in files)
                duck_list = ", ".join(f"'{local(n)}'" for _, n in files)
                ours_sql = tmpl.format(src=f"read_parquet([{ours_list}])")
                duck_sql = tmpl.format(src=f"read_parquet([{duck_list}])")
                got, err = run_iceblood(binary, ours_sql, w)
                want = run_duckdb(con, duck_sql)
                if err is not None:
                    bad += 1
                    print(f"FAIL workers={w} {files}: {err}\n  sql: {ours_sql}", flush=True)
                elif got != want:
                    bad += 1
                    print(f"BAD workers={w} {files}: got {got[:3]} != want {want[:3]}\n  sql: {ours_sql}", flush=True)
        finally:
            srv.shutdown()
            srv.server_close()

    print(f"seed {seed}: {total} queries across workers {WORKERS}, {bad} bad")
    sys.exit(bad > 0)


if __name__ == "__main__":
    main()
