"""Joins, subqueries, set operations and windows over an attached server's table of every type and a local table.

    python3 tests/attach-server/shapes.py ICEBLOOD

Each query runs with all tables local, with the big tables on a server, on one whose init file sets another time zone, NULL order,
sort order and division, and on the first inside a transaction. The answers must be the same. Takes about a minute.
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from run import run_cli, run_cli_stdin, start_server, stop_server

tmp=tempfile.mkdtemp(); rw=tmp+'/r'; lw=tmp+'/l'; aw=tmp+'/a'
for d in (rw,lw,aw): os.makedirs(d)
R="""CREATE TABLE rt (id BIGINT, i32 INTEGER, i8 TINYINT, u8 UTINYINT, u64 UBIGINT, h HUGEINT, f FLOAT, d DOUBLE, dec DECIMAL(18,3), big DECIMAL(38,6), s VARCHAR, dt DATE, tm TIME, ts TIMESTAMP, tz TIMESTAMPTZ, tns TIMESTAMP_NS, b BOOLEAN, bl BLOB, u UUID, iv INTERVAL, li INTEGER[], st STRUCT(a INTEGER, b VARCHAR), m MAP(VARCHAR, INTEGER), j JSON, ttz TIMETZ, bits BIT);
INSERT INTO rt SELECT i, i*3-50, (i%200-100)::TINYINT, (i%250)::UTINYINT, 18446744073709551000::UBIGINT+(i%500)::UBIGINT, i::HUGEINT*100000000000000000000, i/7::FLOAT, CASE WHEN i%50=0 THEN 'nan'::DOUBLE WHEN i%51=0 THEN 'inf'::DOUBLE ELSE i/3.0 END, i/8.0, i*1000000000.5, CASE WHEN i%9=0 THEN NULL WHEN i%10=0 THEN '' ELSE 'O''x"é'||i%40 END, DATE '2020-01-01'+(i%400)::INTEGER, TIME '00:00:00'+ INTERVAL (i*61) SECOND, TIMESTAMP '1969-12-31 23:00:00'+ INTERVAL (i*3601) SECOND, TIMESTAMPTZ '2024-03-31 00:30:00+00'+ INTERVAL (i*600) SECOND, '2024-01-01 00:00:00.123456789'::TIMESTAMP_NS, i%3=0, ('\\x0'||(i%10)||'A')::BLOB, ('00000000-0000-0000-0000-0000000000'||lpad((i%100)::VARCHAR,2,'0'))::UUID, INTERVAL (i) DAY, [i,NULL,i*2], {'a':i,'b':'q'||i}, MAP{'k'||i%5: i}, '{"a":'||i||'}', '10:00:00+02'::TIMETZ, '101'::BIT FROM range(1000) t(i);
CREATE TABLE r2 AS SELECT i AS id, i%10 AS g, 'n'||i%7 AS n FROM range(300) t(i); CREATE VIEW rv AS SELECT id, g*2 AS gg, random() AS rnd FROM r2; CREATE TABLE r0 (id BIGINT, x VARCHAR);"""
L="CREATE TABLE lt AS SELECT i AS id, i%13 AS k, CASE WHEN i%4=0 THEN NULL ELSE i%60 END AS nk, 'O''x\"é'||i%40 AS s, i/3.0 AS d, DATE '2020-01-01'+(i%30)::INTEGER AS dt FROM range(100) t(i);"
for w,t in ((rw,R),(aw,R+L),(lw,L)):
    r=run_cli_stdin(t,['--folder',w]); assert r.returncode==0,(r.stderr,r.stdout)
srv=start_server(['--no-init','--allow-writes','--folder',rw]); U=f"http://127.0.0.1:{srv['port']}"
ini=tmp+'/odd.sql'; open(ini,'w').write("SET TimeZone='Asia/Kolkata'; SET default_null_order='nulls_first'; SET default_order='desc'; SET integer_division=true;\n")
odd=start_server(['--init',ini,'--allow-writes','--folder',rw]); O=f"http://127.0.0.1:{odd['port']}"
T='rt'
cols="id i32 i8 u8 u64 h f d dec big s dt tm ts tz tns b bl u iv li st m j ttz bits".split()
Q=[]
for c in cols:
    Q.append(f"SELECT l.id, r.{c} FROM lt l JOIN {{P}}rt r ON l.id=r.id ORDER BY 1")
    Q.append(f"SELECT r.{c}, count(*) n FROM lt l JOIN {{P}}rt r ON l.id=r.id GROUP BY r.{c} ORDER BY n, r.{c}::VARCHAR")
    Q.append(f"SELECT l.id, r.id FROM lt l JOIN {{P}}rt r ON l.id=r.id WHERE r.{c} > (SELECT min({c}) FROM {{P}}rt WHERE id>10) ORDER BY ALL")
    Q.append(f"SELECT l.id, (SELECT max(r.{c}) FROM {{P}}rt r WHERE r.id<l.id) x FROM lt l ORDER BY 1")
    Q.append(f"SELECT l.id, x.{c} FROM lt l, (SELECT id, {c} FROM {{P}}rt ORDER BY {c}, id LIMIT 7) x WHERE l.id>=x.id ORDER BY ALL")
    Q.append(f"SELECT DISTINCT r.{c} IS NULL, typeof(r.{c}) FROM {{P}}rt r LEFT JOIN lt l USING (id)")
    if c not in('li','st','m','j'): Q.append(f"SELECT a.id, b.id FROM (SELECT {c}, id FROM {{P}}rt WHERE id<60) a JOIN (SELECT r.{c}, r.id FROM {{P}}rt r JOIN lt l ON l.id=r.id) b ON a.{c}=b.{c} ORDER BY ALL LIMIT 500")
Q+=["SELECT l.id, r.id FROM lt l LEFT JOIN {P}rt r ON l.nk=r.id AND r.i32>20 ORDER BY ALL","SELECT l.id, r.id FROM lt l RIGHT JOIN {P}r2 r ON l.nk=r.id ORDER BY ALL","SELECT l.id, r.id FROM lt l FULL JOIN {P}r2 r ON l.nk=r.id AND l.k=r.g ORDER BY ALL",
"SELECT * FROM lt WHERE nk NOT IN (SELECT id FROM {P}r2 WHERE g=3) ORDER BY 1","SELECT * FROM lt WHERE nk IN (SELECT id FROM {P}r0)","SELECT * FROM lt l WHERE NOT EXISTS (SELECT 1 FROM {P}r2 r WHERE r.id=l.nk AND r.g=l.k) ORDER BY 1","SELECT * FROM {P}r2 r WHERE r.id NOT IN (SELECT nk FROM lt) ORDER BY 1","SELECT * FROM {P}r2 r WHERE r.id NOT IN (SELECT nk FROM lt WHERE nk IS NOT NULL) ORDER BY 1",
"SELECT * FROM {P}r2 r SEMI JOIN lt l ON l.s='zz' AND l.id=r.id","SELECT count(*), sum(r.id/2), sum(r.id//2) FROM {P}r2 r, lt l WHERE l.id=r.id","SELECT l.id, r.x FROM lt l, (SELECT id, id/2 AS x, 7/id AS y FROM {P}r2 WHERE id>0) r WHERE r.id=l.id ORDER BY 1","SELECT r.id, l.id FROM (SELECT * FROM {P}rt ORDER BY s LIMIT 20) r LEFT JOIN lt l USING(id) ORDER BY 1",
"SELECT hour(r.tz), r.tz::VARCHAR, r.tz::DATE FROM {P}rt r JOIN lt l USING(id) ORDER BY r.id","SELECT x.h, count(*) FROM (SELECT id, hour(tz) h, date_trunc('day',tz) dd FROM {P}rt) x JOIN lt USING(id) GROUP BY 1 ORDER BY 1","SELECT count(*) FROM {P}rt r JOIN lt l USING(id) WHERE r.tz>='2024-03-31 05:00:00' AND r.tz::DATE='2024-03-31'",
"SELECT s, row_number() OVER (ORDER BY s, id) rn FROM (SELECT r.s, r.id FROM {P}rt r JOIN lt USING(id)) ORDER BY rn","SELECT * FROM (SELECT id, row_number() OVER (PARTITION BY g ORDER BY n, id) rn FROM {P}r2) x JOIN lt USING(id) ORDER BY 1","SELECT * FROM (SELECT g, string_agg(n,',' ORDER BY id) a, list(id ORDER BY n, id DESC) FROM {P}r2 GROUP BY g) x JOIN lt ON lt.id=x.g ORDER BY ALL",
"WITH c AS (SELECT g, count(*) n FROM {P}r2 GROUP BY g) SELECT a.g, b.n FROM c a JOIN c b ON a.g=b.g JOIN lt ON lt.id=a.g ORDER BY ALL","WITH c AS MATERIALIZED (SELECT id, gg FROM {P}rv) SELECT count(*), sum(a.gg-b.gg) FROM c a JOIN c b USING(id) JOIN lt USING(id)",
"WITH RECURSIVE t(i) AS (SELECT 1 UNION ALL SELECT r.id*2 FROM t JOIN {P}r2 r ON r.id=t.i WHERE t.i<200) SELECT * FROM t JOIN lt ON true WHERE lt.id=0 ORDER BY 1",
"SELECT * FROM (SELECT id FROM {P}r2 EXCEPT SELECT id FROM lt) ORDER BY 1 DESC","SELECT id FROM {P}r2 INTERSECT ALL SELECT id FROM lt ORDER BY 1","SELECT id, 'l' FROM lt UNION ALL SELECT id, n FROM {P}r2 ORDER BY ALL","SELECT id FROM lt UNION SELECT id FROM {P}r2 ORDER BY 1",
"SELECT l.id, x.* FROM lt l, LATERAL (SELECT max(r.id) mx, count(*) c FROM {P}r2 r WHERE r.g=l.k) x ORDER BY 1","SELECT l.id, x.id FROM lt l, LATERAL (SELECT r.id FROM {P}r2 r WHERE r.g=l.k ORDER BY r.id DESC LIMIT 2) x ORDER BY ALL","SELECT * FROM lt ASOF JOIN {P}r2 r ON lt.nk>=r.id ORDER BY ALL","SELECT count(*) FROM {P}rt r, lt l WHERE r.s=l.s","SELECT count(*) FROM {P}rt r, lt l WHERE r.s LIKE l.s||'%'","SELECT r.id FROM {P}rt r JOIN lt l ON r.s COLLATE NOCASE = upper(l.s) COLLATE NOCASE ORDER BY 1 LIMIT 5",
"SELECT r.id FROM {P}rt r JOIN lt l ON r.d=l.d ORDER BY 1","SELECT r.id FROM {P}rt r JOIN lt l ON r.dec=l.d ORDER BY 1","SELECT r.id FROM {P}rt r JOIN lt l ON r.dt=l.dt ORDER BY ALL","SELECT r.id FROM {P}rt r JOIN lt l ON r.i8=l.id ORDER BY ALL","SELECT r.id FROM {P}rt r JOIN lt l ON r.u64=l.id","SELECT r.id FROM {P}rt r JOIN lt l ON r.h=l.id*100000000000000000000::HUGEINT ORDER BY ALL",
"SELECT count(*) FROM lt WHERE id < (SELECT count(*) FROM {P}r0)","SELECT max(x), count(*) FROM {P}r0 JOIN lt USING(id)","SELECT l.id, r.st.a, r.li[1], r.m['k1'], r.j->>'a' FROM {P}rt r JOIN lt l USING(id) WHERE r.st.a>5 AND r.li[3]<60 AND (r.j->>'a')::INTEGER>7 ORDER BY 1","SELECT unnest(r.li) x, l.id FROM {P}rt r JOIN lt l USING(id) ORDER BY ALL","SELECT sum(f), avg(f), sum(dec), avg(dec), stddev(i32), median(i32), min(r.s), max(big), sum(h) FROM {P}rt r JOIN lt l USING(id)",
"SELECT * FROM (SELECT g, sum(id) s FROM {P}r2 GROUP BY ROLLUP(g)) x LEFT JOIN lt ON lt.id=x.g ORDER BY ALL","SELECT count(DISTINCT r.g), count(DISTINCT l.k) FROM {P}r2 r JOIN lt l USING(id)","PIVOT (SELECT r.g, l.k FROM {P}r2 r JOIN lt l USING(id)) ON g USING count(*)","SUMMARIZE SELECT r.g, l.k FROM {P}r2 r JOIN lt l USING(id)","DESCRIBE SELECT r.* FROM {P}rt r JOIN lt l USING(id)","SELECT r.* EXCLUDE(id) FROM {P}rt r JOIN lt l USING(id) WHERE r.id=5","SELECT count(*) FROM {P}rt TABLESAMPLE 100% JOIN lt USING(id)","SELECT id FROM {P}r2 WHERE id > getvariable('v') AND id IN (SELECT id FROM lt) ORDER BY 1"]
Z = "SET TimeZone='Europe/Berlin'; SET VARIABLE v=90; "
bad = 0
for q in Q:
    for name, url, more in (("server", U, ""), ("other settings", O, ""), ("other settings, NULLs first", O, "SET default_null_order='nulls_first'; "), ("transaction", U, "BEGIN; ")):
        near = run_cli(Z + more + q.replace("{P}", ""), ["--folder", aw], mode="jsonlines")
        far = run_cli(f"ATTACH '{url}' AS prod (TYPE iceblood); " + Z + more + q.replace("{P}", "prod."), ["--folder", lw], mode="jsonlines")
        if near.returncode or far.returncode or near.stdout != far.stdout:
            bad += 1
            print("DIFFERENT", name, q, "\n  local ", (near.stdout or near.stderr)[:300], "\n  server", (far.stdout or far.stderr)[:300])
for s in (srv, odd): stop_server(s)
print(f"{len(Q)} queries, 4 ways, {bad} different")
sys.exit(bad > 0)
