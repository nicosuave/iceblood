#!/usr/bin/env python3
"""Check result rows, hash partition ownership, retries and cleanup on two real servers.

    python3 tests/benchmark/distributed_exchange.py ./iceblood
"""
import argparse
from contextlib import contextmanager
import http.client
import http.server
from itertools import zip_longest
import os
from pathlib import Path
import re
import secrets
import signal
import subprocess
import tempfile
import threading
import time

from distributed import invoke, reap_engines, server, snapshot


def make_tables(a, env, folder):
    # Every file has every key. One group has no x, another sums beyond 64 bits.
    # Repeated values span files. High-entropy x also exercises the spill budget.
    ddl = ["CREATE TABLE t (k BIGINT, x BIGINT, z BIGINT, seq BIGINT)"]
    for f in range(4):
        ddl.append(f"""INSERT INTO t SELECT
            CASE WHEN i <> 0 THEN i - 35000 END,
            CASE WHEN i = 2 THEN 9223372036854775807 - i
                 WHEN i <> 1 AND ({f} <> 3 OR i % 3 <> 0)
                 THEN (hash(i) % 10000000000000001)::BIGINT - 5000000000000000 + {f % 2} END,
            2 * i, 4 * i + {f} FROM range(70000) r(i)""")
    invoke(a.binary, env, ";".join(ddl), a.workers, folder=folder)

    # Join INTEGER to BIGINT. For each key the two right rows match one and
    # three left rows respectively under the residual predicate l.seq < r.seq.
    other = folder / "right"
    other.mkdir()
    ddl = ["CREATE TABLE t (k INTEGER, seq BIGINT)"]
    for f in (1, 3):
        ddl.append(f"""INSERT INTO t SELECT CASE WHEN i <> 0 THEN i - 35000 END,
            4 * i + {f} FROM range(70000) r(i)""")
    invoke(a.binary, env, ";".join(ddl), a.workers, folder=other)
    return snapshot(folder), snapshot(other)


@contextmanager
def gateway(address, root, fault=None, wait_for=None):
    """Cut one producer stream after a spill or every response from one owner."""
    class Gate(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def forward(self):
            body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            cut = False
            query = self.command == "POST" and self.path == "/v1/query"
            if (fault == "discovery" and self.path == "/v1/server") or (fault == "stream" and query):
                proxy.waiting.set()
                proxy.resume.wait(35)
                self.close_connection = True
                return
            if query:
                qid, sql = self.headers["Iceblood-Query-Id"], body.decode()
                producer = ".metadata.json'" in sql
                if producer:
                    proxy.scans.append((qid, sql))
                    cut = fault in ("producer", "cancel") and len(proxy.scans) == 1
                else:
                    proxy.owner_ids.append(qid)
                    cut = fault == "owner" or (fault == "owner_retry" and len(proxy.owner_ids) == 1)
                    if not cut:
                        proxy.owner_sql.append(sql)
                        proxy.spill_bytes += sum(path.stat().st_size for path in paths(sql))
                    else:
                        proxy.lost_sql = sql
            conn = http.client.HTTPConnection(address.removeprefix("http://"), timeout=30)
            try:
                conn.request(self.command, self.path, body=body, headers=dict(self.headers))
                response = conn.getresponse()
                data = response.read()
            finally:
                conn.close()
            if query and wait_for is not None and not wait_for.wait(8):
                self.close_connection = True
                return
            if query and producer and fault == "prehead" and len(proxy.scans) == 1:
                # The worker already executed the POST on a reused connection.
                proxy.cuts += 1
                self.close_connection = True
                return
            self.send_response(response.status)
            for k, v in response.getheaders():
                if query and fault == "id" and k.lower() == "iceblood-query-id":
                    v = "00000000000000000000000000000000"
                if query and fault == "rows" and k.lower() == "iceblood-rows":
                    continue
                if k.lower() not in ("content-length", "connection", "transfer-encoding"):
                    self.send_header(k, v)
            if query and fault == "rows":
                self.send_header("Iceblood-Rows", "-1")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            if query and not cut and response.status == 200:
                (proxy.producer_ipc if producer else proxy.owner_ipc).append(len(data))
            if not cut or response.status != 200:
                self.wfile.write(data)
                return
            # Send every batch, but withhold the Arrow end marker. Don't close
            # until the coordinator has written data for this particular attempt.
            self.wfile.write(data[:-8])
            if producer:
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    if any(p.stat().st_size for p in root.glob(f"*/p*-{qid}/*.parquet")):
                        proxy.spilled = True
                        if fault == "cancel":
                            proxy.spill_ready.set()
                            proxy.resume.wait(timeout=25)
                        break
                    time.sleep(0.01)
            proxy.cuts += 1
            self.close_connection = True

        def handle(self):
            try:
                super().handle()
            except (ConnectionResetError, BrokenPipeError):
                # A failed peer may cause the client to cancel this connection.
                self.close_connection = True

        do_GET = do_POST = do_DELETE = forward

        def log_message(self, *args):
            pass

    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Gate) as proxy:
        proxy.spill_ready, proxy.resume, proxy.waiting = threading.Event(), threading.Event(), threading.Event()
        proxy.scans, proxy.owner_sql, proxy.owner_ids = [], [], []
        proxy.producer_ipc, proxy.owner_ipc = [], []
        proxy.spilled, proxy.cuts = False, 0
        proxy.spill_bytes = 0
        proxy.url = f"http://127.0.0.1:{proxy.server_port}"
        thread = threading.Thread(target=proxy.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        try:
            yield proxy
        finally:
            proxy.resume.set()
            proxy.shutdown()
            thread.join()


def paths(sql):
    return [Path(s.replace("''", "'")) for s in re.findall(r"'((?:[^']|'')+\.parquet)'", sql)]


def placement(proxies, sources, root, owners, kind, distinct):
    winners = set()
    for table, files in sources.items():
        assigned = []
        for p in proxies:
            scans = [(qid, sql) for qid, sql in p.scans if table in sql]
            if not scans:
                raise RuntimeError(f"expected a producer for {table}")
            qid, sql = scans[-1]
            if not qid or "filename in" not in sql.lower() or re.search(r" (limit|group by) ", sql, re.I):
                raise RuntimeError(f"expected an unbounded scan of the pinned table: {sql}")
            assigned.extend(paths(sql))
            winners.add(qid)
        if sorted(assigned) != sorted(files):
            raise RuntimeError(f"expected each data file exactly once: {assigned}")
    if sum(bool(p.owner_sql) for p in proxies) != owners or any(len(p.owner_sql) > 1 for p in proxies):
        raise RuntimeError(f"expected {owners} nonempty partitions")
    consumed = []
    operator = {"group": "group by", "window": "partition by", "join": " join ", "distinct": "distinct ", "sort": "order by"}[kind]
    for owner, p in enumerate(proxies):
        for sql in p.owner_sql:
            parts = paths(sql)
            if operator not in sql.lower() or (distinct and "distinct" not in sql.lower()):
                raise RuntimeError(f"expected {kind} on owner: {sql}")
            attempts = {path.parent.name.partition("-")[2] for path in parts}
            if attempts != winners or any(path.parents[2] != root for path in parts):
                raise RuntimeError(f"owner must read only the winning attempts of all producers: {sql}")
            if any(not path.name.startswith(f"{owner}-") for path in parts):
                raise RuntimeError(f"wrong partition on owner {owner}: {sql}")
            consumed.extend(parts)
    if len(set(consumed)) != len(consumed):
        raise RuntimeError("a partition file was read more than once")


def large_gathers(a, env, client, urls, root, table):
    """A scan, top candidates and distinct tuples can spill directly into the coordinator."""
    cases = [
        ("scan", 280000, f"SELECT k,seq+17 FROM {table} ORDER BY k+1,seq"),
        ("top", 151058, f"SELECT k,seq FROM {table} ORDER BY k,seq LIMIT 75000 OFFSET 529"),
        ("distinct", 280000, f"SELECT COUNT(DISTINCT k),COUNT(DISTINCT seq) FROM {table}"),
        ("scan", 280000, f"SELECT COUNT(DISTINCT k),COUNT(DISTINCT seq),sum(x) FROM {table}"),
        ("scan", 280000, f"SELECT seq,lag(x) OVER(ORDER BY seq) FROM {table} ORDER BY seq"),
        ("scan", 279899, f"SELECT k+1,sum(x+5) FROM {table} WHERE seq>100 GROUP BY k+1 ORDER BY k+1"),
    ]
    for kind, expected, sql in cases:
        local, _ = invoke(a.binary, env, sql, a.workers)
        with tempfile.TemporaryDirectory() as localdir:
            cmd = [a.binary, "--no-init", "--stats", "--workers", str(a.workers), "--memory", "384",
                   "--cache-memory", "64", "--distributed", ",".join(urls), "--exchange-dir", root,
                   "--temp", localdir, sql]
            run = subprocess.run(cmd, env=client, capture_output=True, text=True, timeout=90)
            if run.returncode or local.stdout != run.stdout or any(root.iterdir()) or any(Path(localdir).iterdir()):
                raise RuntimeError(f"spilled {kind} failed or leaked files: {sql}\n{run.stderr}")
            gather = re.findall(r"^distributed gather: (.*)$", run.stderr, re.M)
            if (len(gather) != 1 or not gather[0].endswith(f"({kind})")
                    or f"distributed spill: {expected} rows" not in run.stderr or "distributed exchange:" in run.stderr):
                raise RuntimeError(f"unexpected spill: {sql}\n{run.stderr}")
            print("ok spilled", gather[0])


def stalled_peer(a, client, left, right, root, grouped, scalar):
    """A bad response from the second worker must cancel the first, even during discovery."""
    for stall in ("discovery", "stream"):
        for mode, query in [("exchange", grouped), ("gather", scalar)]:
            with gateway(left, root, stall) as paused, gateway(right, root, "id", paused.waiting) as bad:
                cmd = [a.binary, "--no-init", "--workers", str(a.workers), "--memory", "512", "--cache-memory", "64",
                       "--distributed", f"{paused.url},{bad.url}"]
                if mode == "exchange":
                    cmd += ["--exchange-dir", root]
                run = subprocess.run([*cmd, query], env=client, capture_output=True, text=True, timeout=15)
                if not paused.waiting.is_set() or not run.returncode or run.stdout or any(root.iterdir()):
                    raise RuntimeError(f"{mode} failed to stop a peer stalled in {stall}: {run.stderr}")
                if "different query" not in run.stderr or len(bad.scans) != 1:
                    raise RuntimeError(f"{mode} did not preserve the first error: {run.stderr}")
            print("ok", mode, "cancelled stalled peer during", stall)


@contextmanager
def paused_exchange(a, client, left, right, root, sql):
    """Hold the first producer after spilling and before its end marker."""
    with gateway(left, root, "cancel") as gate, tempfile.TemporaryDirectory() as local:
        cmd = [a.binary, "--no-init", "--workers", str(a.workers), "--memory", "256", "--stats",
               "--cache-memory", "64", "--temp", local, "--distributed", f"{gate.url},{right}",
               "--exchange-dir", root, sql]
        with subprocess.Popen(cmd, env=client, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as proc:
            try:
                if not gate.spill_ready.wait(timeout=30):
                    raise RuntimeError("producer never spilled")
                qid = gate.scans[0][0]
                staged = list(root.glob(f"*/p*-{qid}/*.parquet"))
                if not staged:
                    raise RuntimeError("expected partial producer files")
                yield proc, gate, Path(local), staged[0]
            finally:
                gate.resume.set()
                if proc.poll() is None:
                    proc.terminate()


def interrupt(a, client, left, right, root, sql):
    """One coordinator aborts while another retries on the same shared mount."""
    expected, _ = invoke(a.binary, client, sql, a.workers)
    with paused_exchange(a, client, left, right, root, sql) as (first, _, scratch, path):
        with paused_exchange(a, client, left, right, root, sql) as (second, gate, other, live):
            if path.parents[1] == live.parents[1] or len(list(root.iterdir())) != 2:
                raise RuntimeError("expected distinct exchange directories")
            first.send_signal(signal.SIGINT)
            out, err = first.communicate(timeout=15)
            if not first.returncode or out or path.parents[1].exists() or any(scratch.iterdir()):
                raise RuntimeError(f"interrupted exchange returned rows or left files: {err}")
            if not live.is_file():
                raise RuntimeError("interrupt removed a different query's spill")
            gate.resume.set()
            out, err = second.communicate(timeout=30)
            if second.returncode or out != expected.stdout or "1 retries" not in err or len(gate.scans) != 2:
                raise RuntimeError(f"concurrent exchange failed to retry: {err}")
            if any(root.iterdir()) or any(other.iterdir()):
                raise RuntimeError("concurrent exchange left files")
    print("ok interrupted one exchange while a second retried and finished on the same mount")


def check(a, folder):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ICEBERG_CATALOG_", "ICEBLOOD_", "OTEL_"))}
    token = secrets.token_hex(24)
    client = dict(env, ICEBLOOD_WORKER_TOKEN=token)
    host = dict(env, ICEBLOOD_TOKEN=token)
    table, other = make_tables(a, env, folder)
    files = {table: list((folder / "t" / "data").glob("*.parquet")),
             other: list((folder / "right" / "t" / "data").glob("*.parquet"))}
    if len(files[table]) != 4 or len(files[other]) != 2:
        raise RuntimeError("expected four files on the left and two on the right")
    root = folder / "c0=123" / "worker's exchange"
    root.parent.mkdir()
    root.mkdir()
    grouped = f"SELECT k,count(*),count(x),sum(x),avg(x) FROM {table} GROUP BY k ORDER BY k"
    mixed = f"SELECT k,count(*),count(DISTINCT x),sum(x) FROM {table} GROUP BY k ORDER BY k"

    def expect(name, sql, rows=280000, output=70000, owners=2, kind="group", fault=None, ranking=None):
        sources = files if kind == "join" else {table: files[table]}
        with gateway(left, root, fault) as x, gateway(right, root) as y:
            cmd = [a.binary, "--no-init", "--workers", str(a.workers), "--stats", "--memory", "1024",
                   "--cache-memory", "256", "--distributed", f"{x.url},{y.url}", "--exchange-dir", root]
            if fault == "budget":
                cmd += ["--exchange-mb", "1"]
            run = subprocess.run([*cmd, sql], capture_output=True, text=True, env=client, timeout=120)
        if not root.is_dir() or any(root.iterdir()):
            raise RuntimeError(f"{name} did not clean up its exchange")
        if fault in ("owner", "budget", "id", "rows"):
            if not run.returncode or run.stdout or "distributed" not in run.stderr.lower():
                raise RuntimeError(f"expected {name} to fail without partial results\n{run.stderr}")
            if fault in ("id", "rows"):
                reason = "different query" if fault == "id" else "bad row count"
                if reason not in run.stderr or x.owner_sql or y.owner_sql or len(x.scans) != 1:
                    raise RuntimeError(f"expected terminal protocol error before the owner barrier: {run.stderr}")
            if fault == "owner" and (not x.cuts or not y.owner_ipc):
                raise RuntimeError("expected a truncated owner response and a healthy peer")
            if fault == "budget" and (x.owner_sql or y.owner_sql or "spill quota" not in run.stderr.lower()):
                raise RuntimeError(f"expected spill budget failure before aggregation\n{run.stderr}")
            print("ok", name, "without partial output")
            return
        if run.returncode:
            raise RuntimeError(f"{name}\n{run.stderr}")
        local, _ = invoke(a.binary, env, sql, a.workers)
        result = run.stdout.splitlines()[1:]
        if run.stdout != local.stdout:
            lines = zip_longest(local.stdout.splitlines(keepends=True), run.stdout.splitlines(keepends=True))
            for n, (before, after) in enumerate(lines, 1):
                if before != after:
                    raise RuntimeError(f"{name} differs on line {n}\nlocal: {before!r}\nexchange: {after!r}")
        if not run.stdout or len(result) != output:
            raise RuntimeError(f"{name} expected a header and {output} rows, got {len(result)} rows")
        spill = x.spill_bytes + y.spill_bytes
        state_rows = owners if kind == "distinct" else output
        if ranking:
            total, bound = ranking
            state_rows = owners * bound
            if f"exchange top: {total} rows before ranking, at most {bound} per owner" not in run.stderr:
                raise RuntimeError(f"{name}: expected complete result sizes\n{run.stderr}")
            for query in x.owner_sql + y.owner_sql:
                if not query.endswith(f" LIMIT {bound}") or " OFFSET " in query:
                    raise RuntimeError(f"expected only a local candidate bound: {query}")
        expected = (f"{2 * len(sources)} producers, {owners} owners, {rows} input rows, "
                    f"{spill} spill bytes, {state_rows} result rows ({kind})")
        if re.findall(r"^distributed exchange: (.*)$", run.stderr, re.M) != [expected] or bool(spill) != bool(rows):
            raise RuntimeError(f"{name} expected {expected}\n{run.stderr}")
        retry = fault in ("producer", "prehead")
        if fault == "owner_retry" and (x.cuts != 1 or len(set(x.owner_ids)) != 2 or x.owner_sql != [x.lost_sql]):
            raise RuntimeError("owner must retry the same committed inputs with a fresh id")
        sent = sum(x.producer_ipc + y.producer_ipc)
        received = sum(x.owner_ipc + y.owner_ipc)
        ipc = f"{sent} producer bytes, {received} owner bytes, {int(retry or fault == 'owner_retry')} retries"
        if re.findall(r"^exchange IPC: (.*)$", run.stderr, re.M) != [ipc]:
            raise RuntimeError(f"{name} expected {ipc}\n{run.stderr}")
        if len(x.scans) != len(sources) + retry or len(y.scans) != len(sources):
            raise RuntimeError("unexpected number of producer attempts")
        if fault == "producer" and not x.spilled:
            raise RuntimeError("expected a spill before retrying")
        if retry and (x.cuts != 1 or x.scans[0][0] == x.scans[1][0] or x.scans[0][1] != x.scans[1][1]):
            raise RuntimeError("expected one retry with a fresh query ID and the same SQL")
        placement((x, y), sources, root, owners, kind, sql == mixed)
        print("ok", name, expected)
        return result

    with server(a, host) as (left, _), server(a, host) as (right, _):
        local, _ = invoke(a.binary, env, grouped, a.workers)
        gathered, _ = invoke(a.binary, client, grouped, a.workers, (left, right))
        if gathered.stdout != local.stdout or "distributed" not in gathered.stderr:
            raise RuntimeError(f"gather of many groups differs from local execution\n{gathered.stderr}")
        print("ok gather of 70,000 groups without --exchange-dir")
        large_gathers(a, env, client, (left, right), root, table)
        rows = expect("wide sum and AVG", grouped)
        if rows[0] != "-34999,4,0,NULL,NULL" or int(rows[1].split(",")[3]) != 4 * (2**63 - 3):
            raise RuntimeError("expected all-null group and a sum wider than 64 bits")
        rows = expect("mixed distinct and ordinary counts", mixed)
        if rows[0] != "-34999,4,0,NULL" or not rows[-1].startswith("NULL,4,2,"):
            raise RuntimeError("expected zero distinct non-nulls and two distinct values for the null key")
        expect("one empty partition", grouped.replace(" GROUP BY", " WHERE z=2 GROUP BY"), 4, 1, 1)
        expect("all empty", grouped.replace(" GROUP BY", " WHERE z=3 GROUP BY"), 0, 0, 0)
        join = f"""SELECT l.k,l.seq,r.seq FROM {table} l JOIN {other} r
                   ON l.k = r.k AND l.seq < r.seq ORDER BY l.k,l.seq,r.seq"""
        expect("join with duplicates and residual", join, rows=420000, output=279996, kind="join")
        same = join.replace("l.k = r.k", "l.k IS NOT DISTINCT FROM r.k")
        rows = expect("null-safe join", same, rows=420000, output=280000, kind="join")
        if rows[-4:] != ["NULL,0,1", "NULL,0,3", "NULL,1,3", "NULL,2,3"]:
            raise RuntimeError("null-safe join must preserve four pairs for the null key")
        window = f"""SELECT k,seq,row_number() OVER(PARTITION BY k ORDER BY seq) AS rn,
                     sum(x) OVER(PARTITION BY k ORDER BY seq
                                 ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS running
                     FROM {table} ORDER BY k,seq"""
        expect("partitioned row number and running sum", window, output=280000, kind="window")
        limit = " LIMIT 37 OFFSET 13"
        expect("top after complete groups", mixed.replace("ORDER BY k", "ORDER BY sum(x) DESC NULLS LAST,k") + limit,
               output=37, ranking=(70000, 50))
        expect("top after join", join + limit, rows=420000, output=37, kind="join", ranking=(279996, 50))
        expect("top after window", window + limit, output=37, kind="window", ranking=(280000, 50))
        ordered = f"SELECT x,seq,k FROM {table} ORDER BY k DESC NULLS FIRST,x,seq DESC"
        expect("complete sort with ties across files", ordered, output=280000, kind="sort")
        expect("retry after partial spill", grouped, fault="producer")
        expect("retry before headers", grouped, fault="prehead")
        expect("incorrect query id", grouped, fault="id")
        expect("invalid row count", grouped, fault="rows")
        expect("owner retry with unchanged partitions", grouped, fault="owner_retry")
        expect("owner failure", grouped, fault="owner")
        expect("spill budget exhausted", grouped, fault="budget")
        stalled_peer(a, client, left, right, root, grouped, f"SELECT sum(x) FROM {table} WHERE z>2")
        if os.name == "posix":
            interrupt(a, client, left, right, root, grouped)
        scalar = f"SELECT count(DISTINCT k),sum(DISTINCT k),avg(DISTINCT k),count(*),sum(x) FROM {table}"
        expect("scalar distinct and ordinary counts", scalar, output=1, kind="distinct")
        expect("scalar distinct empty", scalar + " WHERE z=3", rows=0, owners=0, output=1, kind="distinct")
        for op, output in (("LEFT", 349999), ("FULL", 350001), ("SEMI", 209997), ("ANTI", 70003)):
            query = join.replace(" JOIN ", f" {op} JOIN ")
            if op in ("ANTI", "SEMI"):
                query = query.replace(",r.seq", "")
            expect(f"{op} with duplicates and residual", query, rows=420000, output=output, kind="join")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    args.binary = args.binary.resolve(strict=True)
    args.workers = 4
    with reap_engines(), tempfile.TemporaryDirectory() as directory:
        check(args, Path(directory).resolve())
