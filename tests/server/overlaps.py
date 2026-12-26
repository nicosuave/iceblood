"""Changes of two clients that overlap in a fixed order, where the later commit has to see what the earlier one did.

    overlaps.py ICEBLOOD

One client changes a table in a transaction, another alters it, and the first commits: rows that break a new constraint, or lack the default of a new
column, may not get in. Through the catalog of rest_catalog.py. Then in a folder, where two tables can't change together, triggers of several clients
write to one table: whoever is told that nothing was changed has changed nothing. Needs pyiceberg and pyarrow.
"""

import http.client
import json
import os
import pathlib
import socket
import subprocess
import sys
import tempfile
import threading
import time

import pyarrow as pa

ICE, HERE = os.path.abspath(sys.argv[1]), pathlib.Path(__file__).resolve().parent
ENV = {k: v for k, v in os.environ.items() if not k.startswith("ICEBERG_") and "proxy" not in k.lower()}
# The table, what a transaction does with it, what another client does before its COMMIT, how that ends, and the table then.
ONE = "create table t as select 7::integer id, 7::integer v"
CASES = [
    ("create table t (id integer, v integer)", "insert into t values (1, -5)", "alter table t add constraint c check (v > 0)", "40001", []),
    (ONE, "insert into t values (1, -5)", "alter table t add constraint c check (v > 0)", "40001", [(7, 7)]),
    (ONE, "insert into t values (1, 5)", "alter table t add constraint c check (v > 0)", "40001", [(7, 7)]),
    (ONE, "update t set v = -1", "alter table t add constraint c check (v > 0)", "40001", [(7, 7)]),
    (ONE, "insert into t values (1, 1), (1, 2)", "alter table t add constraint c unique (id)", "40001", [(7, 7)]),
    (ONE, "insert into t values (1, 1), (1, 2)", "create unique index c on t (id)", "40001", [(7, 7)]),
    (ONE, "insert into t values (1, 1), (1, 2)", "alter table t add primary key (id)", "40001", [(7, 7)]),
    (ONE, "delete from t where id = 7", "alter table t add constraint c check (v > 0)", "ok", []),
    (ONE, "insert into t (id, v) values (8, 8)", "alter table t add column x integer default 5", "40001", [(7, 7, 5)]),
    (ONE, "insert into t (id, v) values (8, 8)", "alter table t add column x integer", "ok", [(7, 7, None), (8, 8, None)]),
    ("create table t (id integer, v integer)", "alter table t add column x integer default 5", "insert into t values (8, 8)", "40001", [(8, 8)]),
    ("create table t as select 7::integer id, 7::integer v where false", "alter table t add column x integer default 5", "insert into t values (8, 8)", "40001", [(8, 8)]),
    ("create table t as select 7::integer id, 7::integer v where false", "alter table t alter column v type varchar", "insert into t values (8, 8)", "40001", [(8, 8)]),
    ("create table t (id integer, v integer) with ('format-version' = '3')", "insert into t (id, v) values (8, 8)", "alter table t add column x integer default 5", "ok", [(8, 8, 5)]),
]
bad = []


def free():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Server:
    """`iceblood serve` with these options."""
    def __init__(self, folder, *options, **env):
        self.port = free()
        self.process = subprocess.Popen([ICE, "serve", "--listen", f"127.0.0.1:{self.port}", "--no-init", "--temp", folder, "--allow-writes", "--transactions", "8", *options], env=ENV | env, stderr=subprocess.DEVNULL)
        for _ in range(100):
            try: self.ask("GET", "/v1/server")
            except OSError: time.sleep(.1)
            else: return
        sys.exit("the server doesn't start")

    def ask(self, method, path, body="", turn=None):
        """The rows, or the JSON of anything else, and "ok" or an SQLSTATE."""
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        c.request(method, path, body, {"Iceblood-Transaction": turn} if turn else {})
        r = c.getresponse()
        data = r.read()
        c.close()
        if r.status != 200: return None, json.loads(data)["error"]["sqlstate"]
        if not data[:1] == b"\xff": return json.loads(data), "ok"
        return sorted(zip(*[x.to_pylist() for x in pa.ipc.open_stream(data).read_all().columns]), key=repr), "ok"

    def run(self, sql, turn=None): return self.ask("POST", "/v1/query", sql, turn)

    def need(self, sql, turn=None):
        rows, how = self.run(sql, turn)
        if how != "ok": sys.exit(f"{sql}: {how}")
        return rows


def in_catalog(folder):
    port = free()
    catalog = subprocess.Popen([sys.executable, HERE.parent / "writes/rest_catalog.py", str(port), folder, "lake"], env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    server = None
    try:
        for _ in range(200):
            try: socket.create_connection(("127.0.0.1", port), 1).close()
            except OSError: time.sleep(.1)
            else: break
        server = Server(folder, "--namespace", "default", ICEBERG_CATALOG_URI=f"http://127.0.0.1:{port}")
        for made, first, alter, ends, right in CASES:
            server.run("drop table t")
            server.need(made)
            turn = server.ask("POST", "/v1/transaction")[0]["id"]
            server.need(first, turn)
            server.need(alter)
            how = server.ask("POST", "/v1/transaction/commit", turn=turn)[1]
            rows = server.need("from t")
            if (how, rows) != (ends, right): bad.append(f"{made}; begin; {first}; [another client: {alter}]; commit\n  {how} {rows}, right is {ends} {right}")
    finally:
        if server: server.process.terminate()
        catalog.terminate()


def in_folder(folder):
    server = Server(folder, "--folder", folder + "/lake")
    try:
        for x in ["create table t (id integer)", "create table c as select 0::integer n", "create trigger x after insert on t for each statement update c set n = n + 1"]: server.need(x)
        told = {}

        def client(k):
            for i in range(k, k + 15): told[i] = server.run(f"insert into t values ({i})")[1]
        crew = [threading.Thread(target=client, args=(k * 100,)) for k in range(4)]
        for t in crew: t.start()
        for t in crew: t.join()
        there, count = [i for i, in server.need("from t")], server.need("from c")[0][0]
        fine = [i for i, how in told.items() if how == "ok"]
        # 08007 says that it may be there, 40001 that it isn't.
        if len(set(there)) < len(there) or not set(fine) <= set(there) or any(told[i] not in ("ok", "08007") for i in there): bad.append(f"rows {sorted(there)}, answers {told}")
        if count != len(fine): bad.append(f"the trigger counted {count} of {len(fine)} statements")
        print(f"triggers in a folder: {len(fine)} of {len(told)} statements went through")
    finally: server.process.terminate()


with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
    os.mkdir(b + "/lake")
    in_catalog(a)
    in_folder(b)
for x in bad: print("WRONG", x)
print(f"{len(CASES)} overlaps, {len(bad)} wrong")
sys.exit(bool(bad))
