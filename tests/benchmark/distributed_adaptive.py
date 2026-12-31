"""Read a single CTE through several remote aliases and choose layouts from observed sizes."""
import argparse
from contextlib import ExitStack
import os
from pathlib import Path
import re
import secrets
import subprocess
import tempfile

from distributed import invoke, reap_engines, server, snapshot


def cases(table):
    # Both readers consume the same six thousand groups but may address different columns.
    group = f"SELECT k,count(*) n FROM {table} GROUP BY k"
    shared = f"WITH g AS MATERIALIZED ({group})"
    yield "fork", f"""{shared} SELECT a.k,a.n,b.n FROM g a JOIN g b ON a.k=b.k ORDER BY 1""", [
        "remote table: stage 0, group, 2 readers, 6000 rows", "distributed graph: 2 stages, 2 scan tasks"
    ], ["reuse", "reuse"]
    yield "different keys", f"""{shared} SELECT a.k,a.n,b.n FROM g a LEFT JOIN g b ON a.n=b.k ORDER BY 1""", [
        "remote table: stage 0, group, 2 readers, 6000 rows", "distributed graph: 2 stages, 2 scan tasks"
    ], ["rehash", "reuse"]
    yield "sparse", f"""WITH g AS MATERIALIZED (SELECT k,count(*) n FROM {table} WHERE k<31 GROUP BY k)
        SELECT a.k,a.n,b.n FROM g a LEFT JOIN g b ON a.n=b.k ORDER BY 1""", [
        "remote table: stage 0, group, 2 readers, 31 rows",
        r"adaptive stage: join, 62 rows, \d+ bytes, 1 owners"
    ], ["coalesce", "coalesce"]
    yield "regroup", f"""SELECT k, max(n) FROM (SELECT k,v,count(*) n FROM {table} GROUP BY k,v) g
        GROUP BY k ORDER BY k""", [
        "remote table: stage 0, group, 1 readers", "distributed graph: 2 stages, 2 scan tasks"
    ], ["reuse"]
    yield "window", f"""SELECT k,n,row_number() OVER (PARTITION BY n ORDER BY k)
        FROM ({group}) g ORDER BY k""", [
        "remote table: stage 0, group, 1 readers, 6000 rows", "adaptive stage: window, 6000 rows"
    ], ["reuse"]
    yield "sets", f"""SELECT k FROM ({group}) a EXCEPT ALL SELECT v FROM {table} ORDER BY 1""", [
        "adaptive stage: set,", "distributed graph:"
    ], ["reuse"]
    yield "HAVING before a fork", f"""WITH g AS MATERIALIZED ({group} HAVING count(*) > 3)
        SELECT a.k,a.n,b.n FROM g a JOIN g b ON a.k=b.k ORDER BY 1""", [
        "remote table: stage 1, filter, 2 readers, 6000 rows", "distributed graph: 3 stages, 2 scan tasks"
    ], ["reuse"] * 3
    yield "HAVING with empty output", f"""WITH g AS MATERIALIZED ({group} HAVING count(*) > 4)
        SELECT a.k,a.n,b.n FROM g a JOIN g b ON a.k=b.k ORDER BY 1""", [
        "remote table: stage 1, filter, 2 readers, 0 rows", "distributed graph: 3 stages, 2 scan tasks"
    ], ["reuse", "coalesce", "coalesce"]
    yield "computed projection", f"""WITH g AS MATERIALIZED (SELECT k,count(*)%3 n FROM {table} GROUP BY k)
        SELECT a.k,a.n,b.n FROM g a JOIN g b ON a.k=b.k ORDER BY 1""", [
        "remote table: stage 1, project, 2 readers, 6000 rows", "distributed graph: 3 stages, 2 scan tasks"
    ], ["reuse"] * 3
    yield "UNION ALL", f"""{shared} SELECT n,k FROM g UNION ALL SELECT n,k FROM g ORDER BY 1,2""", [
        "remote table: stage 0, group, 2 readers, 6000 rows", "adaptive stage: set, 12000 rows"
    ], ["reuse", "reuse"]
    # Hidden full-join validation columns must be dropped before the next read.
    yield "FULL JOIN then group", f"""{shared} SELECT a.k,max(b.n) FROM g a FULL JOIN g b ON a.n=b.k
        GROUP BY a.k ORDER BY a.k""", [
        "remote table: stage 1, join, 1 readers, 11999 rows", "distributed graph: 3 stages, 2 scan tasks"
    ], ["rehash", "reuse", "reuse"]
    yield "three readers", f"""{shared} SELECT k,n FROM g EXCEPT
        SELECT n,k FROM g INTERSECT SELECT k,n FROM g ORDER BY 1,2""", [
        "remote table: stage 0, group, 3 readers, 6000 rows",
        "remote table: stage 1, set, 1 readers, 1 rows", "distributed graph: 3 stages, 2 scan tasks"
    ], ["reuse", "rehash", "rehash", "reuse"]
    nullable = f"WITH g AS MATERIALIZED (SELECT k,count(*) n,min(v) x FROM {table} GROUP BY k)"
    yield "compound null-safe key", f"""{nullable}
        SELECT b.k,a.x,b.x,a.k FROM g a FULL JOIN g b ON a.x IS NOT DISTINCT FROM b.x AND a.k=b.k
        ORDER BY 1,2,3,4""", [
        "remote table: stage 0, group, 2 readers, 6000 rows", "distributed graph: 2 stages, 2 scan tasks"
    ], ["reuse", "reuse"]
    yield "nested readers", f"""{nullable}, h AS MATERIALIZED (SELECT n,max(k) k FROM g GROUP BY n)
        SELECT h.k,h.n,g.x FROM h JOIN g ON h.k=g.k ORDER BY 1""", [
        "remote table: stage 0, group, 2 readers, 6000 rows",
        "remote table: stage 1, group, 1 readers, 1 rows", "distributed graph: 3 stages, 2 scan tasks"
    ], ["rehash", "reuse", "reuse"]
    yield "wide SUM stays local between stages", f"""WITH g AS MATERIALIZED (SELECT k,sum(v) n FROM {table} GROUP BY k)
        SELECT a.k,a.n,b.n FROM g a JOIN g b ON a.k=b.k ORDER BY 1""", [], []


def fixture(a, env, folder):
    invoke(a.binary, env, """CREATE TABLE t(k BIGINT,v BIGINT);
        INSERT INTO t SELECT i%6000,CASE WHEN i%7<>0 AND i%20<>0 THEN i%7 END FROM range(0,12000) t(i);
        INSERT INTO t SELECT i%6000,CASE WHEN i%7<>0 AND i%20<>0 THEN i%7 END FROM range(12000,24000) t(i)""",
        a.workers, folder=folder)
    return snapshot(folder)


def check(a, folder):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ICEBERG_CATALOG_", "ICEBLOOD_", "OTEL_"))}
    token = secrets.token_hex(24)
    root = folder / "shared"
    root.mkdir(mode=0o700)
    table = fixture(a, env, folder)
    with ExitStack() as stack:
        servers = [stack.enter_context(server(a, dict(env, ICEBLOOD_TOKEN=token), extra=["--exchange-root", root]))
                   for _ in range(2)]
        cmd = [a.binary, "--no-init", "--stats", "--workers", "2", "--memory", "512",
               "--distributed", ",".join(url for url, _ in servers), "--exchange-dir", root,
               "--worker-writes", "--adaptive-stages"]
        for name, sql, signals, reads in cases(table):
            reference, _ = invoke(a.binary, env, sql, a.workers)
            for flags in ([], ["--typed-fragments", "--reuse-partitions"]):
                run = subprocess.run([*cmd, *flags, sql], text=True, capture_output=True, timeout=90,
                                     env=dict(env, ICEBLOOD_WORKER_TOKEN=token))
                actual = re.findall(r"^remote read: stage \d+, (\w+),", run.stderr, re.M)
                if (run.returncode or run.stdout != reference.stdout or any(root.iterdir()) or
                        sorted(actual) != sorted(reads) or bool(signals) != ("distributed graph:" in run.stderr) or
                        any(not re.search(pattern, run.stderr) for pattern in signals)):
                    raise RuntimeError(f"{name} {flags} differed, used wrong layout, or leaked runs\n{run.stderr}")
            print("ok", name, len(reference.stdout.splitlines()) - 1, "rows", reads)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    args.binary = args.binary.resolve(strict=True)
    args.workers = 4
    with reap_engines(), tempfile.TemporaryDirectory() as d:
        check(args, Path(d).resolve())
