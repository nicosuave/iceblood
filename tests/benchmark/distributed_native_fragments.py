#!/usr/bin/env python3
"""Observe bound scan programs on the wire and compare answers with the local engine."""
import argparse
from contextlib import ExitStack
import http.client
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import tempfile

from distributed import invoke, reap_engines, snapshot
from distributed_stream import MARKER, addresses, gateway, worker


def require_rejection(address, token, root, task, reason):
    """A malformed or stale program must fail before producing any data."""
    query = dict(task, query=secrets.token_hex(16))
    parent = root / f"iceblood-exchange-{query['query']}"
    parent.mkdir(mode=0o700)
    try:
        qid = secrets.token_hex(16)
        (parent / f"p{task['index']}-{qid}").mkdir(mode=0o700)
        conn = http.client.HTTPConnection(address, timeout=30)
        try:
            conn.request("POST", "/v1/query", body=MARKER + json.dumps(query).encode(), headers={
                "Authorization": "Bearer " + token, "Iceblood-Query-Id": qid,
                "Accept": "application/vnd.apache.arrow.stream", "Content-Type": "application/sql; charset=utf-8"})
            result = conn.getresponse()
            data = result.read()
            if result.status == 200 or reason.encode() not in data or list(parent.rglob("*.parquet")):
                raise RuntimeError(f"expected {reason} with no output, got {result.status} {data[:512]!r}")
        finally:
            conn.close()
    finally:
        shutil.rmtree(parent)
    print("ok rejected", reason)


def check(binary, folder):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ICEBERG_CATALOG_", "ICEBLOOD_", "OTEL_"))}
    token = secrets.token_hex(24)
    client = dict(env, ICEBLOOD_WORKER_TOKEN=token)
    host = dict(env, ICEBLOOD_TOKEN=token)
    table = folder / "table"
    table.mkdir()
    invoke(binary, env, """CREATE TABLE t(k BIGINT, id BIGINT, s VARCHAR) WITH
        ('write.parquet.row-group-size-bytes'='65536', 'write.parquet.compression-codec'='none',
         'iceblood.parquet.delta-encodings'='false');
        INSERT INTO t SELECT CASE WHEN i%11<>0 THEN i%79 END, i,
        CASE WHEN i%5<>0 THEN CAST(i%17 AS VARCHAR) END FROM range(40001) r(i)""", 2, folder=table)
    before = snapshot(table)
    invoke(binary, env, "DELETE FROM t WHERE id IN (0, 99, 19999, 20000, 20001, 40000)", 2, folder=table)
    deleted = snapshot(table)
    invoke(binary, env, """INSERT INTO t SELECT i%19,i+40001,CAST(i%17 AS VARCHAR)
        FROM range(10000) r(i)""", 2, folder=table)
    many = snapshot(table)
    seen = []

    def record(owner, path, body, headers):
        if path == "/v1/query" and body.startswith(MARKER + b"{"):
            task = json.loads(body[len(MARKER):])
            if "fragment" in task:
                seen.append((owner, task))
        return False

    cpus = sorted(os.sched_getaffinity(0))
    for stream in [False, True]:
        root = folder / ("stream" if stream else "shared")
        root.mkdir(mode=0o700)
        with ExitStack() as stack:
            direct = addresses()
            urls = [stack.enter_context(gateway(a, i, root, cut=record)) for i, a in enumerate(direct)]
            roots = [root]
            for i, address in enumerate(direct):
                target = root
                if stream:
                    target = folder / f"private{i}"
                    target.mkdir(mode=0o700)
                    roots.append(target)
                stack.enter_context(worker(binary, host, cpus[i % len(cpus)], address, target,
                                           urls if stream else [], queries=2))

            def compare(name, sql, producers=2, *, split=False, native=True, fallback=False, more=()):
                seen.clear()
                options = ["--no-init", "--stats", "--workers", "2", "--memory", "512"]
                local = subprocess.run([binary, *options, sql], env=env, capture_output=True, timeout=90, check=True)
                cmd = [binary, *options, "--distributed", ",".join(urls), "--exchange-dir", root,
                       "--worker-writes", "--typed-fragments", *more]
                if native:
                    cmd.append("--native-fragments")
                if stream:
                    cmd.extend(["--stream-shuffle", "--native-batches"])
                remote = subprocess.run([*cmd, sql], env=client, capture_output=True, timeout=90)
                if (remote.returncode or remote.stdout != local.stdout or len(seen) != producers
                        or any(any(d.iterdir()) for d in roots)):
                    raise RuntimeError(f"{name} failed or fell back, {len(seen)} producers\n{remote.stderr.decode()}")
                if "--receiver-memory-mb" in more:
                    if (b"exchange memory: group," not in remote.stderr
                            or b"batches, 700000 live rows, 0 tail rows" not in remote.stderr):
                        raise RuntimeError(f"expected native buffered handoff\n{remote.stderr.decode()}")
                filtered = "--distributed-filters" in more
                if filtered and sum(bool(t["collect_domain"]) for _, t in seen) != producers // 2:
                    raise RuntimeError(f"expected two builders and two rewritten probes\n{remote.stderr.decode()}")
                for _, task in seen:
                    f = task["fragment"]
                    op = task.get("operators")
                    bound = native and not fallback and (not filtered or task["collect_domain"])
                    if f["version"] != 2 or task["statement"] or bool(op) != bound or bool(f["sql"]) == bound:
                        raise RuntimeError(f"{name} unexpected fragment kind {task}")
                    if bound and (op["outputs"] != [c["id"] for c in f["columns"]] or op["rows"] != task["max_rows"]):
                        raise RuntimeError(f"{name} unbound native outputs")
                if split:
                    spans = sorted((t["operators"]["start"], t["operators"]["end"]) for _, t in seen)
                    if spans[0][0] or spans[0][1] != spans[1][0] or spans[1][1] != 40001:
                        raise RuntimeError(f"{name} incomplete physical row spans {spans}")
                print("ok", root.name, name, len(seen), "producers", len(local.stdout.splitlines()) - 1, "rows")
                return local.stdout

            group = "SELECT k,count(*),min(id),max(id) FROM {} GROUP BY k ORDER BY k"
            compare("sql control", group.format(many), native=False)
            first = compare("old snapshot", group.format(before), split=True)
            later = compare("delete boundary", group.format(deleted), split=True)
            if first == later:
                raise RuntimeError("deletes had no effect")
            compare("filters", f"""SELECT k,count(*),min(id),max(id) FROM {many}
                    WHERE id>=10 AND id<47000 AND id%3<>1 GROUP BY k ORDER BY k""")
            if not all(any(c["op"] == "mod" for c in t["operators"]["code"]) for _, t in seen):
                raise RuntimeError("expected a native residual predicate")
            compare("computed key", f"SELECT id%19 AS j,count(*) FROM {many} GROUP BY 1 ORDER BY 1")
            compare("dictionary", f"SELECT s,count(*),min(id) FROM {many} GROUP BY s ORDER BY s")
            compare("membership", f"""SELECT k,count(*),min(id) FROM {many}
                    WHERE s IN ('1','3','7') AND k IN (1,4,7,9,13,17) GROUP BY k ORDER BY k""")
            compare("unsupported predicate", f"""SELECT k,count(*) FROM {many}
                    WHERE s LIKE '%1%' GROUP BY k ORDER BY k""", fallback=True)
            join = f"SELECT a.id,b.id FROM {many} a JOIN {deleted} b ON a.id=b.id WHERE a.id<5000 ORDER BY 1,2"
            compare("join", join, 4)
            if stream:
                # Each worker must drain multiple batches through a one-batch
                # outlet before the producer can finish.
                big = folder / "multi"
                big.mkdir()
                ddl = ["CREATE TABLE t(k BIGINT,id BIGINT)"]
                for i in range(4):
                    ddl.append(f"INSERT INTO t SELECT i%73, i+{175000*i} FROM range(175000) r(i)")
                invoke(binary, env, ";".join(ddl), 2, folder=big)
                compare("queued receiver", group.format(snapshot(big)),
                        more=("--pipelined", "--incremental-receivers", "--receiver-memory-mb", "4"))
            else:
                compare("rewritten probes", join, 4, more=("--distributed-filters",))
                alias = table / "t" / "metadata" / "alias.metadata.json"
                alias.write_bytes(Path(before[1:-1]).read_bytes())
                compare("original snapshot", group.format(f"'{alias}'"), split=True)
                owner, task = seen[0]
                mixed = dict(task, fragment=dict(task["fragment"], sql="SELECT 1"))
                require_rejection(direct[owner], token, root, mixed, "invalid native fragment envelope")
                invalid = dict(task, operators=dict(task["operators"], code=[dict(op="filter")]))
                require_rejection(direct[owner], token, root, invalid, "invalid native fragment program")
                alias.write_bytes(Path(deleted[1:-1]).read_bytes())
                require_rejection(direct[owner], token, root, task, "invalid native fragment snapshot")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    with reap_engines(), tempfile.TemporaryDirectory() as d:
        check(args.binary.resolve(strict=True), Path(d).resolve())
