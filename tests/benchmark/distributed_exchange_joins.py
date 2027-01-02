#!/usr/bin/env python3
"""Check multi-input joins, including the measured broadcast limit, on three engines."""
import argparse
from contextlib import ExitStack
import os
from pathlib import Path
import re
import secrets
import subprocess
import tempfile

from distributed import engines, invoke, reap_engines, server, snapshot


def check(a, folder):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ICEBERG_CATALOG_", "ICEBLOOD_", "OTEL_"))}
    token = secrets.token_hex(24)
    client = dict(env, ICEBLOOD_WORKER_TOKEN=token)
    root = folder / "shared"
    root.mkdir()
    extra = ["--exchange-root", root] if a.worker_writes else []
    flags_write = ["--worker-writes"] if a.worker_writes else []

    def table(name, fields, query):
        path = folder / name
        path.mkdir()
        # Give each producer one file. A single known row group stays intact.
        statements = [f"CREATE TABLE t({fields})"]
        for i in range(3):
            part, replacements = re.subn(r"range\((\d+)\)", rf"range({i},\1,3)", query)
            if replacements != 1:
                raise ValueError("expected one generator per table")
            statements.append("INSERT INTO t " + part)
        invoke(a.binary, env, ";".join(statements), a.workers, folder=path)
        return snapshot(path)

    x = table("x", "id BIGINT,k BIGINT,v BIGINT", """SELECT i,CASE WHEN i%37<>0 THEN i%3301 END,
              i%61 FROM range(9000) r(i)""")
    y = table("y", "id BIGINT,k BIGINT,w BIGINT", """SELECT i,CASE WHEN i%53<>0 THEN i%3301 END,
              i%41 FROM range(8000) r(i)""")
    d = table("d", "id BIGINT,v BIGINT,label VARCHAR", """SELECT i,i%61,
              CASE WHEN i%9<>0 THEN '猫' ELSE 'ß' END FROM range(183) r(i)""")
    z = table("z", "id BIGINT,w BIGINT", "SELECT i,i%41 FROM range(82) r(i)")
    # A narrow hash key with a wide text payload exceeds the 128 MiB coordinator's
    # broadcast allowance after the scan. Each of three producer frames still fits.
    wide = table("wide", "v BIGINT,label VARCHAR", """SELECT i%61,repeat('x',6000)||CAST(i AS VARCHAR)
                 FROM range(3000) r(i)""")
    with ExitStack() as stack:
        hosts = [stack.enter_context(server(a, dict(env, ICEBLOOD_TOKEN=token), extra=extra)) for _ in range(3)]

        def expect(name, sql, dimensions, owners=3, capped=False, reduction=None, pruned=0):
            local, _ = invoke(a.binary, env, sql, a.workers)
            cmd = [a.binary, "--no-init", "--workers", str(a.workers), "--memory", "128", "--cache-memory", "32",
                   "--stats", "--distributed", ",".join(url for url, _ in hosts), "--exchange-dir", root, *flags_write, sql]
            run = subprocess.run(cmd, env=client, text=True, capture_output=True, timeout=90)
            if run.returncode or not local.stdout or run.stdout != local.stdout or any(root.iterdir()):
                raise RuntimeError(f"{name} failed, differed or leaked files\n{run.stderr}")
            stages = re.findall(r"^distributed exchange: (.*)$", run.stderr, re.M)
            shape = f"{3 * (dimensions + 2) - pruned} producers, {owners} owners,"
            note = "exchange broadcast skipped:" if capped else f"exchange broadcast: {dimensions} complete inputs,"
            if (len(stages) != 1 or not stages[0].startswith(shape) or not stages[0].endswith("(join)")
                    or (dimensions and note not in run.stderr)):
                raise RuntimeError(f"{name}: expected {shape} and {note}\n{run.stderr}")
            mode = re.findall(r"^exchange join aggregate: (\d+) joined rows, (\w+) groups$", run.stderr, re.M)
            if [m[1] for m in mode] != ([reduction] if reduction else []):
                raise RuntimeError(f"{name}: expected {reduction} aggregate\n{run.stderr}")
            print("ok", name, stages[0], len(run.stdout.splitlines()) - 1, "rows", *mode)

        expect("three tables", f"""SELECT x.id,y.id,d.id,d.label FROM {d} d JOIN {x} x ON x.v=d.v
               JOIN {y} y ON y.k=x.k AND x.id>y.id WHERE d.label='猫' ORDER BY 1,2,3""", 1)
        expect("four tables", f"""SELECT x.v,z.w,count(*),sum(d.id) FROM {y} y,{d} d,{z} z,{x} x
               WHERE x.k=y.k AND z.w=y.w AND d.v=x.v GROUP BY x.v,z.w ORDER BY 1,2""", 2, reduction="partial")
        expect("null-safe", f"""SELECT count(*) FROM {x} x JOIN {y} y ON x.k IS NOT DISTINCT FROM y.k
               JOIN {d} d ON d.v=x.v""", 1, reduction="partial")
        expect("empty build", f"""SELECT count(*) FROM {x} x,{y} y,{d} d
               WHERE x.k=y.k AND d.v=x.v AND d.id=11 AND d.label='ß'""", 1, owners=0, reduction="partial", pruned=2)
        expect("wide build", f"""SELECT x.id,y.id,d.label FROM {x} x,{y} y,{wide} d
               WHERE x.k=y.k AND x.v=d.v AND x.id<5 ORDER BY 1,2,3""", 1, owners=1, capped=True)
        expect("complete groups", f"""SELECT x.k,count(*),avg(y.id),count(DISTINCT y.w)
               FROM {x} x LEFT JOIN {y} y ON x.k=y.k GROUP BY x.k ORDER BY x.k""", 0, reduction="complete")
        expect("partial groups", f"""SELECT x.v,count(*),sum(y.w),count(x.id) FILTER (WHERE y.id<90)
               FROM {x} x FULL JOIN {y} y ON x.k=y.k GROUP BY x.v ORDER BY x.v""", 0, reduction="partial")
        expect("scalar", f"""SELECT count(*),avg(y.id),sum(x.id),min(x.id)
               FROM {x} x JOIN {y} y ON x.k=y.k AND x.id>y.id""", 0, reduction="partial")
        expect("distinct across owners", f"""SELECT x.v,count(DISTINCT y.w)
               FROM {x} x JOIN {y} y ON x.k=y.k GROUP BY x.v ORDER BY x.v""", 0)
        print("engine PIDs", *(engines(pid) for _, pid in hosts))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--worker-writes", action="store_true")
    args = parser.parse_args()
    args.binary = args.binary.resolve(strict=True)
    args.workers = 6
    with reap_engines(), tempfile.TemporaryDirectory() as directory:
        check(args, Path(directory).resolve())
