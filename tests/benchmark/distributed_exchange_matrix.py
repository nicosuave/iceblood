"""Compare local, gather and exchange execution on deliberately selected integer queries.

    python3 tests/benchmark/distributed_exchange_matrix.py ./iceblood

This is a placement comparison. Fix the inputs, worker pool and invocation for
each query and check the full ordered result before counting any remote work.
"""
import argparse
from collections import Counter
from contextlib import ExitStack
from itertools import zip_longest
import os
from pathlib import Path
import re
import secrets
import subprocess
import tempfile

from distributed import engines, invoke, reap_engines, server, snapshot


def cases(a, b):
    for aggs in [
        "count(*),min(x),max(v),sum(x),avg(x),count(k)",
        "avg(distinct x),sum(distinct x),count(distinct x),sum(v),count(*)",
        "count(distinct v),count(distinct x),avg(x)",
        "count(distinct id) filter(where k>3),avg(v) filter(where x<8),sum(x) filter(where k is null)",
        "sum(v),count(distinct v),avg(x)",
    ]:
        for by in ["", "k", "k,v"]:
            stmt = f"SELECT {by + ',' if by else ''}{aggs} FROM {a} WHERE id>7 AND (k>-5 OR x<3)"
            if by:
                stmt += f" GROUP BY {by} ORDER BY {by}"
            yield "aggregate", stmt
    for pred in ["x IS NULL", "k<0 AND x>v", "id IN (5,9,233)", "(v=2 OR v IS NULL)", "id>99999"]:
        yield "aggregate", f"SELECT k,count(*),sum(x),avg(x) FROM {a} WHERE {pred} GROUP BY k ORDER BY k"
        yield "aggregate", f"SELECT count(distinct x),avg(distinct x),sum(x) FROM {a} WHERE {pred}"
    for op in ["JOIN", "LEFT JOIN", "RIGHT JOIN", "FULL JOIN", "ANTI JOIN", "SEMI JOIN"]:
        fields = "l.id" if op in ("ANTI JOIN", "SEMI JOIN") else "l.id,r.id"
        for on in [
            "l.k=r.k AND l.v=r.v",
            "l.k IS NOT DISTINCT FROM r.k AND l.v IS NOT DISTINCT FROM r.v",
            "l.k=r.k AND l.x>r.x",
            "l.k=r.k AND (l.v<r.v OR l.id=r.id)",
        ]:
            yield "join", f"SELECT {fields} FROM {a} l {op} {b} r ON {on} ORDER BY {fields}"
        yield "join", (f"SELECT {fields} FROM {a} l {op} (SELECT * FROM {b} WHERE id=5) r"
                       f" ON l.k=r.k ORDER BY {fields}")
    for win in ["rank()", "row_number()", "dense_rank()", "sum(x)", "count(x)", "avg(x)", "min(x)", "max(x)"]:
        for frame in ["", " ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW",
                      " ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING"]:
            yield "window", (f"SELECT id,{win} OVER(PARTITION BY k,v ORDER BY x DESC NULLS FIRST,id{frame})"
                             f" AS w FROM {a} ORDER BY id")
    yield "aggregate", f"SELECT k,sum(x) s FROM {a} GROUP BY k HAVING sum(x)>0 ORDER BY s DESC,k LIMIT 10"
    yield "aggregate", f"SELECT DISTINCT k,x FROM {a} ORDER BY k,x"
    yield "window", f"SELECT k,avg(x) OVER(PARTITION BY k) av,id FROM {a} ORDER BY id"
    yield "join", f"SELECT id FROM {a} WHERE k NOT IN (SELECT k FROM {b}) ORDER BY id"
    yield "join", f"SELECT count(*) FROM {a} l JOIN {b} r ON l.k=r.k"
    yield "join", f"SELECT l.k,count(*) FROM {a} l JOIN {b} r ON l.v=r.v GROUP BY l.k ORDER BY l.k"
    for op in ["UNION", "EXCEPT", "EXCEPT ALL", "INTERSECT", "INTERSECT ALL"]:
        for right in ["v,k", "k,v"]:
            yield "set", (f"SELECT k,v FROM {a} WHERE id>40 {op} SELECT {right} FROM {b} "
                          "WHERE id<>50 ORDER BY 1 NULLS FIRST,2 NULLS LAST")
    yield "subquery", (f"WITH x AS MATERIALIZED (SELECT k,sum(v) s FROM {a} GROUP BY k) "
                       "SELECT k,s FROM x WHERE s<(SELECT max(s) FROM x) ORDER BY k")
    yield "subquery", f"SELECT id,v FROM {a} WHERE v>(SELECT min(k) FROM {b} WHERE id>38) ORDER BY id"


def source(a, env, folder, n, files):
    folder.mkdir()
    ddl = ["CREATE TABLE t (k BIGINT,v BIGINT,x BIGINT,id BIGINT)"]
    for i in range(files):
        ddl.append(f"""INSERT INTO t SELECT CASE WHEN i%4<>0 THEN (hash(i)%23)::BIGINT-11 END,
           CASE WHEN i%7<>0 THEN i%19 END,
           CASE WHEN i%5=0 THEN NULL WHEN i%8=0 THEN -9223372036854775807+i
                WHEN i%13=0 THEN 9223372036854775807-i ELSE i%37-19 END,i
                FROM range({i*n},{(i+1)*n}) r(i)""")
    invoke(a.binary, env, ";".join(ddl), a.workers, folder=folder)
    return snapshot(folder)


def placement(log):
    stages = re.findall(r"^distributed (exchange|gather): .*?\((\w+)\)$", log, re.M)
    return ",".join(".".join(x) for x in stages) or "local"


def compare(a, folder):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ICEBERG_CATALOG_", "ICEBLOOD_", "OTEL_"))}
    token = secrets.token_hex(24)
    client = dict(env, ICEBLOOD_WORKER_TOKEN=token)
    root = folder / "share"
    root.mkdir()
    extra = ["--exchange-root", root] if a.worker_writes else []
    flags_write = ["--worker-writes"] if a.worker_writes else []
    left = source(a, env, folder / "a", 353, 4)
    right = source(a, env, folder / "b", 213, 2)
    summary = Counter()
    with ExitStack() as stack:
        hosts = [stack.enter_context(server(a, dict(env, ICEBLOOD_TOKEN=token), extra=extra)) for _ in range(3)]
        for i, (kind, sql) in enumerate(cases(left, right), 1):
            urls = ",".join(url for url, _ in hosts[:2 + i % 2])
            cmd = [a.binary, "--no-init", "--workers", str(2 + i % 3), "--memory", "384",
                   "--cache-memory", "64", "--stats"]
            gather = ["--distributed", urls]
            results = []
            for flags in [[], gather, [*gather, "--exchange-dir", root, *flags_write]]:
                run = subprocess.run([*cmd, *flags, sql], env=client if flags else env,
                                     capture_output=True, text=True, timeout=90)
                if run.returncode or not run.stdout or any(root.iterdir()):
                    raise RuntimeError(f"query {i} failed or left files: {sql}\n{run.stderr}")
                if results and run.stdout != results[0].stdout:
                    for j, (old, new) in enumerate(zip_longest(results[0].stdout.splitlines(), run.stdout.splitlines())):
                        if old != new:
                            raise RuntimeError(f"query {i}, row {j}: {old!r} != {new!r}\n{sql}\n{run.stderr}")
                    raise RuntimeError(f"query {i}: CSV differs")
                results.append(run)
            before, after = [placement(run.stderr) for run in results[1:]]
            print(f"{i:2} {kind:9} {before:39} {after}")
            summary[kind, after] += 1
        print("engine PIDs", *(engines(pid) for _, pid in hosts))
    print("matches", sum(summary.values()))
    for (kind, stages), count in sorted(summary.items()):
        print(kind, stages, count)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--worker-writes", action="store_true")
    args = parser.parse_args()
    args.binary = args.binary.resolve(strict=True)
    args.workers = 4
    with reap_engines(), tempfile.TemporaryDirectory() as d:
        compare(args, Path(d).resolve())
