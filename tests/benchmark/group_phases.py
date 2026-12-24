"""Where ClickHouse and iceblood spend a ClickBench grouping: core-ms per run by phase, from call stacks.

    python tests/benchmark/group_phases.py ./iceblood ./clickhouse-local 'DIR/hits_*.parquet' [--queries q35,q15]
        [--threads 4] [--runs 5] [--perf perf] [--set enable_adaptive_aggregator=0]

Needs Linux `perf`. Build iceblood with `--symbols`. ClickHouse's release binary is stripped: link the `clickhouse.debug` of its
`-dbg` archive as /usr/lib/debug/.build-id/XX/YYYY.debug, where XXYYYY is the binary's build id (`file clickhouse`).

One process runs a query 1 + RUNS times. Wall is the median without the first run, phases are averages over all runs, and idle is
threads * wall - CPU. A sample belongs to the first phase of the list whose pattern is in its stack, so the order matters, and a copy
or a page fault counts where it was called. Threads of ClickHouse's Parquet reader count as decoding. Startup isn't counted.
"""
import argparse, collections, re, statistics, subprocess, tempfile

QUERIES = {
    "q4": "SELECT COUNT(DISTINCT UserID) FROM hits",
    "q5": "SELECT COUNT(DISTINCT SearchPhrase) FROM hits",
    "q12": "SELECT SearchPhrase, COUNT(*) AS c FROM hits WHERE SearchPhrase <> '' GROUP BY SearchPhrase ORDER BY c DESC LIMIT 10",
    "q15": "SELECT UserID, COUNT(*) AS c FROM hits GROUP BY UserID ORDER BY c DESC LIMIT 10",
    "q16": "SELECT UserID, SearchPhrase, COUNT(*) AS c FROM hits GROUP BY UserID, SearchPhrase ORDER BY c DESC LIMIT 10",
    "q32": "SELECT WatchID, ClientIP, COUNT(*) AS c, SUM(IsRefresh), AVG(ResolutionWidth) FROM hits GROUP BY WatchID, ClientIP "
    "ORDER BY c DESC LIMIT 10",
    "q33": "SELECT URL, COUNT(*) AS c FROM hits GROUP BY URL ORDER BY c DESC LIMIT 10",
    "q35": "SELECT ClientIP, ClientIP - 1, ClientIP - 2, ClientIP - 3, COUNT(*) AS c FROM hits "
    "GROUP BY ClientIP, ClientIP - 1, ClientIP - 2, ClientIP - 3 ORDER BY c DESC LIMIT 10",
}

ICEBLOOD = [
    ("split", r"split_part"),
    ("merge", r"merge_|finish_groups|identify|StrTable\.forget|unite|zone_bits|slice_bounds"),
    ("top-n", r"run_table|read_table"),
    ("grow", r"Groups\.rehash|StrTable\.grow"),
    ("text ids", r"StrTable|number_strings|Ahead\.|hash_string|look_ahead"),
    ("probe", r"Groups\."),
    ("states", r"Worker\.take|count_rows"),
    ("distinct", r"[Dd]istinct"),
    ("decode", r"parquet_parquet\.|zstd|read_column|run_read|read_unit"),
]
CLICKHOUSE = [
    ("stage", r"appendDelayedRecords|accountStagedBatch"),
    ("probe frozen", r"executeFrozen"),
    ("distinct", r"RadixUniqExact|sipHash128"),
    ("merge", r"mergeAndConvert|[dD]rain|convertTo|releaseAdaptive|prepareAdaptive|finishAdaptive|indexCells"),
    ("grow", r"::resize|::grow|rehash"),
    ("probe", r"executeOnBlock|executeImpl|AggregatingTransform"),
]


def command(args, engine, sql):
    if engine == "iceblood":
        table = f"read_parquet('{args.files}', binary_as_string=true)"
        return [args.iceblood, "--no-init", "--workers", str(args.threads), "--cache-memory", "0", "--repeat", str(args.runs + 1),
                re.sub(r"\bhits\b", table, sql)]
    one = re.sub(r"\bhits\b", f"file('{args.files}', Parquet)", sql) + " FORMAT Null;\n"
    return [args.clickhouse, "--tmp", "--max_threads", str(args.threads), "--max_bytes_ratio_before_external_group_by", "0", "--time",
            *(f"--{s}" for s in args.set), "-n", "--query", one * (args.runs + 1)]


def measure(args, engine, name):
    with tempfile.NamedTemporaryFile(prefix="group_phases") as f:
        ran = subprocess.run([args.perf, "record", "-q", "-F", "499", "-g", "-e", "cpu-clock", "-o", f.name,
                              *command(args, engine, QUERIES[name])], capture_output=True, text=True)
        raw = subprocess.run([args.perf, "script", "-i", f.name, "-F", "comm,ip,sym", "--no-inline"], capture_output=True, text=True).stdout
    if engine == "iceblood":
        times = [int(x) / 1000 for x in re.findall(r"time_us=(\d+)", ran.stderr)]
    else:
        times = [float(x) * 1000 for x in ran.stderr.split() if re.fullmatch(r"\d+\.\d+", x)]
    if len(times) != args.runs + 1:
        raise SystemExit(f"{engine} {name}: {len(times)} times for {args.runs + 1} runs\n{ran.stderr[-2000:]}")
    phases = collections.Counter()
    for sample in raw.split("\n\n"):
        comm, _, stack = sample.strip().partition("\n")
        if engine == "clickhouse":
            if comm.startswith("Parquet"):
                phases["decode"] += 1
                continue
            if not comm.startswith("Query"):
                continue
        elif not comm.startswith("iceblood") or "_dl_" in stack:
            continue
        phases[next((n for n, p in (ICEBLOOD if engine == "iceblood" else CLICKHOUSE) if re.search(p, stack)), "other")] += 1
    if not phases:
        raise SystemExit(f"{engine} {name}: no samples; does {args.perf} work here?")
    wall = statistics.median(times[1:])
    scale = 1000 / 499 / (args.runs + 1)
    cpu = sum(phases.values()) * scale
    parts = ", ".join(f"{n} {c * scale:.0f}" for n, c in phases.most_common())
    print(f"{name:4} {engine:10} wall {wall:6.0f}  cpu {cpu:6.0f}  idle {max(0, args.threads * wall - cpu):5.0f} | {parts}", flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("iceblood")
    p.add_argument("clickhouse")
    p.add_argument("files")
    p.add_argument("--queries", default=",".join(QUERIES))
    p.add_argument("--threads", type=int, default=4)
    p.add_argument("--runs", type=int, default=5)
    p.add_argument("--perf", default="perf")
    p.add_argument("--set", action="append", default=[], metavar="NAME=VALUE", help="a ClickHouse setting, repeatable")
    args = p.parse_args()
    for name in args.queries.split(","):
        for engine in ("clickhouse", "iceblood"):
            measure(args, engine, name)
