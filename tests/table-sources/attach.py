"""ATTACH of tables in another format over a simulated S3: names, lists, and how many requests they take.

    python3 attach.py path/to/iceblood path/to/s3sim

The format is pkg/listing. s3sim is apps/s3sim.
"""

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

FIELDS = [{"id": 1, "name": "id", "type": "long", "required": True}, {"id": 2, "name": "name", "type": "string", "required": False}]
MANY = 2300


def main():
    binary, sim = (os.path.abspath(p) for p in sys.argv[1:3])
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = dict(os.environ, AWS_ENDPOINT_URL="http://127.0.0.1:%d" % port, AWS_ACCESS_KEY_ID="x", AWS_SECRET_ACCESS_KEY="y", AWS_REGION="us-east-1", NO_PROXY="127.0.0.1", no_proxy="127.0.0.1")
    env.pop("AWS_CA_BUNDLE", None)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def ask(what, post=False):
        return opener.open(urllib.request.Request("http://127.0.0.1:%d/_sim/%s" % (port, what), data=b"" if post else None)).read()

    def run(sql):
        p = subprocess.run([binary, "--no-init", sql], env=env, capture_output=True, text=True)
        lines = [x for x in p.stdout.splitlines() if not x.startswith("time_us=")]
        return lines[1:] if p.returncode == 0 else p.stderr.strip()

    with tempfile.TemporaryDirectory() as root:
        def table(place, name, start):
            d = os.path.join(root, "lake", place)
            os.makedirs(d, exist_ok=True)
            path = os.path.join(d, name + ".parquet")
            subprocess.run([binary, "--no-init", "copy (select %d + i as id, 'n' || i as name from range(10) t(i)) to '%s'" % (start, path)], check=True, capture_output=True)
            with open(os.path.join(d, name + ".json"), "w") as f:
                json.dump({"schema": {"fields": FIELDS}, "files": [{"path": name + ".parquet", "size": os.path.getsize(path)}]}, f)

        table("", "one", 0)
        table("sales", "orders", 1000)
        table("sales/old", "orders", 2000)
        table("a b/c+d", "50%", 3000)
        # More than two pages of a listing.
        with open(os.path.join(root, "lake", "one.json")) as f:
            text = f.read()
        os.makedirs(os.path.join(root, "lake", "many"))
        for i in range(MANY):
            with open(os.path.join(root, "lake", "many", "t%04d.json" % i), "w") as f:
                f.write(text)

        p = subprocess.Popen([sim, "--port", str(port), root], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(100):
                try:
                    ask("stats")
                    break
                except OSError:
                    time.sleep(0.05)
            else:
                sys.exit("s3sim doesn't answer")
            lake = "attach 's3://lake' as lake (type listing); "
            schemas = ["main", "a b", "a b.c+d", "many", "sales", "sales.old"]
            # A statement, its rows, and the most listings and other requests that it may send.
            checks = [
                ("select min(id) from lake.one", ["0"], 0, 2),
                ("select min(id) from lake.main.one", ["0"], 0, 2),
                ("select min(id) from lake.sales.orders", ["1000"], 0, 2),
                ("select min(id) from lake.sales.old.orders", ["2000"], 0, 2),
                ("select min(id) from lake.\"a b\".\"c+d\".\"50%\"", ["3000"], 0, 2),
                ("select a.id, b.id from lake.one a join lake.sales.orders b on a.name = b.name where a.id = 3", ["3,1003"], 0, 6),
                ("use lake.sales; select min(id) from orders", ["1000"], 0, 2),
                ("use lake; show tables", ["one"], 1, 0),
                ("show tables from lake.sales", ["orders"], 1, 0),
                ("select count(*), min(table_name), max(table_name) from information_schema.tables where table_schema = 'many'", ["%d,t0000,t%04d" % (MANY, MANY - 1)], 12, 0),
                ("select schema_name from information_schema.schemata where catalog_name = 'lake' order by schema_name <> 'main', schema_name", schemas, 12, 0),
                ("attach 's3://lake/sales/orders.json' as o (type listing); select max(id) from o", ["1009"], 1, 2),
            ]
            bad = 0
            for sql, rows, lists, reads in checks:
                ask("reset", True)
                got = run((lake if "attach" not in sql else "") + sql)
                s = json.loads(ask("stats"))
                ok = got == rows and s["lists"] <= lists and s["gets"] + s["heads"] <= reads
                bad += not ok
                print("%s  lists %d reads %d  %s%s" % ("ok " if ok else "BAD", s["lists"], s["gets"] + s["heads"], sql, "" if got == rows else "\n     %s" % got))
            for sql, part in [("from lake.nothing", "no table lake.nothing"), ("delete from lake.one", "can only be read"), ("from lake.one at (version => 1)", "the option version")]:
                got = run(lake + sql)
                ok = part in got
                bad += not ok
                print("%s  %s%s" % ("ok " if ok else "BAD", sql, "" if ok else "\n     %s" % got))
            sys.exit(bad > 0)
        finally:
            p.kill()


main()
