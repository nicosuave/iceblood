"""Answers of two workers against one node where a split could change them without an error: row groups cut between workers under further
conditions on the same files, braces in file names, subqueries whose answer depends on who runs them, row groups of very different sizes,
columns declared with a type they aren't stored as, and the spill quota over several waves.

    python3 tests/benchmark/distributed_agreement.py ./iceblood"""
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import tempfile

from distributed import invoke, server


class Args:
    def __init__(self, binary): self.binary, self.workers = binary, 8


# Ways to split a query: with nothing shared, with one exchange, and with fragments, which a query that has to run on the workers has to take.
WAYS = {"gathered": [], "exchanged": ["--worker-writes", "--partial-aggregates"], "fragments": ["--worker-writes", "--partial-aggregates", "--replicated-joins", "--always-split"]}
COPIED = re.compile(r"fragments: \d+ workers, .*\b[1-9]\d* replicated scans")
RAN = re.compile(r"fragments: \d+ workers\b|distributed exchange: \d+ producers|distributed gather: \d+ tasks")

TABLES = [
    # Two files of several row groups, one larger than the other, so that one is cut.
    "CREATE TABLE cut(a BIGINT, b BIGINT) WITH ('write.parquet.row-group-limit' = '1000')",
    "INSERT INTO cut SELECT i, i % 7 FROM range(9000) r(i)", "INSERT INTO cut SELECT i, i % 7 FROM range(9000, 12000) r(i)",
    "INSERT INTO cut SELECT i, i % 7 FROM range(12000, 14000) r(i)",
    "CREATE TABLE \"br{}ace\"(a BIGINT, b BIGINT)", *(f"INSERT INTO \"br{{}}ace\" SELECT i, i % 7 FROM range({i * 3000}, {(i + 1) * 3000}) r(i)" for i in range(4)),
    "CREATE TABLE own(id BIGINT, ms TIMESTAMP_MS, s TIMESTAMP_S, iv INTERVAL, tiny TINYINT, e ENUM('z', 'y', 'x'), j JSON)",
    *(f"""INSERT INTO own SELECT i, make_timestamp(i * 86400000000 + 123000)::TIMESTAMP_MS, make_timestamp(i * 3600000000)::TIMESTAMP_S, to_days((i % 40)::INT) + to_hours(i % 5),
        (i % 100)::TINYINT, ['z', 'y', 'x'][1 + i % 3]::ENUM('z', 'y', 'x'), ('{{"k": ' || i % 9 || '}}')::JSON FROM range({k * 2000}, {(k + 1) * 2000}) r(i)""" for k in range(4)),
    # The last row group of the larger file has nearly all of its rows, since rows with long texts fill the others.
    "CREATE TABLE uneven(k BIGINT, v BIGINT, t VARCHAR) WITH ('write.parquet.row-group-size-bytes' = '1048576')",
    "INSERT INTO uneven SELECT (hash(i) % 40000)::BIGINT, i, '' FROM range(60000) r(i)",
    "INSERT INTO uneven SELECT (hash(i) % 40000)::BIGINT, i, CASE WHEN i >= 6000 THEN '' ELSE (SELECT string_agg(md5((i * 1000 + j)::VARCHAR), '') FROM range(120) q(j)) END FROM range(106000) r(i) ORDER BY i",
    "CREATE TABLE dim(k BIGINT, n BIGINT)", "INSERT INTO dim SELECT i, i % 50 FROM range(20000) r(i)", "INSERT INTO dim SELECT i, i % 50 FROM range(20000, 40000) r(i)",
    "CREATE TABLE wide(k BIGINT, v BIGINT, w BIGINT)", *(f"INSERT INTO wide SELECT (hash(i) % 40000)::BIGINT, (hash(i + 1) % 1000000007)::BIGINT, (hash(i + 2) % 1000000007)::BIGINT FROM range({i * 150000}, {(i + 1) * 150000}) r(i)" for i in range(4)),
]

# Whether the fragments of a query have to run on the workers. None: it is enough that the answer is right. "once": what each worker
# would read for itself, and might choose another row of, has to be read once.
QUERIES = [
    ("SELECT count(*), sum(a) FROM cut WHERE b < 6", True),
    ("SELECT b, count(*), sum(a) FROM cut GROUP BY b ORDER BY b", True),
    ("SELECT count(*), sum(a) FROM cut WHERE filename = '{big}' AND (filename <> '{big}' OR file_row_group_number < 5)", None),
    ("SELECT count(*), sum(a) FROM cut WHERE (filename <> '{big}' OR file_row_group_number >= 1) AND (filename <> '{big}' OR file_row_group_number < 7)", None),
    ("SELECT a.b, count(*) FROM cut a JOIN cut b ON a.a = b.a GROUP BY a.b ORDER BY 1", True),
    ("SELECT count(*), sum(a) FROM \"br{{}}ace\"", True),
    ("SELECT x.b, count(*), sum(y.a) FROM \"br{{}}ace\" x JOIN \"br{{}}ace\" y ON x.a = y.a GROUP BY x.b ORDER BY 1", True),
    ("SELECT d.n, count(*), sum(u.v) FROM uneven u JOIN dim d ON u.k = d.k GROUP BY d.n ORDER BY d.n", True),
    ("SELECT u.k, count(*), sum(w.v) FROM uneven u JOIN wide w ON u.k = w.k GROUP BY u.k ORDER BY u.k LIMIT 50", True),
    ("SELECT k, v FROM uneven WHERE v % 1000 = 7 ORDER BY v, k", True),
    # Each group has one value, whichever that is, unless two workers chose it.
    ("SELECT count(*) FROM (SELECT y.b, min(w.k) AS lo, max(w.k) AS hi FROM wide w JOIN (SELECT c.b, any_value(c.a) AS v FROM cut c JOIN dim d ON c.a = d.k GROUP BY c.b) y ON w.k = y.v GROUP BY y.b) WHERE lo <> hi", "once"),
    ("SELECT count(*), sum(w.v) FROM wide w JOIN (SELECT c.b, max(c.a) AS v FROM cut c JOIN dim d ON c.a = d.k GROUP BY c.b) y ON w.k = y.v", True),
    ("SELECT x.b, count(*) FROM cut x JOIN (SELECT a % 1000 AS k, any_value(a) AS v FROM cut GROUP BY 1) y ON x.a = y.v GROUP BY x.b ORDER BY 1", None),
    ("SELECT count(*) FROM cut WHERE a IN (SELECT first(a) FROM cut GROUP BY b)", None),
    ("SELECT count(*), sum(CASE WHEN ms > TIMESTAMP '1975-01-01' THEN 1 END), min(ms), max(ms) FROM own", None),
    ("SELECT ms, count(*) FROM own GROUP BY ms ORDER BY ms LIMIT 20", None), ("SELECT s, sum(id) FROM own WHERE id % 3 = 1 GROUP BY s ORDER BY s LIMIT 20", None),
    ("SELECT iv, count(*) FROM own GROUP BY iv ORDER BY iv", None), ("SELECT min(iv), max(iv) FROM own", None),
    ("SELECT tiny, min(ms), max(s) FROM own GROUP BY tiny ORDER BY tiny", None), ("SELECT e, count(*), min(id) FROM own GROUP BY e ORDER BY e", None),
    ("SELECT j, count(*) FROM own GROUP BY j ORDER BY j::VARCHAR", None),
    ("SELECT a.ms, count(*) FROM own a JOIN own b ON a.ms = b.ms GROUP BY a.ms ORDER BY 1 LIMIT 20", None),
    ("SELECT o.s, o.iv, d.n FROM own o JOIN dim d ON d.k = o.id WHERE o.id % 500 = 3 ORDER BY o.id", None),
]


def said(r): return r.stderr.split("TransportStats")[0].strip()[-300:]


def main():
    a = Args(os.path.abspath(sys.argv[1]))
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ICEBERG_CATALOG_", "ICEBLOOD_", "OTEL_"))}
    token = secrets.token_hex(24)
    host, client = dict(env, ICEBLOOD_TOKEN=token), dict(env, ICEBLOOD_WORKER_TOKEN=token)
    bad = 0
    with tempfile.TemporaryDirectory() as tmp:
        lake, shared = Path(tmp).resolve() / "lake", Path(tmp).resolve() / "shared"
        shared.mkdir()
        invoke(a.binary, env, ";".join(TABLES), 1, folder=lake)
        base = [a.binary, "--no-init", "--stats", "--folder", str(lake)]
        run = lambda cmd, sql, e: subprocess.run([*cmd, sql], env=e, capture_output=True, text=True, timeout=120)
        big = run(base, "SELECT filename FROM cut GROUP BY 1 ORDER BY count(*) DESC LIMIT 1", env).stdout.splitlines()[1]
        # Two conditions on one file, with its columns read, without any worker: each is half of the file's share.
        cut = f"(filename <> '{big}' OR file_row_group_number >= 1) AND (filename <> '{big}' OR file_row_group_number < 7)"
        read = run(base, f"SELECT filename, file_row_group_number, a FROM cut WHERE {cut}", env).stdout.splitlines()[1:]
        ok = len(read) == 11000 and {r.split(",")[1] for r in read if r.startswith(big)} == set("123456")
        print("ok" if ok else "FAILED", "one node, two conditions on a file's row groups:", len(read), "rows of 11000")
        bad += not ok
        with server(a, host, extra=["--exchange-root", shared]) as (u, _), server(a, host, extra=["--exchange-root", shared]) as (v, _):
            ways = {name: [*base, "--distributed", f"{u},{v}", *(["--exchange-dir", str(shared)] if flags else []), *flags] for name, flags in WAYS.items()}
            rows = lambda r: [l for l in r.stdout.splitlines() if not l.startswith("time_us=")]
            for sql, split in QUERIES:
                sql = sql.format(big=big)
                one = run([*base, "--workers", "4"], sql, env)
                for name, far in ways.items():
                    two = run(far, sql, client)
                    ran = bool(RAN.search(two.stderr))
                    ok = one.returncode == two.returncode == 0 and rows(one) == rows(two) and (name != "fragments" or split is None or (not COPIED.search(two.stderr) if split == "once" else ran))
                    print("ok" if ok else "FAILED", name, "workers" if ran else "one node", sql[:110], "" if ok else f"\n  one node: {rows(one)[:4]} {said(one) if one.returncode else ''}\n  workers: {rows(two)[:4]} {said(two)}", flush=True)
                    bad += not ok
            bad += not quota(run, ways["fragments"], client)
    sys.exit(1 if bad else 0)


def quota(run, far, client):
    """A spill quota that each wave of moved rows fits in, but not both together, has to stop the query."""
    sql = "SELECT a.k, count(*), sum(b.v), sum(a.v), sum(a.w) FROM wide a JOIN wide b ON a.k = b.k WHERE a.k % 100 < 60 AND a.w % 2 = 0 GROUP BY a.k ORDER BY 1 LIMIT 3"
    free = run(far, sql, client)
    waves = [int(x) for x in re.findall(r"fragments: moved \d+ rows of \d+ scans, (\d+) bytes", free.stderr)]
    if len(waves) < 2: print("FAILED quota: expected two waves", waves, said(free)); return False
    mb = -(-max(waves) * 6 // 5 // 1_048_576)
    less = run([*far, "--exchange-mb", str(mb)], sql, client)
    ok = free.returncode == 0 and sum(waves) > mb * 1_048_576 and less.returncode != 0 and "quota" in less.stderr
    print("ok" if ok else "FAILED", f"waves of {waves} bytes with a quota of {mb} MiB: {said(less)}")
    return ok


if __name__ == "__main__": main()
