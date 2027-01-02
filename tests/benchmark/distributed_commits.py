"""Verify worker file staging, a single Iceberg snapshot, retries and rollback."""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile

from distributed import invoke, reap_engines, server, snapshot
from distributed_stream import gateway, MARKER


def check(a, folder):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ICEBERG_CATALOG_", "ICEBLOOD_", "OTEL_"))}
    token = secrets.token_hex(24)
    root = folder / "shared"
    root.mkdir(mode=0o700)
    src = folder / "source"
    src.mkdir()
    invoke(a.binary, env, """CREATE TABLE t (id BIGINT,k BIGINT);
           INSERT INTO t SELECT i,CASE WHEN i%7<>0 THEN i%5 END FROM range(3000) r(i);
           INSERT INTO t SELECT i+3000,CASE WHEN i%7<>0 THEN i%5 END FROM range(3000) r(i)""",
           a.workers, folder=src)
    table = snapshot(src)
    select = f"SELECT id,k FROM {table} WHERE id%3<>1"
    reference = invoke(a.binary, env, select + " ORDER BY id", a.workers)[0].stdout
    seen = []
    lost = []
    operators = []

    def drop(owner, path, body, headers):
        if path == "/v1/query" and body.startswith(MARKER):
            p = json.loads(body[len(MARKER):])
            if p.get("operators"):
                operators.append((owner, bool(p.get("table_sink"))))
            if p.get("table_sink"):
                seen.append((owner, headers["Iceblood-Query-Id"]))
                if owner == 0 and (fault == "always" or (fault == "once" and not lost)):
                    lost.append(seen[-1])
                    return True
        return False

    with ExitStack() as stack:
        hosts = [stack.enter_context(server(a, dict(env, ICEBLOOD_TOKEN=token), extra=["--exchange-root", root]))
                 for _ in range(2)]
        urls = [stack.enter_context(gateway(url.removeprefix("http://"), i, root, cut=drop))
                for i, (url, _) in enumerate(hosts)]
        for name, partition, fault, typed in [
            ("ctas", "", "", True), ("append", "", "", False), ("partition", " PARTITIONED BY (k)", "", True),
            ("retry", "", "once", True), ("abort", "", "always", False), ("ordered", "", "", True),
            ("one_owner", " PARTITIONED BY (k)", "", True),
        ]:
            seen.clear()
            lost.clear()
            operators.clear()
            dest = folder / name
            dest.mkdir()
            sql = f"CREATE TABLE t AS {select}"
            if name != "ctas":
                invoke(a.binary, env, "CREATE TABLE t (id BIGINT,k BIGINT)" + partition, a.workers, folder=dest)
                sql = f"INSERT INTO t {select}"
            if name == "one_owner":
                sql += " AND k=1"
                reference = invoke(a.binary, env, select + " AND k=1 ORDER BY id", a.workers)[0].stdout
            if name != "ordered":
                sql = "SET preserve_insertion_order=false; " + sql
            history = list((dest / "t/metadata").glob("v*.metadata.json"))
            cmd = [a.binary, "--no-init", "--workers", "2", "--memory", "512", "--cache-memory", "64",
                   "--distributed", ",".join(urls), "--worker-writes", "--distributed-writes",
                   "--exchange-dir", root, "--folder", dest]
            if typed:
                cmd.append("--typed-fragments")
                if a.native_fragments:
                    cmd.append("--native-fragments")
            run = subprocess.run([*cmd, sql], env=dict(env, ICEBLOOD_WORKER_TOKEN=token),
                                 capture_output=True, text=True, timeout=120)
            after = list((dest / "t/metadata").glob("v*.metadata.json"))
            if any(root.iterdir()) or len({q for _, q in seen}) != len(seen):
                raise RuntimeError(f"{name} leaked or repeated attempts {seen}")
            if fault == "always":
                if not run.returncode or len(lost) != 2 or after != history or list((dest / "t/data").glob("*.parquet")):
                    raise RuntimeError(f"failed writer published or was not exercised: {seen} {run.stderr}")
                print("ok", name, "no publication")
                continue
            if run.returncode or len(after) != len(history)+1:
                raise RuntimeError(f"{name} did not publish one version: {seen} {run.stderr}")
            if a.native_fragments and typed and name != "ordered":
                expected = [(0, False), (1, False)] if partition else sorted((owner, True) for owner, _ in seen)
                if sorted(operators) != expected:
                    raise RuntimeError(f"{name} expected bound producer programs on {expected}, got {operators}")
            metadata = json.loads(Path(snapshot(dest)[1:-1]).read_text())
            note = metadata["snapshots"][-1]["summary"]
            data = list((dest / "t/data").glob("*.parquet"))
            if name == "ordered":
                if seen or "iceblood.exchange-id" in note:
                    raise RuntimeError("preserve_insertion_order was ignored")
            elif (not seen or not note.get("iceblood.exchange-id") or len(lost) != (fault == "once")
                  or not data or not all(note["iceblood.exchange-id"] in f.name for f in data)):
                raise RuntimeError(f"{name} did not stage worker files: {seen} {note} {run.stderr}")
            if seen and note.get("iceblood.writer-tasks") != str(len(seen) - len(lost)):
                raise RuntimeError(f"{name} reported wrong number of winning writers: {seen} {note}")
            if name == "one_owner" and len(seen) != 1:
                raise RuntimeError(f"expected one owner for a single key: {seen}")
            if name == "partition" and len(data) != 6:
                raise RuntimeError(f"expected five keys and NULL, got {data}")
            got = invoke(a.binary, env, f"SELECT * FROM {snapshot(dest)} ORDER BY id", a.workers)[0]
            if reference != got.stdout:
                raise RuntimeError(f"{name} returned different rows")
            if a.pyiceberg:
                from pyiceberg.table import StaticTable
                rows = StaticTable.from_metadata(snapshot(dest)[1:-1]).scan().to_arrow()
                actual = sorted(zip(rows["id"].to_pylist(), rows["k"].to_pylist()))
                expected = [(i, i%5 if (i%3000)%7 else None) for i in range(6000) if i%3 != 1]
                if name == "one_owner":
                    expected = [row for row in expected if row[1] == 1]
                if actual != expected:
                    raise RuntimeError(f"{name} failed independent Iceberg readback")
                print("ok", name, "PyIceberg", len(actual), "rows")
            print("ok", name, len(seen), "writer attempts", len(data), "files", len(got.stdout.splitlines())-1, "rows")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--native-fragments", action="store_true", help="require bound programs on typed scan producers")
    parser.add_argument("--pyiceberg", action="store_true", help="also check all values with PyIceberg and PyArrow")
    args = parser.parse_args()
    args.binary = args.binary.resolve(strict=True)
    args.workers = 4
    # Keep this directory's concurrent.py from hiding concurrent.futures in PyArrow.
    if args.pyiceberg and Path(sys.path[0]).resolve() == Path(__file__).resolve().parent:
        sys.path.pop(0)
    with reap_engines(), tempfile.TemporaryDirectory() as d:
        check(args, Path(d).resolve())
