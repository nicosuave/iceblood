# csv_files_speed.py BINARY [REGEX]: seconds to read CSV files of about 45 to 420 MB, iceblood against DuckDB, 4 threads each, best of 3.
import subprocess,sys,os,tempfile,time,re,duckdb
B=sys.argv[1]; only=sys.argv[2] if len(sys.argv)>2 else ''
w=os.path.join(os.environ.get('ICEBLOOD_TESTS') or os.path.join(tempfile.gettempdir(),'iceblood-tests'),'csv-files'); os.makedirs(w,exist_ok=True); os.chdir(w)
con=duckdb.connect(); con.execute("set threads=4")
if not os.path.exists('done'):
    con.execute("""create table t as select range id, 'user'||(range%1000) as name, range*1.25 as price, range%2=0 as ok, date '2020-01-01'+(range%1500)::int as d, timestamp '2024-01-01'+to_seconds(range) as ts,
      case when range%3=0 then null else range%77 end as few, 'some longer text, that is different '||hash(range) as note from range(4000000)""")
    con.execute("copy t to 'wide.csv'"); con.execute("copy (select id, name, price from t) to 'few.csv'"); con.execute("copy (select * exclude(note) from t) to 'bare.csv' (delim '|')")
    con.execute("copy t to 'quoted.csv' (force_quote *)"); con.execute("copy t to 'packed.csv.gz'"); con.execute("copy (select id, strftime(d,'%d/%m/%Y') as d, strftime(ts,'%d/%m/%Y %H:%M:%S') as ts from t) to 'dates.csv'"); open('done','w').close()
Q=["select count(*) from 'few.csv'","select sum(id), max(name), sum(price) from 'few.csv'","select count(*) from 'wide.csv'","select sum(id) from 'wide.csv'","select sum(id), max(name), sum(price), count(*) filter (where ok), sum(few) from 'wide.csv'","select max(d), max(ts) from 'wide.csv'",
 "select max(note) from 'wide.csv'","select count(*), sum(id) from 'bare.csv'","select max(name), max(d), max(ts), sum(price), sum(few) from 'bare.csv'","select sum(id), max(name), sum(price), max(note) from 'quoted.csv'","select max(d), max(ts) from 'dates.csv'",
 "select sum(id) from 'packed.csv.gz'","select name, sum(price) s from 'wide.csv' group by name order by s desc limit 1","select sum(id), max(note) from read_csv('wide.csv', ignore_errors=true)","select sum(id), max(note) from read_csv('wide.csv', all_varchar=false, null_padding=true)","select count(*), max(note) from read_csv('wide.csv', all_varchar=true)"]
for q in Q:
    if only and not re.search(only,q): continue
    a=b=9e9
    for _ in range(3): t=time.time(); r=subprocess.run([B,q],capture_output=True,text=True); a=min(a,time.time()-t)
    for _ in range(3): t=time.time(); x=con.execute(q).fetchall(); b=min(b,time.time()-t)
    y=(r.stdout.strip().split('\n') or [''])[-1]
    print(f"{q[:110]:110} {a:6.2f} {b:6.2f} {a/b:5.2f}  {y[:50]} | {str(x[-1])[:50]} {r.stderr[:80]}",flush=True)
