"""The first groups of a join whose wide texts are read last, on two workers and on one node.

Workers group by the place of the row that the texts come from. That is only right if no group has two such rows, so there is a table
where the key is unique, one where a key repeats with other texts, and one where whole rows repeat. Results have to be equal, and
where the key is unique the groups have to be made on the workers.

    python3 tests/benchmark/distributed_late_texts.py ./iceblood

Takes about a minute, 1 GB of memory and 300 MB of temporary files on 4 cores."""
import itertools
import os
from pathlib import Path
import re
import secrets
import sys
import tempfile

from distributed import server, invoke
from distributed_limits import Args, run

ROWS = 400_000


def newest(folder, table):
    return "'" + str(max((folder / table / "metadata").glob("*.metadata.json"), key=lambda p: p.stat().st_mtime_ns)) + "'"


def main():
    a = Args(os.path.abspath(sys.argv[1]))
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ICEBERG_CATALOG_", "ICEBLOOD_", "OTEL_"))}
    token = secrets.token_hex(24)
    host, client = dict(env, ICEBLOOD_TOKEN=token), dict(env, ICEBLOOD_WORKER_TOKEN=token)
    bad = there = 0
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        shared = folder / "shared"
        shared.mkdir()
        text = "'name ' || i, 'a long address, number ' || (hash(i) % 1000000007)::BIGINT, CASE WHEN i % 7 = 0 THEN NULL ELSE repeat('c', (i % 50)::INT) || i END"
        ddl = ["CREATE TABLE facts(k BIGINT, d BIGINT, v BIGINT)"]
        for i in range(4):
            ddl.append(f"INSERT INTO facts SELECT (hash(i) % {ROWS})::BIGINT, i, (hash(i + 7) % 1000)::BIGINT FROM range({i * ROWS}, {(i + 1) * ROWS}) r(i)")
        for name in ["once", "other", "twice", "gone"]:
            ddl.append(f"CREATE TABLE {name}(k BIGINT, n INT, name TEXT, address TEXT, comment TEXT)")
            for i in range(3):
                ddl.append(f"INSERT INTO {name} SELECT i, (i % 25)::INT, {text} FROM range({i * ROWS // 3}, {(i + 1) * ROWS // 3}) r(i)")
        ddl.append(f"INSERT INTO other SELECT i, 3, 'other ' || i, 'elsewhere', NULL FROM range(500) r(i)")
        ddl.append("INSERT INTO twice SELECT * FROM twice WHERE k % 1000 = 5")
        ddl.append("DELETE FROM gone WHERE k % 11 = 3")
        invoke(a.binary, env, ";".join(ddl), 4, folder=folder)
        facts = newest(folder, "facts")
        orders = ["r DESC, c.k", "r DESC", "count(*) DESC, r, c.k", "max(f.d), c.name"]
        tails = ["LIMIT 20", "LIMIT 7 OFFSET 15", "LIMIT 2000"]
        keys = ["c.k, c.name, c.address, c.comment", "c.k, c.n, c.comment"]
        with server(a, host, extra=["--exchange-root", shared]) as (u, _), server(a, host, extra=["--exchange-root", shared]) as (v, _):
            how = ["--distributed", f"{u},{v}", "--exchange-dir", shared, "--worker-writes", "--replicated-joins", "--always-split"]
            for name, key, order, tail, having in itertools.product(["once", "other", "twice", "gone"], keys, orders, tails, ["", "HAVING sum(f.v) % 3 = 1"]):
                # Without a last key that settles it, ties may fall either way, so only the sums are compared.
                shown = "r" if order == "r DESC" else f"{key}, r"
                order = order.replace("c.name", key.split(", ")[-1] + ", c.k")
                sql = f"SELECT {shown.replace('c.', '')} FROM (SELECT {key}, sum(f.v) r FROM {newest(folder, name)} c JOIN {facts} f ON c.k = f.k WHERE f.d % 3 <> 1 GROUP BY {key} {having} ORDER BY {order} {tail})"
                _, _, one, _ = run(a.binary, env, sql)
                _, code, out, log = run(a.binary, client, sql, *how)
                same = code == 0 and one.strip() != "" and sorted(out.splitlines()) == sorted(one.splitlines())
                split = any(l.startswith("fragments: 2 workers") for l in log.splitlines())
                # Each worker sends only its first ones, either through the second stage or, where its groups are whole, straight here.
                most = 2 * sum(int(x) for x in re.findall(r"\d+", tail))
                whole = re.search(r"distributed gather: 2 tasks, (\d+) whole groups", log)
                top = any(l.startswith("exchange top:") for l in log.splitlines()) or (whole is not None and int(whole[1]) <= most)
                there += top
                if not same or (name == "once" and not split):
                    bad += 1
                    print("FAILED", name, key, order, tail, having, [l for l in log.splitlines() if l.startswith(("iceblood", "fragments", "error"))][:3], out[:150], one[:150])
        print(f"{there} queries had their first groups chosen on workers, {bad} failed")
    return bad or there == 0


if __name__ == "__main__":
    sys.exit(main())
