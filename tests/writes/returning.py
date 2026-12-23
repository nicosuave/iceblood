"""INSERT, UPDATE, DELETE and MERGE with RETURNING and with queries named before them, in iceblood and in
DuckDB: both must return the same rows, or both refuse, in tables of versions 2 and 3.

    returning.py ICEBLOOD
"""
import csv
import io
import subprocess
import sys
import tempfile

import duckdb

ICE = sys.argv[1]
TABLES = ["create table t (id bigint, g int, s varchar, d decimal(9,2), l int[])", "create table u (id bigint, s varchar)"]
STATEMENTS = [
    "insert into t values (1,1,'a',1.5,[1,2]),(2,1,'b',2.5,null),(3,2,null,3,[3]) returning *",
    "insert into t (id,s) values (4,'x'),(5,'y') returning id, upper(s) as up, g, t.id*2 as twice",
    "insert into t select id+10,g,s,d,l from t order by id returning id, g+1 as more",
    "insert into t select * from t where false returning id",
    "insert into u values (1,'one'),(2,'two'),(99,'new'),(98,'newer') returning s, id",
    "with q as (select 50 as i) insert into t (id) select i from q returning id",
    "with q as (select 50 as i) insert into t (id) select i+1 from q",
    "update t set g=g*10, s='u' where id<3 returning id,g,s",
    "update t set g=7 where id=1000 returning *",
    "update t set s=u.s from u where u.id=t.id returning t.*",
    "with q as (select 11 as i) update t set g=77 from q where t.id=q.i returning id,g",
    "delete from t where id=4 returning *, id+1 as nx",
    "with q as (select 12 i) delete from t using q where t.id=q.i returning t.id",
    "merge into t using u on t.id=u.id when matched and u.id=1 then delete when matched then update set s=u.s||'!' when not matched then insert (id,s) values (u.id,u.s) returning merge_action, *",
    "merge into t using u on t.id=u.id when matched then do nothing returning id",
    "with v as (select 98 id) merge into t using v on t.id=v.id when matched then update set g=5 returning merge_action, id, g",
    "delete from t where id>90 returning count(*)",
    "update t set g=1 returning (select 1)",
    "insert into t (id) values (7) returning nope",
    "insert into t (id) values (7) returning row_number() over ()",
    "insert into t (id) values (7) returning unnest(l)",
    "select 1 returning",
    "insert into t default values returning *",
    "delete from t returning id",
    "delete from t returning id",
    "select count(*) as n from t",
]


def ours(home, sql):
    p = subprocess.run([ICE, "--warehouse", home, sql], capture_output=True, text=True)
    if p.returncode:
        return "refused: " + p.stderr.strip()
    lines = [x for x in csv.reader(io.StringIO(p.stdout)) if not x or not x[0].startswith("time_us")]
    return lines[0], sorted(lines[1:])


def theirs(db, sql):
    try:
        c = db.execute(sql)
    except duckdb.Error as e:
        return "refused: " + str(e).split("\n")[0]
    return [d[0] for d in c.description], sorted(["NULL" if v is None else str(v) for v in r] for r in c.fetchall())


wrong = 0
for version in (2, 3):
    home, db = tempfile.mkdtemp(prefix="iceblood-returning-"), duckdb.connect()
    for sql in TABLES:
        db.execute(sql)
        ours(home, f"{sql} with ('format-version' = '{version}')")
    for sql in STATEMENTS:
        a, b = ours(home, sql), theirs(db, sql)
        if a != b and not (isinstance(a, str) and isinstance(b, str)):
            wrong += 1
            print(f"version {version}: {sql}\n  iceblood {a}\n  DuckDB   {b}")
    print(f"version {version}: {len(STATEMENTS)} statements")
sys.exit(1 if wrong else 0)
