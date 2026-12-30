#!/usr/bin/env python3
"""Times iceblood builds against other engines' ClickBench entries on one hits.parquet, in turns.

    clickbench_entries.py --clickbench CHECKOUT --file hits.parquet --out OUT.json \\
        --build main=./iceblood [--build other=./iceblood-other] --entry pivot-parquet --entry ctrlb [--runs 6] [--queries 0,4,8]

Per query and engine, as ClickBench's driver does it: stop the server, drop the OS page cache, start the server, run the query --runs times.
The first run is the cold one, the best of the others the hot one. Entries run through their own ./start, ./check, ./query and ./stop; they
must be installed and loaded before. iceblood runs as `iceblood serve` with default settings, and curl measures it up to the last byte, as
in its entry. Results are written after each query, so a run that is cut short keeps what it has. Needs sudo for the page cache.
"""
import argparse, json, math, os, shutil, signal, subprocess, sys, tempfile, time

p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
p.add_argument("--clickbench", required=True)
p.add_argument("--file", required=True, help="hits.parquet, or a pattern for the partitioned files")
p.add_argument("--out", required=True)
p.add_argument("--build", action="append", default=[], metavar="NAME=PATH")
p.add_argument("--entry", action="append", default=[], metavar="DIRECTORY")
p.add_argument("--runs", type=int, default=6)
p.add_argument("--queries", default="")
p.add_argument("--pause", type=float, default=8, help="seconds between dropping the page cache and starting the server")
p.add_argument("--warm", action="store_true", help="only repeated runs: the page cache stays, and so does each server from one query to the next")
p.add_argument("--port", type=int, default=8123)
a = p.parse_args()

SQL = [q.replace("toDateTime(EventTime)", "epoch_ms(EventTime * 1000)") for q in open(f"{a.clickbench}/duckdb-parquet/queries.sql").read().splitlines()]
URL = f"http://127.0.0.1:{a.port}/v1/query"
builds = dict(b.split("=", 1) for b in a.build)
work = tempfile.mkdtemp(prefix="clickbench-")


class Build:
    def __init__(self, path):
        self.path, self.server = os.path.abspath(path), None
        self.folder = tempfile.mkdtemp(dir=work)
        view = f"CREATE VIEW hits AS SELECT * REPLACE (make_date(EventDate) AS EventDate) FROM read_parquet('{os.path.abspath(a.file)}', binary_as_string = true)"
        subprocess.run([self.path, "--no-init", "--folder", self.folder, view], check=True, capture_output=True)

    def start(self):
        if subprocess.run(["curl", "-s", "-o", os.devnull, URL]).returncode == 0:
            sys.exit(f"another server listens on port {a.port}")
        self.server = subprocess.Popen([self.path, "serve", "--no-init", "--folder", self.folder, "--allow-paths", "--listen", f"127.0.0.1:{a.port}"],
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        for _ in range(600):
            # It ends where the port is taken, and then another server would answer in its place.
            if self.server.poll() is not None:
                break
            try:
                return self.ask("SELECT 1")
            except RuntimeError:
                time.sleep(0.05)
        raise RuntimeError("the server doesn't answer")

    def stop(self):
        if self.server:
            os.killpg(self.server.pid, signal.SIGTERM)
            self.server.wait()
            # Its engine processes too: drop_caches keeps the pages that a process still has mapped.
            for i in range(600):
                try:
                    os.killpg(self.server.pid, signal.SIGKILL if i == 200 else 0)
                except ProcessLookupError:
                    break
                time.sleep(0.05)
            self.server = None

    def ask(self, sql):
        r = subprocess.run(["curl", "-s", "-o", f"{work}/answer", "-w", "%{http_code} %{time_total}", "--data-binary", "@-", URL], input=sql.encode(), capture_output=True)
        code, seconds = r.stdout.decode().split()
        if code != "200":
            raise RuntimeError(f"HTTP {code}")
        return float(seconds)

    def query(self, i):
        return self.ask(SQL[i])


class Entry:
    def __init__(self, name):
        self.dir = os.path.join(os.path.abspath(a.clickbench), name)
        self.sql = open(f"{self.dir}/queries.sql").read().splitlines()

    def start(self):
        subprocess.run(["./start"], cwd=self.dir, capture_output=True)
        for _ in range(600):
            if subprocess.run(["./check"], cwd=self.dir, capture_output=True).returncode == 0:
                return
            time.sleep(0.1)
        raise RuntimeError("the server doesn't answer")

    def stop(self):
        subprocess.run(["./stop"], cwd=self.dir, capture_output=True)

    def query(self, i):
        r = subprocess.run(["./query"], cwd=self.dir, input=self.sql[i].encode(), capture_output=True)
        if r.returncode:
            raise RuntimeError(r.stderr.decode(errors="replace")[-300:])
        return float(r.stderr.decode().strip().splitlines()[-1])


engines = {n: Build(b) for n, b in builds.items()} | {n: Entry(n) for n in a.entry}
seconds = {n: {} for n in engines}
numbers = [int(q) for q in a.queries.split(",")] if a.queries else range(len(SQL))


def run(name, e, i):
    """The runs of one query, after what ClickBench's driver does before it."""
    try:
        if not a.warm:
            e.stop()
            subprocess.run("sync; echo 3 | sudo tee /proc/sys/vm/drop_caches >/dev/null", shell=True, check=True)
            # AWS's gp2 disks give the first 300 MB after a moment of rest at 900 MB/s, then 260: without this, a server that starts slowly reads faster.
            time.sleep(a.pause)
            e.start()
        return [e.query(i) for _ in range(a.runs)]
    except (RuntimeError, ValueError) as x:
        print(f"Q{i} {name}: {x}", flush=True)
        return None
    finally:
        if not a.warm:
            e.stop()


if a.warm:
    # One server at a time: engines keep threads and memory.
    for name, e in engines.items():
        e.start()
        seconds[name] = {i: run(name, e, i) for i in numbers}
        e.stop()
for i in numbers:
    if not a.warm:
        for name, e in engines.items():
            seconds[name][i] = run(name, e, i)
    print(f"Q{i:<3}", *(f"{n} {s[i][0]:.3f}/{min(s[i][1:]):.3f}" if s[i] else f"{n} failed" for n, s in seconds.items()), flush=True)
    with open(a.out, "w") as f:
        json.dump(seconds, f)
shutil.rmtree(work)

first = next(iter(engines))
for name in engines:
    both = [i for i in seconds[first] if seconds[first][i] and seconds[name][i]]
    for kind, pick in (("cold", lambda r: r[0]), ("hot", lambda r: min(r[1:]))):
        ours, theirs = [pick(seconds[first][i]) for i in both], [pick(seconds[name][i]) for i in both]
        ratio = math.exp(sum(math.log((x + 0.01) / (y + 0.01)) for x, y in zip(ours, theirs)) / len(both))
        print(f"{name} {kind}: {sum(theirs):.2f} s over {len(both)} queries; {first} takes {ratio:.2f} of its time (geometric mean)")
