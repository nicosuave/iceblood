"""Queries that one node answers and that used to fail on two workers, or not to run on them, because of a fixed limit:

- a worker needs more than 60 seconds for a stage,
- the coordinator receives more than 1 GiB,
- workers exchange more than 1 GiB through files, with either way to join. With --exchange-mb 1 the same query has to name that limit,
- a table has more than 8,192 files,
- a worker has more than 65,536 groups. They are split by the key's hash then, whatever the keys are: numbers, texts, two keys,
  NULLs, or one key with half of the rows,

and a worker that stops answering, which still has to end the query.

    python3 tests/benchmark/distributed_limits.py ./iceblood [time gather spill files groups texts nulls pairs skew lost]

Takes about 5 minutes, 2 GB of memory and 4 GB of temporary files on 4 cores."""
import os
from pathlib import Path
import re
import secrets
import signal
import subprocess
import sys
import tempfile
import time

from distributed import server, snapshot, invoke

MANY = ["groups", "texts", "nulls", "pairs", "skew"]
NAME = ["time", "gather", "spill", "files", *MANY, "lost"]


class Args:
    def __init__(self, binary): self.binary, self.workers = binary, 2


def run(binary, env, sql, *more, limit=400):
    start = time.monotonic()
    p = subprocess.run([binary, "--no-init", "--workers", "4", "--stats", *map(str, more), sql], env=env, capture_output=True, text=True, timeout=limit)
    return time.monotonic() - start, p.returncode, p.stdout, p.stderr


def main():
    a = Args(os.path.abspath(sys.argv[1]))
    wanted = sys.argv[2:] or NAME
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ICEBERG_CATALOG_", "ICEBLOOD_", "OTEL_"))}
    token = secrets.token_hex(24)
    host, client = dict(env, ICEBLOOD_TOKEN=token), dict(env, ICEBLOOD_WORKER_TOKEN=token)
    bad = 0
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        # Statements list the files that they read: long names make them as long as a 5 GB exchange with short ones.
        shared = folder.joinpath(*["x" * 200] * 17)
        shared.mkdir(parents=True)
        rows = 520_000
        ddl = ["CREATE TABLE t(id BIGINT, g BIGINT, x BIGINT, s TEXT)"]
        for i in range(4):
            ddl.append(f"INSERT INTO t SELECT i, i % 8, (hash(i) % 1000003)::BIGINT, repeat(chr((65 + i % 26)::INT), 1000) FROM range({i * rows // 4}, {(i + 1) * rows // 4}) r(i)")
        invoke(a.binary, env, ";".join(ddl), 4, folder=folder)
        t = snapshot(folder)
        with server(a, host, extra=["--exchange-root", shared]) as (u, p), server(a, host, extra=["--exchange-root", shared]) as (v, q):
            gather = ["--distributed", f"{u},{v}"]
            exchange = [*gather, "--exchange-dir", shared, "--worker-writes"]
            slow = f"SELECT count(*), sum(a.x), sum(b.x), max(a.x) FROM {t} a JOIN {t} b ON a.g = b.g AND a.x < b.x"
            cases = {
                "time": (slow, exchange),
                "gather": (f"SELECT count(*), sum(length(s)), max(n) FROM (SELECT a.s, row_number() OVER (ORDER BY a.id, b.id) n FROM {t} a JOIN {t} b ON a.g = b.g AND a.x < b.x WHERE b.id % 5000 = 0)", exchange),
                "groups": (f"SELECT count(*), sum(n), max(m) FROM (SELECT id, count(*) n, max(x) m FROM {t} GROUP BY id)", gather),
            }
            for name, key in {"texts": "'k' || id", "nulls": "CASE WHEN id % 3 > 0 THEN id END", "pairs": "id // 4, x", "skew": "CASE WHEN id % 2 = 0 THEN 7 ELSE id END"}.items():
                names = ", ".join(f"k{i}" for i in range(2 if name == "pairs" else 1))
                keys = ", ".join(f"{e} k{i}" for i, e in enumerate(key.split(", ")))
                by = ", ".join(map(str, range(1, names.count(",") + 2)))
                cases[name] = (f"SELECT count(*), sum(n), max(n), sum(m), sum(hash({names}) % 1000003) FROM (SELECT {keys}, count(*) n, max(x) m FROM {t} GROUP BY {by})", [*exchange, "--replicated-joins", "--always-split"])
            for name, (sql, how) in cases.items():
                if name not in wanted: continue
                _, _, one, err = run(a.binary, env, sql)
                took, code, out, log = run(a.binary, client, sql, *how)
                ok = code == 0 and out == one and one != ""
                notes = [l for l in log.splitlines() if l.startswith(("distributed", "local:", "iceblood", "error"))]
                if name == "time" and took < 62:
                    ok = False
                    notes.append("too quick to tell: give it more rows")
                if name == "gather":
                    sent = [int(l.split(" producer bytes, ")[1].split()[0]) for l in log.splitlines() if l.startswith("exchange IPC:")]
                    if sum(sent) <= 1 << 30:
                        ok = False
                        notes.append("less than 1 GiB came")
                if name in MANY and any(l.startswith("local:") for l in notes):
                    ok = False
                    notes.append("one node ran it")
                print("ok" if ok else "FAILED", name, f"{took:.1f} s", out.split(), one.split(), notes[:6], [l for l in log.splitlines() if "IPC" in l][:3], flush=True)
                bad += not ok
            if "spill" in wanted:
                # Digests don't compress below half of their text, and the join needs the texts of both sides.
                wide = folder / "wide"
                wide.mkdir()
                text = " || ".join(f"md5((i * 100 + {k})::TEXT)" for k in range(80))
                invoke(a.binary, env, ";".join(["CREATE TABLE t(id BIGINT, s TEXT)", *(f"INSERT INTO t SELECT (hash(i) % 100000007)::BIGINT, {text} FROM range({i * 125_000}, {(i + 1) * 125_000}) r(i)" for i in range(4))]), 4, folder=wide)
                big = snapshot(wide)
                sql = f"SELECT count(*), sum(CASE WHEN a.s <= b.s THEN 1 ELSE 0 END), md5(min(a.s)) FROM {big} a JOIN {big} b ON a.id = b.id"
                _, _, one, _ = run(a.binary, env, sql)
                for how in ([], ["--replicated-joins", "--always-split"]):
                    took, code, out, log = run(a.binary, client, sql, *exchange, *how)
                    sent = [int(n) for n in re.findall(r"(\d+) spill bytes|moved \d+ rows of \d+ scans, (\d+) bytes", log) for n in n if n]
                    _, low, _, why = run(a.binary, client, sql, *exchange, "--exchange-mb", 1, *how)
                    left = list(shared.glob("iceblood-exchange-*"))
                    ok = code == 0 and out == one and one != "" and sum(sent) > 1 << 30 and low != 0 and "spill quota" in why and not left
                    print("ok" if ok else "FAILED", "spill", f"{took:.1f} s", out.split(), one.split(), f"{sum(sent)} bytes", how, left, [l for l in (log + why).splitlines() if l.startswith(("iceblood", "local:"))], flush=True)
                    bad += not ok
            if "files" in wanted:
                small = folder / "small"
                small.mkdir()
                invoke(a.binary, env, "CREATE TABLE t(p BIGINT, k BIGINT, x BIGINT) PARTITIONED BY (p); INSERT INTO t SELECT i % 9000, i, (hash(i) % 1000003)::BIGINT FROM range(90000) r(i)", 4, folder=small)
                many = snapshot(small)
                sql = f"SELECT count(*), sum(a.x), max(b.p) FROM {many} a JOIN {many} b ON a.k = b.x"
                _, _, one, _ = run(a.binary, env, sql)
                for how in ([], ["--replicated-joins", "--always-split"]):
                    took, code, out, log = run(a.binary, client, sql, *exchange, *how)
                    ok = code == 0 and out == one and one != "" and "distributed exchange:" in log
                    print("ok" if ok else "FAILED", "files", f"{took:.1f} s", out.split(), one.split(), how, [l[:200] for l in log.splitlines() if l.startswith(("iceblood", "local:", "distributed"))], flush=True)
                    bad += not ok
            if "lost" in wanted:
                # The process is there and its connections stay open, but nothing answers.
                start = time.monotonic()
                with subprocess.Popen([a.binary, "--no-init", "--workers", "1", *map(str, exchange), slow], env=client, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as c:
                    time.sleep(10)  # by now both run the join
                    os.kill(q, signal.SIGSTOP)
                    try: _, err = c.communicate(timeout=150)
                    except subprocess.TimeoutExpired:
                        c.kill()
                        err = "still waiting after 150 s"
                    os.kill(q, signal.SIGCONT)
                ok = "has not answered" in err
                print("ok" if ok else "FAILED", "lost", f"{time.monotonic() - start:.1f} s", err.strip()[:300], flush=True)
                bad += not ok
    sys.exit(1 if bad else 0)


if __name__ == "__main__": main()
