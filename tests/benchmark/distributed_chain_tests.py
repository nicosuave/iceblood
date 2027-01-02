#!/usr/bin/env python3
"""Check distributed chains, partition ownership and retries on two real servers.

    python3 tests/benchmark/distributed_chain_tests.py ./iceblood
"""
import argparse
from contextlib import contextmanager
from dataclasses import dataclass, field
import http.client
import http.server
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import tempfile
import threading

from distributed import invoke, reap_engines, server, snapshot
from distributed_exchange import paths
from distributed_exchange_values import tables
from distributed_worker_tests import MARKER


@dataclass
class Attempt:
    directory: Path
    sql: str
    runs: dict = field(default_factory=dict)
    ipc: int = 0


@contextmanager
def gateway(address, root, fault=None):
    """Observe closed Parquet runs before forwarding each worker receipt."""
    class Gate(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def forward(self):
            body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            query = self.command == "POST" and self.path == "/v1/query"
            write = query and body.startswith(MARKER)
            relay = False
            if write:
                request = json.loads(body[len(MARKER):])
                qid = self.headers["Iceblood-Query-Id"]
                attempt = root / f"iceblood-exchange-{request['query']}" / f"p{request['index']}-{qid}"
                task = Attempt(attempt, request["statement"])
                if not qid or qid in proxy.ids or (attempt / "runs").exists():
                    raise RuntimeError(f"reused partition attempt {attempt}")
                proxy.ids.add(qid)
                relay = "read_parquet" in task.sql.lower()
                if relay and proxy.lost:
                    lost = proxy.lost[-1]
                    if lost.directory.exists() or task.sql != lost.sql:
                        raise RuntimeError("relay retry retained its old attempt or changed its inputs")
                (proxy.relays if relay else proxy.scans).append(task)
            elif query:
                proxy.owners.append(body.decode())

            conn = http.client.HTTPConnection(address.removeprefix("http://"), timeout=30)
            try:
                conn.request(self.command, self.path, body=body, headers=dict(self.headers))
                response = conn.getresponse()
                data = response.read()
            finally:
                conn.close()

            cut = False
            if write and response.status == 200:
                task.ipc = len(data)
                for path in (attempt / "runs").glob("*.parquet"):
                    with path.open("rb") as f:
                        f.seek(-4, os.SEEK_END)
                        if f.read() != b"PAR1":
                            raise RuntimeError(f"unfinished run {path}")
                        task.runs[path] = f.tell()
                if relay and (fault == "lose both" or (fault in ("retry", "stale") and not proxy.lost)):
                    if not task.runs:
                        raise RuntimeError("expected a completed nonempty relay before losing the receipt")
                    proxy.lost.append(task)
                    proxy.receipt = data
                    cut = True
                elif relay and fault == "stale":
                    # Even with a valid retry ID the old receipt must match the new files.
                    next(iter(task.runs)).write_bytes(b"")
                    data = proxy.receipt
            elif query and response.status == 200:
                proxy.owner_bytes += len(data)
            self.send_response(response.status)
            for key, value in response.getheaders():
                if key.lower() not in ("content-length", "connection", "transfer-encoding"):
                    self.send_header(key, value)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            if cut:
                self.close_connection = True
                data = data[:-8]  # Drop the Arrow end marker after the worker has finished.
            self.wfile.write(data)

        def handle(self):
            try:
                super().handle()
            except (ConnectionResetError, BrokenPipeError):
                pass  # Terminal errors cancel the peer.
            except Exception as exc:
                proxy.errors.append(exc)

        do_GET = do_POST = do_DELETE = forward

        def log_message(self, *args):
            pass

    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Gate) as proxy:
        proxy.daemon_threads = False
        proxy.scans, proxy.relays, proxy.lost, proxy.owners = [], [], [], []
        proxy.ids, proxy.errors = set(), []
        proxy.owner_bytes = 0
        proxy.url = f"http://127.0.0.1:{proxy.server_port}"
        thread = threading.Thread(target=proxy.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        try:
            yield proxy
        finally:
            proxy.shutdown()
            thread.join()
    if proxy.errors:
        raise proxy.errors[0]


def placement(proxies, chain, rows, stats):
    """Match each stage's SQL and accounting to the preceding winning attempts."""
    previous = [task for p in proxies for task in p.scans]
    queues = [[task for task in p.relays if task not in p.lost] for p in proxies]
    operators = {"join": " join ", "group": "group by", "window": "partition by", "set": "except all"}
    winners = previous + [task for queue in queues for task in queue]
    spill = sum(sum(task.runs.values()) for task in winners)
    sent = sum(task.ipc for task in previous)
    received = sum(p.owner_bytes for p in proxies)
    retries = sum(len(p.lost) for p in proxies)
    totals = [f"exchange worker writes: {len(winners)} attempts, {spill} bytes",
              f"exchange IPC: {sent} producer bytes, {received} owner bytes, {retries} retries"]
    if any(stats.splitlines().count(line) != 1 for line in totals):
        raise RuntimeError(f"expected committed exchange totals {totals}\n{stats}")
    fused_join = chain == "join -> group -> group" and len(rows) == 1
    colocated = [f"{chain}, 2 tasks"] if not rows else []
    if fused_join:
        colocated = ["join -> group, 2 tasks"]
    if re.findall(r"^exchange colocated: (.*)$", stats, re.M) != colocated:
        raise RuntimeError(f"expected colocated stages {colocated}\n{stats}")
    expected = []
    stages = chain.split(" -> ") if rows else [chain]
    if fused_join:
        stages = ["join -> group", "group"]
    for stage, kind in enumerate(stages):
        current = []
        for worker, proxy in enumerate(proxies):
            files = sorted(path for task in previous for path in task.runs if path.name.startswith(f"{worker}-"))
            if not files:
                continue
            if stage < len(rows):
                if not queues[worker]:
                    raise RuntimeError(f"missing relay on worker {worker} for {kind}\n{stats}")
                task = queues[worker].pop(0)
                current.append(task)
                sql = task.sql
            else:
                if not proxy.owners:
                    raise RuntimeError(f"missing final owner {worker} for {kind}\n{stats}")
                sql = proxy.owners.pop(0)
            if sorted(paths(sql)) != files or any(operators[op] not in sql.lower() for op in kind.split(" -> ")):
                raise RuntimeError(f"{kind} worker {worker} must read exactly its committed partitions: {sql}")
        if stage < len(rows):
            size = sum(sum(task.runs.values()) for task in current)
            ipc = sum(task.ipc for task in current)
            if bool(size) != bool(rows[stage]) or any(not 0 < task.ipc <= 65536 for task in current):
                raise RuntimeError(f"unexpected {kind} spill or receipt size: {size}, {ipc}")
            expected.append(f"{len(current)} tasks, {rows[stage]} rows, {size} bytes, {ipc} IPC bytes")
            previous = current
    if any(queues) or any(p.owners for p in proxies):
        raise RuntimeError("unexpected additional relay or final owner")
    if re.findall(r"^exchange relay: (.*)$", stats, re.M) != expected:
        raise RuntimeError(f"expected committed relay totals {expected}\n{stats}")


def fixture(a, env, folder):
    # Four copies of k, two of (k,x), except that all four x are NULL for multiples of 17.
    # Every file contains every k. Distinct y values repeat across join owners.
    ddl = ["CREATE TABLE t (k BIGINT, x BIGINT, y BIGINT, z BIGINT, hot BIGINT)"]
    for f in range(4):
        ddl.append(f"""INSERT INTO t SELECT CASE WHEN i<>0 THEN i END,
                   CASE WHEN i%17<>0 THEN (i+{f % 2})%31 END, i%128, 4*i+{f},
                   CASE WHEN i=27 THEN 1 ELSE 0 END FROM range(4096) r(i)""")
    invoke(a.binary, env, ";".join(ddl), a.workers, folder=folder)
    return snapshot(folder)


def cases(t, expect):
    join = f"FROM {t} a JOIN {t} b ON a.k=b.k AND a.z<b.z"
    distinct = f"SELECT a.x,count(*),count(DISTINCT b.y),avg(b.z) {join} GROUP BY a.x ORDER BY a.x"
    grouped = f"SELECT k,x,count(*) AS n FROM {t} GROUP BY k,x"
    ranked = f"SELECT k,x,z,row_number() OVER (PARTITION BY k ORDER BY z) AS rn FROM {t}"
    regroup = f"SELECT x,count(*),max(n),sum(n) FROM ({grouped}) g GROUP BY x ORDER BY x"
    rank = f"SELECT k,x,n,row_number() OVER (PARTITION BY x ORDER BY k) AS rn FROM ({grouped}) g ORDER BY x,k"
    pairs = 4095 * 6
    groups = 4096 * 2 - 241

    expect("opt-in disabled", distinct, enabled=False)
    expect("distinct across join owners", distinct, "join -> group", [pairs])
    expect("count join groups", f"""SELECT n,count(*) FROM
           (SELECT a.k,count(b.z) AS n {join} GROUP BY a.k) g GROUP BY n ORDER BY n""",
           "join -> group -> group", [4095])
    expect("rank final groups", distinct.replace("ORDER BY a.x", "ORDER BY count(*) DESC,a.x LIMIT 7 OFFSET 5"),
           "join -> group", [pairs])
    expect("null-safe join", distinct.replace("a.k=b.k", "a.k IS NOT DISTINCT FROM b.k"),
           "join -> group", [pairs + 6])
    expect("unmatched rows", distinct.replace(" JOIN ", " FULL JOIN "), "join -> group", [pairs + 2 * (4095 + 4)])
    expect("rank joined rows", f"""SELECT a.x,a.z,b.z,row_number() OVER (PARTITION BY a.x ORDER BY a.z,b.z) AS rn
           {join} ORDER BY a.z,b.z""", "join -> window", [pairs])
    expect("regroup composite keys", regroup, "group -> group", [groups])
    expect("rank complete groups", rank, "group -> window", [groups])
    expect("aggregate ranks", f"SELECT x,count(*),sum(rn) FROM ({ranked}) w GROUP BY x ORDER BY x",
           "window -> group", [16384])
    expect("colocated ranks", f"SELECT k,count(*),max(x),sum(rn) FROM ({ranked}) w GROUP BY k ORDER BY k",
           "window -> group")
    diff = f"SELECT k,x FROM {t} EXCEPT ALL SELECT k,x FROM {t} WHERE z<8192"
    expect("set multiplicities", f"SELECT x,count(*),count(DISTINCT k) FROM ({diff}) s GROUP BY x ORDER BY x",
           "set -> group", [8192])
    maxima = f"SELECT k,x,max(rn) AS n FROM ({ranked}) w GROUP BY k,x"
    expect("rank group maxima", rank.replace(grouped, maxima), "window -> group -> window", [16384, groups])
    expect("skewed destination", distinct.replace("a.x", "a.hot"), "join -> group", [pairs])
    for name, predicate, count in [("one key", "z=8192", 1), ("empty", "z=8192 AND y=1", 0)]:
        expect(name, regroup.replace(" GROUP BY k,x", f" WHERE {predicate} GROUP BY k,x"), "group -> group", [count])
    expect("global window", rank.replace("PARTITION BY x ORDER BY k", "ORDER BY k,x"))
    expect("wide intermediate", rank.replace("count(*)", "sum(z)"))

    for fault in ("retry", "lose both", "stale"):
        expect(fault, distinct, "join -> group", [pairs], fault=fault)
    # Producers fit 1 MiB, but the join expands 128 copies of each y to 8128 pairs.
    expanded = join.replace("a.k=b.k", "a.y=b.y")
    expect("relay quota", f"SELECT a.x,count(DISTINCT b.z),sum(a.z) {expanded} GROUP BY a.x ORDER BY a.x",
           "join -> group", [128 * 8128], fault="quota")


def check(a, folder):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ICEBERG_CATALOG_", "ICEBLOOD_", "OTEL_"))}
    token = secrets.token_hex(24)
    client = dict(env, ICEBLOOD_WORKER_TOKEN=token)
    host = dict(env, ICEBLOOD_TOKEN=token)
    t = fixture(a, env, folder)
    root = folder / "worker's exchange"
    root.mkdir(mode=0o700)
    temp = folder / "local"
    temp.mkdir()
    missing = subprocess.run([a.binary, "--no-init", "--distributed-chains", "SELECT 1"],
                             env=env, capture_output=True, text=True, timeout=10)
    if not missing.returncode or "--distributed-chains requires --worker-writes" not in missing.stderr:
        raise RuntimeError(f"expected --worker-writes requirement\n{missing.stderr}")

    def expect(name, sql, chain=None, rows=(), enabled=True, fault=None):
        local, _ = invoke(a.binary, env, sql, a.workers)
        with gateway(left, root, fault) as x, gateway(right, root) as y:
            cmd = [a.binary, "--no-init", "--workers", str(a.workers), "--stats", "--memory", "1024",
                   "--cache-memory", "256", "--temp", temp, "--distributed", f"{x.url},{y.url}",
                   "--exchange-dir", root, "--worker-writes"]
            if enabled:
                cmd.append("--distributed-chains")
            if fault == "quota":
                cmd.extend(["--exchange-mb", "1"])
            run = subprocess.run([*cmd, sql], env=client, capture_output=True, text=True, timeout=90)
        if any(root.iterdir()) or any(temp.iterdir()):
            raise RuntimeError(f"{name} left shared or local files")
        if fault in ("retry", "lose both", "stale") and (len(x.relays) != 2 or len(x.lost) != 1 + (fault == "lose both")):
            raise RuntimeError(f"{name} expected exactly one relay retry\n{run.stderr}")
        error = {"lose both": "distributed worker", "stale": "invalid exchange run size", "quota": "spill quota"}
        if fault in error:
            if (not run.returncode or run.stdout or error[fault] not in run.stderr or x.owners or y.owners
                    or not (x.relays or y.relays) or len(y.relays) > 1 or (fault == "quota" and len(x.relays) > 1)):
                raise RuntimeError(f"{name} expected a failed relay before final owner dispatch\n{run.stderr}")
            print("ok", name, "without partial results")
            return

        if run.returncode or not local.stdout or run.stdout != local.stdout:
            raise RuntimeError(f"{name} failed or differed from local execution\n{run.stderr}")
        if re.findall(r"^distributed chain: (.*)$", run.stderr, re.M) != ([chain] if chain else []):
            raise RuntimeError(f"{name} expected chain {chain}\n{run.stderr}")
        if chain:
            placement((x, y), chain, rows, run.stderr)
        elif x.relays or y.relays or "exchange relay:" in run.stderr or run.stderr.count("distributed exchange:") != 1:
            raise RuntimeError(f"{name} expected one ordinary exchange\n{run.stderr}")
        print("ok", name, chain or "fallback", len(local.stdout.splitlines()) - 1, "rows")

    extra = ["--exchange-root", root]
    with server(a, host, extra=extra) as (left, _), server(a, host, extra=extra) as (right, _):
        cases(t, expect)


        # Cross a third process with text dictionaries in different insertion orders,
        # NaNs, signed zero, null keys, dates and fixed-point payloads.
        typed = folder / "typed"
        typed.mkdir()
        data, _ = tables(a, env, typed)
        with server(a, host, extra=extra) as (third, _):
            for label, shape, sql in [
                ("unicode", "group -> group", f"""
                    SELECT k, count(*), min(first_day), max(cost)
                    FROM (SELECT label, k, min(d) AS first_day, max(price) AS cost FROM {data} GROUP BY label,k) g
                    GROUP BY k ORDER BY k"""),
                ("decimal", "window -> group", f"""
                    SELECT price, count(DISTINCT rn), min(d), max(label)
                    FROM (SELECT price,d,label,row_number() OVER (PARTITION BY k ORDER BY id) AS rn FROM {data}) w
                    GROUP BY price ORDER BY price"""),
                # Both signs occur in the same zero group. Its representative
                # depends on arrival order. Keep both grouping keys unmodified.
                ("floating", "group -> group", f"""
                    SELECT CASE WHEN measure=0 THEN 0.0::DOUBLE ELSE measure END AS value, count(*), max(n)
                    FROM (SELECT label,measure,count(*) AS n FROM {data} GROUP BY label,measure) g
                    GROUP BY measure ORDER BY measure"""),
                ("negative zero", "group -> group", f"""
                    SELECT measure,count(*),max(n) FROM (
                        SELECT label,measure,count(*) AS n FROM {data} WHERE id%32 BETWEEN 16 AND 19 GROUP BY label,measure
                    ) g GROUP BY measure ORDER BY measure"""),
            ]:
                local, _ = invoke(a.binary, env, sql, a.workers)
                cmd = [a.binary, "--no-init", "--workers", str(a.workers), "--stats", "--memory", "1024",
                       "--cache-memory", "256", "--temp", temp, "--distributed", f"{left},{right},{third}",
                       "--exchange-dir", root, "--worker-writes", "--distributed-chains", sql]
                got = subprocess.run(cmd, env=client, capture_output=True, text=True, timeout=90)
                if label == "negative zero" and not local.stdout.splitlines()[1].startswith("-0.0,"):
                    raise RuntimeError(f"negative zero fixture did not preserve its only sign: {local.stdout}")
                if (got.returncode or got.stdout != local.stdout or any(root.iterdir()) or any(temp.iterdir())
                        or f"distributed chain: {shape}" not in got.stderr or "exchange relay: 3 tasks" not in got.stderr):
                    raise RuntimeError(f"{label} on three workers failed or left files\n{got.stderr}")
                print("ok", label, shape, "three workers")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    args.binary = args.binary.resolve(strict=True)
    args.workers = 4
    with reap_engines(), tempfile.TemporaryDirectory() as directory:
        check(args, Path(directory).resolve())
