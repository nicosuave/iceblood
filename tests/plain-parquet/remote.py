"""The same comparison over a simulated S3, with the requests and bytes that each engine needed.

    python3 remote.py path/to/iceblood path/to/s3sim path/to/httpfs.duckdb_extension [part of a query]

s3sim is apps/s3sim. The extension is in the PyPI package duckdb-core-ext-httpfs of DuckDB's version. Every
query starts a new process or connection, so nothing is in memory.
"""

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

import duckdb

import compare
import data

QUERIES = [q for q in compare.QUERIES if "/none" not in q] + [
    "select sum(l) from '{r}/big/one.parquet'",
    "select count(*) from '{r}/big/one.parquet'",
    "select count(*) from '{r}/big/one.parquet' where a between 1000 and 2000",
    "select sum(l), max(s) from '{r}/big/one.parquet' where a = 123456",
    "select count(*) from '{r}/big/parts/**/*.parquet'",
    "select sum(l) from '{r}/big/parts/**/*.parquet' where p = 7",
    "select sum(l) from '{r}/big/parts/p=*/*.parquet' where p in (7, 90)",
    "select sum(l) from '{r}/big/parts/p=11/*.parquet'",
    "select p, sum(l) from '{r}/big/parts/**/*.parquet' group by p",
    "select sum(l) from '{h}/big/one.parquet'",
    "select * from '{h}/many/a/1.parquet'",
    "select * from read_parquet(['{h}/many/a/1.parquet', '{h}/many/a/2.parquet'])",
]


# Queries that DuckDB answers differently over S3 than on disk. iceblood answers as on disk.
KNOWN = {
    "/?.parquet": "httpfs takes what follows a question mark for settings",
    "read_parquet('{r}/many')": "httpfs doesn't look into a directory",
    "/words/": "httpfs leaves out files with a percent sign in their names",
}


def make_big(root):
    con = duckdb.connect()
    os.makedirs(os.path.join(root, "big"))
    con.execute("create table b as select i as a, (i * 7919) % 1000003 as l, 'text ' || (i % 5000) as s, random() as r, i % 100 as p from range(2000000) t(i)")
    con.execute("copy (select a, l, s, r from b) to '%s/big/one.parquet'" % root)
    con.execute("copy b to '%s/big/parts' (format parquet, partition_by (p))" % root)


def requests(s):
    return s["gets"] + s["heads"] + s["lists"]


class Sim:
    def __init__(self, binary, root):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.p = subprocess.Popen([binary, "--port", str(self.port), "--latency-us", "15000", root], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(100):
            try:
                self.ask("stats")
                return
            except OSError:
                time.sleep(0.05)
        raise SystemExit("s3sim doesn't answer")

    def ask(self, what, post=False):
        url = "http://127.0.0.1:%d/_sim/%s" % (self.port, what)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        return opener.open(urllib.request.Request(url, data=b"" if post else None)).read()

    def count(self, run):
        self.ask("reset", True)
        t = time.time()
        out = run()
        took = time.time() - t
        s = json.loads(self.ask("stats"))
        return out, took, s


def main():
    binary, sim_binary, ext = (os.path.abspath(p) for p in sys.argv[1:4])
    only = sys.argv[4] if len(sys.argv) > 4 else ""
    with tempfile.TemporaryDirectory() as tmp:
        root = os.path.join(tmp, "bucket")
        data.make(root)
        make_big(root)
        sim = Sim(sim_binary, tmp)
        os.environ.update(AWS_ENDPOINT_URL="http://127.0.0.1:%d" % sim.port, AWS_ACCESS_KEY_ID="x", AWS_SECRET_ACCESS_KEY="y", AWS_REGION="us-east-1", NO_PROXY="127.0.0.1", no_proxy="127.0.0.1")
        os.environ.pop("AWS_CA_BUNDLE", None)
        bad = 0
        total = {"DuckDB": [0, 0, 0.0], "iceblood": [0, 0, 0.0]}
        try:
            for q in QUERIES:
                if only not in q:
                    continue
                text = q.format(r="s3://bucket", h="http://127.0.0.1:%d/bucket" % sim.port)

                def duck():
                    con = duckdb.connect()
                    con.execute("load '%s'" % ext)
                    con.execute("set timezone = 'UTC'; set s3_endpoint = '127.0.0.1:%d'; set s3_use_ssl = false; set s3_url_style = 'path'; set s3_access_key_id = 'x'; set s3_secret_access_key = 'y'; set s3_region = 'us-east-1'" % sim.port)
                    return compare.duck(con, text)

                x, tx, sx = sim.count(duck)
                y, ty, sy = sim.count(lambda: compare.ours(binary, text))
                why = compare.differs(q, x, y)
                known = [k for part, k in KNOWN.items() if part in q]
                if why and known:
                    print("known: %s: %s" % (q, known[0]))
                elif why:
                    bad += 1
                    print("DIFFERS %s\n    %s" % (q, why))
                for name, s, t in (("DuckDB", sx, tx), ("iceblood", sy, ty)):
                    total[name][0] += requests(s)
                    total[name][1] += s["bytes"]
                    total[name][2] += t
                if "big" in q or only:
                    print("%s\n    DuckDB %d requests, %.2f MB, %.0f ms; iceblood %d requests, %.2f MB, %.0f ms" % (q, requests(sx), sx["bytes"] / 1e6, tx * 1e3, requests(sy), sy["bytes"] / 1e6, ty * 1e3))
        finally:
            sim.p.terminate()
        for name, (n, b, t) in total.items():
            print("%s in all: %d requests, %.2f MB, %.1f s" % (name, n, b / 1e6, t))
        print("%d differ" % bad)
    sys.exit(bad > 0)


if __name__ == "__main__":
    main()
