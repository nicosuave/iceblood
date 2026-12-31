# searchbench.py: SearchBench's 92 queries (searchbench.sql) over a sample of its logs (searchbench_make.py) or all of them.
#   load BIN LAKE SOURCE          makes the table otel_logs in LAKE from the Parquet files SOURCE, sorted by service and time as the published
#                                 ClickHouse and DuckDB tables are, and its text index; prints times, memory and sizes
#   check BIN LAKE SOURCE         compares every answer with DuckDB over SOURCE, with the word rules and BM25 written again here, and tells for each
#                                 query what the index did and how much of the data files was read
#   answers BIN LAKE LOG.gz       for the whole billion, where that takes too much memory: compares counts, joins and the counts of groups with those of a
#                                 published run, such as SearchBench's runs/hippo-20261105/extra/clickhouse-1p7g/rounds/r1-ch17/*.results.log.gz
#   run OUT.json LAKE NAME=BIN..  times them as SearchBench does: each query in a new process, three times in a row (cold, hot, hot), with --cache-memory 0.
#                                 What was read of the index stays in memory even so, where the published runs of ClickHouse and Datadog keep only
#                                 metadata: compare cold runs with theirs, not hot ones. Builds take turns, ROUNDS (3) times. Prints medians, and on S3 the requests and bytes of each run
# LAKE is a directory or s3://BUCKET/PLACE, whose requests are those that iceblood counts. With S3SIM=<binary> it is the root of that store instead, which
# counts them, and the table lies in its bucket `logs`. LATENCY_US (20000), CONN_MBPS (90) and TOTAL_MBPS (1000) are its delays, for `run` alone. Before a cold run on a local disk the table's files are dropped from the page cache.
# WORKERS and MEMORY (MB) go to iceblood, DUCKDB_MEMORY (4GB) to DuckDB; HOT_CACHE=on leaves its cache of data on.
import collections,csv,glob,io,json,math,os,re,resource,subprocess,sys,time,urllib.request
import numpy as np
HERE=os.path.dirname(os.path.abspath(__file__)); E=os.environ.get; SIM=E('S3SIM'); PORT='9134'; URL=f'http://127.0.0.1:{PORT}'; csv.field_size_limit(10**9)
MORE=[x for n,o in (('WORKERS','--workers'),('MEMORY','--memory')) if E(n) for x in (o,E(n))]
def queries():
    """(number, task, whether its scores are others, SQL or None)"""
    out=[]
    for tag,sql in re.findall(r'^-- (Q\d\d task=.*)\n(.*)$',open(HERE+'/searchbench.sql').read(),re.M):
        out.append((tag[:3],re.search(r'task=(\w+)',tag)[1],'other-score' in tag,None if sql.startswith('UNSUPPORTED') else sql.rstrip(';')))
    assert len(out)==92; return out
class Store:
    """The lake, on a disk or on the simulated S3."""
    def __init__(s,lake,slow=False):
        s.remote=bool(SIM) or lake.startswith('s3://'); s.lake=lake if lake.startswith('s3://') else os.path.abspath(lake); s.sim=None; s.env=dict(os.environ); s.folder=s.lake; s.last=''
        if SIM:
            s.folder='s3://logs'; os.makedirs(s.lake+'/logs',exist_ok=True); s.env.update(AWS_ENDPOINT_URL=URL,AWS_ACCESS_KEY_ID='a',AWS_SECRET_ACCESS_KEY='b',AWS_REGION='us-east-1')
            s.sim=subprocess.Popen([SIM,'--port',PORT,s.lake],stdout=subprocess.DEVNULL)
            for _ in range(100):
                try: s.ask('stats'); break
                except OSError: time.sleep(.05)
            if slow: s.ask(f"set?latency-us={E('LATENCY_US','20000')}&conn-mbps={E('CONN_MBPS','90')}&total-mbps={E('TOTAL_MBPS','1000')}",b'')
        elif not s.remote: os.makedirs(s.lake,exist_ok=True)
    def ask(s,x,data=None): return urllib.request.urlopen(urllib.request.Request(URL+'/_sim/'+x,data=data)).read()
    def run(s,b,*o):
        r=subprocess.run([b,'--folder',s.folder,*MORE,*o],capture_output=True,text=True,env=s.env)
        if r.returncode: s.close(); sys.exit(f'{o}: {r.stderr}')
        s.last=r.stdout+r.stderr; return r
    def forget(s):
        """A cold start: nothing of the table in memory. The store's own files stay in the page cache, as its delays are set."""
        if s.sim: s.ask('reset',b''); return
        if s.remote: return
        for a,_,fs in os.walk(s.lake+'/otel_logs'):
            for f in fs:
                h=os.open(os.path.join(a,f),os.O_RDONLY); os.posix_fadvise(h,0,0,os.POSIX_FADV_DONTNEED); os.close(h)
    def counts(s):
        if not s.sim: x=re.search(r'TransportStats \{ requests: (\d+).*? bytes: (\d+)',s.last); return int(x[1]),int(x[2])
        x=json.loads(s.ask('stats')); return x['gets']+x['heads']+x['lists'],x['bytes']
    def close(s):
        if s.sim: s.sim.kill()
def times(r): return [int(x) for x in re.findall(r'^time_us=(\d+)',r.stdout+'\n'+r.stderr,re.M)]
def data_bytes(s,b): return int(s.run(b,'select sum(file_size_in_bytes) from otel_logs.data_files').stdout.split()[1])
def load(b,lake,source):
    s=Store(lake)
    for name,sql in (('table',f"create table otel_logs as select * from read_parquet('{source}') order by ServiceName, Timestamp"),('index','create index on otel_logs using text (Body)')):
        t=time.time(); s.run(b,sql); print(f'{name}: {time.time()-t:.1f} s, at most {resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss/1e6:.1f} GB of memory so far',flush=True)
    print(f'data files {data_bytes(s,b)/1e6:.0f} MB'); print(s.run(b,'show indexes from otel_logs').stdout); s.close()
# What a pattern over the text finds, said of its words, which stand in `w` with one blank around each.
PATTERNS={'failed([^a-z0-9]+[a-z0-9]+){0,2}':"regexp_matches({w}, ' failed ([a-z0-9]+ ){0,2}order | order failed ')",')charg[':"contains({w}, ' charg')",')ord[':"contains({w}, ' ord')",
    ')conn':"contains({w}, ' conn')",')c[a-z0-9]che(':"regexp_matches({w}, ' c[a-z0-9]che ')","'tion(":"contains({w}, 'tion ')"}
def check(b,lake,source):
    import duckdb; sys.path.insert(0,HERE); import ref
    s=Store(lake); c=duckdb.connect(); c.execute(f"set timezone = 'UTC'; set memory_limit = '{E('DUCKDB_MEMORY','4GB')}'")
    # Every text as its words, and each word's count from there. The logs have two characters beyond ASCII, µ, which is a letter, and ⨯, which isn't.
    c.execute(f"""create table logs as select epoch_ns(Timestamp) as Timestamp, ServiceName, SeverityText, SeverityNumber, ScopeName, TraceId, Body,
        ' ' || trim(regexp_replace(lower(Body), '[^\\p{{L}}\\p{{N}}]+', ' ', 'g')) || ' ' as w from read_parquet('{source}')""")
    c.execute("create view otel_logs as select * from logs"); other=c.execute("select count(*) from logs where regexp_matches(Body, '[^\\x00-\\x7f]')").fetchone()[0]
    c.execute("create macro n_words(w) as case when w = '  ' then 0 else length(w) - length(replace(w, ' ', '')) - 1 end")
    c.execute("create macro n_of(w, x) as (length(replace(w, ' ', '  ')) - length(replace(replace(w, ' ', '  '), ' ' || x || ' ', ''))) // (length(x) + 2)")
    N,words=c.execute('select count(*), sum(n_words(w)) from logs').fetchone(); print(f'{N} logs, {words} words, {other} logs with other characters than ASCII',flush=True)
    near={}
    def fuzzy(col,x,d):
        if (x,d) not in near:
            some=c.execute(f"select distinct t from (select unnest(string_split(trim(w), ' ')) t from (select distinct w from logs)) where abs(length(t) - {len(x)}) <= {d} and damerau_levenshtein(t, '{x}') <= {d}").fetchall()
            near[x,d]=[t for t, in some if ref.near(t,x,int(d))]; print('words within',d,'of',x,near[x,d])
        return '('+' or '.join(f"contains({col}, ' {t} ')" for t in near[x,d]+['?'])+')'
    def plain(q):
        """The query in words that DuckDB has."""
        w=lambda m: m.replace('Body','w')
        q=re.sub(r"regexp_matches\(lower\(([\w.]+)\), ('.*?')\)(?= |$)",lambda m: next(v for k,v in PATTERNS.items() if k in m[2]).replace('{w}',w(m[1])),q)
        q=re.sub(r"lower\(Body\) LIKE '%(\w+)%'",r"contains(w, '\1')",q)
        q=re.sub(r"hasTokenFuzzy\(([\w.]+), '(\w+)', (\d)\)",lambda m: fuzzy(w(m[1]),m[2],int(m[3])),q)
        q=re.sub(r"hasTokenPrefix\(([\w.]+), '(\w+)'\)",lambda m: f"contains({w(m[1])}, ' {m[2]}')",q)
        q=re.sub(r"(?:hasToken|hasPhrase)\(([\w.]+), '([\w ]+)'\)",lambda m: f"contains({w(m[1])}, ' {m[2]} ')",q)
        for f,o in (('hasAllTokens',' and '),('hasAnyTokens',' or ')): q=re.sub(f+r"\(([\w.]+), '([\w ]+)'\)",lambda m: '('+o.join(f"contains({w(m[1])}, ' {x} ')" for x in m[2].split())+')',q)
        q=re.sub(r"(?<!TIMESTAMP )'(2025-09-23 [\d:]+)'",r"epoch_ns(timestamptz '\1+00')",q)
        return q.replace("date_trunc('minute', Timestamp)",'Timestamp // 60000000000 * 60000000000')
    def ns(x):
        m=re.fullmatch(r'2025-09-23 (\d\d):(\d\d):(\d\d)(?:\.(\d{1,9}))?\+00',x); assert m,x
        return (1758585600+int(m[1])*3600+int(m[2])*60+int(m[3]))*10**9+int((m[4] or '').ljust(9,'0'))
    df={}
    def frequency(x):
        if x not in df: df[x]=c.execute(f"select count(*) from logs where contains(w, ' {x} ')").fetchone()[0]
        return df[x]
    bad=0; total=data_bytes(s,b); print('| query | rows or count | same | index | data files read, MB of',round(total/1e6),'| rows looked at |\n|---|---:|---|---|---:|---:|')
    for q,task,others,sql in queries():
        if sql is None: print(f'| {q} | | not expressible | | | |'); continue
        r=s.run(b,'--stats',sql); got=list(csv.reader(io.StringIO(r.stdout)))[1:]; x=r.stdout+r.stderr; want=plain(sql); num=lambda n: sum(map(int,re.findall(rf'\b{n}: (\d+)',x)))
        if task in('count','join'): ok=got==[[str(c.execute(want).fetchone()[0])]]; n=got[0][0]
        elif task=='group_by':
            have=[tuple([ns(k) if 'minute' in sql else k for k in g[:-1]]+[int(g[-1])]) for g in got]; full=[tuple(g) for g in c.execute(re.sub(' LIMIT .*','',want)).fetchall()]; cut=20 if 'LIMIT' in sql else len(full)
            # Which of the groups with equal counts are the last ones is open.
            ok=len(have)==len(set(have))==min(cut,len(full)) and set(have)<=set(full) and sorted(h[-1] for h in have)==sorted(f[-1] for f in full)[-len(have):] and ('ORDER BY cnt' not in sql or [h[-1] for h in have]==sorted((h[-1] for h in have),reverse=True)) and ('ORDER BY minute' not in sql or have==sorted(have)); n=len(got)
        else:
            where=re.search(r' WHERE (.*?)(?: ORDER BY | LIMIT )',want)[1]; n=len(got); cols='Timestamp, ServiceName, Body' if task=='top_k' else 'Timestamp, ServiceName, SeverityText, Body'
            rows=[(ns(g[0]),*g[1:(3 if task=='top_k' else 4)]) for g in got]; c.execute('create or replace temp table got as select * from (select '+cols+' from logs limit 0)')
            if rows: c.executemany(f"insert into got values ({', '.join('?'*len(rows[0]))})",rows)
            ok=c.execute(f'select count(*) from (select * from got except all select {cols} from logs where {where})').fetchone()[0]==0 and n==min(100,c.execute(f'select count(*) from logs where {where}').fetchone()[0])
            if 'ORDER BY Timestamp' in sql: ok=ok and [k[0] for k in rows]==[k for k, in c.execute(f'select Timestamp from logs where {where} order by 1 desc limit 100').fetchall()]
            if task=='top_k':
                text=re.search(r"bm25\(Body, '([^']*)'\)",sql)[1]; idf={k:math.log(1+(N-frequency(k)+.5)/(frequency(k)+.5)) for k in text.split()}
                e=' + '.join(f"{i!r}::double - {i!r}::double / (1 + n_of(w, '{k}') / (1.2 * (0.25 + 0.75 * n_words(w) / {words/N!r}::double)))" for k,i in idf.items())
                top=[v for v, in c.execute(f'select {e} v from logs where {where} order by v desc limit 100').fetchall()]; ok=ok and all(abs(float(g[3])-v)<1e-9 for g,v in zip(got,top)) and len(top)==n
        bad+=not ok; read=num('bytes_read'); how='chose the best rows' if 'the text index chose' in x else 'none' if not num('searched') else 'alone' if num('answered') and not read else 'then rows are read'
        print(f"| {q} | {n} | {'yes' if ok else 'NO'}{', by the words of the phrase' if others else ''} | {how} | {read/1e6:.1f} | {num('rows_in')} |",flush=True)
    s.close(); print(bad,'bad'); sys.exit(bad>0)
def answers(b,lake,log):
    import gzip
    said={int(n):rows.strip('\n').split('\n') for n,rows in re.findall(r'^===== Q(\d+) \(rows: \d+\) =====\n.*?^----- result -----\n(.*?)(?=^=====|\Z)',gzip.open(log,'rt').read(),re.M|re.S)}
    s=Store(lake); bad=seen=0
    for q,task,_,sql in queries():
        if sql is None or task not in('count','join','group_by') or int(q[1:]) not in said: continue
        have=sorted(int(g[-1]) for g in list(csv.reader(io.StringIO(s.run(b,sql).stdout)))[1:]); want=sorted(int(x.split('\t')[-1]) for x in said[int(q[1:])] if x); seen+=1
        if have!=want: bad+=1; print(q,'gives',have[-5:],'and not',want[-5:],flush=True)
    s.close(); print(seen,'compared,',bad,'differ'); sys.exit(bad>0 or seen==0)
def run(out,lake,*builds):
    builds=[x.split('=',1) for x in builds]; s=Store(lake,slow=True); Q=[q for q in queries() if q[3]]; got=collections.defaultdict(list); rounds=int(E('ROUNDS','3')); cache=['--stats']*(s.remote and not s.sim)+([] if E('HOT_CACHE')=='on' else ['--cache-memory','0'])
    for r in range(rounds):
        for q,_,_,sql in Q:
            for name,b in (builds if r%2==0 else builds[::-1]):
                s.forget()
                if s.remote: one=times(s.run(b,*cache,sql)); a=s.counts(); s.forget()
                three=times(s.run(b,*cache,'--repeat','3',sql)); assert len(three)==3
                x=dict(ms=[t/1e3 for t in three])
                if s.remote: z=s.counts(); x.update(cold_again=one[0]/1e3,requests=[a[0],(z[0]-a[0])/2],bytes=[a[1],(z[1]-a[1])/2])
                got[name,q].append(x)
        print('round',r+1,'done',file=sys.stderr,flush=True)
    s.close(); med=lambda f,name,q: float(np.median([f(x) for x in got[name,q]])); cold=lambda x: x['ms'][0]; hot=lambda x: min(x['ms'][1:])
    json.dump([dict(system=name,query=q,task=t,other_score=o,rounds=got[name,q]) for name,_ in builds for q,t,o,_ in Q],open(out,'w'))
    head=['cold ms','hot ms']+(['requests cold, hot','MB cold, hot'] if s.remote else [])
    print('| query | task | '+' | '.join(f'{n} {h}' for n,_ in builds for h in head)+' |\n|---|---|'+'---:|'*len(head)*len(builds))
    def cells(name,q):
        o=[f'{med(cold,name,q):.1f}',f'{med(hot,name,q):.1f}']
        if s.remote: o+=[f"{med(lambda x:x['requests'][0],name,q):.0f}, {med(lambda x:x['requests'][1],name,q):.0f}",f"{med(lambda x:x['bytes'][0],name,q)/1e6:.1f}, {med(lambda x:x['bytes'][1],name,q)/1e6:.1f}"]
        return o
    for q,t,o,_ in Q: print(f"| {q}{'*' if o else ''} | {t} | "+' | '.join(x for n,_ in builds for x in cells(n,q))+' |')
    # The 57 that the published comparison is over: counts, groupings and recent rows without joins, rankings, distances and nearness.
    common=[q for q,t,_,_ in Q if t in('count','group_by','recent') and q not in('Q13','Q22','Q23','Q24','Q59')]; assert len(common)==57
    mean=lambda f,name,some: math.exp(np.mean([math.log(max(.001,med(f,name,q))) for q in some]))
    for label,some in [('the 57 of the published comparison',common)]+[(t,[q for q,u,o,_ in Q if u==t and not o]) for t in ('count','group_by','recent','top_k','join')]:
        print(f'{label} ({len(some)} queries), geometric means of medians: '+'; '.join(f'{n} cold {mean(cold,n,some):.1f} ms, hot {mean(hot,n,some):.1f} ms'+(f", {sum(med(lambda x:x['requests'][0],n,q) for q in some):.0f} requests and {sum(med(lambda x:x['bytes'][0],n,q) for q in some)/1e6:.0f} MB cold in all" if s.remote else '') for n,_ in builds))
    spread=[max(v)/min(v) for (n,q) in got for v in [[hot(x) for x in got[n,q]]]]; print(f'slowest round over fastest, hot: median {np.median(spread):.2f}, worst {max(spread):.2f}; {rounds} rounds')
if __name__=='__main__': dict(load=load,check=check,answers=answers,run=run)[sys.argv[1]](*sys.argv[2:])
