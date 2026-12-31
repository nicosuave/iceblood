"""Changes of two clients that overlap in a fixed order, where the later commit has to see what the earlier one did.

    overlaps.py ICEBLOOD

One client changes a table in a transaction, another alters it, and the first commits: rows that break a new constraint, or lack the default of a new
column, may not get in. Through the catalog of rest_catalog.py. Then in a folder, where two tables can't change together, triggers of several clients
write to one table: whoever is told that nothing was changed has changed nothing. And a table that is replaced between two looks that one statement of a
transaction takes at it ends that statement at once, but not an expiry that has made its commit. Needs pyiceberg and pyarrow.
"""

import http.client
import http.server
import json
import os
import pathlib
import re
import select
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


class Server:
    """`iceblood serve` with these options."""
    def __init__(self, folder, *options, **env):
        said = tempfile.TemporaryFile("w+")
        self.process = subprocess.Popen([ICE, "serve", "--listen", "127.0.0.1:0", "--no-init", "--temp", folder, "--allow-writes", "--transactions", "8", *options], env=ENV | env, stderr=said)
        for _ in range(600):
            said.seek(0)
            told = said.read()
            if at := re.search(r"listening on http://127\.0\.0\.1:(\d+)\n", told):
                self.port = int(at[1])
                return
            if self.process.poll() is not None: break
            time.sleep(.1)
        self.process.kill()
        sys.exit(f"the server doesn't start, exit code {self.process.wait()}: {told}")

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


def catalog_on(folder):
    """The process of a catalog, and its port."""
    catalog = subprocess.Popen([sys.executable, HERE.parent / "writes/rest_catalog.py", "0", folder, "lake"], env=ENV, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    port = int(catalog.stdout.readline().rsplit(":", 1)[1])
    threading.Thread(target=catalog.stdout.read, daemon=True).start()
    return catalog, port


def in_catalog(folder):
    catalog, port = catalog_on(folder)
    server = None
    try:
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


class Between(http.server.BaseHTTPRequestHandler):
    """Hands requests on to the catalog at `port`. Before the load of table t with number `at`, counted from when `do` was set, it calls that. `done` is
    set after that, and `late` says that the client no longer waited: a load that takes over 200 ms is sent once more, and that one may have been
    answered before."""
    protocol_version, port, at, do, seen, late, lock, done = "HTTP/1.1", 0, 0, None, 0, False, threading.Lock(), threading.Event()

    def hand_on(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        do = None
        with Between.lock:
            if Between.do and self.command == "GET" and self.path.split("?")[0].endswith("/tables/t"):
                Between.seen += 1
                if Between.seen == Between.at: do, Between.do = Between.do, None
        if do:
            do()
            # Readable without a request means closed.
            Between.late = bool(select.select([self.connection], [], [], 0)[0])
            Between.done.set()
        c = http.client.HTTPConnection("127.0.0.1", Between.port, timeout=60)
        c.request(self.command, self.path, body, {k: v for k, v in self.headers.items() if k.lower() not in ("host", "content-length", "connection")})
        r = c.getresponse()
        data = r.read()
        c.close()
        self.send_response(r.status)
        self.send_header("Content-Type", r.getheader("Content-Type") or "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if self.command != "HEAD": self.wfile.write(data)
    do_GET = do_POST = do_DELETE = do_HEAD = hand_on

    def log_message(self, *_): pass


def replaced(folder):
    """A transaction that has read t deletes from it or updates it, while another client replaces t before the statement's look number `at`."""
    catalog, Between.port = catalog_on(folder)
    server = None
    between = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Between)
    port = between.server_address[1]
    threading.Thread(target=between.serve_forever, daemon=True).start()
    try:
        server = Server(folder, "--namespace", "default", ICEBERG_CATALOG_URI=f"http://127.0.0.1:{port}")
        server.need("create table l (id integer)")
        for change in ("delete from t where id = 7", "update t set v = 8 where id = 7"):
            for trigger in (False, True):
                for at in (1, 2):
                    server.need("create or replace table t as select 7::integer id, 7::integer v")
                    if trigger: server.need(f"create trigger x after {change[:6]} on t referencing old table as z for each statement insert into l select id from z")
                    turn = server.ask("POST", "/v1/transaction")[0]["id"]
                    server.need("from t", turn)
                    Between.done.clear()
                    Between.seen, Between.late, Between.at, Between.do = 0, False, at, lambda: server.need("create or replace table t as select 7::integer id, 9::bigint v")
                    try: how = server.run(change, turn)[1]
                    except TimeoutError: how = "no answer within 60 s"
                    met, Between.do = Between.do is None, None
                    if met: Between.done.wait(60)
                    server.ask("POST", "/v1/transaction/rollback", turn=turn)
                    # A statement that looks only once isn't disturbed at the second look.
                    if how not in (["40001"] + ["ok"] * Between.late if met else ["ok"]): bad.append(f"begin; from t; {change} [t replaced at look {at}, trigger: {trigger}]\n  {how}")
                    print(f"{change}, t replaced at look {at}{' of one with a trigger' if trigger else ''}: {how}")
        # The look after the commit of an expiry, for the files that nothing needs any more.
        for then, right in (["drop table t", "create table t as select 9::integer id"], [(9,)]), (["drop table t"], None):
            server.run("drop table t")
            server.need("create table t as select 7::integer id")
            server.need("insert into t values (8)")
            Between.done.clear()
            Between.seen, Between.late, Between.at, Between.do = 0, False, 2, lambda: [server.need(x) for x in then]
            rows, how = server.run("call system.expire_snapshots(table => 't', older_than => timestamp '2100-01-01', retain_last => 1)")
            met, Between.do = Between.do is None, None
            if not met or how != "ok" or server.run("from t")[0] != right: bad.append(f"expire_snapshots [{'; '.join(then)}, after its commit: {met}]\n  {how} {rows}")
            print(f"expire_snapshots, {'; '.join(then)} after its commit: {how} {rows}")
    finally:
        if server: server.process.terminate()
        between.shutdown()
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


with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b, tempfile.TemporaryDirectory() as c:
    os.mkdir(b + "/lake")
    in_catalog(a)
    replaced(c)
    in_folder(b)
for x in bad: print("WRONG", x)
print(f"{len(CASES) + 10} overlaps, {len(bad)} wrong")
sys.exit(bool(bad))
