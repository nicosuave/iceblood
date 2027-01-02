#!/usr/bin/env python3
"""Check numeric results, row identity and overflow on two loopback workers.

    python3 tests/benchmark/distributed_numeric.py ./iceblood
"""
import argparse
import csv
from decimal import Decimal
import io
import os
from pathlib import Path
import re
import secrets
import subprocess
import tempfile

from distributed import invoke, reap_engines, server, snapshot
from distributed_exchange import gateway, paths


MAX = 2**63 - 1
PRICE = Decimal("9999999999999999.99")
CREDIT = Decimal("-9999999999999999.98")


def fixture(args, env, folder):
    # Each file has both signs. The two partial sums of x overflow BIGINT
    # in opposite directions. The positive decimal sums need >64 bits too.
    ddl = ["""create table t(id bigint, k bigint, x bigint, d decimal(18,2),
                            m double, exact_sum double, rounded_sum double)"""]
    for start, positive, zero, sign, small in [(0, 10, "-0.0", "", 1), (26, 14, "0.0", "-", 32)]:
        ddl.append(f"""insert into t select
            i + {start},
            case when i < {positive} then 0 when i < {positive + 12} then 1 else 2 end,
            case when i < {positive} then {MAX} when i < {positive + 12} then -{MAX - 1} end,
            case when i < {positive} then {PRICE} when i < {positive + 12} then {CREDIT} end,
            case i when 0 then '-Infinity'::double when 1 then '{zero}'::double
                   when 2 then 'Infinity'::double when 3 then 'NaN'::double when 4 then 1.5::double end,
            case when i < 10 then {sign}{2**46}::double when i = 10 then 0.125::double end,
            case when i = 0 then {sign}{2**53}::double when i = 1 then {small}::double end
            from range(26) r(i)""")
    invoke(args.binary, env, ";".join(ddl), args.workers, folder=folder)
    return snapshot(folder)


def cases(t):
    yield "wide partials", "gather.aggregate", f"""
        select count(*), count(x), sum(x), avg(x), sum(d), avg(d),
               sum(x) filter (where k = 0), sum(d) filter (where k = 0)
        from {t}""", [(52, 48, 24, 0.5, "0.24", 0.005, 24 * MAX, PRICE * 24)]
    yield "complete groups", "exchange.group", f"""
        select k, count(*), count(d), sum(x), sum(d), min(d), max(d), avg(d)
        from {t} group by k order by k""", [
            (0, 24, 24, 24 * MAX, PRICE * 24, PRICE, PRICE, 1e16),
            (1, 24, 24, -24 * (MAX - 1), CREDIT * 24, CREDIT, CREDIT, -1e16),
            (2, 4, 0, "NULL", "NULL", "NULL", "NULL", "NULL")]
    yield "distinct cents", "exchange.distinct", f"""
        select count(distinct d), sum(distinct d), avg(distinct d), sum(x)
        from {t}""", [(2, "0.01", 0.005, 24)]
    # A group may show either representative of the zeros. Their count,
    # row identities and position relative to infinities and NaNs are exact.
    yield "floating keys", "exchange.group", f"""
        select m, count(*), count(m), min(id), max(id)
        from {t} group by m order by m nulls last""", [
            ("-inf", 2, 2, 0, 26), ({"0.0", "-0.0"}, 2, 2, 1, 27),
            (1.5, 2, 2, 4, 30), ("inf", 2, 2, 2, 28), ("nan", 2, 2, 3, 29),
            ("NULL", 42, 0, 5, 51)]
    # In a payload the sign belongs to the row. Sorting must preserve both.
    yield "ordered payloads", "exchange.sort", f"""
        select id, m from {t} order by m nulls last, id""", [
            (0, "-inf"), (26, "-inf"), (1, "-0.0"), (27, "0.0"),
            (4, 1.5), (30, 1.5), (2, "inf"), (28, "inf"), (3, "nan"), (29, "nan"),
            *((i, "NULL") for i in range(52) if i % 26 >= 5)]
    # All partial sums in the first column are representable in eighths.
    # In the second, adding 1 to 2**53 or 2**53+32 can round away the 1.
    # Only that sum and its mean can vary with reduction order.
    yield "cancellation", "gather.scan", f"""
        select sum(exact_sum), count(exact_sum), sum(rounded_sum), avg(rounded_sum),
               count(rounded_sum), sum(m), avg(m) from {t}""", [
            (0.25, 22, {"32.0", "33.0"}, {"8.0", "8.25"}, 4, "nan", "nan")]
    # Either sum passes this predicate. No tolerance applies to which
    # groups survive or to the number of rows in a surviving group.
    yield "cancellation in having", "gather.scan", f"""
        select k, count(*), sum(rounded_sum) from {t}
        group by k having sum(rounded_sum) > 31 order by k""", [(0, 24, {"32.0", "33.0"})]
    for col, typ in [("x", "bigint"), ("d", "decimal(18,2)")]:
        yield f"overflow casting to {typ}", "gather.aggregate", f"""
            select cast(sum({col}) as {typ}) from {t} where k = 0""", None


def verify(name, run, expected):
    if expected is None:
        if run.returncode <= 0 or run.stdout or "out of range:" not in run.stderr:
            raise RuntimeError(f"{name}: expected overflow without rows\n{run.stdout}\n{run.stderr}")
        return next(line for line in run.stderr.splitlines() if "out of range:" in line)
    rows = list(csv.reader(io.StringIO(run.stdout)))
    if run.returncode or len(rows) != len(expected) + 1 or len(rows[0]) != len(expected[0]):
        raise RuntimeError(f"{name}: unexpected result\n{run.stdout}\n{run.stderr}")
    for i, (got, want) in enumerate(zip(rows[1:], expected), 1):
        if len(got) != len(want):
            raise RuntimeError(f"{name}: row {i} width {len(got)} != {len(want)}")
        for j, (cell, value) in enumerate(zip(got, want), 1):
            if isinstance(value, set):
                if cell in value:
                    continue
            elif isinstance(value, float):
                if float(cell) == value:
                    continue
            elif cell == str(value):
                continue
            raise RuntimeError(f"{name}: row {i}, column {j}: {cell!r} expected {value!r}")
    return rows[0]


def check(args, folder):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ICEBERG_CATALOG_", "ICEBLOOD_", "OTEL_"))}
    token = secrets.token_hex(24)
    host = dict(env, ICEBLOOD_TOKEN=token)
    client = dict(env, ICEBLOOD_WORKER_TOKEN=token)
    table = fixture(args, env, folder)
    files = sorted((folder / "t" / "data").glob("*.parquet"))
    root = folder / "shared"
    root.mkdir(mode=0o700)
    base = [args.binary, "--no-init", "--workers", str(args.workers), "--stats",
            "--memory", "512", "--cache-memory", "128"]
    with server(args, host) as (left, _), server(args, host) as (right, _), \
            gateway(left, root) as a, gateway(right, root) as b:
        flags = ["--distributed", f"{a.url},{b.url}", "--exchange-dir", root]
        for name, stage, sql, expected in cases(table):
            local = subprocess.run([*base, sql], env=env, capture_output=True, text=True, timeout=60)
            reference = verify(name + " local", local, expected)
            for worker in (a, b):
                worker.scans.clear()
                worker.producer_ipc.clear()
            remote = subprocess.run([*base, *flags, sql], env=client, capture_output=True, text=True, timeout=60)
            if verify(name + " distributed", remote, expected) != reference or any(root.iterdir()):
                raise RuntimeError(f"{name}: changed header, diagnostic or leaked exchange files\n{remote.stderr}")
            # Failed projections do not report stats. Check the two successful
            # partial scans directly, including the aggregate before the cast.
            scans = [q for _, q in a.scans + b.scans]
            if (any(len(p.scans) != 1 or len(p.producer_ipc) != 1 for p in (a, b)) or len(files) != 2 or
                    sorted(path for q in scans for path in paths(q)) != files or
                    any(table not in q or (stage == "gather.aggregate") != ("sum(" in q.lower()) for q in scans)):
                raise RuntimeError(f"{name}: wrong worker assignments {scans}\n{remote.stderr}")
            stages = re.findall(r"^distributed (exchange|gather): .*?\((\w+)\)$", remote.stderr, re.M)
            if expected is not None and [".".join(s) for s in stages] != [stage]:
                raise RuntimeError(f"{name}: expected {stage}\n{remote.stderr}")
            print("ok", name, stage)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    args.binary = args.binary.resolve(strict=True)
    args.workers = 4
    with reap_engines(), tempfile.TemporaryDirectory() as directory:
        check(args, Path(directory).resolve())
