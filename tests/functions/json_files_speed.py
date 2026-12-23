# json_files_speed.py BINARY [REGEX]: seconds to read JSON files of about 100 to 430 MB, iceblood against DuckDB, 4 threads each, best of 3.
import subprocess,sys,os,tempfile,time,re,duckdb
B=sys.argv[1]; only=sys.argv[2] if len(sys.argv)>2 else ''
w=os.path.join(os.environ.get('ICEBLOOD_TESTS') or os.path.join(tempfile.gettempdir(),'iceblood-tests'),'json-files'); os.makedirs(w,exist_ok=True); os.chdir(w)
con=duckdb.connect(); con.execute("set threads=4")
if not os.path.exists('done'):
    con.execute("""create table t as select range id, 'user'||(range%1000) as name, range*1.25 as price, range%2=0 as ok, date '2020-01-01'+(range%1500)::int as d, timestamp '2024-01-01'+to_seconds(range) as ts,
      {'city':'c'||(range%50),'zip':range%99999} as addr, [range%7,range%11] as tags, 'some longer text that is different '||hash(range) as note from range(2000000)""")
    con.execute("copy t to 'wide.json'"); con.execute("copy (select id, name, price from t) to 'few.json'"); con.execute("copy t to 'array.json' (array true)"); con.execute("copy t to 'packed.json.gz'"); open('done','w').close()
Q=["select count(*) from 'few.json'","select sum(id), max(name), sum(price) from 'few.json'","select count(*) from 'wide.json'","select sum(id) from 'wide.json'","select sum(id), max(name), sum(price), count(*) filter (where ok) from 'wide.json'","select max(d), max(ts) from 'wide.json'",
 "select max(addr.city), sum(addr.zip) from 'wide.json'","select sum(tags[1]) from 'wide.json'","select max(note) from 'wide.json'","select name, sum(price) s from 'wide.json' group by name order by s desc, name limit 3","select count(*) from 'wide.json' where id=777",
 "select max(id), max(name), max(price), max(ok), max(d), max(ts), max(addr.city), max(tags[1]), max(note) from 'wide.json'","select max(json->>'name') from read_json_objects('wide.json')","select sum(id), max(note) from read_json('wide.json', columns={'id':'BIGINT','note':'VARCHAR'})",
 "select sum(id), max(name) from 'array.json'","select sum(id), max(name) from 'packed.json.gz'"]
for q in Q:
    if only and not re.search(only,q): continue
    a=b=9e9
    for _ in range(3): t=time.time(); r=subprocess.run([B,q],capture_output=True,text=True); a=min(a,time.time()-t)
    for _ in range(3): t=time.time(); x=con.execute(q).fetchall(); b=min(b,time.time()-t)
    y=(r.stdout.strip().split('\n') or [''])[-1]
    print(f"{q[:110]:110} {a:6.2f} {b:6.2f} {a/b:5.2f}  {y[:50]} | {str(x[-1])[:50]} {r.stderr[:80]}",flush=True)
