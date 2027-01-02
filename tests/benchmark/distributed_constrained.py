#!/usr/bin/env python3
"""Compare one and two local CPUs with two isolated single-CPU Iceblood servers.

Linux x86-64, glibc, Docker, taskset, prlimit, dash and a trusted release binary.
    python3 tests/benchmark/distributed_constrained.py ./iceblood --output times.csv
"""
import argparse
from contextlib import contextmanager
import csv
import http.client
import os
from pathlib import Path
import re
import secrets
import shutil
from statistics import median
import subprocess
import tarfile
import tempfile
import time

from distributed import invoke, make_table, snapshot


def docker(*args, **options):
    return subprocess.check_output(["docker", *args], text=True, timeout=120, **options).strip()


@contextmanager
def image(binary):
    """Use the same binaries and shared libraries on the host and in the containers."""
    files = {"bin/iceblood": binary}
    for tool in ("dash", "prlimit", "taskset"):
        files["bin/" + tool] = Path(shutil.which(tool))
    for exe in list(files.values()):
        libs = subprocess.check_output(["ldd", exe], text=True)
        for path in re.findall(r"(/\S+) \(0x", libs):
            files["lib64/" + Path(path).name] = Path(path)
    with tempfile.TemporaryFile() as buf:
        with tarfile.open(fileobj=buf, mode="w", dereference=True) as tar:
            for dest, src in files.items():
                info = tar.gettarinfo(str(src), arcname=dest)
                info.mode, info.uid, info.gid = 0o755, 0, 0
                with src.open("rb") as f:
                    tar.addfile(info, f)
            tmp = tarfile.TarInfo("tmp")
            tmp.type, tmp.mode = tarfile.DIRTYPE, 0o1777
            tar.addfile(tmp)
        buf.seek(0)
        tag = "iceblood-bench:" + secrets.token_hex(6)
        docker("import", "-", tag, stdin=buf)
    try:
        yield tag
    finally:
        docker("image", "rm", tag)


@contextmanager
def worker(tag, cpu, token, folder, exchange=None):
    mount = ["--mount", f"type=bind,source={exchange},target={exchange},readonly"] if exchange else []
    cid = docker("create", "--init", *mount, "--shm-size", "256m", "-p", "127.0.0.1::8123",
                 "-e", "ICEBLOOD_TOKEN", "-e", "LD_LIBRARY_PATH=/lib64", tag,
                 "/bin/taskset", "-c", str(cpu), "/bin/prlimit", "--as=2147483648",
                 "/bin/iceblood", "serve", "--no-init", "--allow-paths", "--listen", "0.0.0.0:8123",
                 "--queries", "1", "--trials", "0", "--workers", "1", "--memory", "512",
                 "--cache-memory", "128", "--engine-memory", "1024",
                 env=dict(os.environ, ICEBLOOD_TOKEN=token))
    try:
        # Preserve absolute metadata and data paths on independent filesystems.
        docker("cp", str(folder), cid + ":/tmp/")
        docker("start", cid)
        addr = docker("port", cid, "8123/tcp")
        if not re.fullmatch(r"127\.0\.0\.1:\d+", addr):
            raise RuntimeError("expected a loopback port")
        for _ in range(100):
            conn = http.client.HTTPConnection(addr, timeout=1)
            try:
                conn.request("GET", "/v1/server", headers={"Authorization": "Bearer " + token})
                response = conn.getresponse()
                response.read()
                if response.status == 200:
                    break
            except OSError:
                pass
            finally:
                conn.close()
            time.sleep(0.05)
        else:
            raise RuntimeError("worker failed to start")
        yield cid, "http://" + addr
    except Exception:
        print(docker("logs", cid, stderr=subprocess.STDOUT))
        raise
    finally:
        docker("rm", "-f", cid)


def verify(cid, cpu):
    status = docker("exec", cid, "/bin/dash", "-c", """
        for file in /proc/[0-9]*/status; do
            while read key val; do
                case $key in
                    Name:) name=$val ;;
                    Pid:) pid=$val ;;
                    VmHWM:) peak=$val ;;
                    Cpus_allowed_list:) if [ "$name" = iceblood ]; then echo "$pid $val $peak"; fi ;;
                esac
            done < "$file"
        done
    """)
    procs = [row.split() for row in status.splitlines()]
    if len(procs) != 2 or any(int(row[1]) != cpu for row in procs):
        raise RuntimeError(f"unexpected CPU affinity for {cid}: {status}")
    print(f"{cid[:12]} pinned to CPU {cpu}, server and engine PID / peak RSS (KiB)",
          [(p[0], p[2]) for p in procs])


def run(a, env, cpus, urls, query, files, exchange=None, operator=None):
    threads = 2 if urls else len(cpus)
    cmd = ["taskset", "-c", ",".join(map(str, cpus)), "prlimit", "--as=2147483648",
           a.binary, "--no-init", "--stats", "--repeat", str(a.repeat + 1),
           "--workers", str(threads), "--memory", str(512 * len(cpus)), "--cache-memory", str(128 * len(cpus))]
    if urls:
        cmd += ["--distributed", ",".join(urls)]
        if exchange:
            cmd += ["--exchange-dir", exchange]
    p = subprocess.run([*cmd, query], capture_output=True, text=True, env=env, timeout=300)
    times = [int(x) for x in re.findall(r"^time_us=(\d+)$", p.stderr, re.M)]
    gather = re.findall(r"^distributed gather: (.*)$", p.stderr, re.M)
    stages = re.findall(r"^distributed exchange: (.*)$", p.stderr, re.M)
    if p.returncode or not p.stdout.strip() or len(times) != a.repeat + 1 or len(gather) + len(stages) != int(bool(urls)):
        raise RuntimeError(p.stderr)
    traffic = [""] * 5 if exchange else []
    if urls and exchange:
        if operator == "join_aggregate":
            if "exchange join aggregate: " not in p.stderr or not stages or not stages[0].endswith(", 2 result rows (join)"):
                raise RuntimeError(f"expected two partial states\n{p.stderr}")
            operator = "join"
        elif operator != "sort" and "at most 100 per owner" not in p.stderr:
            raise RuntimeError(f"missing owner LIMIT\n{p.stderr}")
        if len(stages) != 1 or "2 owners," not in stages[0] or not stages[0].endswith(f"({operator})"):
            raise RuntimeError(p.stderr)
        result = re.search(r"(\d+) spill bytes, (\d+) result rows", stages[0])
        ipc = re.search(r"^exchange IPC: (\d+) producer bytes, (\d+) owner bytes, (\d+) retries$", p.stderr, re.M)
        if not result or not ipc:
            raise RuntimeError(f"missing exchange accounting\n{p.stderr}")
        traffic = [*result.groups(), *ipc.groups()]
        if any(exchange.iterdir()):
            raise RuntimeError("exchange files left on shared volume")
    elif urls and not gather[0].startswith(f"2 tasks, {files} files, "):
        raise RuntimeError(p.stderr)
    return p.stdout, times, stages, traffic


def exchange_table(a, env, folder):
    # Every file has every key. z is a unique tie breaker. The join keeps one ordering of each pair of distinct rows.
    inserts = ["CREATE TABLE t (k BIGINT, x BIGINT, z BIGINT)"]
    for f in range(a.files):
        inserts.append(f"""INSERT INTO t SELECT i, (hash(i) % 1000003)::BIGINT + {f % 2},
                        i + {a.rows * f} FROM range({a.rows}) r(i)""")
    invoke(a.binary, env, ";".join(inserts), a.workers, folder=folder)
    t = snapshot(folder)
    files = len(list((folder / "t" / "data").glob("*.parquet")))
    if files != a.files:
        raise RuntimeError(f"expected {a.files} files, got {files}")
    print(f"{a.files * a.rows:,} rows, {files} files, {a.rows:,} distinct keys")
    return files, {
        "group": f"SELECT k,count(*),sum(x),count(DISTINCT x),avg(x) FROM {t} GROUP BY k ORDER BY sum(x) DESC,k LIMIT 100",
        "join": f"SELECT a.z,b.z FROM {t} a JOIN {t} b ON a.k=b.k AND a.z<b.z ORDER BY b.z DESC,a.z LIMIT 100",
        "join_aggregate": f"SELECT count(*),sum(a.z),avg(b.z) FROM {t} a JOIN {t} b ON a.k=b.k AND a.z<b.z",
        "window": f"SELECT k,z,row_number() OVER (PARTITION BY k ORDER BY z) AS rn FROM {t} ORDER BY x DESC,z LIMIT 100",
        "sort": f"SELECT k,x,z FROM {t} ORDER BY x DESC,k,z",
    }


def measure(a, tag, folder, per_file, writer, exchange):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ICEBERG_CATALOG_", "ICEBLOOD_", "OTEL_"))}
    a.rows = per_file
    if exchange:
        files, queries = exchange_table(a, env, folder)
    else:
        table, files = make_table(a, env, folder)
        source = f"FROM {table} WHERE z >= 512 AND z <= 1756"
        queries = {"count": f"SELECT count(*) {source}",
                   "grouped": f"SELECT k,count(*),count(x),min(x),max(x),sum(x) {source} GROUP BY k ORDER BY k"}
    token = secrets.token_hex(24)
    cpu1, cpu2 = a.cpus
    with worker(tag, cpu1, token, folder, exchange) as (left, u), worker(tag, cpu2, token, folder, exchange) as (right, v):
        print(f"workers {left[:12]} {u}, {right[:12]} {v}")
        for key, sql in queries.items():
            remote = "exchange" if exchange else "gather"
            samples = {"one": [], "two": [], remote: []}
            answer = None
            for i in range(a.rounds):
                # Rotate the run order and alternate the CPU for local and coordinator queries.
                primary = a.cpus[i % 2]
                modes = list(samples)
                if i % 2:
                    modes.reverse()
                shift = (i // 2) % 3
                for n, mode in enumerate(modes[shift:] + modes[:shift]):
                    urls = [u, v] if mode == remote else []
                    cpus = a.cpus if mode == "two" else [primary]
                    client = dict(env, ICEBLOOD_WORKER_TOKEN=token) if urls else env
                    rows, timings, stages, traffic = run(a, client, cpus, urls, sql, files, exchange, key)
                    if i == 0 and stages:
                        print(stages[0])
                    if answer is not None and rows != answer:
                        raise RuntimeError(f"result mismatch for {key} in {mode}")
                    answer = rows
                    samples[mode].extend(timings[1:])
                    writer.writerow([per_file * a.files, files, key, i + 1, n + 1, mode,
                                     "+".join(map(str, cpus)), left[:12], right[:12], *timings, *traffic])
            one, two, gather = [median(x) / 1000 for x in samples.values()]
            print(f"{key} 1 CPU {one:.3f} ms, 2 CPUs {two:.3f} ms, 2 x 1 CPU {gather:.3f} ms,"
                  f" {one/gather:.2f}x vs 1 CPU, {two/gather:.2f}x vs 2 CPUs")
        verify(left, cpu1)
        verify(right, cpu2)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cpus", type=int, nargs=2, default=sorted(os.sched_getaffinity(0))[:2])
    parser.add_argument("--sizes", type=int, nargs="+", help="rows per file")
    parser.add_argument("--exchange", action="store_true", help="benchmark hash exchange using a shared read-only mount")
    parser.add_argument("--rounds", type=int, default=6)
    parser.add_argument("--repeat", type=int, default=5)
    parser.set_defaults(files=8, workers=4)
    a = parser.parse_args()
    if a.exchange:
        a.files = 4
    if not a.sizes:
        a.sizes = [70000] if a.exchange else [100000, 1000000, 4000000]
    if len(set(a.cpus)) != 2 or not set(a.cpus) <= os.sched_getaffinity(0):
        parser.error("need two distinct CPUs in the current affinity mask")
    if min(a.sizes) < 1024 or min(a.repeat, a.rounds) < 1:
        parser.error("need at least 1024 rows per file and positive repeat and round counts")
    a.binary = a.binary.resolve(strict=True)
    print(subprocess.check_output([a.binary, "--version"], text=True).strip())
    with image(a.binary) as tag, a.output.open("x", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        extra = ["parquet_bytes", "owner_rows", "producer_ipc_bytes", "owner_ipc_bytes", "retries"] if a.exchange else []
        writer.writerow(["rows", "files", "query", "round", "order", "mode", "cli_cpus", "container_a",
                         "container_b", "first_us"] + [f"warm_{n+1}_us" for n in range(a.repeat)] + extra)
        for size in a.sizes:
            with tempfile.TemporaryDirectory(dir="/tmp") as folder, tempfile.TemporaryDirectory(dir="/tmp") as root:
                measure(a, tag, Path(folder), size, writer, Path(root) if a.exchange else None)
                f.flush()


if __name__ == "__main__":
    main()
