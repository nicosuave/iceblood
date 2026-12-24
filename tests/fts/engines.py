# engines.py ENGINE [BIN]: searches and rankings over the table of hn.py in one engine: iceblood (BIN), clickhouse,
# duckdb or tantivy. Prints what loading and indexing took, how large the result is, and for each search the
# answer, the first run and the best of five more in the same process. All on a local disk, from a warm page cache.
#
# Words are lower-cased runs of ASCII letters and digits in ClickHouse and DuckDB, and of Unicode ones in Tantivy and
# iceblood, so counts can differ a little. No stemming or stop words anywhere.
import glob,os,re,resource,shutil,subprocess,sys,tempfile,time
E=sys.argv[1]; T=tempfile.gettempdir(); SRC=os.path.join(T,'hn/lake/hn'); D=os.path.join(T,'fts-engines',E)
FILES=sorted(glob.glob(SRC+'/data/*.parquet')); K=5
FIND=[('any','clickhouse'),('all','postgres vacuum'),('phrase','garbage collector'),('any','python'),('any','the'),('any','zzzznever')]
RANK=['garbage collector','the best database','the']
def size(p): return sum(os.path.getsize(os.path.join(a,f)) for a,_,fs in os.walk(p) for f in fs)/1e6
def told(what,t0):
    u=resource.getrusage(resource.RUSAGE_SELF); c=resource.getrusage(resource.RUSAGE_CHILDREN)
    print(f'{what}: {time.time()-t0:.1f} s, {max(u.ru_maxrss,c.ru_maxrss)/1e6:.1f} GB of memory at most',flush=True)
def show(name,f):
    ts=[]
    for _ in range(K+1): t=time.time(); a=f(); ts.append((time.time()-t)*1000)
    print(f'{name}: {a} first {ts[0]:.0f} ms, then {min(ts[1:]):.1f} ms',flush=True)
new=not os.path.exists(D); os.makedirs(D,exist_ok=True)
if E=='clickhouse':
    from chdb import session
    s=session.Session(D); q=lambda x: str(s.query(x,'TSV')).strip()
    if new:
        t=time.time(); q('create database h'); q("create table h.hn (id Int64, text Nullable(String)) engine=MergeTree order by id"); q(f"insert into h.hn select id, text from file('{SRC}/data/*.parquet')"); q('optimize table h.hn final'); told('load',t)
        t=time.time(); q("alter table h.hn add index w (text) type text(tokenizer=splitByNonAlpha, preprocessor=lower(text))"); q('alter table h.hn materialize index w settings mutations_sync=2'); told('index',t)
    print(q("select version()"),q("select 'index MB', round(sum(secondary_indices_compressed_bytes)/1e6), 'parts', count() from system.parts where active and database='h'"))
    F={'any':'hasAnyTokens','all':'hasAllTokens','phrase':'hasPhrase'}
    for m,w in FIND: show(f'{m} {w}',lambda: q(f"select count(), max(id) from h.hn where {F[m]}(text, '{w}')").replace('\t',' '))
    print('no ranking by relevance in this version')
elif E=='duckdb':
    import duckdb
    c=duckdb.connect(D+'/x.duckdb',config={'allow_unsigned_extensions':'true'})
    c.execute(f"load '{glob.glob(sys.prefix+'/lib/python*/site-packages/duckdb_extension_fts/extensions/*/fts.duckdb_extension')[0]}'")
    if new:
        t=time.time(); c.execute(f"create table hn as select id, text from read_parquet('{SRC}/data/*.parquet')"); c.execute('checkpoint'); told('load',t); n=size(D)
        t=time.time(); c.execute(r"pragma create_fts_index('hn','id','text',stemmer='none',stopwords='none',ignore='[^a-z0-9]+')"); c.execute('checkpoint'); told('index',t); print(f'index: {size(D)-n:.0f} MB')
    B="fts_main_hn.match_bm25(id, '{}', conjunctive := {})"
    print(duckdb.__version__)
    for m,w in FIND:
        if m!='phrase': show(f'{m} {w}',lambda: c.execute(f"select count(*), max(id) from (select id, {B.format(w,int(m=='all'))} r from hn) where r is not null").fetchone())
    for w in RANK: show(f'rank {w}',lambda: c.execute(f"select id, {B.format(w,0)} r from hn order by r desc nulls last limit 10").fetchone())
elif E=='tantivy':
    import tantivy,pyarrow.parquet as pq
    b=tantivy.SchemaBuilder(); b.add_integer_field('id',stored=True,fast=True); b.add_text_field('text',stored=False,index_option='position'); sc=b.build()
    if new:
        t=time.time(); ix=tantivy.Index(sc,D); w=ix.writer(2_000_000_000,4)
        for f in FILES:
            for r in pq.ParquetFile(f).iter_batches(50_000,columns=['id','text']):
                for i,x in zip(r['id'].to_pylist(),r['text'].to_pylist()): w.add_document(tantivy.Document(id=i,text=x or ''))
        w.commit(); w.wait_merging_threads(); told('index, through Python',t)
    ix=tantivy.Index(sc,D); ix.reload(); s=ix.searcher(); print(tantivy.__version__,f'index: {size(D):.0f} MB,',s.num_segments,'segments')
    Q={'any':lambda w:w,'all':lambda w:' AND '.join(w.split()),'phrase':lambda w:f'"{w}"'}
    for m,w in FIND: show(f'{m} {w}',lambda: s.search(ix.parse_query(Q[m](w),['text']),1,count=True).count)
    def top(w): r=s.search(ix.parse_query(w,['text']),10,count=False).hits; return s.doc(r[0][1])['id'][0],round(r[0][0],4)
    for w in RANK: show(f'rank {w}',lambda: top(w))
elif E=='iceblood':
    B=sys.argv[2]; m=D+'/hn/metadata'
    if new:
        os.makedirs(m); shutil.copy(sorted(glob.glob(SRC+'/metadata/*.metadata.json'))[-1],m+'/v1.metadata.json'); open(m+'/version-hint.text','w').write('1')
        t=time.time(); subprocess.run([B,'--folder',D,'create index on hn using text (text)'],check=True,capture_output=True); told('index',t)
    # The table's own place is where it was made, so the index lies there.
    P=set(re.findall(r'"statistics-path":"file://([^"]+)"',open(m+'/v2.metadata.json').read())); print(f'index: {sum(map(os.path.getsize,P))/1e6:.0f} MB')
    def runs(name,sql):
        r=subprocess.run([B,'--workers','4','--folder',D,'--repeat',str(K+1),sql],capture_output=True,text=True); x=r.stdout+r.stderr
        ts=[int(n)/1000 for n in re.findall(r'time_us=(\d+)',x)]; assert len(ts)==K+1,x
        print(f'{name}: {r.stdout.splitlines()[1].replace(","," ")} first {ts[0]:.0f} ms, then {min(ts[1:]):.1f} ms',flush=True)
    F={'any':'hasAnyTokens','all':'hasAllTokens','phrase':'hasPhrase'}
    for k,w in FIND: runs(f'{k} {w}',f"select count(*), max(id) from hn where {F[k]}(text, '{w}')")
    for w in RANK: runs(f'rank {w}',f"select id, bm25(text, '{w}') r from hn order by r desc nulls last limit 10")
else: sys.exit('no such engine')
