"""Replan on a changed Iceberg snapshot without opening a speculative native cursor."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time

from tables import lifecycle


def checks(binary, path):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        env = {"PATH": os.environ["PATH"], "HOME": tmp, "NO_PROXY": "127.0.0.1"}
        command = [binary, "--no-init", "--workers", "4", "--mode", "jsonlines"]
        subprocess.run([*command, "--folder", root, "create table s.t (n bigint); "
                        "insert into s.t values (2); insert into s.t values (3)"],
                       env=env, check=True, stdout=subprocess.DEVNULL, timeout=30)

        # Each CLI process warms its cache on v2. The catalog advances to v3
        # on the conditional request, regardless of when the validator runs.
        class Catalog(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def do_GET(self):
                if self.path.startswith("/v1/config"):
                    self.reply({"defaults": {}, "overrides": {}})
                elif self.path.split("?")[0] == "/v1/namespaces/s/tables/t":
                    version = "v3" if self.headers.get("If-None-Match") == '"v2"' else "v2"
                    if version == "v3":
                        # Give a premature cursor time to run before cancellation.
                        time.sleep(0.05)
                    doc = root / "s/t/metadata" / f"{version}.metadata.json"
                    self.reply({"metadata-location": str(doc), "metadata": json.loads(doc.read_text())}, version)
                else:
                    self.send_error(404)

            def reply(self, body, version=None):
                data = json.dumps(body).encode()
                self.send_response(200)
                if version:
                    self.send_header("ETag", f'"{version}"')
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        with ThreadingHTTPServer(("127.0.0.1", 0), Catalog) as server:
            thread = threading.Thread(target=server.serve_forever, args=(0.05,))
            thread.start()
            try:
                profile = root / "query.json"
                warm = (f"attach '' as k (type iceberg, uri 'http://127.0.0.1:{server.server_port}', "
                        "authorization_type 'none'); select sum(n) as n from k.s.t; ")
                for sql, expected in [
                    ("select sum(n+i) as n from k.s.t cross join native_rows(2)", 12),
                    ("with q as materialized (select i from native_rows(2)) "
                     "select sum(n+a.i) as n from k.s.t, q a join q b on a.i=b.i", 12),
                    ("select sum(n)+(select sum(i) from native_rows(2)) as n from k.s.t", 6),
                    ("select sum(i) as n from (select sum(n)::bigint as x from k.s.t) t, native_rows(t.x)", 10),
                ]:
                    p = subprocess.run([*command, "--extension", path, "--profile-output", profile, warm + sql],
                                       env=env, text=True, capture_output=True, timeout=30)
                    if p.returncode or [json.loads(line) for line in p.stdout.splitlines()] != [{"n": 2}, {"n": expected}]:
                        raise AssertionError(f"{sql}\n{p.stderr}\n{p.stdout}")
                    lifecycle(p, 1, 2, 1)
                    # A fresh load alone could give the right answer and the same callback counts.
                    statement = json.loads(profile.read_text().splitlines()[-1])["spans"][0]
                    phases = [s["name"] for s in statement["spans"]]
                    if phases.count("open tables") != 2 or phases.count("run") != 1:
                        raise AssertionError(f"{sql}: expected two plans and one execution, got {phases}")
            finally:
                server.shutdown()
                thread.join()
