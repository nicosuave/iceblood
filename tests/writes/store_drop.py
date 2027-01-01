"""DROP TABLE and DROP VIEW in an S3 store without a catalog: everything of theirs goes, and what is beside them
stays, also where its name begins the same.

    store_drop.py ICEBLOOD BUCKET     (with AWS_ENDPOINT_URL and keys set, as for the catalog in the README)
"""
import os
import re
import subprocess
import sys
import urllib.request

ICE, BUCKET = sys.argv[1:3]
ROOT = f"s3://{BUCKET}/drop"


def run(sql):
    p = subprocess.run([ICE, "--folder", ROOT, sql], capture_output=True, text=True)
    return p.returncode, p.stdout, p.stderr.strip()


def keys(prefix):
    with urllib.request.urlopen(f"{os.environ['AWS_ENDPOINT_URL']}/{BUCKET}?list-type=2&prefix=drop/{prefix}") as r:
        return re.findall("<Key>(.*?)</Key>", r.read().decode())


def must(sql):
    code, out, err = run(sql)
    assert code == 0, (sql, err)
    return out


for name in ("t", "t2", "s.t"):
    must(f"create table {name} (a int, b varchar) partitioned by (a)")
    must(f"insert into {name} values (1, 'x'), (2, 'y'), (3, 'z')")
must("create view v as select a from t2")
assert keys("t/data") and keys("t/metadata") and keys("v/")
must("drop table t")
assert keys("t/") == [], keys("t/")
assert run("select * from t")[0] != 0
assert run("drop table t")[0] != 0
must("drop table if exists t")
assert "3" in must("select count(*) from t2") and "3" in must("select count(*) from s.t")
must("drop view v")
assert keys("v/") == []
must("create table t (z int)")
assert "0" in must("select count(*) from t")
# Table t and schema t are the same directory.
must("create view v as select a from t2")
for name in ("t.b", "v.b"):
    must(f"create table {name} as select 7 as i")
for what in ("table t", "view v"):
    code, _, err = run(f"drop {what}")
    assert code != 0 and "which is also a schema with b in it" in err, (what, err)
    assert must(f"select count(*) from {what.split()[1]}")
for name in ("t.b", "v.b"):
    assert "7" in must(f"select * from {name}")
    must(f"drop table {name}")
must("drop view v")
for name in ("t", "t2", "s.t"):
    must(f"drop table {name}")
assert keys("") == [], keys("")
print("dropped tables and views are gone, and nothing else is")
