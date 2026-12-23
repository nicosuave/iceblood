# inserts.py BIN PARQUET N: a table with an index of the first 200,000 `text`s of the Parquet files PARQUET (a pattern), then N INSERTs of 200 rows each, with
# the time of the INSERT, of a search and of a ranking (the best of six) every few of them, and what SHOW INDEXES says.
import re,shutil,subprocess,sys,tempfile,time
B,F,N=sys.argv[1],sys.argv[2],int(sys.argv[3]); D=tempfile.mkdtemp(prefix='inserts')
def q(*a):
    r=subprocess.run([B,'--folder',D,*a],capture_output=True,text=True)
    if r.returncode: raise SystemExit(r.stderr)
    return r.stdout+r.stderr
def best(s): return min(int(x) for x in re.findall(r'time_us=(\d+)',q('--repeat','6',s)))/1000
q(f"create table t (id bigint, text varchar); insert into t select id, text from '{F}' limit 200000; create table few as select * from t limit 200; create index on t using text (text)")
for n in range(1,N+1):
    t=time.time(); q('insert into t select * from few'); t=time.time()-t
    if n%8 and n%16!=15: continue
    a=best("select count(*) from t where hasAllTokens(text,'garbage collector')"); b=best("select id, bm25(text,'garbage collector') r from t order by r desc nulls last,id limit 10")
    print(f'{n} INSERTs: the last {t*1000:.0f} ms, search {a:.1f} ms, top 10 {b:.1f} ms;',[x for x in q('show indexes from t').split('\n') if x.startswith('t_')][0],flush=True)
shutil.rmtree(D)
