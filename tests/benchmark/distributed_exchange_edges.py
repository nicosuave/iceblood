"""Cross-check three-way exchange, unmatched rows, deletes, skew and local fallbacks."""
import argparse
from contextlib import ExitStack
import os
from pathlib import Path
import re
import secrets
import subprocess
import tempfile
import threading

from distributed import engines, invoke, reap_engines, server, snapshot


def check(a, folder):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ICEBERG_CATALOG_", "ICEBLOOD_", "OTEL_"))}
    token = secrets.token_hex(24)
    root = folder / "shared"
    root.mkdir()
    extra = ["--exchange-root", root] if a.worker_writes else []
    flags_write = ["--worker-writes"] if a.worker_writes else []
    targets = []
    for name, n in [("left", 4097), ("right", 3027)]:
        path = folder / name
        path.mkdir()
        invoke(a.binary, env, f"""CREATE TABLE t(k BIGINT,x BIGINT,id BIGINT);
                 INSERT INTO t SELECT CASE WHEN i%97=0 THEN NULL WHEN i%13=0 THEN -7 ELSE i%601 END,
                    CASE WHEN i%7<>0 THEN i%13 END,i FROM range({n}) r(i)""", a.workers, folder=path)
        targets.append(snapshot(path))
    l, r = targets
    invoke(a.binary, env, "DELETE FROM t WHERE id IN (0, 134, 1670, 4096)", a.workers, folder=folder / "left")
    new = snapshot(folder / "left")
    one = folder / "one"
    one.mkdir()
    invoke(a.binary, env, "CREATE TABLE t(k BIGINT,id BIGINT); INSERT INTO t VALUES (-7,8)", a.workers, folder=one)
    dim = snapshot(one)
    env_client = dict(env, ICEBLOOD_WORKER_TOKEN=token)
    with ExitStack() as stack:
        workers = [stack.enter_context(server(a, dict(env, ICEBLOOD_TOKEN=token), extra=extra)) for _ in range(3)]

        def expect(key, sql, kind, side=0, producers=3):
            urls = [url for url, _ in workers]
            if side == 1:
                urls.reverse()
            cmd = [a.binary, "--no-init", "--workers", str(a.workers), "--memory", "128", "--cache-memory", "32",
                   "--stats", "--distributed", ",".join(urls), "--exchange-dir", root, *flags_write, sql]
            remote = subprocess.run(cmd, env=env_client, capture_output=True, text=True, timeout=90)
            if remote.returncode:
                raise RuntimeError(f"{key}: {remote.stderr}")
            local = invoke(a.binary, env, sql, a.workers)[0]
            if local.stdout != remote.stdout:
                raise RuntimeError(f"{key} result mismatch: {len(local.stdout)} vs {len(remote.stdout)} bytes")
            stages = re.findall(r"^distributed exchange: (.*)$", remote.stderr, re.M)
            if kind and (len(stages) != 1 or not stages[0].endswith(f"({kind})")
                         or not stages[0].startswith(f"{producers} producers")):
                raise RuntimeError(f"{key}: {remote.stderr}")
            if not kind and stages:
                raise RuntimeError(f"{key}: unexpected exchange {stages}")
            print("ok", key, stages or "no exchange")
            return remote.stdout

        q = "SELECT k,x,count(*),sum(id),avg(id),count(DISTINCT id) FILTER(WHERE id>42) FROM {} GROUP BY k,x ORDER BY k,x"
        results = []

        def compare(name, path, order):
            results.append(expect(name, q.format(path), "group", order))

        old = threading.Thread(target=compare, args=("pinned", l, 0))
        old.start()
        try:
            compare("deleted", new, 1)
        finally:
            old.join()
        if len(results) != 2 or results[0] == results[1]:
            raise RuntimeError("missing result or position delete had no effect")
        print("engine PIDs", *(engines(pid) for _, pid in workers))
        expect("hot and null", f"SELECT k, count(*),sum(id) FROM {new} GROUP BY k ORDER BY k", "group")
        for unit in ["RANGE", "GROUPS"]:
            expect("zero offset " + unit, f"""SELECT id,count(*) OVER (PARTITION BY x ORDER BY k
                   {unit} BETWEEN 0 PRECEDING AND CURRENT ROW) FROM {new} ORDER BY id""", "window")
        expect("distinct tuples", f"SELECT DISTINCT k,x FROM {l} ORDER BY k,x", "group")
        expect("null-safe composite key", f"""SELECT a.id,b.id FROM {new} a JOIN {r} b
               ON b.k IS NOT DISTINCT FROM a.k AND a.x=b.x ORDER BY a.id,b.id""", "join", producers=6)
        expect("rank peers", f"""SELECT id,rank() OVER (PARTITION BY k ORDER BY x) AS rk,
            dense_rank() OVER (PARTITION BY k ORDER BY x) AS dr FROM {new} ORDER BY id""", "window")
        expect("one-row dimension", f"SELECT a.id,b.id FROM {l} a JOIN {dim} b ON a.k=b.k ORDER BY a.id",
               "join", producers=4)
        expect("filter after left join", f"""SELECT a.id FROM {l} a LEFT JOIN {r} b ON a.k=b.k
               WHERE b.id IS NULL ORDER BY a.id""", "join", producers=6)
        expect("membership filters", f"""SELECT k,count(*) FILTER(WHERE x IN (2,9,7)),sum(id)
               FROM {l} WHERE x NOT IN (5,11,3) GROUP BY k ORDER BY k""", "group")
        for name, calls in [
            ("position", ["lag(x,2)", "lead(x)", "ntile(7)", "percent_rank()", "cume_dist()"]),
            ("position in frame", ["first_value(x)", "last_value(x)", "nth_value(x,2)"]),
        ]:
            cols = ",".join(f"{fn} OVER(PARTITION BY k ORDER BY id)" for fn in calls)
            expect(name, f"SELECT id,{cols} FROM {l} ORDER BY id", "window")
        for unit in ("ROWS", "GROUPS", "RANGE"):
            order = "id" if unit == "ROWS" else "x"
            frame = f"PARTITION BY k ORDER BY {order} DESC NULLS FIRST {unit} BETWEEN 2 PRECEDING AND 1 FOLLOWING"
            expect(unit, f"SELECT id,sum(id) OVER({frame}),count(x) OVER({frame}) FROM {l} ORDER BY id", "window")
        for order in ["k NULLS FIRST,x DESC NULLS LAST,id", "x DESC NULLS FIRST,k,id", "id DESC", "k,x,id"]:
            expect("sorted ranges " + order, f"SELECT id,k,x FROM {new} ORDER BY {order}", "sort")
        expect("global window", f"SELECT id,row_number() OVER(ORDER BY id) FROM {l} ORDER BY id", None)
        for name, where in [("null anywhere", ""), ("nonempty", "WHERE k IN (1,2,3)"),
                            ("empty", "WHERE id=22 AND x=8")]:
            result = expect("NOT IN " + name, f"SELECT id FROM {l} WHERE k NOT IN "
                            f"(SELECT k FROM {r} {where}) ORDER BY id", "join", producers=6)
            ids = result.splitlines()[1:]
            if name == "null anywhere" and ids:
                raise RuntimeError("a NULL in any build partition must reject every unmatched probe")
            if name == "nonempty" and ("0" in ids or not ids):
                raise RuntimeError("a NULL probe survived a nonempty build")
            if name == "empty" and (len(ids) != 4097 or ids[0] != "0"):
                raise RuntimeError("empty global build must preserve all probes")
        for op in ["LEFT", "FULL", "ANTI", "SEMI"]:
            cols = "a.id,b.id" if op in ("LEFT", "FULL") else "a.id"
            sql = f"""SELECT {cols} FROM {new} a {op} JOIN
                (SELECT k,id FROM {r} WHERE x=1 AND id<3) b ON a.k=b.k ORDER BY {cols}"""
            expect(op + " mostly empty build", sql, "join", producers=6)
    if list(root.iterdir()):
        raise RuntimeError("leaked exchange")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--worker-writes", action="store_true")
    args = parser.parse_args()
    args.binary = args.binary.resolve(strict=True)
    args.workers = 4
    with reap_engines(), tempfile.TemporaryDirectory() as d:
        check(args, Path(d).resolve())
