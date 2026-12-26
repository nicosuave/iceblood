"""Random results that are sent while their query runs, against DuckDB.

    streamed_random.py ICEBLOOD SEED [QUERIES]

Columns of many types with nulls, lists and structs, through filters, expressions, joins, UNION ALL and unnest, by several clients at once, each in one to
four streams, plain, LZ4 or Zstd, some with a server of little memory. Every row must arrive once.
streaming.py checks slow readers, cancelling and killed engines.
"""

import http.client
import os
import random
import socket
import subprocess
import sys
import tempfile
import threading
import time

import duckdb
import pyarrow as pa

BINARY, SEED = os.path.abspath(sys.argv[1]), int(sys.argv[2])
QUERIES = int(sys.argv[3]) if len(sys.argv) > 3 else 40
R = random.Random(SEED)
D = duckdb.connect()
D.execute("SET TimeZone = 'UTC'")
COLUMNS = {
    "id": "i::BIGINT",
    "n": "nullif((hash(i) % 1000)::INTEGER, 7)",
    "w": "(hash(i) % 9007199254740993)::BIGINT * CASE WHEN i % 2 = 0 THEN 1 ELSE -1 END",
    "u": "(hash(i) % 251)::UTINYINT",
    "s": "CASE WHEN i % 11 = 0 THEN NULL ELSE 's' || (hash(i) % 5000) END",
    "t": "repeat('é', (i % 9)::INTEGER) || i",
    "d": "DATE '2000-01-01' + (i % 9999)::INTEGER",
    "z": "TIMESTAMP '1999-12-31 23:59:59.999999' + to_microseconds(i * 1234567)",
    "c": "((i * 7919) % 1000003 / 100)::DECIMAL(12, 2)",
    "h": "(i * 1000003)::DECIMAL(30, 3)",
    "f": "CASE WHEN i % 13 = 0 THEN NULL ELSE (i % 1000) / 8.0 END",
    "b": "i % 3 = 0",
    "l": "CASE WHEN i % 10 = 0 THEN NULL ELSE [x for x in [i % 7, NULL, i % 3] if x IS NULL OR x > 0] END",
    "r": "{'p': i % 100, 'q': CASE WHEN i % 4 = 0 THEN NULL ELSE 'q' || (i % 50) END}",
    "e": "encode('x' || (i % 77))",
}
MADE = ["n + 1", "id % 97", "upper(s)", "s || '-' || n", "l[1]", "r.q", "len(l)", "n > 500", "coalesce(s, 'none')", "d + 1", "CASE WHEN b THEN n END", "[n, u]", "{'a': n, 'b': s}", "f * 2", "substr(t, 3)", "c", "n::SMALLINT", "year(d)", "NULL", "'fixed'", "n % 7 = 0 AND b"]
FILTERS = ["", "", "", "n < 500", "s LIKE 's1%'", "b", "id % 1000 = 3", "n IS NULL", "f > 100 OR u = 3", "s IN ('s1', 's2', 's3')", "l IS NOT NULL AND n > 10", "false", "id > 100000"]


def one(*xs):
    return R.choice(xs)


def picked(p=""):
    items = R.sample(list(COLUMNS), R.randint(1, 6)) + (R.sample(MADE, R.randint(0, 3)) if not p else [])
    return ", ".join(f"{p}{x} AS c{i}" for i, x in enumerate(items))


def where(p=""):
    f = R.choice(FILTERS)
    return f" WHERE {f}" if f else ""


def query(files):
    a, b = R.choice(files), R.choice(files)
    k = R.randrange(9)
    if k < 4:
        return f"SELECT {picked()} FROM {a}{where()}"
    if k == 4:
        return f"SELECT {picked('a.')}, b.s AS other FROM {a} a {one('', 'LEFT ')}JOIN (SELECT * FROM {b}{where()}) b ON a.id = b.id"
    if k == 5:
        p = picked()
        return f"SELECT {p} FROM {a}{where()} UNION ALL SELECT {p} FROM {b}{where()}"
    if k == 6:
        return f"SELECT id, unnest(l) AS x, s FROM {a}{where()}"
    if k == 7:
        return f"SELECT {picked()} FROM {a} WHERE {one('id', 'n')} IN (SELECT {one('id', 'n')} FROM {b} WHERE n < {R.randrange(300)})"
    return f"SELECT s, count(*) AS n, max(t) AS t, min(d) AS d FROM {a}{where()} GROUP BY s"


def ask(method, path, body=None, headers={}):
    c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=100)
    c.request(method, path, body, headers)
    r = c.getresponse()
    if r.status != 200:
        raise RuntimeError(f"{r.status} {r.read()[:300]}")
    return r


def fetch(sql, streams, codec):
    first = ask("POST", "/v1/query", sql, {"Iceblood-Max-Streams": str(streams), "Accept": f'application/vnd.apache.arrow.stream; codecs="{codec}"'})
    parts, faults = [None] * int(first.headers["Iceblood-Streams"] or 1), []

    def take(k):
        try:
            r = first if k == 0 else ask("GET", f"/v1/query/{first.headers['Iceblood-Query-Id']}/{k}")
            parts[k] = pa.ipc.open_stream(r).read_all()
        except Exception as e:
            faults.append(repr(e))

    threads = [threading.Thread(target=take, args=(k,)) for k in range(len(parts))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    if faults:
        raise RuntimeError(faults[0])
    return pa.concat_tables(parts), first.headers["Iceblood-Rows"] is None


bad = live = refused = checked = 0
lock = threading.Lock()


def check(sql, streams, codec):
    global bad, live, refused, checked
    with lock:
        cursor = D.cursor()
    try:
        cursor.execute(f"CREATE TEMP TABLE want AS {sql}")
    except duckdb.Error as e:
        cursor = None
        fault = str(e)[:150]
    try:
        got, running = fetch(sql, streams, codec)
    except (RuntimeError, OSError, http.client.HTTPException) as e:
        with lock:
            if cursor:
                bad += 1
                print("BAD", streams, codec, sql, "\n ", e, flush=True)
            else:
                refused += 1
        return
    with lock:
        live += running
        checked += 1
    if not cursor:
        with lock:
            print("only DuckDB refuses", sql, fault)
        return
    rows, columns = cursor.execute("SELECT count(*) FROM want").fetchone()[0], len(cursor.execute("DESCRIBE want").fetchall())
    cursor.register("got", got)
    spelled = ", ".join(f'"{c}"::VARCHAR' for c in got.column_names)
    only = [cursor.execute(f"SELECT count(*), any_value(q::VARCHAR) FROM ((SELECT {spelled} FROM {x}) EXCEPT ALL (SELECT {spelled} FROM {y})) q").fetchone() for x, y in (("want", "got"), ("got", "want"))]
    if only[0][0] or only[1][0] or columns != got.num_columns:
        with lock:
            bad += 1
            print("BAD", streams, codec, "sent while running" if running else "", sql, "\n  only DuckDB", only[0], "of", rows, "\n  only ours  ", only[1], "of", got.num_rows, flush=True)


with tempfile.TemporaryDirectory() as folder:
    os.mkdir(f"{folder}/w")
    files = []
    for i, rows in enumerate((one(300, 5000), one(800_000, 1_500_000), 300_000)):
        D.execute(f"COPY (SELECT {', '.join(f'{e} AS {c}' for c, e in COLUMNS.items())} FROM range({rows}) t(i)) TO '{folder}/f{i}.parquet' (ROW_GROUP_SIZE {one(5000, 30_000, 122_880)})")
        files.append(f"'{folder}/f{i}.parquet'")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        PORT = s.getsockname()[1]
    options = one([], ["--memory", "64"], ["--workers", "2"])
    server = subprocess.Popen([BINARY, "serve", "--allow-paths", "--listen", f"127.0.0.1:{PORT}", "--folder", f"{folder}/w", *options], stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", PORT), 1).close()
                break
            except OSError:
                time.sleep(0.1)
        todo = [(query(files), R.randint(1, 4), one("", "lz4", "zstd")) for _ in range(QUERIES)]

        def client():
            while True:
                with lock:
                    if not todo:
                        return
                    q = todo.pop()
                check(*q)

        clients = [threading.Thread(target=client) for _ in range(3)]
        for t in clients:
            t.start()
        for t in clients:
            t.join()
    finally:
        server.terminate()
        server.wait()
print(f"{SEED}: {QUERIES} queries, {live} sent while running, {refused} refused by both, {bad} bad, server {' '.join(options)}")
sys.exit(bad > 0 or checked + refused + bad < QUERIES)
