#!/usr/bin/env python3
"""Check both placement and final answers, including more engines than files.

    python3 tests/benchmark/distributed_coverage.py ./iceblood
"""
import argparse
from contextlib import ExitStack
from copy import copy
import os
from pathlib import Path
import re
import secrets
import tempfile

from distributed import engines, invoke, reap_engines, server, snapshot


def insert(start, end):
    return f"""INSERT INTO t SELECT i, CASE WHEN i%10<>0 THEN i%8 END,
                CASE WHEN i%5<>0 THEN i%33 END FROM range({start}, {end}) a(i)"""


def check(a, folder):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ICEBERG_CATALOG_", "ICEBLOOD_", "OTEL_"))}
    token = secrets.token_hex(24)
    client = dict(env, ICEBLOOD_WORKER_TOKEN=token)
    host = dict(env, ICEBLOOD_TOKEN=token)

    totals = []

    def write(sql):
        invoke(a.binary, env, sql, a.workers, folder=folder)
        return snapshot(folder)

    def expect(name, sql, endpoints, kinds, partials=None):
        local, _ = invoke(a.binary, env, sql, a.workers)
        remote, _ = invoke(a.binary, client, sql, a.workers, endpoints)
        if not local.stdout.strip() or local.stdout != remote.stdout:
            raise RuntimeError(f"{name} mismatch\n{local.stdout[:400]}\n{remote.stdout[:400]}")
        markers = re.findall(r"^distributed gather: (\d+) tasks, (\d+) files, (\d+) partial rows, "
                             r"(\d+) IPC bytes \((\w+)\)$", remote.stderr, re.M)
        if [m[4] for m in markers] != kinds or any(int(m[0]) != len(endpoints) for m in markers):
            raise RuntimeError(f"unexpected placement for {name}\n{remote.stderr}")
        if partials is not None and sum(int(m[2]) for m in markers) != partials:
            raise RuntimeError(f"{name} returned unexpected candidate counts {markers}")
        previous = []
        if a.baseline:
            old, _ = invoke(a.baseline, client, sql, a.workers, baseline[:len(endpoints)])
            if old.stdout != local.stdout:
                raise RuntimeError(f"baseline mismatch for {name}")
            previous = re.findall(r"^distributed gather: (\d+) tasks,", old.stderr, re.M)
        totals.append((bool(markers), bool(previous)))
        before = f"baseline {sum(map(int, previous))} tasks" if a.baseline else ""
        current = " + ".join(f"{k} on {n} workers, {f} files, {r} rows, {b} bytes" for n, f, r, b, k in markers)
        print("ok", name, before, current or "local")
        return remote.stdout

    one = write("CREATE TABLE t (id BIGINT, k BIGINT, x BIGINT) WITH "
                "('write.parquet.row-group-size-bytes'='8192', 'write.parquet.compression-codec'='none', "
                "'iceblood.parquet.delta-encodings'='false');" + insert(0, 20003))
    if len(list((folder / "t" / "data").glob("*.parquet"))) != 1:
        raise RuntimeError("the first snapshot should have one file")
    two = write(insert(20003, 50000))
    with ExitStack() as stack:
        (l, p), (r, q), (s, h) = [stack.enter_context(server(a, host)) for _ in range(3)]
        if a.baseline:
            old = copy(a)
            old.binary = a.baseline
            baseline = [stack.enter_context(server(old, host))[0] for _ in range(3)]
        pair = l, r
        trio = l, r, s
        for i, table in enumerate((one, two), 1):
            sql = f"SELECT k,count(*),min(id),max(id),sum(id) FROM {table} WHERE x>1 GROUP BY k ORDER BY k"
            expect(f"three-way split of {i} file(s)", sql, trio, ["aggregate"])
        print("engine PIDs", engines(p), engines(q), engines(h))
        cases = [
            ("scalar distinct", "SELECT count(DISTINCT k) FROM @ WHERE x>10", "distinct"),
            ("distinct rows", "SELECT DISTINCT k FROM @ WHERE x>10 ORDER BY k", "distinct"),
            ("grouped distinct", "SELECT k,count(DISTINCT x) FROM @ WHERE id>47 GROUP BY k ORDER BY k", "distinct"),
            ("two distinct arguments", "SELECT count(DISTINCT x),count(DISTINCT k) FROM @ WHERE id>47", "distinct"),
            ("mixed multiplicity", "SELECT count(DISTINCT k),sum(x),count(*) FROM @ WHERE id>47", "scan"),
            ("weighted AVG", "SELECT k,avg(x) FROM @ WHERE id>50 GROUP BY k ORDER BY k", "aggregate"),
            ("computed sum", "SELECT k,sum(x*id) FROM @ WHERE id>40 GROUP BY k ORDER BY k", "scan"),
            ("projection", "SELECT id,x,k FROM @ WHERE x<3 ORDER BY id", "scan"),
            ("grouped Top-K", "SELECT k,sum(x) FROM @ WHERE x>5 GROUP BY k ORDER BY sum(x) DESC,k LIMIT 3", "aggregate"),
            ("membership", "SELECT k,count(*) FROM @ WHERE x IN (3,7,21) GROUP BY k ORDER BY k", "aggregate"),
            ("disjunction", "SELECT k,count(*) FROM @ WHERE x<2 OR id>49000 GROUP BY k ORDER BY k", "aggregate"),
            ("window input", "SELECT id,k,row_number() OVER(PARTITION BY k ORDER BY id) rn FROM @ WHERE x<3 ORDER BY id", "scan"),
            ("join input", f"SELECT a.k,count(*),sum(b.x) FROM @ a JOIN {one} b ON a.id=b.id WHERE b.x>0 GROUP BY a.k ORDER BY a.k", "scan"),
        ]
        for name, sql, kind in cases:
            expect(name, sql.replace("@", two), pair, [kind])
        expect("top offset", f"SELECT id,x FROM {two} WHERE k>0 ORDER BY x DESC NULLS LAST,id LIMIT 10 OFFSET 3",
               pair, ["top"], partials=26)
        expect("hidden order key", f"SELECT id FROM {two} WHERE k>0 ORDER BY x NULLS FIRST,id DESC LIMIT 10 OFFSET 3",
               pair, ["top"], partials=26)
        expect("union branches", f"SELECT count(*) FROM {two} WHERE x>10 UNION ALL SELECT count(*) FROM {one} WHERE x>10",
               pair, ["aggregate", "aggregate"])
        expect("metadata only", f"SELECT count(*) FROM {two}", pair, [])

        # The group scoring six on each worker loses locally but wins the combined ranking.
        with tempfile.TemporaryDirectory(dir=folder) as tiny:
            ddl = ("CREATE TABLE t (k BIGINT, x BIGINT);"
                   "INSERT INTO t VALUES (1,6),(2,10),(1,NULL),(4,NULL);"
                   "INSERT INTO t VALUES (1,6),(3,10),(4,NULL),(1,0)")
            invoke(a.binary, env, ddl, a.workers, folder=tiny)
            scores = snapshot(Path(tiny))
            ranking = f"SELECT k,sum(x) AS value FROM {scores} GROUP BY k ORDER BY value DESC NULLS LAST,k LIMIT 1"
            winner = expect("globally winning group", ranking, pair, ["aggregate"], partials=6)
            if winner.splitlines()[-1] != "1,12":
                raise RuntimeError("workers discarded the global winner")
            avg = f"SELECT k,avg(x) FILTER(WHERE x<10) FROM {scores} GROUP BY k ORDER BY k"
            means = expect("unequal counts and empty AVG", avg, pair, ["aggregate"])
            if means.splitlines()[1:] != ["1,4.0", "2,NULL", "3,NULL", "4,NULL"]:
                raise RuntimeError("the average must ignore nulls and weight each input row equally")
            distinct = f"SELECT k,sum(DISTINCT x),count(DISTINCT x) FROM {scores} GROUP BY k ORDER BY k"
            values = expect("duplicates across files and null groups", distinct, pair, ["distinct"])
            if values.splitlines()[1:] != ["1,6,2", "2,10,1", "3,10,1", "4,NULL,0"]:
                raise RuntimeError("distinct inputs must preserve all-null groups")

        # Delete on both sides of a split and across file boundaries, then re-read both snapshots.
        removed = [1, 10001, 10002, 20002, 20003, 35001, 35002, 40000]
        new = write("DELETE FROM t WHERE id IN (" + ",".join(map(str, removed)) + ")")
        deletes, _ = invoke(a.binary, env, "SELECT count(*) FROM t.delete_files", a.workers, folder=folder)
        if int(deletes.stdout.splitlines()[-1]) == 0:
            raise RuntimeError("the test requires a delete file")
        for label, table, skip in (("pinned", two, []), ("deleted", new, removed)):
            sql = f"SELECT count(*),sum(id) FROM {table} WHERE x>=0"
            result = expect(label, sql, trio, ["aggregate"])
            live = [i for i in range(50000) if i % 5 and i not in skip]
            if result.splitlines()[-1] != f"{len(live)},{sum(live)}":
                raise RuntimeError("physical row coverage differs from the fixture")


    print(f"queries with a remote stage {sum(now for now, _ in totals)}/{len(totals)}")
    if a.baseline:
        print(f"baseline with a remote stage {sum(old for _, old in totals)}/{len(totals)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--baseline", type=Path, help="also start three servers with a previous distributed build")
    args = parser.parse_args()
    if args.baseline:
        args.baseline = args.baseline.resolve(strict=True)
    args.binary = args.binary.resolve(strict=True)
    args.workers = 4
    with reap_engines(), tempfile.TemporaryDirectory() as root:
        check(args, Path(root).resolve())
