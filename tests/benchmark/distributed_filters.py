"""Compare complete join results and inspect build receipts and probe counts."""
import argparse
from contextlib import ExitStack
import os
from pathlib import Path
import re
import secrets
import subprocess
import tempfile

from distributed import invoke, reap_engines, server, snapshot


def check(a, folder):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ICEBERG_CATALOG_", "ICEBLOOD_", "OTEL_"))}
    token = secrets.token_hex(24)
    root = folder / "shared"
    root.mkdir(mode=0o700)
    tables = []
    for name, n, key in [("big", 2000, "CASE WHEN i%997<>0 THEN i-1000 END"),
                         ("small", 30, "CASE WHEN i%11<>0 THEN i%5-7 END")]:
        dest = folder / name
        dest.mkdir()
        invoke(a.binary, env, f"""CREATE TABLE t(k BIGINT, id BIGINT);
               INSERT INTO t SELECT {key}, i FROM range({n}) r(i);
               INSERT INTO t SELECT {key}, i+{n} FROM range({n}) r(i)""", a.workers, folder=dest)
        tables.append(snapshot(dest))
    big, small = tables
    with ExitStack() as stack:
        hosts = [stack.enter_context(server(a, dict(env, ICEBLOOD_TOKEN=token),
                                            extra=["--exchange-root", root])) for _ in range(2)]
        cmd = [a.binary, "--no-init", "--stats", "--workers", "2", "--memory", "512",
               "--distributed", ",".join(url for url, _ in hosts), "--exchange-dir", root, "--distributed-filters"]
        for name, sql, active in [
            ("residual", f"SELECT a.id,b.id FROM {big} a JOIN {small} b ON a.k=b.k AND a.id>b.id ORDER BY 1,2", True),
            ("nullable", f"SELECT a.id,b.id FROM {big} a JOIN {small} b ON a.k IS NOT DISTINCT FROM b.k ORDER BY 1,2", True),
            ("preserved", f"SELECT a.id,b.id FROM {small} a LEFT JOIN {big} b ON a.k=b.k ORDER BY 1,2", True),
            ("semi", f"SELECT a.id FROM {big} a SEMI JOIN {small} b ON a.k=b.k ORDER BY 1", True),
            ("full", f"SELECT a.id,b.id FROM {big} a FULL JOIN {small} b ON a.k=b.k ORDER BY 1,2", False),
            ("nullable anti", f"SELECT id FROM {big} WHERE k NOT IN (SELECT k FROM {small}) ORDER BY 1", False),
        ]:
            reference, _ = invoke(a.binary, env, sql, a.workers)
            for flags in ([], ["--worker-writes", "--typed-fragments"]):
                run = subprocess.run([*cmd, *flags, sql], text=True, capture_output=True, timeout=90,
                                     env=dict(env, ICEBLOOD_WORKER_TOKEN=token))
                found = re.findall(r"^exchange filter: input (\d+), (\d+) builders, (\d+) nonnull keys, (\d+) probe rows", run.stderr, re.M)
                if (run.returncode or run.stdout != reference.stdout or bool(found) != active
                        or "distributed exchange:" not in run.stderr or any(root.iterdir())):
                    raise RuntimeError(f"{name} {flags} failed, differed, used wrong plan or leaked files\n{run.stderr}")
                if active and (len(found) != 1 or found[0][1] != "2" or int(found[0][-1]) >= 100):
                    raise RuntimeError(f"did not reduce probe on {name}: {run.stderr}")
            print("ok", name, found or "unfiltered")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    args.binary = args.binary.resolve(strict=True)
    args.workers = 4
    with reap_engines(), tempfile.TemporaryDirectory() as d:
        check(args, Path(d).resolve())
