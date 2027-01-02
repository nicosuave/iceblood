"""Tables that two workers share although they are named through --folder, a view or a REST catalog, each compared with one node,
and those that have to stay on one node, for which --stats says why.

    python3 tests/benchmark/distributed_tables.py ./iceblood

The catalog is a few lines below: it only answers reads, over the folder's own metadata files."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import threading

from distributed import invoke, server


class Args:
    def __init__(self, binary): self.binary, self.workers = binary, 2


def catalog(lake):
    """Table `lent.t` is table `free.t` with credentials that only the catalog's answer has."""
    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        def log_message(self, *_): pass
        def say(self, status, what):
            b = json.dumps(what).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            if self.command != "HEAD": self.wfile.write(b)
        def do_HEAD(self): self.do_GET()
        def do_GET(self):
            parts = self.path.split("?")[0].strip("/").split("/")
            if parts == ["v1", "config"]: return self.say(200, {"defaults": {}, "overrides": {}})
            if parts == ["v1", "namespaces"]: return self.say(200, {"namespaces": [["free"], ["lent"]]})
            if len(parts) == 3: return self.say(200, {"namespace": [parts[2]], "properties": {}})
            if len(parts) == 5 and parts[3] == "tables" and (lake / parts[4] / "metadata").is_dir():
                at = lake / parts[4] / "metadata"
                file = at / f"v{(at / 'version-hint.text').read_text().strip()}.metadata.json"
                out = {"metadata-location": str(file), "metadata": json.loads(file.read_text()), "config": {}}
                if parts[2] == "lent": out["storage-credentials"] = [{"prefix": "s3://elsewhere/", "config": {"s3.access-key-id": "a", "s3.secret-access-key": "b"}}]
                return self.say(200, out)
            self.say(404, {"error": {"message": "no such table", "type": "NoSuchTableException", "code": 404}})
    h = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=h.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{h.server_address[1]}"


def main():
    a = Args(os.path.abspath(sys.argv[1]))
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ICEBERG_CATALOG_", "ICEBLOOD_", "OTEL_"))}
    token = secrets.token_hex(24)
    host, client = dict(env, ICEBLOOD_TOKEN=token), dict(env, ICEBLOOD_WORKER_TOKEN=token)
    bad = 0
    with tempfile.TemporaryDirectory() as tmp:
        lake, shared = Path(tmp).resolve() / "lake", Path(tmp) / "shared"
        shared.mkdir()
        ddl = ["CREATE TABLE t(id BIGINT, g BIGINT, s TEXT)", "CREATE TABLE e(id BIGINT)"]
        for i in range(4): ddl.append(f"INSERT INTO t SELECT i, i % 8, 's' || i % 5 FROM range({i * 50_000}, {(i + 1) * 50_000}) r(i)")
        ddl += ["DELETE FROM t WHERE id % 1000 = 7", "CREATE VIEW v AS SELECT id, g FROM t WHERE id > 5"]
        invoke(a.binary, env, ";".join(ddl), 4, folder=lake)
        uri = catalog(lake)
        folder, relative = ["--folder", lake], ["--folder", os.path.relpath(lake)]
        rest = []
        group = "SELECT g, count(*), sum(id) FROM {} GROUP BY g ORDER BY g"
        # The query, how its names are found, and how a line of --stats has to begin. Empty: no line may say that it was distributed.
        cases = [
            (group.format("t"), folder, "distributed gather:"), (group.format("t"), relative, "distributed gather:"),
            (group.format("v"), folder, "distributed gather:"),
            (group.format("free.t"), rest, "distributed gather:"),
            (group.format("lent.t"), rest, "local: workers can't open lent.t:"),
            ("SELECT count(*), sum(a.id) FROM t a JOIN t b ON a.id = b.id WHERE b.g < 3", folder, "distributed exchange:"),
            ("SELECT count(*), sum(a.id) FROM free.t a JOIN free.t b ON a.id = b.id WHERE b.g < 3", rest, "distributed exchange:"),
            ("SELECT count(*), sum(id) FROM e", folder, "local: e is empty"),
            (group.format("t AT (TIMESTAMP => now())"), folder, ""),
        ]
        with server(a, host, extra=["--exchange-root", shared]) as (u, _), server(a, host, extra=["--exchange-root", shared]) as (v, _):
            for sql, names, want in cases:
                found = {} if names else {"ICEBERG_CATALOG_URI": uri}
                base = [a.binary, "--no-init", "--workers", "4", "--stats", *map(str, names)]
                more = ["--distributed", f"{u},{v}"]
                if "exchange" in want: more += ["--exchange-dir", str(shared), "--worker-writes", "--partial-aggregates", "--replicated-joins", "--always-split"]
                one = subprocess.run([*base, sql], env=env | found, capture_output=True, text=True, timeout=60)
                two = subprocess.run([*base, *more, sql], env=client | found, capture_output=True, text=True, timeout=60)
                said = [l for l in two.stderr.splitlines() if l.startswith(("distributed", "local", "iceblood"))]
                ok = one.returncode == two.returncode == 0 and one.stdout == two.stdout and (any(l.startswith(want) for l in said) if want else not any(l.startswith("distributed") for l in said))
                print("ok" if ok else "FAILED", names[:1], sql[:70], said, "" if ok else (one.stderr[-300:], one.stdout == two.stdout), flush=True)
                bad += not ok
    sys.exit(1 if bad else 0)


if __name__ == "__main__": main()
