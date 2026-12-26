"""Windows without ORDER BY inside larger queries, against the same query with the order of the table spelled out in DuckDB.

    unordered_deep.py ICEBLOOD SEED [QUERIES]

`id` grows in the order of the rows, in Parquet files and in Iceberg tables of several inserts with deletes. Windows without an order go by it, also
below joins, aggregates, UNION ALL, other windows and filters, in CTEs that are read twice, and with little memory. row_order.py has the plain ones.
"""

import csv
import io
import os
import random
import subprocess
import sys
import tempfile

import duckdb

BINARY, SEED = os.path.abspath(sys.argv[1]), int(sys.argv[2])
QUERIES = int(sys.argv[3]) if len(sys.argv) > 3 else 60
R = random.Random(SEED)
WHOLE = "ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING"
D = duckdb.connect()


def one(*xs):
    return R.choice(xs)


def ours(folder, sql, *options):
    r = subprocess.run([BINARY, "--folder", folder, *options, sql], capture_output=True, text=True, timeout=120)
    if r.returncode:
        return f"error {r.returncode}: {r.stderr.strip()[:300]}"
    return sorted(tuple(x) for x in list(csv.reader(io.StringIO(r.stdout)))[1:] if not x or not x[0].startswith("time_us"))


def text(v):
    return "NULL" if v is None else str(v)


def windows(n):
    """`n` calls as pairs: without the order, and with it."""
    made = []
    for i in range(n):
        by = one("", "", "PARTITION BY g", "PARTITION BY s", "PARTITION BY g, s", "PARTITION BY k % 3")
        call, frame = one(
            ("row_number()", None),
            ("row_number()", None),
            ("lag(k)", None),
            (f"lead(id, {R.randint(1, 40)}, -1)", None),
            (f"ntile({R.randint(1, 9)})", None),
            ("first_value(k)", WHOLE),
            ("last_value(s)", WHOLE),
            (f"nth_value(id, {R.randint(1, 5)})", WHOLE),
            ("sum(k)", "ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW"),
            ("count(k)", f"ROWS BETWEEN {R.randint(0, 9)} PRECEDING AND {R.randint(0, 9)} FOLLOWING"),
            ("max(s)", f"ROWS BETWEEN CURRENT ROW AND {R.randint(0, 99)} FOLLOWING"),
            ("sum(k)", WHOLE),
        )
        plain = frame if frame and frame != WHOLE else ""
        made.append((f"{call} OVER ({by} {plain}) AS w{i}", f"{call} OVER ({by} ORDER BY id {frame or ''}) AS w{i}"))
    return made


def query(sources):
    """A query as a function of 0 (without orders) or 1 (with them)."""
    source = R.choice(sources)
    where = one("", "", " WHERE k < 500", " WHERE g = 3", " WHERE k % 7 = 1 AND s <> 'v3'", " WHERE id > 7000", " WHERE k IN (1, 2, 3)", " WHERE s LIKE 'v1%'", " WHERE k IS NOT NULL")
    n = R.randint(1, 3)
    calls = windows(n)
    names = ", ".join(f"w{i}" for i in range(n))
    keep = one("id, ", "g, s, ", "id, k, ", "")
    inner = [f"SELECT {keep}{', '.join(c[o] for c in calls)} FROM {source}{where}" for o in (0, 1)]
    full = [f"SELECT id, g, k, s, {', '.join(c[o] for c in calls)} FROM {source}{where}" for o in (0, 1)]
    other = R.choice(sources)
    shape = R.randrange(10)
    test = f"w{R.randrange(n)}"
    if shape < 2:
        return inner
    if shape == 2:
        return [f"SELECT g, count(*), min({test}), max({test}), count({test}) FROM ({q}) GROUP BY g" for q in full]
    if shape == 3:
        far = R.randrange(3)
        return [f"SELECT q.id, {names}, o.k FROM ({q}) q JOIN {other} o ON o.id = q.id + {far}" for q in full]
    if shape == 4:
        # Over another window rows have no order of their own (docs/queries.md), so the outer one names it in both.
        again = windows(1)[0][1].replace("AS w0", "AS z")
        return [f"SELECT q.*, {again} FROM ({q}) q" for q in full]
    if shape == 5:
        return [f"WITH q AS ({q}) SELECT a.id, a.{test}, b.{test} FROM q a JOIN q b ON a.id = b.id" for q in full]
    if shape == 6:
        return [f"SELECT id, {names} FROM ({q}) UNION ALL SELECT id, {names} FROM ({q}) WHERE g = 1" for q in full]
    if shape == 7:
        cut, op = R.randint(1, 3000), one("<=", ">", "=")
        return [f"SELECT * FROM (SELECT id, k, row_number() OVER ({order}) AS n FROM {source}{where}) WHERE n {op} {cut}" for order in ("", "ORDER BY id")]
    if shape == 8:
        return [f"SELECT id, {names} FROM ({q}) q WHERE EXISTS (SELECT 1 FROM {other} o WHERE o.k = q.k AND o.g = 2)" for q in full]
    return [f"SELECT s, sum(id), count(DISTINCT {test}) FROM ({q}) WHERE {test} IS NOT NULL GROUP BY s" for q in full]


bad = done = both = 0
with tempfile.TemporaryDirectory() as folder:
    os.mkdir(f"{folder}/t")
    row = "i AS id, nullif((i * 7919) % 1000, 13) AS k, (i * 104729) % 17 AS g, 'v' || (i * 31 % 101) AS s"
    sources, at = [], 0
    for name, files, rows in (("a", 1, one(9000, 70_000, 200_000)), ("b", 4, one(3000, 40_000)), ("c", 9, 1500)):
        os.mkdir(f"{folder}/{name}")
        for f in range(files):
            D.execute(f"COPY (SELECT {row} FROM range({f * rows}, {(f + 1) * rows}) t(i)) TO '{folder}/{name}/f{f}.parquet' (ROW_GROUP_SIZE {one(2048, 6000, 130_000)})")
        sources.append(f"'{folder}/{name}/*.parquet'")
    for name in ("it", "iu"):
        for sql in [f"CREATE TABLE {name} (id BIGINT, k BIGINT, g BIGINT, s VARCHAR)"] + [
            x for j in range(R.randint(2, 7)) for n in [one(1, 50, 3000, 60_000)] for x in (f"INSERT INTO {name} SELECT {row} FROM range({j * 100_000}, {j * 100_000 + n}) t(i)", f"DELETE FROM {name} WHERE id % {R.randint(2, 9)} = 0 AND id < {R.randrange(700_000)}")
        ]:
            got = ours(folder, sql)
            assert isinstance(got, list), got
            D.execute(sql)
        sources.append(name)
    for n in range(QUERIES):
        plain, ordered = query(sources)
        options = one([], [], ["--workers", "1"], ["--memory", "8"], ["--memory", "2", "--workers", "3"])
        try:
            want = sorted(tuple(text(v) for v in x) for x in D.execute(ordered).fetchall())
        except duckdb.Error as e:
            want = f"error {str(e)[:200]}"
        got = ours(folder, plain, *options)
        done += 1
        if isinstance(want, str) and isinstance(got, str):
            both += 1
        elif want != got:
            bad += 1
            print("BAD", *options, plain, "\n  want", want[:3] if isinstance(want, list) else want, len(want), "\n  got ", got[:3] if isinstance(got, list) else got, len(got), flush=True)
print(f"{SEED}: {done} queries, {both} refused by both, {bad} bad")
sys.exit(bad > 0)
