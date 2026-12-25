"""Tables, views and namespaces of a REST catalog whose names have capitals, read and changed by names in another case, also within one
transaction. A name that exists as it is written comes first, and one that fits several others finds none.

    name_case.py ICEBLOOD BUCKET     (with AWS_ENDPOINT_URL and keys set, as for the catalog in the README)
"""
import os
import pathlib
import socket
import subprocess
import sys
import time
import urllib.request

ICE, BUCKET = sys.argv[1:3]
HERE = pathlib.Path(__file__).resolve().parent
with socket.socket() as s:
    s.bind(("127.0.0.1", 0))
    PORT = s.getsockname()[1]
URI = f"http://127.0.0.1:{PORT}"


def run(sql):
    p = subprocess.run([ICE, "--no-init", "--namespace", "default", sql], capture_output=True, text=True, env={**os.environ, "ICEBERG_CATALOG_URI": URI})
    return p.returncode, p.stdout, p.stderr


def must(sql):
    code, out, err = run(sql)
    assert code == 0, (sql, err)
    return [line for line in out.splitlines()[1:] if not line.startswith("time_us")]


server = subprocess.Popen([sys.executable, HERE / "rest_catalog.py", str(PORT), os.environ["AWS_ENDPOINT_URL"], BUCKET])
try:
    for _ in range(600):
        assert server.poll() is None
        try:
            urllib.request.urlopen(f"{URI}/v1/config").read()
            break
        except OSError:
            time.sleep(0.1)
    must('create table "MyTable" (i int)')
    must("insert into mytable values (1), (2)")
    assert must('select i from "MYTABLE" order by i') == ["1", "2"]
    must("update mytable set i = i + 10 where i = (select max(i) from MyTable)")
    must("delete from mytable where i = 1")
    assert must('from "MyTable"') == ["12"]
    must("alter table mytable add column j int")
    assert must("select i, j from default.mytable") == ["12,NULL"]
    assert must('begin; insert into mytable values (13, 1); update "MyTable" set j = 2 where i = 13; commit; select i, j from mytable order by i')[-2:] == ["12,NULL", "13,2"]
    must('create view "MyView" as select i from mytable')
    assert must("select count(*) from myview") == ["2"]
    must('create schema "Sales"')
    must('create table "Sales"."Orders" (k int)')
    must("insert into sales.orders values (7)")
    assert must("from sales.orders") == ["7"]
    # As it is written, a name means what it says.
    must("create table mytable (other int)")
    assert must("from mytable") == [] and must('select i from "MyTable" order by i') == ["12", "13"]
    code, _, err = run('from "MYTABLE"')
    assert code != 0 and "no table" in err, err
    must("drop table mytable")
    must("drop table mytable")
    assert must("drop table if exists mytable") == []
    code, _, err = run('from "MyTable"')
    assert code != 0, "still there"
    must("drop view myview")
    print("ok")
finally:
    server.kill()
