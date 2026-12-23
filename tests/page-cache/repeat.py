#!/usr/bin/env python3
"""Runs each query several times in one server, and compares every answer with the first one.

The first run decompresses the pages, the second fills the page cache (pkg/pages) and the later ones read
from it, so an answer that changes points there.

    repeat.py ICEBLOOD WAREHOUSE QUERIES [--runs 4] [--cache-memory MB] [--only q01,q02]

WAREHOUSE is what `iceblood --warehouse` takes, with the storage's settings in the environment. QUERIES is a
directory of .sql files. It prints the milliseconds of each run, their sums, and ends with an error when an
answer changed. An order that the query leaves open doesn't count, nor do the last digits of doubles.
"""
import argparse, math, pathlib, socket, subprocess, sys, tempfile, time, urllib.error, urllib.request
import pyarrow as pa


def ask(port, sql):
    start = time.monotonic()
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/v1/query", sql.encode(), timeout=600) as r:
        table = pa.ipc.open_stream(r.read()).read_all()
    return (time.monotonic() - start) * 1000, rows(table)


def rows(table):
    """The rows with doubles to nine digits, sorted: ties may come in any order."""
    def plain(v):
        return "nan" if isinstance(v, float) and math.isnan(v) else f"{v:.9g}" if isinstance(v, float) else repr(v)
    columns = [[plain(v) for v in c.to_pylist()] for c in table.columns]
    return table.num_rows, sorted(zip(*columns))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("iceblood"); p.add_argument("warehouse"); p.add_argument("queries", type=pathlib.Path)
    p.add_argument("--runs", type=int, default=4)
    p.add_argument("--cache-memory", help="megabytes; 1 makes pages come and go")
    p.add_argument("--only", help="names of queries, with commas")
    a = p.parse_args()
    files = [f for f in sorted(a.queries.glob("*.sql")) if not a.only or f.stem in a.only.split(",")]
    if not files or a.runs < 2:
        sys.exit("no queries, or fewer than two runs")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    changed, sums = [], [0.0] * a.runs
    with tempfile.TemporaryDirectory() as temp:
        command = [a.iceblood, "serve", "--listen", f"127.0.0.1:{port}", "--warehouse", a.warehouse, "--temp", temp]
        server = subprocess.Popen(command + (["--cache-memory", a.cache_memory] if a.cache_memory else []))
        try:
            for _ in range(100):
                try:
                    ask(port, "select 1 as x")
                    break
                except (urllib.error.URLError, ConnectionError):
                    time.sleep(0.1)
            for f in files:
                try:
                    got = [ask(port, f.read_text()) for _ in range(a.runs)]
                except urllib.error.HTTPError as e:
                    print(f.stem, "FAILED", e.read().decode(errors="replace")[:300])
                    changed.append(f.stem)
                    continue
                sums = [x + ms for x, (ms, _) in zip(sums, got)]
                same = all(answer == got[0][1] for _, answer in got)
                if not same:
                    changed.append(f.stem)
                print(f.stem, *(f"{ms:.0f}" for ms, _ in got), "" if same else "CHANGED", flush=True)
        finally:
            server.terminate()
            server.wait()
    print("sum", *(f"{x:.0f}" for x in sums))
    print(f"{len(files)} queries, {len(changed)} changed or failed", *changed)
    sys.exit(1 if changed else 0)


if __name__ == "__main__":
    main()
