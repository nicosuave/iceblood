"""Check adaptive layouts, shared readers and owner-side join reduction on two and four servers."""
import argparse
from contextlib import ExitStack
import os
from pathlib import Path
import re
import secrets
import subprocess
import tempfile

from distributed import invoke, reap_engines, server, snapshot


def cases(table):
    # Both readers consume the same six thousand groups but may address different columns.
    group = f"SELECT k,count(*) n FROM {table} GROUP BY k"
    shared = f"WITH g AS MATERIALIZED ({group})"
    yield "fork", f"""{shared} SELECT a.k,a.n,b.n FROM g a JOIN g b ON a.k=b.k ORDER BY 1""", [
        "remote table: stage 0, group, 2 readers, 6000 rows", "distributed graph: 2 stages, 2 scan tasks"
    ], ["reuse", "reuse"]
    yield "different keys", f"""{shared} SELECT a.k,a.n,b.n FROM g a LEFT JOIN g b ON a.n=b.k ORDER BY 1""", [
        "remote table: stage 0, group, 2 readers, 6000 rows", "distributed graph: 2 stages, 2 scan tasks"
    ], ["rehash", "reuse"]
    yield "sparse", f"""WITH g AS MATERIALIZED (SELECT k,count(*) n FROM {table} WHERE k<31 GROUP BY k)
        SELECT a.k,a.n,b.n FROM g a LEFT JOIN g b ON a.n=b.k ORDER BY 1""", [
        "remote table: stage 0, group, 2 readers, 31 rows",
        r"adaptive stage: join, 62 rows, \d+ bytes, 1 owners"
    ], ["coalesce", "coalesce"]
    yield "regroup", f"""SELECT k, max(n) FROM (SELECT k,v,count(*) n FROM {table} GROUP BY k,v) g
        GROUP BY k ORDER BY k""", [
        "remote table: stage 0, group, 1 readers", "distributed graph: 2 stages, 2 scan tasks"
    ], ["reuse"]
    yield "window", f"""SELECT k,n,row_number() OVER (PARTITION BY n ORDER BY k)
        FROM ({group}) g ORDER BY k""", [
        "remote table: stage 0, group, 1 readers, 6000 rows", "adaptive stage: window, 6000 rows"
    ], ["reuse"]
    yield "sets", f"""SELECT k FROM ({group}) a EXCEPT ALL SELECT v FROM {table} ORDER BY 1""", [
        "adaptive stage: set,", "distributed graph:"
    ], ["reuse"]
    yield "HAVING before a fork", f"""WITH g AS MATERIALIZED ({group} HAVING count(*) > 3)
        SELECT a.k,a.n,b.n FROM g a JOIN g b ON a.k=b.k ORDER BY 1""", [
        "remote table: stage 1, filter, 2 readers, 6000 rows", "distributed graph: 3 stages, 2 scan tasks"
    ], ["reuse"] * 3
    yield "HAVING with empty output", f"""WITH g AS MATERIALIZED ({group} HAVING count(*) > 4)
        SELECT a.k,a.n,b.n FROM g a JOIN g b ON a.k=b.k ORDER BY 1""", [
        "remote table: stage 1, filter, 2 readers, 0 rows", "distributed graph: 3 stages, 2 scan tasks"
    ], ["reuse", "coalesce", "coalesce"]
    yield "computed projection", f"""WITH g AS MATERIALIZED (SELECT k,count(*)%3 n FROM {table} GROUP BY k)
        SELECT a.k,a.n,b.n FROM g a JOIN g b ON a.k=b.k ORDER BY 1""", [
        "remote table: stage 1, project, 2 readers, 6000 rows", "distributed graph: 3 stages, 2 scan tasks"
    ], ["reuse"] * 3
    yield "UNION ALL", f"""{shared} SELECT n,k FROM g UNION ALL SELECT n,k FROM g ORDER BY 1,2""", [
        "remote table: stage 0, group, 2 readers, 6000 rows", "adaptive stage: set, 12000 rows"
    ], ["reuse", "reuse"]
    # Hidden full-join validation columns must be dropped before the next read.
    yield "FULL JOIN then group", f"""{shared} SELECT a.k,max(b.n) FROM g a FULL JOIN g b ON a.n=b.k
        GROUP BY a.k ORDER BY a.k""", [
        "remote table: stage 1, join, 1 readers, 11999 rows", "distributed graph: 3 stages, 2 scan tasks"
    ], ["rehash", "reuse", "reuse"]
    yield "three readers", f"""{shared} SELECT k,n FROM g EXCEPT
        SELECT n,k FROM g INTERSECT SELECT k,n FROM g ORDER BY 1,2""", [
        "remote table: stage 0, group, 3 readers, 6000 rows",
        "remote table: stage 1, set, 1 readers, 1 rows", "distributed graph: 3 stages, 2 scan tasks"
    ], ["reuse", "rehash", "reuse", "reuse"]
    nullable = f"WITH g AS MATERIALIZED (SELECT k,count(*) n,min(v) x FROM {table} GROUP BY k)"
    yield "compound null-safe key", f"""{nullable}
        SELECT b.k,a.x,b.x,a.k FROM g a FULL JOIN g b ON a.x IS NOT DISTINCT FROM b.x AND a.k=b.k
        ORDER BY 1,2,3,4""", [
        "remote table: stage 0, group, 2 readers, 6000 rows", "distributed graph: 2 stages, 2 scan tasks"
    ], ["reuse", "reuse"]
    yield "nested readers", f"""{nullable}, h AS MATERIALIZED (SELECT n,max(k) k FROM g GROUP BY n)
        SELECT h.k,h.n,g.x FROM h JOIN g ON h.k=g.k ORDER BY 1""", [
        "remote table: stage 0, group, 2 readers, 6000 rows",
        "remote table: stage 1, group, 1 readers, 1 rows", "distributed graph: 3 stages, 2 scan tasks"
    ], ["rehash", "reuse", "reuse"]
    yield "wide SUM stays local between stages", f"""WITH g AS MATERIALIZED (SELECT k,sum(v) n FROM {table} GROUP BY k)
        SELECT a.k,a.n,b.n FROM g a JOIN g b ON a.k=b.k ORDER BY 1""", [], []


def shared_scan(a, env, folder):
    # A materialized scan up to 100,000 rows inherits table order. Use a
    # larger table so the worker scan may distribute the two files.
    base = folder / "shared-input"
    base.mkdir()
    invoke(a.binary, env, """create table t(k bigint, v bigint);
        insert into t select i,case when i%7<>0 then i%7 end from range(50001) t(i);
        insert into t select i,case when i%7<>0 then i%7 end from range(50001,100002) t(i)""",
        a.workers, folder=base)
    table = snapshot(base)
    # Neither alias needs the scan's initial one-column layout. The shared
    # writer can hash both columns once, including NULL-safe matches.
    return "shared scan layout", f"""WITH g AS MATERIALIZED (SELECT k,v FROM {table})
        SELECT a.k,a.v,b.v FROM g a JOIN g b ON a.k=b.k AND a.v IS NOT DISTINCT FROM b.v ORDER BY 1,2,3""", [
        "remote table: stage 0, scan, 2 readers, 100002 rows", "distributed graph: 2 stages, 2 scan tasks",
    ], ["reuse", "reuse"]


def width_cases(table):
    # The scan emits 4,800 rows. Each pair of physical hash partitions fits
    # on one owner. The shared result has too many possible pairs for one.
    shared = f"WITH g AS MATERIALIZED (SELECT k,count(*) n FROM {table} WHERE k<1200 GROUP BY k)"
    signals = [
        r"adaptive stage: group, 4800 rows, \d+ bytes, 2 owners",
        "remote table: stage 0, group, 2 readers, 1200 rows",
        r"adaptive stage: join, 2400 rows, \d+ bytes, 2 owners",
    ]
    yield "intermediate owners", f"{shared} SELECT a.k,a.n,b.n FROM g a JOIN g b ON a.k=b.k ORDER BY 1", signals, [
        "coalesce", "coalesce",
    ]
    yield "intermediate owners after rehash", f"""{shared}
        SELECT a.k,a.n,b.n FROM g a LEFT JOIN g b ON a.n=b.k ORDER BY 1""", signals, [
        "rehash", "coalesce",
    ]
    # Every key has four different residues modulo seven, except the 85
    # multiples of twenty that always produce NULL. Rank the 6,545 groups
    # inside their complete key partitions after the second coalescing.
    yield "intermediate window", f"""SELECT k,v,n,row_number() OVER (PARTITION BY k ORDER BY v DESC NULLS LAST)
        FROM (SELECT k,v,count(*) n FROM {table} WHERE k<1700 GROUP BY k,v) g ORDER BY 1,4""", [
        r"adaptive stage: group, 6800 rows, \d+ bytes, 2 owners",
        r"adaptive stage: window, 6545 rows, \d+ bytes, 2 owners",
    ], ["coalesce"]


def fixture(a, env, folder):
    invoke(a.binary, env, """CREATE TABLE t(k BIGINT,v BIGINT);
        INSERT INTO t SELECT i%6000,CASE WHEN i%7<>0 AND i%20<>0 THEN i%7 END FROM range(0,12000) t(i);
        INSERT INTO t SELECT i%6000,CASE WHEN i%7<>0 AND i%20<>0 THEN i%7 END FROM range(12000,24000) t(i)""",
        a.workers, folder=folder)
    return snapshot(folder)


def q13_cases(a, env, folder, customers):
    orders = folder / "orders"
    orders.mkdir()
    invoke(a.binary, env, """create table t(k bigint, order_id bigint, note varchar);
        insert into t values (1,11,'normal'), (2,null,'normal'), (3,13,'special delivery requests'), (5,15,null);
        insert into t values (1,21,'normal'), (4,24,'normal'), (null,26,'normal')""",
        a.workers, folder=orders)
    order_table = snapshot(orders)
    repeated = folder / "repeated"
    repeated.mkdir()
    insert = """insert into t select 1 + i%3,
        case when i%3=1 or (i%3=0 and i%5<>0) then i end,
        case when i%4=0 then 'special delivery requests' else 'normal' end
        from range({}, {}) t(i)"""
    invoke(a.binary, env, ";".join(["create table t(k bigint, order_id bigint, note varchar)",
                                    insert.format(0, 12000), insert.format(12000, 24000)]),
           a.workers, folder=repeated)
    repeated_table = snapshot(repeated)
    # Each customer key occurs four times across the two input files. Key 1 matches
    # two orders and key 4 matches one. Key 2 matches a NULL ID. The second pattern
    # rejects every non-NULL comment, so the join must still emit all 6,000 groups.
    for name, source, pattern, expected in [
        ("Q13", order_table, "%special%requests%", ["0,5998", "8,1", "4,1"]),
        ("Q13 empty orders", order_table, "%a%l%", ["0,6000"]),
        # Both producers contribute to every key. Of 6,000 qualifying orders per
        # key, 4,800, 6,000 and zero have non-NULL IDs. Each joins four customers.
        ("Q13 repeated", repeated_table, "%special%requests%", ["0,5998", "24000,1", "19200,1"]),
        ("Q13 repeated empty", repeated_table, "%a%l%", ["0,6000"]),
    ]:
        sql = f"""select n, count(*) as customers from (
            select c.k, count(o.order_id) as n from {customers} c
            left join {source} o on c.k = o.k and o.note not like '{pattern}'
            group by c.k
        ) counts group by n order by customers desc, n desc"""
        yield name, sql, [
            r"adaptive stage: (?:join|joined_group), \d+ rows, \d+ bytes, 2 owners",
            "remote table: stage 0, joined_group, 1 readers, 6000 rows,",
            "adaptive stage: group, 6000 rows,",
            r"adaptive load: stage 0, input 0, 24000 rows, [1-9]\d* files, 2 of 2 occupied, \d+ peak rows, 2 owner tasks",
            r"adaptive load: stage 1, input 0, 6000 rows,",
            "distributed graph: 2 stages, 4 scan tasks",
        ], ["reuse"], expected


def check(a, folder):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ICEBERG_CATALOG_", "ICEBLOOD_", "OTEL_"))}
    token = secrets.token_hex(24)
    root = folder / "shared"
    root.mkdir(mode=0o700)
    table = fixture(a, env, folder)
    with ExitStack() as stack:
        servers = []
        checks = [(2, *case) for case in q13_cases(a, env, folder, table)]
        if not a.q13_only:
            checks.extend((2, *case, None) for case in cases(table))
            checks.append((2, *shared_scan(a, env, folder), None))
            checks.extend((4, *case, None) for case in width_cases(table))
        for width, name, sql, signals, reads, expected in checks:
            while len(servers) < width:
                servers.append(stack.enter_context(server(a, dict(env, ICEBLOOD_TOKEN=token), extra=["--exchange-root", root])))
            cmd = [a.binary, "--no-init", "--stats", "--workers", "2", "--memory", "512",
                   "--distributed", ",".join(url for url, _ in servers[:width]), "--exchange-dir", root,
                   "--worker-writes", "--adaptive-stages"]
            if name == "shared scan layout":
                # Keep the shared scan through the optimizer's CTE inlining pass.
                cmd.extend(["--without", "apart"])
            reference, _ = invoke(a.binary, env, sql, a.workers)
            if expected is not None and reference.stdout.splitlines()[1:] != expected:
                raise RuntimeError(f"{name} expected {expected}, got local output\n{reference.stdout}")
            paths = [[], ["--typed-fragments", "--reuse-partitions"]]
            if name == "Q13 repeated":
                paths.append(["--without", "early-groups"])
            for flags in paths:
                run = subprocess.run([*cmd, *flags, sql], text=True, capture_output=True, timeout=90,
                                     env=dict(env, ICEBLOOD_WORKER_TOKEN=token))
                actual = re.findall(r"^remote read: stage \d+, (\w+),", run.stderr, re.M)
                if name == "Q13 repeated":
                    load = re.search(r"^adaptive load: stage 0, input 1, (\d+) rows,", run.stderr, re.M)
                    # A scan can push the ON filter down before moving raw rows.
                    wanted = {18000, 24000} if "--without" in flags else {6}
                    if not load or int(load[1]) not in wanted:
                        raise RuntimeError(f"{name} {flags} expected {wanted} order rows at the join\n{run.stderr}")
                if (run.returncode or run.stdout != reference.stdout or any(root.iterdir()) or
                        sorted(actual) != sorted(reads) or bool(signals) != ("distributed graph:" in run.stderr) or
                        any(not re.search(pattern, run.stderr) for pattern in signals)):
                    raise RuntimeError(f"{name} {flags} differed, used wrong layout, or leaked runs\n{run.stderr}")
            print("ok", name, len(reference.stdout.splitlines()) - 1, "rows", reads)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--q13-only", action="store_true", help="only check join reduction before regrouping")
    args = parser.parse_args()
    args.binary = args.binary.resolve(strict=True)
    args.workers = 4
    with reap_engines(), tempfile.TemporaryDirectory() as d:
        check(args, Path(d).resolve())
