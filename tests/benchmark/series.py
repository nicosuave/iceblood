#!/usr/bin/env python3
"""A long series of `bench run`, one engine and query at a time, that can be stopped and resumed. Runs on macOS and Linux.

Usage: series.py plan|make|link|run|report [options]

  plan    what will run, with which settings, and whether the disk has room
  make    builds the lakes and the DuckDB databases with the reference answers, unless they exist
  link    measures what the store can send at most: it must exceed --total-mbps by 30%
  run     the series: every query of every engine in every round that results.csv doesn't have yet
  report  tables of what results.csv has, medians over the rounds

DIR/bin has bench, s3sim and iceblood. DIR gets the lakes (s3root), databases (db), certificates (tls), results.csv,
results.json with the settings, and series.log. --name NAME keeps another setup's results beside them. `run` starts s3sim and nginx and stops them again.

Exit status of `run`: 0 all done, 75 stopped by the hook or because the machine slept (run it again to go on), 1 an error.
"""
import argparse
import collections
import csv
import json
import math
import os
import platform
import random
import re
import resource
import shutil
import signal
import statistics
import subprocess
import sys
import tempfile
import time

import versions

HERE = os.path.dirname(os.path.abspath(__file__))
QUERIES = {"tpch": 22, "tpcds": 99}
TABLES = {"tpch": 8, "tpcds": 24}
# GB for each unit of scale: the lake and the database, measured at SF10.
SIZES = {"tpch": (0.22, 0.28), "tpcds": (0.26, 0.31)}
COLUMNS = ["suite", "sf", "round", "query", "engine", "kind", "us", "requests", "bytes", "process_us", "open_us", "answer"]
NAMES = {"iceblood": "iceblood", "duckdb": "DuckDB", "clickhouse": "ClickHouse"}
STOPPED = 75

cores = os.cpu_count()
memory_mb = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") // 1_000_000

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("step", choices=["plan", "make", "link", "run", "report"])
ap.add_argument("--dir", default=".")
ap.add_argument("--name", default="results", help="of the CSV file and of the JSON file with its settings")
ap.add_argument("--sets", default="tpch:10,tpcds:10,tpch:100,tpcds:100", help="SUITE:SF,.. in the order to run")
ap.add_argument("--queries", default="", help="numbers, comma separated (default all)")
ap.add_argument("--engines", default="iceblood,duckdb,clickhouse")
ap.add_argument("--rounds", type=int, default=3, help="each is one cold process and one warm process of every engine")
ap.add_argument("--again", type=int, default=3, help="warm runs in a round")
ap.add_argument("--threads", type=int, default=max(cores - 4, 1), help="iceblood's (default all cores but four)")
ap.add_argument("--other-threads", default="", help="DuckDB's and ClickHouse's: a number, or duckdb=N,clickhouse=N (default four times --threads)")
ap.add_argument("--memory-mb", type=int, default=memory_mb // 2, help="each engine's limit (default half of the machine's)")
ap.add_argument("--cache-mb", type=int, default=0, help="iceblood's and ClickHouse's data cache within it (default a quarter)")
ap.add_argument("--latency-us", type=int, default=20000)
ap.add_argument("--conn-mbps", type=int, default=100)
ap.add_argument("--total-mbps", type=int, default=1500)
ap.add_argument("--nginx-workers", type=int, default=2)
ap.add_argument("--timeout", type=int, default=0, help="seconds for a process (default 300, from SF100 on 900)")
ap.add_argument("--cpus", default="", help="the engines' cores, Linux only")
ap.add_argument("--store-cpus", default="", help="the store's cores, Linux only")
ap.add_argument("--port", type=int, default=9100, help="s3sim's; nginx takes the next one")
ap.add_argument("--duckdb", default="duckdb")
ap.add_argument("--clickhouse", default="clickhouse")
ap.add_argument("--extensions", default="", help="DuckDB's extension directory")
ap.add_argument("--pause", type=int, default=300, help="seconds without load after each round")
ap.add_argument("--hook", default="", help="a command to run before every block and after each round's pause; it may wait, for "
                "the machine to cool down, say; any status but 0 ends the series. SERIES_AT is engine or round, SERIES_SET, SERIES_ROUND, "
                "SERIES_QUERY and SERIES_ENGINE say where")
ap.add_argument("--block", choices=["engine", "query"], default="engine", help="what follows one hook: all queries of an engine, the "
                "engines' order rotated from round to round, or one query of an engine, in random order")
ap.add_argument("--read-limit", type=int, default=110, help="report cold iceblood runs that read more than this percentage of DuckDB's bytes")
ap.add_argument("--retry-failed", action="store_true", help="ask engines again that failed a query in an earlier round")
a = ap.parse_args()
a.other_threads = a.other_threads or str(4 * a.threads)
a.cache_mb = a.cache_mb or a.memory_mb // 4
root = os.path.abspath(a.dir)
sets = [(s.split(":")[0], s.split(":")[1]) for s in a.sets.split(",")]
engines = a.engines.split(",")
results = f"{root}/{a.name}.csv"
store = f"127.0.0.1:{a.port}"
children = []


def tool(name):
    path = f"{root}/bin/{name}"
    if not os.path.exists(path):
        sys.exit(f"{path} is missing")
    return path


def say(text):
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {text}"
    print(line, flush=True)
    with open(f"{root}/series.log", "a") as f:
        f.write(line + "\n")


def output(*args):
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=120).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def lake(suite, sf):
    return f"{root}/s3root/lake/{suite}-sf{sf}-plain"


def database(suite, sf):
    return f"{root}/db/{suite}-sf{sf}.duckdb"


def made(suite, sf):
    return os.path.exists(f"{lake(suite, sf)}/made")


def threads_of(engine):
    """How many threads --other-threads gives `engine`; the others' number doesn't concern iceblood."""
    if "=" not in a.other_threads:
        return a.other_threads
    each = dict(x.split("=") for x in a.other_threads.split(","))
    return each.get(engine, str(4 * a.threads))


def bench(suite, sf, *more, engine=""):
    args = [tool("bench"), more[0], "--suite", suite, "--sf", sf, "--root", f"{root}/s3root", "--db", f"{root}/db",
            "--duckdb", a.duckdb, "--clickhouse", a.clickhouse, "--iceblood", tool("iceblood"), "--threads", str(a.threads),
            "--other-threads", threads_of(engine)]
    if a.extensions:
        args += ["--extensions", a.extensions]
    return args + list(more[1:]) + ["plain"]


def plan():
    free = shutil.disk_usage(root).free / 1e9
    need = 0
    for suite, sf in sets:
        size = [float(sf) * x for x in SIZES[suite]]
        there = made(suite, sf)
        need += 0 if there else sum(size)
        print(f"{suite} SF{sf}: lake about {size[0]:.0f} GB, database about {size[1]:.0f} GB{', made' if there else ''}")
    spare = 5 + 0.3 * max(float(sf) for _, sf in sets)
    print(f"To write {need:.0f} GB, free {free:.0f} GB; {spare:.0f} GB must stay free for queries that spill")
    for k, v in settings().items():
        print(f"  {k}: {v}")
    return free - need > spare


def make():
    if not plan():
        sys.exit("not enough disk space: leave sets out with --sets")
    os.makedirs(f"{root}/db", exist_ok=True)
    for suite, sf in sets:
        if made(suite, sf):
            continue
        shutil.rmtree(lake(suite, sf), ignore_errors=True)
        partial = database(suite, sf) + ".partial"
        for path in [partial, partial + ".wal"]:
            if os.path.exists(path):
                os.remove(path)
        say(f"making {suite} SF{sf}")
        subprocess.run(bench(suite, sf, "make"), check=True)
        tables = [t for t in os.listdir(lake(suite, sf)) if os.path.isdir(f"{lake(suite, sf)}/{t}/metadata")]
        if len(tables) != TABLES[suite]:
            sys.exit(f"{suite} SF{sf} has {len(tables)} tables")
        open(f"{lake(suite, sf)}/made", "w").close()


def pinned(args):
    return ["taskset", "-c", a.store_cpus, *args] if a.store_cpus else args


def sim(target):
    import urllib.request
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    data = None if target.startswith("stats") else b""
    return opener.open(f"http://{store}/_sim/{target}", data=data, timeout=10).read()


def start_store():
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    # A shell on macOS often starts with 256.
    want = 10240 if hard == resource.RLIM_INFINITY else min(hard, 10240)
    if soft != resource.RLIM_INFINITY and soft < want:
        resource.setrlimit(resource.RLIMIT_NOFILE, (want, hard))
    log = open(f"{root}/s3sim.log", "a")
    children.append(subprocess.Popen(pinned([tool("s3sim"), "--port", str(a.port), f"{root}/s3root"]), stderr=log))
    tls = [sys.executable, f"{HERE}/tls.py", f"{root}/tls", "--port", str(a.port + 1), "--store", store,
           "--workers", str(a.nginx_workers), "--cpu", a.store_cpus]
    subprocess.run(tls, check=True)
    for _ in range(50):
        try:
            sim("stats")
            return
        except OSError:
            if children[0].poll() is not None:
                sys.exit(f"s3sim ended, see {root}/s3sim.log")
            time.sleep(0.1)
    sys.exit("s3sim doesn't answer")


def stop_store():
    for c in children:
        c.terminate()
    if os.path.exists(f"{root}/tls/nginx.pid"):
        subprocess.run(["nginx", "-p", f"{root}/tls", "-c", f"{root}/tls/nginx.conf", "-s", "stop"], stderr=subprocess.DEVNULL)


def seconds(text):
    """[[DD-]HH:]MM:SS[.ss] as ps prints CPU time."""
    days, _, rest = text.strip().rpartition("-")
    total = 0.0
    for part in rest.split(":"):
        total = total * 60 + float(part)
    return total + 86400 * int(days or 0)


def store_cpu():
    """CPU seconds of s3sim and nginx since they started."""
    pids = [str(children[0].pid)]
    try:
        master = open(f"{root}/tls/nginx.pid").read().strip()
        pids += [master, *output("pgrep", "-P", master).split()]
    except OSError:
        pass
    return sum(seconds(x) for x in output("ps", "-o", "time=", "-p", ",".join(pids)).splitlines())


def overflows():
    """Connections the system dropped because a listener's queue was full. Each costs its client a second."""
    if platform.system() == "Darwin":
        m = re.search(r"(\d+) listen queue overflow", output("netstat", "-s", "-p", "tcp"))
        return int(m[1]) if m else 0
    m = re.search(r"TcpExtListenDrops\s+(\d+)", output("nstat", "-az", "TcpExtListenDrops"))
    return int(m[1]) if m else 0


def link():
    """Many connections fetch the largest files at once, without a limit, through nginx."""
    files = []
    for suite, sf in sets:
        for d, _, names in os.walk(lake(suite, sf)):
            files += [f"{d}/{n}" for n in names if n.endswith(".parquet")]
    files = sorted(files, key=os.path.getsize, reverse=True)[:32]
    if not files:
        sys.exit("no lake yet")
    start_store()
    sim("set?latency-us=0&jitter-us=0&conn-mbps=0&total-mbps=0")
    urls = [f"https://localhost:{a.port + 1}/{os.path.relpath(f, root + '/s3root')}" for f in files]
    fetch = ["curl", "-sS", "--noproxy", "*", "--cacert", f"{root}/tls/ca.pem"]
    best = 0
    for clients in [4, 8, 16]:
        sim("reset")
        cpu, begin = store_cpu(), time.monotonic()
        runs = []
        for k in range(clients):
            mine = (urls[k % len(urls):] + urls[:k % len(urls)]) * 20
            runs.append(subprocess.Popen(fetch + ["--max-time", "6"] + [x for u in mine for x in ("-o", os.devnull, u)], stderr=subprocess.DEVNULL))
        time.sleep(5)
        sent = json.loads(sim("stats"))["bytes"]
        took, used = time.monotonic() - begin, store_cpu() - cpu
        for r in runs:
            r.terminate()
        for r in runs:
            r.wait()
        rate = sent / took / 1e6
        best = max(best, rate)
        say(f"link: {clients} connections, {rate:,.0f} MB/s, s3sim and nginx used {used / took:.1f} cores")
    if best < a.total_mbps * 1.3:
        sys.exit(f"the store sends at most {best:,.0f} MB/s: use --total-mbps {int(best / 1.3 // 100 * 100)} or more --nginx-workers")
    say(f"link: enough for --total-mbps {a.total_mbps}")


def settings():
    mac = platform.system() == "Darwin"
    return {
        "date": time.strftime("%Y-%m-%d"),
        "system": f"{platform.system()} {platform.release()} {platform.machine()}",
        "cpu": output("sysctl", "-n", "machdep.cpu.brand_string") if mac else output("sh", "-c", "grep -m1 'model name' /proc/cpuinfo"),
        "cores": cores, "machine_memory_mb": memory_mb,
        "iceblood": output(f"{root}/bin/iceblood", "--version"), "duckdb": output(a.duckdb, "--version"),
        "clickhouse": output(a.clickhouse, "--version"), "nginx": subprocess.getoutput("nginx -v"),
        "engines": a.engines, "threads": a.threads, "other_threads": a.other_threads, "memory_mb": a.memory_mb, "cache_mb": a.cache_mb,
        "latency_us": a.latency_us, "conn_mbps": a.conn_mbps, "total_mbps": a.total_mbps, "nginx_workers": a.nginx_workers,
        "again": a.again, "block": a.block, "cpus": a.cpus, "store_cpus": a.store_cpus,
        "somaxconn": output("sysctl", "-n", "kern.ipc.somaxconn" if mac else "net.core.somaxconn"),
    }


def same_settings():
    """One results.csv has one setup. The date may differ."""
    now, path = settings(), f"{root}/{a.name}.json"
    if os.path.exists(path):
        before = json.load(open(path))
        changed = [f"{k} was {before.get(k)}, is {v}" for k, v in now.items() if k != "date" and before.get(k) != v]
        if changed:
            sys.exit(f"{path} has other settings: " + "; ".join(changed) + ". Use another --name")
    else:
        with open(path, "w") as f:
            json.dump(now, f, indent=1)


def rows():
    if not os.path.exists(results):
        return []
    with open(results) as f:
        return list(csv.DictReader(f))


def hook(at, where, round_, query, engine=""):
    if not a.hook:
        return
    env = dict(os.environ, SERIES_AT=at, SERIES_SET=where, SERIES_ROUND=str(round_), SERIES_QUERY=str(query), SERIES_ENGINE=engine)
    status = subprocess.run(a.hook, shell=True, env=env).returncode
    if status:
        say(f"stopped by the hook, status {status}, before {where} round {round_} Q{query} {engine}")
        sys.exit(STOPPED)


def measure(suite, sf, round_, query, engine):
    """One `bench run` of one engine: its rows for results.csv, or None if the machine slept meanwhile."""
    with tempfile.TemporaryDirectory() as d:
        out = f"{d}/out.csv"
        args = bench(suite, sf, "run", "--queries", str(query), "--engines", engine, "--rounds", "1", "--again", str(a.again),
                     "--store", store, "--tls", f"localhost:{a.port + 1}", "--ca", f"{root}/tls/ca.pem", "--latency-us", str(a.latency_us),
                     "--conn-mbps", str(a.conn_mbps), "--total-mbps", str(a.total_mbps), "--memory-mb", str(a.memory_mb),
                     "--cache-mb", str(a.cache_mb), "--timeout", str(a.timeout or (900 if float(sf) >= 100 else 300)), "--out", out, engine=engine)
        if a.cpus:
            args[-1:-1] = ["--cpus", a.cpus]
        env = {k: v for k, v in os.environ.items() if k.lower() not in ("http_proxy", "https_proxy", "all_proxy")}
        # The wall clock goes on while a machine sleeps, the monotonic one doesn't.
        wall, awake = time.time(), time.monotonic()
        p = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env, start_new_session=True)
        try:
            printed, complaints = p.communicate()
        except BaseException:
            os.killpg(p.pid, signal.SIGKILL)  # the engine with it
            raise
        slept = (time.time() - wall) - (time.monotonic() - awake)
        if slept > 0.5:
            say(f"the machine slept for {slept:.1f} s during {suite} SF{sf} round {round_} Q{query}, {engine}: query dropped")
            return None
        answers = {}
        for line in printed.splitlines():
            cells = [x.strip() for x in line.strip("| ").split(" | ")]
            if re.fullmatch(r"\| Q\d+ \|.*", line) and len(cells) > 2:
                answers[cells[1]] = " | ".join(cells[12:])[:200]
        if set(answers) != {engine} or not os.path.exists(out):
            say(f"bench failed on {suite} SF{sf} round {round_} Q{query}: {(complaints or printed).strip()[-500:]}")
            sys.exit(1)
        if complaints.strip() and engine == "iceblood":
            say(complaints.strip())
        got = []
        for r in csv.reader(open(out)):
            if r[1] == "version":
                continue  # results.json has them for the series.
            _, _, _, _, kind, us, requests, size, process, opening = r
            got.append([suite, sf, round_, query, engine, kind, us, requests, size, process, opening, answers[engine]])
        return got


def append(got):
    """All rows of a query and engine in one write, so that a series never resumes in the middle of one."""
    new = not os.path.exists(results)
    text = tempfile.SpooledTemporaryFile(mode="w+", newline="")
    w = csv.writer(text, lineterminator="\n")
    if new:
        w.writerow(COLUMNS)
    w.writerows(got)
    text.seek(0)
    with open(results, "a") as f:
        f.write(text.read())
        f.flush()
        os.fsync(f.fileno())


def reads(got):
    """For the rows of a query in a round: what `bench` complains about when it runs iceblood beside DuckDB: too many bytes, or so few that a read bypassed the store."""
    size = {r["engine"]: int(r["bytes"]) for r in got if r["kind"] == "cold"}
    ours, theirs = size.get("iceblood"), size.get("duckdb")
    if not ours or not theirs:
        return ""
    if ours > theirs * a.read_limit / 100 + 1e6 or ours * 3 + 10e6 < theirs:
        return f"iceblood read {ours / 1e6:.0f} MB, DuckDB {theirs / 1e6:.0f} MB"
    return ""


def blocks(round_, queries, done, failed):
    """What to run in a round: (engine, its queries) in order. Nothing of a later block depends on what ran before a stop."""
    left = {e: [q for q in queries if (q, e) not in done and e not in failed[q]] for e in engines}
    if a.block == "query":
        for q in queries:
            for e in random.sample(engines, len(engines)):
                if q in left[e]:
                    yield e, [q]
        return
    # Over as many rounds as there are engines, each is once in every place.
    k = (round_ - 1) % len(engines)
    for e in engines[k:] + engines[:k]:
        if left[e]:
            yield e, left[e]


def run():
    for suite, sf in sets:
        if not made(suite, sf):
            sys.exit(f"no lake for {suite} SF{sf}: series.py make")
    same_settings()
    start_store()
    for suite, sf in sets:
        where = f"{suite}:{sf}"
        queries = [q for q in range(1, QUERIES[suite] + 1) if not a.queries or str(q) in a.queries.split(",")]
        for round_ in range(1, a.rounds + 1):
            before = rows()
            done = {(int(r["query"]), r["engine"]) for r in before if (r["suite"], r["sf"], int(r["round"])) == (suite, sf, round_)}
            failed = collections.defaultdict(set)
            for r in before:
                if (r["suite"], r["sf"], r["kind"]) == (suite, sf, "failed") and not a.retry_failed:
                    failed[int(r["query"])].add(r["engine"])
            todo = list(blocks(round_, queries, done, failed))
            if not todo:
                continue
            # The store reads from memory where the lake fits beside the engine, else from the SSD.
            for d, _, names in os.walk(lake(suite, sf)):
                for n in names:
                    with open(f"{d}/{n}", "rb") as f:
                        while f.read(8 << 20):
                            pass
            cpu, dropped, begin = store_cpu(), overflows(), time.monotonic()
            say(f"{where} round {round_}: {sum(len(qs) for _, qs in todo)} engine runs in {len(todo)} blocks")
            for e, qs in todo:
                waiting = time.monotonic()
                hook("engine", where, round_, qs[0], e)
                if a.hook:
                    say(f"{where} round {round_} {e}: the hook took {time.monotonic() - waiting:.0f} s")
                for q in qs:
                    got = measure(suite, sf, round_, q, e)
                    if got is None:
                        sys.exit(STOPPED)
                    append(got)
                    ms = {k: [int(r[6]) / 1e3 for r in got if r[5] == k] for k in ("cold", "warm")}
                    text = "/".join(f"{statistics.median(v):.0f}" if v else "-" for v in ms.values())
                    say(f"{where} round {round_} Q{q} {e}: cold/warm {text} ms" + ("" if got[0][11] == "matches" else f", {got[0][11]}"))
            by_query = collections.defaultdict(list)
            for r in rows():
                if (r["suite"], r["sf"], int(r["round"])) == (suite, sf, round_):
                    by_query[int(r["query"])].append(r)
            for q, got in sorted(by_query.items()):
                if reads(got):
                    say(f"{where} round {round_} Q{q}: {reads(got)}")
            took = time.monotonic() - begin
            say(f"{where} round {round_} done in {took / 60:.1f} min; s3sim and nginx used {(store_cpu() - cpu) / took:.2f} cores on average; "
                f"{overflows() - dropped} dropped connections")
            time.sleep(a.pause)
            hook("round", where, round_, 0)
    say("the series is complete")


def geomean(xs):
    return math.exp(sum(map(math.log, xs)) / len(xs))


def report():
    got = rows()
    if os.path.exists(f"{root}/{a.name}.json"):
        setup = json.load(open(f"{root}/{a.name}.json"))
        print(versions.line({NAMES.get(e, e): setup[e] for e in engines if setup.get(e)}))
    for suite, sf in sets:
        times, rounds_of = collections.defaultdict(list), collections.defaultdict(list)
        answers, sizes, rounds = {}, collections.defaultdict(list), set()
        for r in got:
            if (r["suite"], r["sf"]) != (suite, sf):
                continue
            q, e = int(r["query"]), r["engine"]
            rounds.add(r["round"])
            if r["answer"] != "matches":
                answers[q, e] = r["answer"]
            if r["kind"] in ("cold", "warm"):
                times[q, e, r["kind"]].append(int(r["us"]))
                rounds_of[q, e, r["kind"], r["round"]].append(int(r["us"]))
            if r["kind"] == "cold":
                sizes[q, e].append((int(r["requests"]), int(r["bytes"])))
        if not rounds:
            continue
        print(f"\n## {suite} SF{sf}, {len(rounds)} rounds\n")
        queries = sorted({q for q, _, _ in times} | {q for q, _ in answers})
        broken = {(q, e) for (q, e), v in answers.items() if v.startswith(("failed", "timed"))}
        for pair in [engines[:2], engines] if any(e == "clickhouse" for _, e in broken) else [engines]:
            qs = [q for q in queries if all((q, e) not in broken and (q, e, k) in times for e in pair for k in ("cold", "warm"))]
            if not qs:
                continue
            print(f"{len(qs)} queries, geometric mean of medians\n\n| Engine | Cold | Warm | Cold MB | Cold requests |\n|---|---:|---:|---:|---:|")
            ours = {}
            for e in pair:
                cells = []
                for k in ("cold", "warm"):
                    mid = {q: statistics.median(times[q, e, k]) / 1e3 for q in qs}
                    ms = geomean(mid.values())
                    text = f"{ms:,.0f} ms"
                    if e == "iceblood":
                        ours[k] = (ms, mid)
                    elif k in ours:
                        wins = sum(ours[k][1][q] < mid[q] for q in qs)
                        text += f" (iceblood {ms / ours[k][0]:.2f}x, on {wins} of {len(qs)})"
                    cells.append(text)
                size = [statistics.median(x[i] for x in sizes[q, e]) for i in (1, 0) for q in qs]
                print(f"| {NAMES.get(e, e)} | {cells[0]} | {cells[1]} | {sum(size[:len(qs)]) / 1e6:,.0f} | {sum(size[len(qs):]):,.0f} |")
            spread = {}
            for e in pair:
                per = {k: [geomean([statistics.median(rounds_of[q, e, k, n]) / 1e3 for q in qs]) for n in sorted(rounds) if all((q, e, k, n) in rounds_of for q in qs)]
                       for k in ("cold", "warm")}
                spread[e] = ", ".join(f"{k} " + " / ".join(f"{x:,.0f}" for x in v) + " ms" for k, v in per.items())
            print("\nBy round: " + "; ".join(f"{NAMES.get(e, e)} {v}" for e, v in spread.items()) + "\n")
        head = " | ".join(f"{NAMES.get(e, e)} cold | warm" for e in engines)
        print(f"| Query | {head} | Answers |\n|---|{'---:|' * 2 * len(engines)}---|")
        for q in queries:
            cells = [f"{statistics.median(times[q, e, k]) / 1e3:,.0f}" if times.get((q, e, k)) else "" for e in engines for k in ("cold", "warm")]
            print(f"| Q{q} | {' | '.join(cells)} | {'; '.join(f'{NAMES.get(e, e)} {v}' for (n, e), v in answers.items() if n == q) or 'match'} |")


def ended(*_):
    sys.exit(STOPPED)


os.makedirs(root, exist_ok=True)
signal.signal(signal.SIGTERM, ended)
try:
    if a.step == "plan":
        sys.exit(0 if plan() else 1)
    {"make": make, "link": link, "run": run, "report": report}[a.step]()
finally:
    if children:
        stop_store()
