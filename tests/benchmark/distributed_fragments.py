#!/usr/bin/env python3
"""Check negotiated scan fragment dispatch and retained shared runs."""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import secrets
import subprocess
import tempfile

from distributed import reap_engines, server
from distributed_chain_tests import fixture
from distributed_stream import MARKER, gateway


def check(a, directory):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ICEBERG_CATALOG_", "ICEBLOOD_", "OTEL_"))}
    token = secrets.token_hex(24)
    host = dict(env, ICEBLOOD_TOKEN=token)
    client = dict(env, ICEBLOOD_WORKER_TOKEN=token)
    t = fixture(a, env, directory)
    root = directory / "shared"
    root.mkdir(mode=0o700)
    sql = f"""SELECT k,x,n,row_number() OVER (PARTITION BY x,k ORDER BY n) AS rn
              FROM (SELECT k,x,count(*) AS n FROM {t} GROUP BY k,x) g ORDER BY k,x"""
    cmd = [a.binary, "--no-init", "--stats", "--memory", "512", "--workers", "2"]
    local = subprocess.run([*cmd, sql], capture_output=True, text=True, env=env, timeout=60, check=True)
    requests = []

    def record(owner, path, body, headers):
        if path == "/v1/query" and body.startswith(MARKER):
            requests.append((owner, json.loads(body[len(MARKER):])))
        return False

    with ExitStack() as stack:
        address = [stack.enter_context(server(a, host, extra=["--exchange-root", root] if i != 2 else []))[0]
                   for i in range(3)]
        urls = [stack.enter_context(gateway(addr.removeprefix("http://"), i, root, cut=record))
                for i, addr in enumerate(address)]
        for peer in (2, 1):
            run = subprocess.run([*cmd, "--distributed", f"{urls[0]},{urls[peer]}", "--exchange-dir", root,
                                  "--worker-writes", "--distributed-chains", "--typed-fragments",
                                  "--reuse-partitions", sql], capture_output=True, text=True, env=client, timeout=90)
            if any(root.iterdir()):
                raise RuntimeError(f"left a query or failed attempt\n{run.stderr}")
            if peer == 2:
                if not run.returncode or requests or run.stdout or "incompatible worker exchange codec" not in run.stderr:
                    raise RuntimeError(f"expected rejection before dispatch\n{run.stderr}")
                print("ok disabled peer refused before dispatch")
                continue
            if run.returncode or run.stdout != local.stdout or "exchange reuse: 2 tasks" not in run.stderr:
                raise RuntimeError(f"fragment output or placement mismatch\n{run.stderr}")
            scans = [(d, r) for d, r in requests if not r.get("relay")]
            if sorted(d for d, _ in scans) != [0, 1]:
                raise RuntimeError(f"expected two scan producers\n{run.stderr}")
            for _, r in scans:
                f = r["fragment"]
                ids = [c["id"] for c in f["columns"]]
                if (r["statement"] or r["keys"] or r["types"] or f["version"] != 2
                        or f["partition_by"] != ids or len(ids) != 2 or not f["sql"].startswith("SELECT ")):
                    raise RuntimeError("expected unambiguous typed scan and partition IDs")
            print("ok typed scans and retained shared runs", len(run.stdout.splitlines()) - 1, "rows")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    args.binary = args.binary.resolve(strict=True)
    args.workers = 2
    with reap_engines(), tempfile.TemporaryDirectory() as folder:
        check(args, Path(folder).resolve())
