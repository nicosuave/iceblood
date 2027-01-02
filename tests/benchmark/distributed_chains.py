#!/usr/bin/env python3
"""Compare local execution, one exchange and distributed exchange chains.

    python3 tests/benchmark/distributed_chains.py ./previous ./iceblood --output chains.csv

Linux, taskset and prlimit. All three modes use the same two CPUs and snapshot.
Each release runs its own pair of single-CPU servers with --exchange-root.
The coordinator alternates CPUs each round. Six rounds cover every run order.
The CSV separates the first execution from warm times and records the last
execution's exchange counters.
"""
import argparse
from contextlib import ExitStack
import csv
import os
from pathlib import Path
import re
import secrets
from statistics import median
import subprocess
import tempfile

from distributed import invoke, reap_engines, server, snapshot
from distributed_constrained import exchange_table
from distributed_writes import STATS as WRITE_STATS, pinned, verify


def queries(t):
    join = f"FROM {t} a JOIN {t} b ON a.k=b.k AND a.z<b.z"
    grouped = f"SELECT k,x,count(*) AS n FROM {t} GROUP BY k,x"
    joined_groups = f"SELECT a.x,b.x AS y,count(DISTINCT b.z) AS n {join} GROUP BY a.x,b.x"
    return {
        "join_group": f"SELECT a.x,count(DISTINCT b.z) AS n {join} GROUP BY a.x ORDER BY n DESC,a.x LIMIT 100",
        "join_window": f"SELECT a.x,a.z,b.z,row_number() OVER (PARTITION BY a.x ORDER BY a.z,b.z) AS rn "
                       f"{join} ORDER BY rn DESC,a.z,b.z LIMIT 100",
        "group_group": f"SELECT x,count(*) AS c,max(n) AS m FROM ({grouped}) g GROUP BY x ORDER BY c DESC,x LIMIT 100",
        "group_window": f"SELECT x,k,n,row_number() OVER (PARTITION BY x ORDER BY k) AS rn "
                        f"FROM ({grouped}) g ORDER BY rn DESC,x LIMIT 100",
        "join_group_window": f"SELECT x,y,n,row_number() OVER (PARTITION BY x ORDER BY y) AS rn "
                             f"FROM ({joined_groups}) g ORDER BY rn DESC,x LIMIT 100",
    }


def cardinalities(a, env, t):
    # Each k has four rows with x offsets 0, 1, 0, 1 from its hash. Count collisions
    # once outside the timed runs. Join pairs have equal x or differ by +/-1.
    sql = f"SELECT count(DISTINCT x),count(DISTINCT x) FILTER (WHERE z<{a.rows}) FROM {t}"
    result, _ = invoke(a.binary, env, sql, a.workers)
    groups, hashes = map(int, result.stdout.splitlines()[1].split(","))
    pairs = groups + 2 * hashes
    joined = 6 * a.rows
    grouped = 2 * a.rows
    return {
        "join_group": [joined, groups],
        "join_window": [joined, joined],
        "group_group": [grouped, groups],
        "group_window": [grouped, grouped],
        "join_group_window": [joined, pairs, pairs],
    }


RELAY = ["tasks", "rows", "bytes", "ipc_bytes"]
STATS = (WRITE_STATS + ["chain", "before_top"] + [f"relay_{k}" for k in RELAY]
         + [f"relay_{i}_{k}" for i in range(1, 4) for k in RELAY])


def stats(mode, key, rows, counts, log, *, owners=2):
    def lines(label):
        return re.findall(rf"^{label}: (.*)$", log, re.M)

    if mode == "local":
        if re.search(r"^(distributed |exchange )", log, re.M):
            raise RuntimeError(f"unexpected distributed stage\n{log}")
        return [""] * len(STATS)

    ops = key.split("_")
    producers = 4 if ops[0] == "join" else 2
    inputs = producers * 2 * rows
    chain = lines("distributed chain")
    top = lines("exchange top")
    partial = lines("exchange join aggregate")
    # PairsFirst can group by the DISTINCT argument before counting. There
    # are 1, 2 and 2 different left x values for the last three right z's.
    if mode == "baseline":
        if partial:
            if not key.startswith("join_group") or partial != [f"{6 * rows} joined rows, partial groups"]:
                raise RuntimeError(f"unexpected join reduction\n{log}")
            counts = [5 * rows]
        ops, counts = ops[:1], counts[:1]
        if chain or top:
            raise RuntimeError(f"unexpected baseline placement\n{log}")
    else:
        expanded = ["join", "group", *ops[1:]]
        if key.startswith("join_group") and chain == [" -> ".join(expanded)]:
            ops = expanded
            counts = [counts[0], 5 * rows, *counts[1:]]
        if chain != [" -> ".join(ops)] or partial:
            raise RuntimeError(f"expected {key} on workers\n{log}")
        if top and top != [f"{counts[-1]} rows before ranking, at most 100 per owner"]:
            raise RuntimeError(f"unexpected owner LIMIT\n{log}")

    outputs = 100 * owners if top else counts[-1]
    stage = (rf"{producers} producers, {owners} owners, {inputs} input rows, "
             rf"([1-9]\d*) spill bytes, {outputs} result rows \({ops[-1]}\)")
    stages = lines("distributed exchange")
    ipc = lines("exchange IPC")
    partition = re.fullmatch(stage, stages[0]) if len(stages) == 1 else None
    traffic = re.fullmatch(r"(\d+) producer bytes, (\d+) owner bytes, 0 retries", ipc[0]) if len(ipc) == 1 else None
    if not partition or not traffic or lines("distributed gather"):
        raise RuntimeError(f"{key}: expected one successful exchange without retries\n{log}")

    relays = lines("exchange relay")
    if len(relays) != len(ops) - 1:
        raise RuntimeError(f"expected {len(ops) - 1} relay stages\n{log}")
    counters = []
    for count, line in zip(counts, relays):
        match = re.fullmatch(rf"{owners} tasks, {count} rows, ([1-9]\d*) bytes, ([1-9]\d*) IPC bytes", line)
        if not match or int(match[2]) >= 8 * count:
            raise RuntimeError(f"unexpected relay cardinality or manifest traffic\n{log}")
        counters.append([owners, count, int(match[1]), int(match[2])])

    tasks, routed, written, manifests = map(sum, zip(*counters)) if counters else (0, 0, 0, 0)
    spill = int(partition[1])
    sent, received = map(int, traffic.groups())
    attempts = producers + tasks
    if (lines("exchange worker writes") != [f"{attempts} attempts, {spill} bytes"]
            or spill <= written or not 0 < sent < 8 * inputs or not received):
        raise RuntimeError(f"unexpected worker writes or IPC volume\n{log}")
    values = [producers, owners, inputs, spill, outputs, sent, received, 0, attempts, spill,
              " -> ".join(ops), counts[-1] if top else "", tasks, routed, written, manifests]
    for counter in counters:
        values.extend(counter)
    return values + [""] * (len(STATS) - len(values))


def run(a, env, cpus, mode, urls, root, key, sql, counts):
    binary = a.baseline if mode == "baseline" else a.binary
    cmd = [*pinned(cpus), binary, "--no-init", "--stats", "--repeat", str(a.repeat + 1),
           "--workers", "2", "--memory", str(512 * len(cpus)), "--cache-memory", str(128 * len(cpus))]
    if urls:
        cmd.extend(["--distributed", ",".join(urls), "--exchange-dir", root, "--worker-writes"])
    if mode == "chain":
        cmd.append("--distributed-chains")
    p = subprocess.run([*cmd, sql], capture_output=True, env=env, timeout=300)
    log = p.stderr.decode(errors="replace")
    times = [int(t) for t in re.findall(r"^time_us=(\d+)$", log, re.M)]
    if p.returncode or len(p.stdout.splitlines()) != 101 or len(times) != a.repeat + 1 or any(root.iterdir()):
        raise RuntimeError(f"{key} {mode} failed or left exchange files\n{log}")
    return p.stdout, times, stats(mode, key, a.rows, counts, log)


def measure(a, folder, root, writer):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ICEBERG_CATALOG_", "ICEBLOOD_", "OTEL_"))}
    files, _ = exchange_table(a, env, folder)
    t = snapshot(folder)
    counts = cardinalities(a, env, t)
    token = secrets.token_hex(24)
    host = dict(env, ICEBLOOD_TOKEN=token)
    client = dict(env, ICEBLOOD_WORKER_TOKEN=token)
    pools = {"local": [], "baseline": [], "chain": []}
    with ExitStack() as stack:
        for mode, binary in (("baseline", a.baseline), ("chain", a.binary)):
            extra = ["--engine-memory", "1024", "--exchange-root", root]
            for cpu in a.cpus:
                args = argparse.Namespace(binary=binary, workers=2)
                url, pid = stack.enter_context(server(args, host, pinned([cpu]), extra))
                engine = verify(pid, cpu)
                print(f"{mode} CPU {cpu} server {pid} engine {engine} {url}")
                pools[mode].append((url, pid, engine))

        for key, sql in queries(t).items():
            samples = {mode: [] for mode in pools}
            answer = None
            for i in range(a.rounds):
                # Each CPU sees all three rotations. Six rounds cover every permutation.
                modes = list(pools)
                if i % 2:
                    modes.reverse()
                shift = (i // 2) % 3
                for order, mode in enumerate(modes[shift:] + modes[:shift], 1):
                    urls = [url for url, _, _ in pools[mode]]
                    cpus = [a.cpus[i % 2]] if urls else a.cpus
                    result, times, counters = run(a, client if urls else env, cpus, mode, urls, root, key, sql, counts[key])
                    if answer is None:  # Round one starts with the local query.
                        answer = result
                    elif result != answer:
                        raise RuntimeError(f"{key} {mode} round {i + 1}: CSV differs from local execution")
                    samples[mode].extend(times[1:])
                    pids = [pid for _, pid, _ in pools[mode]] if urls else ["", ""]
                    writer.writerow([a.rows * files, files, key, i + 1, order, mode, "+".join(map(str, cpus)),
                                     *pids, *times, *counters])
            local, old, new = [median(s) / 1000 for s in samples.values()]
            print(f"{key} local {local:.3f} ms, baseline {old:.3f} ms, chain {new:.3f} ms,"
                  f" {old / new:.2f}x vs baseline, {local / new:.2f}x vs local")
        for pool in pools.values():
            for cpu, (_, pid, engine) in zip(a.cpus, pool):
                if verify(pid, cpu) != engine:
                    raise RuntimeError(f"engine {engine} restarted")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("baseline", type=Path, help="previous release with --worker-writes")
    parser.add_argument("binary", type=Path, help="new release with --distributed-chains")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cpus", type=int, nargs=2, default=sorted(os.sched_getaffinity(0))[:2])
    parser.add_argument("--sizes", type=int, nargs="+", default=[70000, 350000], help="rows per file")
    parser.add_argument("--rounds", type=int, default=6)
    parser.add_argument("--repeat", type=int, default=3)
    parser.set_defaults(files=4, workers=4)
    a = parser.parse_args()
    if len(set(a.cpus)) != 2 or not set(a.cpus) <= os.sched_getaffinity(0):
        parser.error("need two distinct CPUs in the current affinity mask")
    if min(a.sizes) < 1024 or min(a.repeat, a.rounds) < 1:
        parser.error("need at least 1024 rows per file and positive repeat and round counts")
    a.baseline = a.baseline.resolve(strict=True)
    a.binary = a.binary.resolve(strict=True)
    for binary in (a.baseline, a.binary):
        print(binary, subprocess.check_output([binary, "--version"], text=True).strip())
    with reap_engines(), a.output.open("x", newline="") as out:
        writer = csv.writer(out, lineterminator="\n")
        writer.writerow(["rows", "files", "query", "round", "order", "mode", "cli_cpus", "server_a", "server_b",
                         "first_us", *[f"warm_{i+1}_us" for i in range(a.repeat)], *STATS])
        for a.rows in a.sizes:
            with tempfile.TemporaryDirectory() as folder, tempfile.TemporaryDirectory() as root:
                measure(a, Path(folder).resolve(), Path(root).resolve(), writer)
                out.flush()


if __name__ == "__main__":
    main()
