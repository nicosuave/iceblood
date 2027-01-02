"""Check durable input pinning, concurrent clients and refusal of unsafe reads."""
import argparse
from contextlib import ExitStack
import os
from pathlib import Path
import secrets
import subprocess
import tempfile

from distributed import invoke, reap_engines, server, snapshot


def check(a, folder):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ICEBERG_CATALOG_", "ICEBLOOD_", "OTEL_"))}
    token = secrets.token_hex(24)
    client = dict(env, ICEBLOOD_WORKER_TOKEN=token)
    root = folder / "shared"
    root.mkdir(mode=0o700)
    invoke(a.binary, env, """CREATE TABLE t(k BIGINT);
        INSERT INTO t SELECT i%47 FROM range(50000) r(i);
        INSERT INTO t SELECT i%73 FROM range(55000) r(i)""", 2, folder=folder)
    old = Path(snapshot(folder)[1:-1]).read_bytes()
    invoke(a.binary, env, "INSERT INTO t VALUES (999)", 2, folder=folder)
    new = Path(snapshot(folder)[1:-1]).read_bytes()
    alias = folder / "t" / "metadata" / "frozen.metadata.json"
    alias.write_bytes(old)
    query = f"SELECT k,count(*) FROM '{alias}' GROUP BY k ORDER BY 1;"
    expected = invoke(a.binary, env, query, 2)[0].stdout.encode()
    with ExitStack() as stack:
        host = dict(env, ICEBLOOD_TOKEN=token)
        urls = [stack.enter_context(server(a, host, extra=["--exchange-root", root]))[0] for _ in range(2)]
        base = [a.binary, "--no-init", "--stats", "--workers", "2", "--memory", "256", "--mode", "csv",
                "--worker-writes", "--exchange-dir", root, "--distributed", ",".join(urls), "--durable-id"]
        uid = secrets.token_hex(16)
        cmd = [*base, uid, query]
        journal = root / f"iceblood-exchange-{uid}"
        peers = [stack.enter_context(subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                                     env=client)) for _ in range(2)]
        logs = []
        for peer in peers:
            answer, log = peer.communicate(timeout=45)
            if peer.returncode or answer != expected:
                raise RuntimeError(f"incorrect concurrent answer {answer[:100]!r} {log.decode()}")
            logs.append(log)
        if sum(b"already committed" in log for log in logs) != 1 or len(list(journal.glob("answer-*.csv"))) != 1:
            raise RuntimeError("concurrent clients executed twice")
        print("ok two concurrent coordinators, one execution, two complete copies")
        wider = cmd.copy()
        wider[wider.index("--distributed") + 1] += ",https://unused.invalid"
        replay = subprocess.run(wider, env=client, capture_output=True, timeout=45)
        if replay.returncode or replay.stdout != expected or b"already committed" not in replay.stderr:
            raise RuntimeError(f"completed result required its old worker width: {replay.stderr.decode()}")
        other_sql = [*wider[:-1], query.replace("count(*)", "count(k)")]
        mismatch = subprocess.run(other_sql, env=client, capture_output=True, timeout=45)
        if mismatch.returncode <= 0 or mismatch.stdout or b"mismatch" not in mismatch.stderr:
            raise RuntimeError("wider replay did not bind the original SQL")
        print("ok completed result replayed with a different worker count and bound SQL")
        (journal / "result").rename(journal / "earlier-result")
        third, _ = stack.enter_context(server(a, host, extra=["--exchange-root", root]))
        wider[wider.index("--distributed") + 1] = ",".join([*urls, third])
        alias.write_bytes(new)
        run = subprocess.run(wider, env=client, capture_output=True, timeout=45)
        if run.returncode <= 0 or run.stdout or b"snapshots mismatch" not in run.stderr or (journal / "result").exists():
            raise RuntimeError(f"snapshot change was not rejected before publication {run.stderr.decode()}")
        alias.write_bytes(old)
        run = subprocess.run(wider, env=client, capture_output=True, timeout=45)
        if run.returncode or run.stdout != expected or b"2 restored of 2" not in run.stderr:
            raise RuntimeError(f"original snapshot could not resume {run.stderr.decode()}")
        print("ok replacement snapshot refused, original restored with a wider pool")
        for sql in [f"SELECT random() FROM '{alias}'", f"SELECT current_timestamp FROM '{alias}'",
                    f"SELECT k FROM '{alias}' WHERE random() < 0.5", f"SELECT uuid() FROM '{alias}'",
                    query + " SELECT 1", "SELECT 1"]:
            other = secrets.token_hex(16)
            run = subprocess.run([*base, other, sql], env=client, capture_output=True, timeout=45)
            if run.returncode <= 0 or run.stdout or (root / f"iceblood-exchange-{other}" / "result").exists():
                raise RuntimeError(f"unsafe query published {sql!r} {run.stderr.decode()}")
        print("ok volatile, timed, multi-statement and unpinned queries refused")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    args.binary = args.binary.resolve(strict=True)
    args.workers = 2
    with reap_engines(), tempfile.TemporaryDirectory() as tmp:
        check(args, Path(tmp).resolve())
