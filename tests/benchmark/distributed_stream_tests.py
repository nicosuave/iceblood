#!/usr/bin/env python3
"""Exercise direct shuffle retries and failures with disjoint private worker directories."""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import tempfile
import threading

import distributed_exchange_values as values
from distributed_stream import MARKER, addresses, exchange_table, gateway, reap_engines, snapshot, worker


def check(a, folder):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ICEBERG_CATALOG_", "ICEBLOOD_", "OTEL_"))}
    token = secrets.token_hex(24)
    client = dict(env, ICEBLOOD_WORKER_TOKEN=token)
    host = dict(env, ICEBLOOD_TOKEN=token)
    _, queries = exchange_table(a, env, folder)
    t = snapshot(folder)
    roots = [folder / f"worker {i}'s spill" for i in range(2)]
    coord = folder / "coordinator"
    for path in [*roots, coord]:
        path.mkdir(mode=0o700)

    def run(sql, urls=(), extra=(), error=None):
        cmd = [a.binary, "--no-init", "--stats", "--memory", "256", "--workers", "2"]
        if urls:
            cmd.extend(["--distributed", ",".join(urls), "--exchange-dir", coord, "--worker-writes", "--stream-shuffle"])
            if a.native_batches:
                cmd.append("--native-batches")
            if a.incremental_receivers:
                cmd.append("--incremental-receivers")
                if a.receiver_memory_mb is not None:
                    cmd.extend(["--receiver-memory-mb", str(a.receiver_memory_mb)])
            if a.pipelined:
                cmd.append("--pipelined")
        p = subprocess.run([*cmd, *extra, sql], env=client, capture_output=True, text=True, timeout=90)
        for path in [*roots, coord]:
            if any(path.iterdir()):
                raise RuntimeError(f"leak in {path} after {sql}\n{p.stderr}")
        if error is not None:
            if not p.returncode or error not in p.stderr or p.stdout or "exchange stream:" in p.stderr:
                raise RuntimeError(f"expected {error!r} without partial output\n{p.stderr}")
        elif p.returncode or (urls and "exchange stream:" not in p.stderr):
            raise RuntimeError(f"unexpected query failure or fallback\n{p.stderr}")
        elif urls and a.pipelined and not re.search(r"^exchange (pipeline|barrier):", p.stderr, re.M):
            raise RuntimeError(f"missing consumption mode\n{p.stderr}")
        return p

    run("SELECT 1", extra=["--stream-shuffle"], error="requires --worker-writes")
    run("SELECT 1", extra=["--native-batches"], error="requires --stream-shuffle")
    run("SELECT 1", extra=["--pipelined"], error="requires --stream-shuffle")
    damaged, dropped, attempts = [], [], []
    other_drop = threading.Event()
    delayed_drop = threading.Event()

    def cut(dst, path, body, headers):
        if "/begin/0/" in path and dst == 0:
            attempts.append(path)
        if "/drop/" in path:
            dropped.append((dst, path.split("/")[-1]))
            if dst == 1:
                other_drop.set()
            elif not other_drop.wait(5):
                delayed_drop.set()
            return dst == 0 and fault == "drop"
        if damaged or dst != 0:
            return False
        if fault == "pull" and "/pull/0/" in path and path.endswith("/0/1"):
            damaged.append(path)
            return True
        if fault in ("receipt", "drop") and path == "/v1/query" and body.startswith(MARKER):
            plan = json.loads(body[len(MARKER):])
            if plan["index"] == 0:
                damaged.append(headers["Iceblood-Query-Id"])
                return True
        if fault == "ack" and "/block/" in path and path.split("/")[-4] == "1":
            damaged.append(path.split("/")[-3])
            return True
        return False

    with ExitStack() as stack:
        targets = addresses()
        urls = [stack.enter_context(gateway(addr, i, roots[i], cut=cut))
                for i, addr in enumerate(targets)]
        for i, cpu in enumerate(sorted(os.sched_getaffinity(0))[:2]):
            stack.enter_context(worker(a.binary, host, cpu, targets[i], roots[i], urls, queries=2 if a.pipelined else 1))
        fault = ""
        group = queries["group"]
        local = run(group).stdout
        run(group, urls[::-1], error="peer list")
        run(group, urls, ["--exchange-mb", "1"], error="spill quota")
        print("ok peer mismatch and quota abort before publication")
        for name, sql in [
            ("range", queries["sort"]),
            ("partial aggregate", queries["join_aggregate"]),
            ("broadcast", f"""SELECT a.k,b.z,c.z FROM {t} a JOIN {t} b ON a.k=b.k
                             JOIN {t} c ON c.k=a.k WHERE c.z<1024 ORDER BY 1,2,3 LIMIT 100"""),
        ]:
            result = run(sql, urls)
            if result.stdout != run(sql).stdout or (name == "broadcast" and "exchange broadcast:" not in result.stderr):
                raise RuntimeError(f"{name} mismatch\n{result.stderr}")
            if a.pipelined and "exchange barrier:" not in result.stderr:
                raise RuntimeError(f"expected a barrier for {name}\\n{result.stderr}")
            print(f"ok {name} matched local")
        if not a.pipelined:
            fault = "receipt"
            result = run(group, urls)
            if (result.stdout != local or "1 retries" not in result.stderr or len(damaged) != 1 or delayed_drop.is_set()
                    or sorted(dropped) != [(0, damaged[0]), (1, damaged[0])]):
                raise RuntimeError(f"failed to discard and recompute a lost receipt\n{result.stderr}")
            print("ok lost receipt discarded concurrently on both owners, one retry, exact local output")
            damaged.clear()
            dropped.clear()
            attempts.clear()
            other_drop.clear()
            fault = "drop"
            run(group, urls, error="distributed worker:")
            if (len(damaged) != 1 or len(attempts) != 1 or delayed_drop.is_set()
                    or sorted(dropped) != [(0, damaged[0]), (1, damaged[0])]):
                raise RuntimeError(f"failed cleanup allowed replay or missed a destination: {attempts}, {dropped}")
            print("ok lost cleanup ACK prevented producer replay")
            damaged.clear()
        fault = "ack"
        run(group, urls, error="shuffle")
        if len(damaged) != 1:
            raise RuntimeError("expected to lose one cross-worker acknowledgement")
        print("ok lost block acknowledgement returned no result and cleaned both owners")
        fault = ""
        if run(group, urls).stdout != local:
            raise RuntimeError("query after failure differs from local")
        print("ok fresh query after failure")
        if a.receiver_memory_mb is not None:
            damaged.clear()
            fault = "pull"
            run(queries["join"], urls, error="distributed worker:")
            if len(damaged) != 1:
                raise RuntimeError("expected a lost pull after the first buffered batch")
            fault = ""
            if run(queries["join"], urls).stdout != run(queries["join"]).stdout:
                raise RuntimeError("query after lost pull differs from local")
            print("ok truncated pull aborted and the next buffered join matched local")


    typed = folder / "typed"
    typed.mkdir()
    tables = values.tables(a, env, typed)
    with ExitStack() as stack:
        targets = addresses()
        urls = ["http://" + addr for addr in targets]
        for i, cpu in enumerate(sorted(os.sched_getaffinity(0))[:2]):
            stack.enter_context(worker(a.binary, host, cpu, targets[i], roots[i], urls, queries=2 if a.pipelined else 1))
        for name, expected, sql in values.cases(*tables):
            if not expected.startswith("exchange."):
                continue
            result = run(sql, urls)
            stages = re.findall(r"^distributed exchange: .*?\((\w+)\)$", result.stderr, re.M)
            if stages != [expected.split(".")[1]] or result.stdout != run(sql).stdout:
                raise RuntimeError(f"unexpected {name} result or plan\n{result.stderr}")
            mode = re.search(r"^exchange (pipeline|barrier):", result.stderr, re.M)
            print("ok", name, expected, len(result.stdout.splitlines()) - 1, "rows", "receiver" if "exchange receiver:" in result.stderr else mode[1] if mode else "stream")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--native-batches", action="store_true")
    parser.add_argument("--receiver-memory-mb", type=int)
    parser.add_argument("--incremental-receivers", action="store_true")
    parser.add_argument("--pipelined", action="store_true")
    parser.set_defaults(files=4, rows=70000, workers=4)
    args = parser.parse_args()
    if args.receiver_memory_mb is not None:
        args.incremental_receivers = True
    if args.incremental_receivers:
        args.native_batches = args.pipelined = True
    args.binary = args.binary.resolve(strict=True)
    with reap_engines(), tempfile.TemporaryDirectory() as tmp:
        check(args, Path(tmp).resolve())
