"""local_parquet.py SUITE DATA_DIR REFERENCE_DB NAME=ENGINE:PATH..: latency of iceblood, Quixote, blood_sql, ZeroDuck, Lakeserve, Pivot and DuckDB over the same local Parquet files.

For engines without object store or Iceberg support. DATA_DIR has one directory of Parquet files per table, REFERENCE_DB is a DuckDB database with
the same tables, whose results are the reference. ENGINE is `iceblood` (PATH is the binary, with extra arguments after spaces), `blood_sql` (PATH is its shell), `zeroduck` (PATH is its packed SQL reader, on Linux ARM64), `lakeserve` (PATH is the
binary, followed by settings such as LAKESERVE_PARQUET__DECOMPRESSED_PAGES__ENABLED=false), `pivot` (PATH is the binary, for Linux, followed by settings), or `quixote` or
`duckdb` (PATH is a Python interpreter that has the package). This script's own interpreter needs duckdb.

The queries are DuckDB's texts of SUITE, or with --sql the files DIR/q*.sql. A file of the same name in DIR/ENGINE replaces one for an engine
with another dialect; iceblood takes those of `duckdb`.

Every measurement is a new process that creates views over the tables a query references, then runs the query --repeat times. First is the first
run, Warm the fastest of the rest, both without process startup and view creation in every engine. Files stay in the OS page cache. Engine order
is random. Modules are imported before the clock starts, and a run that imports one fails. Results are fetched as Arrow (Quixote, DuckDB) or printed as CSV (iceblood). blood_sql's clock stops when the
result is complete in memory, before it is printed, and it prints only the first run. It gets no
memory limit, as in its author's benchmarks: with one it keeps less freed memory between runs.

ZeroDuck runs one statement per process, so its time is that of the whole process, startup and output included, and every run is a new one. It always
uses eight workers and has no memory setting. Its only table is `t`, bound to files on the command line, and it compares dates with day numbers:
`zeroduck_text` changes both in the query text and nothing else. Queries it rejects are shown as failed.

Lakeserve is a server: `lakeserve start` in an empty directory, queried over Spark Connect as in its authors' benchmarks, which needs
`pyspark[connect]` in this script's interpreter. Its times include the request and the result as an Arrow table. It keeps decompressed pages between
runs, unless PATH is followed by LAKESERVE_PARQUET__DECOMPRESSED_PAGES__ENABLED=false. It may not reuse results or the hash tables of joins
(`lakeserve.reuse.enabled = false`), nor remember which rows a filter kept in an earlier run (`parquet.condition_cache_size_limit = 0`), and one query may use all of the memory. Spark SQL takes names in backticks: `spark_text` changes that and
nothing else. A query with other differences needs its own text in DIR/lakeserve.

Pivot is a server too: `pivot server` with the configuration of its authors' ClickBench entry, asked over one connection of psql, whose \\timing
is the time, as there. Its tables are declared with the files' own types and adopt them in place (with_pre_existing_parquets), without a load. It
writes a log beside the files it adopts, so it gets hard links to them. It needs io_uring, which Docker's default seccomp
profile blocks. It keeps compressed and
decompressed pages between runs within --memory; PIVOT_DECOMPRESSED_CACHE=false after PATH turns off the latter. Writes every sample to --out as JSON lines."""
import argparse
import csv
import datetime
import glob
import io
import json
import math
import multiprocessing
import os
import random
import re
import shutil
import signal
import statistics
import socket
import subprocess
import sys
import tempfile
import time

sys.path.append(sys.path.pop(0))  # concurrent.py in this directory would hide the standard library's from pandas and PySpark.

import duckdb

import tpch
import versions

HOST = """
import json, sys, time
x = json.load(sys.stdin)
import pyarrow  # Both engines import it for their first Arrow result, which would count as part of the first run.
pyarrow.table({'a': pyarrow.array([1])})  # Its first table imports pandas where that is installed.
if x['engine'] == 'duckdb':
    import duckdb
    c = duckdb.connect()
    c.execute(f"SET threads={x['threads']}"); c.execute(f"SET memory_limit='{x['memory']}GiB'"); c.execute("SET parquet_metadata_cache=true"); c.execute("SET enable_progress_bar=false")
    run, make = lambda q: c.execute(q).to_arrow_table(), c.execute
else:
    import quixote as qe
    s = qe.Session(qe.Runtime(cpu_threads=x['threads'], memory_limit=(x['memory'] + 1) << 30), query_memory_limit=x['memory'] << 30)
    run, make = lambda q: s.sql(q).to_arrow(), s.execute
for v in x['views']:
    make(v)
times, r, loaded = [], None, set(sys.modules)
for _ in range(x['repeat']):
    r = None  # Quixote doesn't admit a query while results are held.
    t = time.perf_counter(); r = run(x['query']); times.append(time.perf_counter() - t)
late = sorted(set(sys.modules) - loaded)
if late:
    sys.exit('imported inside a timed run, import before the clock starts: ' + ', '.join(late))
print(json.dumps({'times': times, 'rows': [[None if v is None else str(v) for v in row.values()] for row in r.rename_columns([str(i) for i in range(r.num_columns)]).to_pylist()]}))
"""


KINDS = ("iceblood", "quixote", "duckdb", "blood_sql", "zeroduck", "lakeserve", "pivot")


def zeroduck_text(query, table):
    """The query over ZeroDuck's table `t`, with days since 1970 for date literals."""
    days = lambda m: str((datetime.date.fromisoformat(m[1]) - datetime.date(1970, 1, 1)).days)
    return re.sub(r"(?:\bDATE\s*)?'(\d{4}-\d\d-\d\d)'", days, re.sub(rf"\bFROM\s+{table}\b", "FROM t", query, flags=re.I), flags=re.I)


def spark_text(query):
    """The query with names in backticks instead of double quotes, which are strings in Spark SQL."""
    return "".join(part if k % 2 else part.replace('"', "`") for k, part in enumerate(re.split(r"('(?:[^']|'')*')", query)))


def same(a, b):
    a, b = (re.sub(r"^(\d{4}-\d\d-\d\d)T", r"\1 ", re.sub(r"(\d\d:\d\d:\d\d)(\+00:00|Z)$", r"\1", v or "")) for v in (a, b))
    if a == b:
        return True
    try:
        x, y = float(a), float(b)
    except (TypeError, ValueError):
        return str(a).lower() == str(b).lower() or re.sub(r"[T ]00:00:00.*$", "", str(a)) == re.sub(r"[T ]00:00:00.*$", "", str(b))
    # blood_sql, like DataFusion, divides decimals to four digits more than the dividend's and pads them: 0.123400 stands for 0.12345.
    digits = lambda s: len(re.sub(r"(?<=\.\d{4})(\d*)00$", r"\1", s).split(".")[1]) if "." in s and "e" not in s.lower() else 0
    return math.isclose(x, y, rel_tol=1e-9, abs_tol=1e-9) or abs(x - y) <= 1.01 * 10 ** -min(digits(a), digits(b)) * (min(digits(a), digits(b)) > 0)


def order(row):
    """Sorts by text and rounded numbers, so that the last digits don't change the order."""
    def one(v):
        try:
            return (1, f"{float(v):.5g}")
        except (TypeError, ValueError):
            return (0, re.sub(r"[T ]00:00:00.*$", "", v or ""))
    return [one(v) for v in row]


def equal(got, want):
    return len(got) == len(want) and all(len(g) == len(w) and all(map(same, g, w)) for g, w in zip(sorted(got, key=order), sorted(want, key=order)))


ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("suite", choices=["tpch", "tpcds", "clickbench"])
ap.add_argument("data")
ap.add_argument("reference")
ap.add_argument("engines", nargs="+", metavar="NAME=ENGINE:PATH")
ap.add_argument("--extension", help="path of the suite's DuckDB extension, for the query texts")
ap.add_argument("--commit", action="append", default=[], metavar="NAME=COMMIT", help="the source of a program whose --version doesn't say it, such as blood_sql or ZeroDuck")
ap.add_argument("--sql", metavar="DIR", help="query texts, instead of the extension's")
ap.add_argument("--threads", type=int, default=4)
ap.add_argument("--memory", type=int, default=8, help="GiB")
ap.add_argument("--rounds", type=int, default=3)
ap.add_argument("--repeat", type=int, default=3)
ap.add_argument("--timeout", type=int, default=120)
ap.add_argument("--queries", default="", help="numbers with commas (default all)")
ap.add_argument("--out", required=True)
a = ap.parse_args()
engines = {n: v.split(":", 1) for n, v in (x.split("=", 1) for x in a.engines)}


def exact(row):
    """A row with one spelling for each value: whole numbers in full, others to nine digits."""
    def one(v):
        v = re.sub(r"^(\d{4}-\d\d-\d\d)T", r"\1 ", v or "")
        try:
            return v if re.fullmatch(r"-?\d+", v) else f"{float(v):.9g}"
        except ValueError:
            return re.sub(r" 00:00:00.*$", "", v)
    return tuple(map(one, row))


def tied(query, got, want):
    """Whether `got` differs from `want` only in which of several equal rows a final LIMIT keeps: as many rows, all of them in the result
    without the LIMIT, with the same values in the columns that ORDER BY names. Runs in a process of its own, as `reference` does."""
    cut = re.fullmatch(r"(.*?)\s+LIMIT\s+\d+(\s+OFFSET\s+\d+)?", query, re.I | re.S)
    if not cut or len(got) != len(want):
        return False
    ref = duckdb.connect(a.reference, read_only=True).execute(cut[1])
    names = [d[0].lower() for d in ref.description]
    by = re.fullmatch(r".*\bORDER BY\s+([^()]*(?:\([^()]*\)[^()]*)*)", cut[1], re.I | re.S)
    keys = [re.sub(r"\s+(ASC|DESC)$", "", k.strip(), flags=re.I).lower().replace("count(*)", "count_star()").strip('"') for k in by[1].split(",")] if by else []
    if any(k not in names for k in keys):
        return False
    pick = lambda rows: sorted(exact([row[names.index(k)] for k in keys]) for row in rows)
    left = {exact(row) for row in got}
    if pick(got) != pick(want) or len(left) != len(got):
        return False
    while left and (rows := ref.fetchmany(100000)):
        left -= {exact([None if v is None else str(v) for v in row]) for row in rows}
    return not left


def text(name, dialect):
    """The text of a query in --sql, in a dialect that may have its own."""
    own = f"{a.sql}/{dialect}/{name}"
    with open(own if os.path.exists(own) else f"{a.sql}/{name}") as f:
        return re.sub(r"--[^\n]*", "", f.read()).strip().rstrip(";")


def reference():
    """[(number, {engine: text})], and the right answer of each query."""
    ref = duckdb.connect(a.reference, read_only=True)
    if a.sql:
        files = sorted(os.path.basename(f) for f in glob.glob(f"{a.sql}/q*.sql"))
        texts = [(int(f[1:-4]), {k: text(f, "duckdb" if k == "iceblood" else k) for k in KINDS}) for f in files]
    else:
        ref.execute(f"LOAD '{a.extension}'" if a.extension else f"LOAD {a.suite}")
        rows = tpch.queries(ref, tpch.scale_of(ref) if a.suite == "tpch" else 1, a.suite).items()
        texts = [(n, dict.fromkeys(KINDS, q.strip().rstrip(";"))) for n, q in rows]
    wanted = set(a.queries.split(",")) if a.queries else None
    texts = [(n, q) for n, q in texts if not wanted or str(n) in wanted]
    return texts, {n: [[None if v is None else str(v) for v in row] for row in ref.execute(q["duckdb"]).fetchall()] for n, q in texts}


def apart(f, *args):
    """f(*args) in a process of its own: a child's peak RSS starts at its parent's, so this process stays small."""
    with multiprocessing.get_context("fork").Pool(1) as pool:
        return pool.apply(f, args)


queries, answers = apart(reference)
tables = sorted(os.listdir(a.data))
for f in glob.glob(f"{a.data}/*/*.parquet"):  # Into the page cache.
    with open(f, "rb") as h:
        while h.read(1 << 24):
            pass


if any(kind == "pivot" for kind, _ in engines.values()):
    # Pivot's hard links, on the file system of the data. Made once: a link changes a file's ctime, and iceblood doesn't cache files that
    # changed in the last two seconds.
    links = tempfile.TemporaryDirectory(dir=os.path.dirname(os.path.abspath(a.data)))
    for t in tables:
        os.mkdir(f"{links.name}/{t}")
        for f in glob.glob(f"{a.data}/{t}/*.parquet"):
            os.link(f, f"{links.name}/{t}/{os.path.basename(f)}")
    time.sleep(3)


def process(command, env, given=""):
    """Runs a command to its end: its time and memory, or its error, and what it printed."""
    with tempfile.TemporaryFile("w+") as stdin, tempfile.TemporaryFile("w+") as out, tempfile.TemporaryFile("w+") as err:
        stdin.write(given)
        stdin.seek(0)
        t = time.perf_counter()
        p = subprocess.Popen(command, stdin=stdin, stdout=out, stderr=err, start_new_session=True, env=env)
        signal.signal(signal.SIGALRM, lambda *_: os.killpg(p.pid, signal.SIGKILL))
        signal.alarm(a.timeout)
        _, status, use = os.wait4(p.pid, 0)
        wall = time.perf_counter() - t
        signal.alarm(0)
        p.returncode = os.waitstatus_to_exitcode(status)
        out.seek(0), err.seek(0)
        text, bad = out.read(), err.read()
    r = {"wall": wall, "cpu": use.ru_utime + use.ru_stime, "rss": use.ru_maxrss / (1 << 20 if sys.platform == "darwin" else 1024)}
    if p.returncode:
        r["error"] = f"timeout after {a.timeout} s" if p.returncode == -9 and wall >= a.timeout - 1 else f"exit {p.returncode}: {(bad.strip() or text.strip())[-300:]}"
    return r, text, bad


def stop(p):
    """Ends a server: its time and memory, which are unknown if it had ended by itself and `poll` has waited for it."""
    if p.poll() is not None:
        return {"cpu": 0, "rss": 0}
    p.terminate()
    _, status, use = os.wait4(p.pid, 0)
    p.returncode = os.waitstatus_to_exitcode(status)
    return {"cpu": use.ru_utime + use.ru_stime, "rss": use.ru_maxrss / (1 << 20 if sys.platform == "darwin" else 1024)}


def ask_spark(address, views, query):
    """The times of --repeat runs of the query, and its rows."""
    from pyspark.sql import SparkSession
    from pyspark.sql.connect.dataframe import DataFrame
    from pyspark.sql.connect.plan import SQL

    spark = SparkSession.builder.remote(f"sc://{address}").create()
    run = lambda sql: DataFrame(SQL(sql), spark).toArrow()  # spark.sql() would send a statement twice.
    try:
        run("SELECT 1 AS one")  # Python and gRPC load what they need for a first result.
        for v in ["SET spark.sql.session.timeZone = UTC", *views]:
            spark.sql(v).collect()
        times = []
        for _ in range(a.repeat):
            t = time.perf_counter()
            got = run(query)
            times.append(time.perf_counter() - t)
    except Exception as e:  # PySpark has a class for each kind of error, which may not pickle.
        raise RuntimeError(str(e)[-300:]) from None
    return times, [[None if v is None else str(v) for v in row.values()] for row in got.rename_columns([str(i) for i in range(got.num_columns)]).to_pylist()]


def lakeserve(path, views, query, env):
    """Starts a server and asks it the query, from a process of its own: PySpark leaves threads behind that a later fork would wait for."""
    program, *settings = path.split()
    with socket.socket() as one, socket.socket() as two, socket.socket() as three:
        for s in (one, two, three):
            s.bind(("127.0.0.1", 0))
        address, http, postgres = (f"127.0.0.1:{s.getsockname()[1]}" for s in (one, two, three))
    env |= {"LAKESERVE_MEMORY__LIMIT": str(a.memory << 30), "LAKESERVE_MEMORY__FRACTION": "1", "LAKESERVE_MEMORY__QUERY_FRACTION": "1",
            "LAKESERVE_SESSION__LAKESERVE__REUSE__ENABLED": "false", "LAKESERVE_PARQUET__CONDITION_CACHE_SIZE_LIMIT": "0",
            "LAKESERVE_EXECUTION__DEFAULT_PARALLELISM": str(a.threads)}
    env |= dict(x.split("=", 1) for x in settings)
    start = time.perf_counter()
    with tempfile.TemporaryDirectory() as home, tempfile.TemporaryFile("w+") as log:
        p = subprocess.Popen([program, "start", "--data-dir", home, "--address", address, "--http-address", http, "--pg-address", postgres],
                             stdout=log, stderr=log, start_new_session=True, env=env)
        times, rows, error = [], None, None
        try:
            while True:
                with socket.socket() as probe:
                    if probe.connect_ex(("127.0.0.1", int(address.split(":")[1]))) == 0:
                        break
                if p.poll() is not None or time.perf_counter() - start > 30:
                    log.seek(0)
                    raise RuntimeError("the server didn't start: " + log.read()[-300:])
                time.sleep(0.02)
            with multiprocessing.get_context("fork").Pool(1) as pool:
                times, rows = pool.apply_async(ask_spark, (address, views, query)).get(a.timeout)
        except multiprocessing.TimeoutError:
            error = f"timeout after {a.timeout} s"
        except RuntimeError as e:
            error = str(e)
        used = stop(p)
    r = {"wall": time.perf_counter() - start} | used
    return r | ({"error": error} if error else {"times": times, "rows": rows})


def pivot_tables(names, links):
    """The statements that declare tables over the files in `links`, with the types DuckDB finds in them."""
    columns = lambda t: duckdb.execute(f"DESCRIBE SELECT * FROM read_parquet('{os.path.abspath(a.data)}/{t}/*.parquet')").fetchall()
    return [f"CREATE TABLE {t} ({', '.join(f'{c[0]} {c[1]}' for c in columns(t))}) WITH (with_pre_existing_parquets = '{links}/{t}')" for t in names]


def pivot(path, names, query, env):
    """Starts a server, declares the tables and asks the query --repeat times over one connection."""
    program, *settings = path.split()
    env |= dict(x.split("=", 1) for x in settings)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    start = time.perf_counter()
    with tempfile.TemporaryDirectory() as home, tempfile.TemporaryFile("w+") as log:
        for t in names:  # The log of the server before.
            for x in os.listdir(f"{links.name}/{t}"):
                if not x.endswith(".parquet"):
                    shutil.rmtree(f"{links.name}/{t}/{x}")
        with open(f"{home}/config.yaml", "w") as f:
            f.write(f"memory: {a.memory}g\nworkers: {a.threads}\nserver:\n  bind: 127.0.0.1:{port}\n"
                    f"datastores:\n  default:\n    kind: pivot\n    location: {home}/catalog\n    default: true\n    compact: false\n")
        os.mkdir(f"{home}/catalog")
        p = subprocess.Popen([program, "server", "--config", f"{home}/config.yaml"], stdout=log, stderr=log, start_new_session=True, env=env)
        psql = ["psql", "-X", "-q", "-h", "127.0.0.1", "-p", str(port), "-U", "pivot", "-d", "postgres", "-v", "ON_ERROR_STOP=1", "--csv", "-P", "null=NULL"]
        result = {}
        try:
            while subprocess.run([*psql, "-c", "SELECT 1"], capture_output=True).returncode:
                if p.poll() is not None or time.perf_counter() - start > 60:
                    log.seek(0)
                    raise RuntimeError("the server didn't start: " + log.read()[-300:])
                time.sleep(0.02)
            made, text, bad = process([*psql, *(x for v in apart(pivot_tables, names, links.name) for x in ("-c", v))], env)
            if "error" not in made:
                made, text, bad = process([*psql, "-c", "\\timing", *["-c", query] * a.repeat], env)
            if "error" in made:
                raise RuntimeError(made["error"])
            runs = re.split(r"^Time: ([\d.]+) ms.*\n", text, flags=re.M)
            result = {"times": [float(x) / 1e3 for x in runs[1::2]],
                      "rows": [[None if v == "NULL" else v for v in row] for row in csv.reader(io.StringIO(runs[0]))][1:]}
        except RuntimeError as e:
            result = {"error": str(e)}
        used = stop(p)
    return {"wall": time.perf_counter() - start} | used | result


def measure(name, query):
    kind, path = engines[name]
    query = query[kind]
    used = [t for t in tables if re.search(rf"\b{t}\b", query, re.I)]
    views = [f"CREATE {'OR REPLACE TEMP ' if kind == 'iceblood' else ''}VIEW {t} AS SELECT * FROM read_parquet('{os.path.abspath(a.data)}/{t}/*.parquet')" for t in used]
    env = dict(os.environ)
    if kind == "blood_sql":
        views = [f"CREATE EXTERNAL TABLE {t} STORED AS PARQUET LOCATION '{os.path.abspath(a.data)}/{t}/'" for t in used]
        env["BLOOD_THREADS"] = str(a.threads)
    if kind == "lakeserve":
        return lakeserve(path, [f"CREATE TEMPORARY VIEW {t} AS SELECT * FROM read_parquet('{os.path.abspath(a.data)}/{t}/*.parquet')" for t in used], spark_text(query), env)
    if kind == "pivot":
        return pivot(path, used, query, env)
    if kind == "zeroduck":
        if len(used) != 1:
            return {"wall": 0, "cpu": 0, "rss": 0, "error": f"reads one table, the query has {len(used)}"}
        files = sorted(glob.glob(f"{os.path.abspath(a.data)}/{used[0]}/*.parquet"))
        runs = []
        for _ in range(a.repeat):
            r, text, bad = process(path.split() + ["--sql", zeroduck_text(query, used[0]), "", ""] + files, env)
            runs.append(r)
            if "error" in r:
                return r
        rows = [[None if v == "NULL" else v for v in row] for row in csv.reader(io.StringIO(text))]
        return {"wall": sum(r["wall"] for r in runs), "cpu": sum(r["cpu"] for r in runs), "rss": max(r["rss"] for r in runs), "times": [r["wall"] for r in runs], "rows": rows}
    with tempfile.NamedTemporaryFile("w", suffix=".sql") as f:
        given = ""
        if kind in ("iceblood", "blood_sql"):
            f.write(";\n".join(views + [query]) + ";\n")
            f.flush()
        if kind == "blood_sql":
            command = [path, "--timing", "--repeat", str(a.repeat), "--format", "csv", "--file", f.name]
        elif kind == "iceblood":
            command = path.split() + ["--no-init", "--workers", str(a.threads), "--memory", str(a.memory * 1024), "--repeat", str(a.repeat), "--file", f.name]
        else:
            command = [path, "-c", HOST]
            given = json.dumps({"engine": kind, "threads": a.threads, "memory": a.memory, "repeat": a.repeat, "views": views, "query": query})
        r, text, bad = process(command, env, given)
    if "error" in r:
        return r
    if kind == "iceblood":
        times = [int(x) / 1e6 for x in re.findall(r"^time_us=(\d+)$", text + "\n" + bad, re.M)][-a.repeat:]
        body = re.sub(r"^time_us=\d+\n", "", text, flags=re.M).split("Success\n")[-1]
        rows = [[None if v == "NULL" else v for v in row] for row in csv.reader(io.StringIO(body))][1:]
    elif kind == "blood_sql":
        times = [float(x) / 1e3 for x in re.findall(r"^([\d.]+) ms, \d+ rows$", bad, re.M)][-a.repeat:]
        rows = list(csv.reader(io.StringIO(text)))[1:]
    else:
        got = json.loads(text)
        times, rows = got["times"], got["rows"]
    return r | {"times": times, "rows": rows}


used = {n: "ZeroDuck" if kind == "zeroduck" else versions.program(path) if kind in ("iceblood", "blood_sql", "lakeserve", "pivot") else versions.package(path, {"quixote": "quixote-engine"}.get(kind, kind)) for n, (kind, path) in engines.items()}
for name, commit in (x.split("=", 1) for x in a.commit):
    used[name] += f" ({commit})"
if missing := [n for n, (kind, _) in engines.items() if kind in ("blood_sql", "zeroduck") and "(" not in used[n]]:
    raise SystemExit(f"--commit is missing for {', '.join(missing)}")
print(versions.line(used) + "\n")
samples = {}
with open(a.out, "w") as log:
    log.write(json.dumps({"versions": used}) + "\n")
    for k in range(a.rounds):
        for n, q in queries:
            for name in random.sample(list(engines), len(engines)):
                r = measure(name, q)
                rows = r.pop("rows", None)
                if rows is not None:
                    r["right"] = equal(rows, answers[n]) or apart(tied, q["duckdb"], rows, answers[n])
                    if not r["right"]:
                        r["got"], r["want"] = rows[:3], answers[n][:3]
                samples.setdefault((n, name), []).append(r)
                log.write(json.dumps({"round": k, "query": n, "engine": name} | r) + "\n")
                log.flush()

names = list(engines)
print("| Query | " + " | ".join(f"{e} first, ms | warm, ms" for e in names) + " |\n|---|" + "---:|" * (2 * len(names)))
best = {}
for n, _ in queries:
    cells = []
    for e in names:
        s = samples[n, e]
        fail = next((x for x in s if "error" in x or not x["right"]), None)
        if fail:
            cells += ["failed" if "error" in fail else "wrong"] * 2
            continue
        best[n, e] = first, warm = statistics.median(x["times"][0] for x in s), statistics.median(min(x["times"][1:] or x["times"]) for x in s)
        cells += [f"{first * 1000:,.0f}", f"{warm * 1000:,.0f}"]
    print(f"| Q{n} | " + " | ".join(cells) + " |")
print(f"\n{names[0]} against each engine, over the queries both answer correctly (ratio above 1: {names[0]} is faster):\n")
print("| Engine | Answered | First, geomean | Behind on | Warm, geomean | Behind on | Total first, s | Total warm, s | Peak RSS, max MB |\n|---|" + "---:|" * 8)
for e in names:
    if not any((n, e) in best for n, _ in queries):
        print(f"| {e} | 0 of {len(queries)} |" + " |" * 7)
        continue
    both = [n for n, _ in queries if (n, e) in best and (n, names[0]) in best]
    cells = []
    for i in (0, 1):
        x = [best[n, e][i] / best[n, names[0]][i] for n in both]
        cells += [f"{statistics.geometric_mean(x):.2f}x", str(sum(v < 1 for v in x))]
    total = [f"{sum(best[n, e][i] for n in both):.1f}" for i in (0, 1)]
    print(f"| {e} | {sum((n, e) in best for n, _ in queries)} of {len(queries)} | " + " | ".join(cells + total) + f" | {max(x['rss'] for n, _ in queries for x in samples[n, e]):,.0f} |")
