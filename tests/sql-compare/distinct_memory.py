# Time, peak memory and bytes written to disk of count(distinct) over texts, for each BIN and for DuckDB. BIN...
# "few" groups 37M rows of three scans in a UNION ALL by two texts, with 6M ids of 36 characters that repeat across groups, workers
# and scans. "unique" has one group and 24M ids that hardly repeat. LIMITS="0 2000 1000" are the memory limits in MB, 0 for none.
from place import TESTS
import sys,os,subprocess,time,resource,hashlib,threading,shutil,re
D=f'{TESTS}/distinct-memory'; T=f'{D}/tmp'
ID="cast(md5(cast((hash(i,{0})%{1}) as varchar)) as uuid)::varchar"
def make():
    import duckdb
    c=duckdb.connect(); c.execute("set threads=4; set memory_limit='8GB'; set preserve_insertion_order=false")
    def put(name,q):
        if os.path.exists(f'{D}/{name}.parquet'): return
        c.execute(f"copy ({q}) to '{D}/{name}.tmp' (format parquet, compression zstd, row_group_size 500000)"); os.replace(f'{D}/{name}.tmp',f'{D}/{name}.parquet')
    for name,n,ev,seed in [('a',24_000_000,40,1),('b',9_000_000,24,2),('c',4_000_000,12,3)]:
        put(name,f"""select case when hash(i*7+{seed})%10<2 then upper(e) else e end as event, p as platform, {ID.format(seed,6_000_000)} as id,
          timestamp '2026-01-01'+to_seconds((hash(i,{seed}+9)%8000000)::int) as ts, (hash(i,{seed}+5)%100000)::int as amount
          from (select i, '{name}_event_'||(sqrt(hash(i,{seed}+1)%({ev}*{ev})))::int e, ['ios','android','web'][1+(hash(i,{seed}+2)%3)::int] p from range({n}) t(i))""")
    put('u',f"select {ID.format(1,2_000_000_000)} as id, case when hash(i,3)%9=0 then null else repeat('x',(hash(i,4)%20)::int) end note from range(24000000) t(i)")
scan=lambda x: f"select lower(event) ev, platform, id, ts, amount from read_parquet('{D}/{x}.parquet') where regexp_matches(lower(event), '^[abc]_event_[0-9]+$')"
Q={'few':f"select ev, platform, count(*) n, count(distinct id) ids, min(ts), max(ts), sum(amount) from ({' union all '.join(map(scan,'abc'))}) t group by ev, platform order by n desc, ev, platform limit 80",
   'unique':f"select count(*), count(note), count(distinct id), sum(length(id)), min(id), max(id) from read_parquet('{D}/u.parquet')"}
def duck(q,mb):
    import duckdb
    c=duckdb.connect(); c.execute(f"set threads=4; set temp_directory='{T}'"); most=[0]; end=threading.Event()
    if mb: c.execute(f"set memory_limit='{mb}MB'")
    def watch():
        while not end.wait(.02):
            try: most[0]=max(most[0],sum(os.stat(f'{T}/{f}').st_blocks*512 for f in os.listdir(T)))
            except OSError: pass
    w=threading.Thread(target=watch); w.start(); t=time.time(); r=c.execute(q).fetchall(); t=time.time()-t; end.set(); w.join()
    print(f"{t:.2f} {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024:.0f} {most[0]/1e6:.0f} {hashlib.md5(str([x for y in r for x in y if isinstance(x,int)]).encode()).hexdigest()[:8]}")
def child(cmd): return subprocess.run([sys.executable,os.path.abspath(__file__),*cmd],capture_output=True,text=True)
def ours(b,q,mb):
    a=[b,'--no-init',*(['--memory',str(mb)] if mb else []),'--temp',T]; t=time.time(); r=subprocess.run([*a,q],capture_output=True,text=True); t=time.time()-t
    if r.returncode: sys.exit(r.stderr)
    ints=[int(x) for l in r.stdout.splitlines()[1:] for x in l.split(',') if re.fullmatch(r'-?\d+',x)]
    rss=resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss/1024
    told=subprocess.run([*a,'explain analyze '+q],capture_output=True,text=True).stdout
    wrote=re.search(r'([\d.,]+) MB written',told)
    print(f"{t:.2f} {rss:.0f} {float(wrote[1].replace(',','')) if wrote else 0:.0f} {hashlib.md5(str(ints).encode()).hexdigest()[:8]}")
if sys.argv[1]=='--one':
    who,name,mb=sys.argv[2:]; (duck(Q[name],int(mb)) if who=='duckdb' else ours(who,Q[name],int(mb))); sys.exit()
os.makedirs(T,exist_ok=True); make(); bad=0
print(f"{'query':8}{'limit MB':>9}{'seconds':>9}{'peak MB':>9}{'disk MB':>9}")
for name in Q:
    for mb in os.environ.get('LIMITS','0 2000 1000').split():
        seen=set()
        for who in ['duckdb',*sys.argv[1:]]:
            r=child(['--one',who,name,mb])
            if r.returncode: print(name,mb,who,r.stderr[-300:]); bad+=who!='duckdb'; continue
            t,rss,wrote,answer=r.stdout.split(); seen.add(answer); print(f"{name:8}{mb:>9}{t:>9}{rss:>9}{wrote:>9}  {who}",flush=True)
        if len(seen)>1: bad+=1; print('BAD: the answers differ')
shutil.rmtree(T,ignore_errors=True); sys.exit(bool(bad))
