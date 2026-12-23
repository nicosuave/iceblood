# copy_text_speed.py BINARY: seconds to write CSV and JSON files of 4,000,000 rows from a Parquet file, iceblood against DuckDB, 4 threads each, best of 2.
import subprocess,sys,os,tempfile,time,duckdb
B=sys.argv[1]; w=os.path.join(os.environ.get('ICEBLOOD_TESTS') or os.path.join(tempfile.gettempdir(),'iceblood-tests'),'copy-text'); os.makedirs(w,exist_ok=True); os.chdir(w)
con=duckdb.connect(); con.execute("set threads=4; set preserve_insertion_order=false")
if not os.path.exists('t.parquet'):
    con.execute("""copy (select range id, 'user'||(range%1000) as name, range*1.25 as price, (range/7)::double as r, range%2=0 as ok, date '2020-01-01'+(range%1500)::int as d, timestamp '2024-01-01'+to_seconds(range) as ts, case when range%3=0 then null else range%77 end as few,
      'some longer text, that is different '||hash(range) as note from range(4000000)) to 't.parquet'""")
for q in ["select id, few from 't.parquet'","select id, name, price from 't.parquet'","select id, name, r from 't.parquet'","select d, ts from 't.parquet'","select note from 't.parquet'","from 't.parquet'"]:
    for f in ['csv','json','csv.gz']:
        if f=='csv.gz' and not q.startswith('from'): continue
        a=b=9e9
        for _ in range(2):
            t=time.time(); r=subprocess.run([B,f"copy ({q}) to 'o.{f}'"],capture_output=True,text=True); a=min(a,time.time()-t)
            t=time.time(); con.execute(f"copy ({q}) to 'd.{f}'"); b=min(b,time.time()-t)
        print(f'{q:45} {f:7} {a:6.2f} {b:6.2f} {a/b:5.2f}  {os.path.getsize("o."+f)/1e6:.0f} {os.path.getsize("d."+f)/1e6:.0f} MB',r.stderr[:100] if r.returncode else '',flush=True)
        os.remove('o.'+f); os.remove('d.'+f)
