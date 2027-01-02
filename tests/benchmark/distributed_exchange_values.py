"""Check dictionary-independent text, temporal and exact numeric data across two engines."""
import argparse
from itertools import zip_longest
import os
from pathlib import Path
import re
import secrets
import subprocess
import tempfile

from distributed import engines, invoke, reap_engines, server, snapshot


def tables(a, env, folder):
    # Change first-seen dictionary order in every file. More than one batch per producer.
    ddl = ["CREATE TABLE t(k VARCHAR, id BIGINT, label VARCHAR, d DATE, ts TIMESTAMP, tod TIME, "
           "price DECIMAL(12,2), total DECIMAL(18,2), active BOOLEAN, measure DOUBLE)"]
    for i in range(4):
        ddl.append(f"""INSERT INTO t SELECT
            CASE (i+{i})%7 WHEN 0 THEN NULL WHEN 1 THEN '' WHEN 2 THEN 'O''Neill'
                 WHEN 3 THEN 'ß' WHEN 4 THEN '猫' WHEN 5 THEN 'é' ELSE 'é' END,
            4*i+{i}, CASE WHEN i%11<>0 THEN 'label:' || CAST(i AS VARCHAR) END,
            CASE WHEN i%9<>0 THEN DATE '1969-12-25'+CAST(i%24 AS INTEGER) END,
            CASE i%3 WHEN 0 THEN TIMESTAMP '1960-06-05 04:03:02.000001'
                WHEN 1 THEN TIMESTAMP '2020-01-31 23:59:59.999999' END,
            CASE i%3 WHEN 1 THEN TIME '00:00:00' WHEN 2 THEN TIME '12:13:14.123456' END,
            CASE WHEN i%19<>0 THEN CAST((i%41-20)*0.05 AS DECIMAL(12,2)) END,
            CASE WHEN i%5=0 THEN -9999999999999999.99 WHEN i%5<>1 THEN 9999999999999999.99 END,
            CASE WHEN i%17<>0 THEN i%3=0 END,
            CASE i%8 WHEN 0 THEN NULL WHEN 1 THEN 'NaN'::DOUBLE WHEN 2 THEN 'Infinity'::DOUBLE
                 WHEN 3 THEN '-Infinity'::DOUBLE WHEN 4 THEN '-0.0'::DOUBLE WHEN 5 THEN 0.0::DOUBLE
                 ELSE (i%7-3)*0.1::DOUBLE END
            FROM range(40000) r(i)""")
    invoke(a.binary, env, ";".join(ddl), a.workers, folder=folder)
    other = folder / "other"
    other.mkdir()
    invoke(a.binary, env, """CREATE TABLE t(k VARCHAR, n BIGINT, price DECIMAL(12,2),m DOUBLE);
            INSERT INTO t VALUES ('猫',1,-0.05,0.0),('O''Neill',2,0.10,0.1),('',3,-1.00,'NaN'::DOUBLE),(NULL,4,NULL,NULL);
            INSERT INTO t VALUES ('é',5,0.05,'Infinity'::DOUBLE),('ß',6,1.00,'-Infinity'::DOUBLE),
                ('猫',7,-0.05,-0.1),('missing',8,0,0.0)""", a.workers, folder=other)
    return snapshot(folder), snapshot(other)


def cases(t, u):
    yield "text groups beyond candidate cap", "exchange.group", f"""SELECT label,count(*) AS n FROM {t}
            GROUP BY label ORDER BY n DESC,label LIMIT 65537"""
    yield "text groups", "exchange.group", f"""SELECT k,count(*),min(label),max(label),sum(id),
        count(DISTINCT label) FROM {t} GROUP BY k ORDER BY k"""
    yield "text distinct", "exchange.distinct", f"SELECT count(DISTINCT k),sum(id),count(*) FROM {t}"
    yield "date range", "exchange.group", f"""SELECT d,count(*),min(k),max(ts) FROM {t}
            WHERE d >= DATE '1969-12-27' AND d < DATE '1970-01-05' GROUP BY d ORDER BY d"""
    yield "temporal groups", "exchange.group", f"""SELECT ts,tod,min(d),max(k),count(*)
            FROM {t} GROUP BY ts,tod ORDER BY ts,tod"""
    yield "timestamp filter", "exchange.group", f"""SELECT d,count(*),max(ts) FROM {t}
            WHERE ts < TIMESTAMP '1970-01-01 00:00:00' GROUP BY d ORDER BY d"""
    yield "text null-safe join", "exchange.join", f"""SELECT a.id,a.k,b.n FROM {t} a JOIN {u} b
            ON a.k IS NOT DISTINCT FROM b.k ORDER BY a.id,b.n"""
    yield "text full join", "exchange.join", f"""SELECT a.id,a.k,b.k,b.n FROM {t} a FULL JOIN {u} b
            ON a.k=b.k ORDER BY a.id,b.n"""
    yield "text empty build", "exchange.join", f"""SELECT a.id,b.k FROM {t} a LEFT JOIN
            (SELECT k FROM {u} WHERE n=4) b ON a.k=b.k ORDER BY a.id"""
    yield "text partition", "exchange.window", f"""SELECT id,row_number() OVER (PARTITION BY k ORDER BY d,id),
            lag(label) OVER (PARTITION BY k ORDER BY d,id) FROM {t} ORDER BY id"""
    yield "distinct tuples", "exchange.group", f"SELECT DISTINCT k,d,ts,tod FROM {t} ORDER BY k,d,ts,tod"
    yield "text payload", "exchange.sort", f"SELECT id,label,k,d FROM {t} ORDER BY id DESC"
    yield "typed top", "gather.top", f"SELECT k,d,id,label FROM {t} ORDER BY k,d,id LIMIT 100 OFFSET 500"
    yield "text list", "exchange.group", f"""SELECT k,count(*),sum(id) FROM {t}
            WHERE k IN ('猫','O''Neill','','ß') GROUP BY k ORDER BY k"""
    yield "text residual", "exchange.group", f"""SELECT k,count(*) FROM {t}
            WHERE k <> '' AND label LIKE '%el:34%' GROUP BY k ORDER BY k"""
    yield "decimal groups", "exchange.group", f"""SELECT price,count(*),min(total),max(total),
            sum(total),sum(DISTINCT total),avg(price) FROM {t} GROUP BY price ORDER BY price"""
    yield "decimal range", "exchange.group", f"""SELECT k,count(*),sum(price),avg(price) FROM {t}
            WHERE price >= -0.35 AND price < 0.15 AND price <> -0.10 GROUP BY k ORDER BY k"""
    yield "decimal distinct", "exchange.distinct", f"""SELECT count(DISTINCT price),
            sum(DISTINCT price),sum(total),min(price) FROM {t}"""
    yield "decimal join", "exchange.join", f"""SELECT a.id,a.price,b.n FROM {t} a LEFT JOIN {u} b
            ON a.price IS NOT DISTINCT FROM b.price ORDER BY a.id,b.n"""
    yield "decimal window", "exchange.window", f"""SELECT id,sum(total) OVER (PARTITION BY price
            ORDER BY id ROWS BETWEEN 60 PRECEDING AND CURRENT ROW),lag(price) OVER
            (PARTITION BY price ORDER BY id) FROM {t} ORDER BY id"""
    yield "decimal sort", "exchange.sort", f"SELECT price,total,id FROM {t} ORDER BY price DESC NULLS FIRST,id"
    yield "decimal arithmetic", "gather.aggregate", f"""SELECT sum(price * price), min(total)
            FROM {t} WHERE price IN (-0.05,0.20,0.85)"""
    yield "decimal states", "gather.aggregate", f"""SELECT sum(total),avg(total),avg(price),
            count(price),min(k),max(d),min(ts),avg(price) FILTER (WHERE id=9) FROM {t} WHERE id>25001"""
    yield "decimal distinct means", "exchange.distinct", f"""SELECT avg(DISTINCT price),
            sum(DISTINCT price),avg(total),count(*) FROM {t} WHERE id<12345"""
    yield "decimal products", "exchange.group", f"""SELECT k,sum(price * (1 - price)),
            sum(price * (1 - price) * (1 + price)),avg(price) FROM {t} GROUP BY k ORDER BY k"""
    for op in ["UNION", "EXCEPT", "EXCEPT ALL", "INTERSECT", "INTERSECT ALL"]:
        yield "typed " + op, "exchange.set", (f"SELECT k,price FROM {t} WHERE id<3000 {op} "
                                             f"SELECT k,price FROM {u} ORDER BY 1,2")
    yield "boolean grouping", "exchange.group", f"""SELECT active,count(*),count(active),min(measure)
            FROM {t} GROUP BY active ORDER BY active"""
    yield "boolean input", "exchange.group", f"""SELECT k,count(*),count(DISTINCT active)
            FROM {t} WHERE active OR active IS NULL GROUP BY k ORDER BY k"""
    yield "floating point keys", "exchange.group", f"""SELECT measure,active,count(*),sum(id)
            FROM {t} GROUP BY measure,active ORDER BY measure,active"""
    yield "double distinct", "exchange.distinct", f"SELECT count(DISTINCT measure),max(measure) FROM {t}"
    yield "double null-safe join", "exchange.join", f"""SELECT a.id,a.measure,b.n FROM {t} a JOIN {u} b
            ON a.measure IS NOT DISTINCT FROM b.m ORDER BY a.id,b.n"""
    yield "double filter", "exchange.group", f"""SELECT active,count(*),min(measure),max(measure)
            FROM {t} WHERE measure >= -0.1::DOUBLE GROUP BY active ORDER BY active"""
    yield "double ordering", "exchange.sort", f"""SELECT id,active,measure FROM {t}
            ORDER BY measure DESC NULLS FIRST,active,id"""
    yield "bool projection", "gather.top", f"SELECT active FROM {t} ORDER BY id DESC LIMIT 43"
    yield "text range", "exchange.sort", f"SELECT k,label,id FROM {t} ORDER BY k NULLS FIRST,label DESC,id"
    yield "shared text prefix", "exchange.sort", f"SELECT label,k,id FROM {t} ORDER BY label DESC NULLS LAST,k,id"
    yield "decimal cast top", "gather.top", f"""SELECT price::DECIMAL(18,2) AS p,id FROM {t}
            ORDER BY p,id LIMIT 9 OFFSET 3"""
    yield "decimal cast extrema", "exchange.group", f"""SELECT k,
            max(price::DECIMAL(18,2)),min(price::DECIMAL(14,2)) FROM {t} GROUP BY k ORDER BY k"""
    yield "decimal product extrema", "exchange.group", f"""SELECT k,min(total*total),max(total*total),
            min(total*0.99),max(total*0.99) FROM {t} GROUP BY k ORDER BY k"""
    yield "modulus", "exchange.group", f"SELECT id%17,count(*) FROM {t} GROUP BY id%17 ORDER BY 1"
    yield "calendar keys", "exchange.group", f"""SELECT year(d),month(d),day(ts),count(*)
            FROM {t} GROUP BY year(d),month(d),day(ts) ORDER BY 1,2,3"""
    yield "text keys", "exchange.group", f"""SELECT lower(k),length(k),count(*)
            FROM {t} GROUP BY lower(k),length(k) ORDER BY 1,2"""
    yield "computed window partition", "exchange.window", f"""SELECT id,
            row_number() OVER (PARTITION BY id%97 ORDER BY id) FROM {t} ORDER BY id"""


def check(a, folder):
    token = secrets.token_hex(24)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ICEBERG_CATALOG_", "ICEBLOOD_", "OTEL_"))}
    client = dict(env, ICEBLOOD_WORKER_TOKEN=token)
    host = dict(env, ICEBLOOD_TOKEN=token)
    root = folder / "shared"
    root.mkdir()
    extra = ["--exchange-root", root] if a.worker_writes else []
    flags_write = ["--worker-writes"] if a.worker_writes else []
    if a.native_fragments:
        flags_write.extend(["--typed-fragments", "--native-fragments"])
    tables_ = tables(a, env, folder)
    with server(a, host, extra=extra) as (left, p), server(a, host, extra=extra) as (right, q):
        for name, expected, sql in cases(*tables_):
            local, _ = invoke(a.binary, env, sql, a.workers)
            cmd = [a.binary, "--no-init", "--workers", str(a.workers), "--memory", "512", "--cache-memory", "128",
                   "--stats", "--distributed", f"{left},{right}", "--exchange-dir", root, *flags_write, sql]
            remote = subprocess.run(cmd, env=client, text=True, capture_output=True, timeout=90)
            if remote.returncode or not remote.stdout or any(root.iterdir()):
                raise RuntimeError(f"{name} failed or leaked files: {remote.stderr}")
            if local.stdout != remote.stdout:
                for i, (old, new) in enumerate(zip_longest(local.stdout.splitlines(), remote.stdout.splitlines())):
                    if old != new:
                        raise RuntimeError(f"{name}, row {i}: {old!r} != {new!r}")
                raise RuntimeError(f"{name}: CSV differs")
            stages = re.findall(r"^distributed (exchange|gather): .*?\((\w+)\)$", remote.stderr, re.M)
            if [".".join(s) for s in stages] != [expected]:
                raise RuntimeError(f"{name}: expected {expected}, got {stages}\n{remote.stderr}")
            print("ok", name, expected, len(remote.stdout.splitlines()) - 1, "rows")
        print("engine PIDs", engines(p), engines(q))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--worker-writes", action="store_true")
    parser.add_argument("--native-fragments", action="store_true", help="enable worker writes with bound scan programs")
    args = parser.parse_args()
    if args.native_fragments:
        args.worker_writes = True
    args.binary = args.binary.resolve(strict=True)
    args.workers = 4
    with reap_engines(), tempfile.TemporaryDirectory() as d:
        check(args, Path(d).resolve())
