#!/usr/bin/env python3
"""Check NULL-aware joins and scalar cardinality with two real workers.

    python3 tests/benchmark/distributed_operator_matrix.py ./iceblood

Both executions must agree with the SQL truth table, including duplicates.
Check producer receipts as well as the final placement reported by --stats.
"""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import tempfile

from distributed import invoke, reap_engines, server, snapshot
from distributed_stream import MARKER, gateway


def tables(a, env, folder):
    probe, build = folder / "probe", folder / "build"
    probe.mkdir()
    build.mkdir()
    # Both files probe the same keys. Key 2 and NULL route to opposite owners.
    invoke(a.binary, env, """create table t(id bigint, k bigint);
        insert into t values (1,null),(2,1),(3,2),(4,8);
        insert into t values (5,null),(6,1),(7,2),(8,8)""", a.workers, folder=probe)
    # Both files' bounds cover tags 2..4. Tag 2 is absent, so even the empty build
    # must finish both scans. The heavier file goes first. The three-row
    # file adds the only NULL (tag 4) and a second match for 2 (tag 5).
    invoke(a.binary, env, """create table t(k bigint, tag bigint, v bigint);
        insert into t select case when i=0 then 2 else (hash(i)%1000000)::bigint+100 end,
            case when i=0 then 3 when i%2=1 then 1 else 6 end, i+22
            from range(1024) r(i);
        insert into t values (99,1,0),(null,4,41),(2,5,29)""", a.workers, folder=build)
    return snapshot(probe), snapshot(build)


def ids(numbers):
    return "id\n" + "".join(f"{i}\n" for i in numbers)


def projected(values):
    return "id,answer\n" + "".join(f"{i},{v}\n" for i, v in enumerate(values * 2, 1))


def cases(probe, build):
    # Columns of the mark truth table correspond to NULL, 1, 2 and 8.
    all_ids = range(1, 9)
    misses = (1, 2, 4, 5, 6, 8)
    for name, predicate, rows, anti, negative, mark in [
        ("empty", "tag=2", 0, all_ids, all_ids, ("false", "false", "false", "false")),
        ("nonempty", "tag=3", 1, misses, (2, 4, 6, 8), ("NULL", "false", "true", "false")),
        ("NULL only", "tag=4", 1, all_ids, (), ("NULL", "NULL", "NULL", "NULL")),
        ("late NULL", "tag between 3 and 4", 2, misses, (), ("NULL", "NULL", "true", "NULL")),
    ]:
        sub = f"(select k from {build} where {predicate})"
        yield f"{name} anti", (f"select p.id as id from {probe} p anti join {sub} b "
                               "on p.k=b.k order by p.id"), ids(anti), rows
        yield f"{name} NOT IN", (f"select id from {probe} where k not in {sub} "
                                 "order by id"), ids(negative), rows
        exists = ["false" if i in anti else "true" for i in range(1, 5)]
        yield f"{name} EXISTS mark", (f"select p.id as id,exists(select 1 from {build} b where b.k=p.k "
                                      f"and {predicate}) as answer from {probe} p order by p.id"), projected(exists), None
        yield f"{name} IN mark", (f"select id,k in {sub} as answer from {probe} "
                                  "order by id"), projected(mark), None
        inverted = {"true": "false", "false": "true", "NULL": "NULL"}
        yield f"{name} projected NOT IN", (f"select id,k not in {sub} as answer from {probe} "
                                           "order by id"), projected([inverted[v] for v in mark]), None
        answer = {"true": 1, "false": 0, "NULL": -1}
        yield f"{name} CASE", (f"select id,case (k in {sub}) when true then 1 when false then 0 "
                               f"else -1 end as answer from {probe} order by id"), projected([answer[v] for v in mark]), None

    for name, value, predicate, expected in [
        ("zero", "b.v", "tag=2", projected(["NULL"] * 4)),
        ("one", "b.v", "tag between 3 and 4", projected(["NULL", "NULL", 22, "NULL"])),
        ("two", "b.v", "tag between 3 and 5", None),
        ("two equal values", "b.k", "tag between 3 and 5", None),
    ]:
        sql = (f"select p.id as id,(select {value} from {build} b where b.k=p.k and {predicate}) as answer "
               f"from {probe} p order by p.id")
        yield f"scalar {name}", sql, expected, None


def placement(log, receipts, build_rows, output_rows):
    stages = re.findall(r"^distributed (exchange|gather): (.*)$", log, re.M)
    if build_rows is None:
        # An independently distributed scan below a local mark or single
        # join is safe. A partitioned join would lose global information.
        if receipts or any(kind == "exchange" or not stage.endswith("(scan)") for kind, stage in stages):
            raise RuntimeError(f"expected a local join, got {stages} and receipts {receipts}")
        return "local join" + "".join(f", {kind} scan" for kind, _ in stages)
    if sorted(r[1:] for r in receipts) != [(0, 4), (1, 4), (2, 1024), (3, 3)] or {r[0] for r in receipts} != {0, 1}:
        raise RuntimeError(f"wrong (worker, producer, file rows) receipts {receipts}")
    owners = 0 if not output_rows else 2
    expected = (rf"4 producers, {owners} owners, {8 + build_rows} input rows, "
                rf"\d+ spill bytes, {output_rows} result rows \(join\)")
    if len(stages) != 1 or stages[0][0] != "exchange" or not re.fullmatch(expected, stages[0][1]):
        raise RuntimeError(f"expected {expected}, got {stages}")
    return stages[0][1]


def check(a, folder):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ICEBERG_CATALOG_", "ICEBLOOD_", "OTEL_"))}
    token = secrets.token_hex(24)
    client = dict(env, ICEBLOOD_WORKER_TOKEN=token)
    root = folder / "exchange"
    root.mkdir(mode=0o700)
    probe, build = tables(a, env, folder)
    receipts = []

    def record(worker, path, body, headers):
        if path == "/v1/query" and body.startswith(MARKER):
            task = json.loads(body[len(MARKER):])
            receipts.append((worker, task["index"], task["max_rows"]))
        return False

    with ExitStack() as stack:
        urls = []
        for i in range(2):
            url, _ = stack.enter_context(server(a, dict(env, ICEBLOOD_TOKEN=token), extra=["--exchange-root", root]))
            urls.append(stack.enter_context(gateway(url.removeprefix("http://"), i, root, cut=record)))
        # A two-BIGINT producer needs 24 MiB plus five Arrow frames.
        # Allow exactly one producer per wave so the small build file is last.
        cmd = [a.binary, "--no-init", "--stats", "--workers", "2", "--memory", "55", "--cache-memory", "4"]
        flags = ["--distributed", ",".join(urls), "--exchange-dir", root, "--worker-writes", "--typed-fragments"]
        for name, sql, expected, build_rows in cases(probe, build):
            receipts.clear()
            for mode, extra in [("local", []), ("distributed", flags)]:
                run = subprocess.run([*cmd, *extra, sql], env=client if extra else env,
                                     capture_output=True, text=True, timeout=90)
                if expected is None:
                    ok = (run.returncode == 1 and not run.stdout and "distributed worker:" not in run.stderr
                          and "a scalar subquery gave more than one row" in run.stderr)
                else:
                    ok = run.returncode == 0 and run.stdout == expected
                if not ok or any(root.iterdir()):
                    raise RuntimeError(f"{name} {mode} failed or leaked files\n{sql}\nexpected {expected!r}, "
                                       f"got {run.stdout!r} (exit {run.returncode})\n{run.stderr}")
            try:
                stage = placement(run.stderr, receipts, build_rows, len(run.stdout.splitlines()) - 1)
            except RuntimeError as exc:
                raise RuntimeError(f"{name}: {exc}\n{sql}\n{run.stderr}") from exc
            print("ok", name, stage)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    args.binary = args.binary.resolve(strict=True)
    args.workers = 2
    with reap_engines(), tempfile.TemporaryDirectory() as directory:
        check(args, Path(directory).resolve())
