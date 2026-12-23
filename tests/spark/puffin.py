"""Puffin files between Spark and iceblood: iceblood's search indexes on tables that Spark changes and cleans up, and the statistics
of tables and partitions that each of them makes, which have to say the same.
puffin.py ICEBLOOD [SEED]"""
import sys,random,re,urllib.request,time
from lab import *
bin=sys.argv[1]; seed=int(sys.argv[2]) if len(sys.argv)>2 else 1; R=random.Random(seed); L=Lab(bin)
WORDS=[a+b for a in ('re','un','de','co','ex') for b in ('fund','load','tail','late','port','mark')]
def meta(t): return json.load(urllib.request.urlopen(f'{L.uri}/v1/namespaces/d/tables/{t}'))['metadata']
def files(t): return {x['statistics-path'].replace('file:','') for x in meta(t).get('statistics',[])}
key=0
def rows(n):
    global key; out=[]
    for _ in range(n): key+=1; out.append((key,' '.join(R.choice(WORDS) for _ in range(R.randint(1,9))),[R.randint(-8,8)/4 for _ in range(4)]))
    return out
def put(who,n):
    rs=rows(n); a='array' if who=='spark' else ''
    getattr(L,who)('insert into d.t values '+', '.join(f"({k}, '{s}', {'cast(array('+', '.join(map(str,v))+') as array<float>)' if who=='spark' else str(v)+'::float[]'})" for k,s,v in rs))
def ask(what):
    "The index may change how the answer is found, never the answer; and Spark still reads the table."
    w=R.sample(WORDS,2); v=[R.randint(-8,8)/4 for _ in range(4)]
    q=f"select id, round(bm25(body, '{w[0]} {w[1]}'), 5) from d.t where bm25(body, '{w[0]} {w[1]}') > 0"
    L.same(f'{what}: {q}',('with index',L.ice(q)),('without',L.ice(q,'--without','text-index')))
    # Looking at all lists of the index finds all that are near.
    q=f"select round(f(v, {v}::float[4]), 4) d from d.t order by f(v, {v}::float[4]) limit 7"
    L.same(f'{what}: {q}',('with index',L.ice(q.replace(f'f(v, {v}::float[4]) l',f'approx_array_distance(v, {v}, 9999) l').replace('f(','array_distance('))),('without',L.ice(q.replace('f(','array_distance('))))
    L.same(what,('iceblood',L.ice('select id, body, to_json(v) from d.t')),('spark',L.spark('select id, body, to_json(v) from d.t')))
def used():
    "How many data files the text index answered for, in place of reading them."
    r=subprocess.run([bin,'--stats',f"select count(*) from d.t where bm25(body, '{WORDS[0]}') > 0"],capture_output=True,text=True,env={**os.environ,'ICEBERG_CATALOG_URI':L.uri})
    return int(re.search(r'answered: (\d+)',r.stdout+r.stderr)[1])
def there(what):
    gone=[f for f in files('t') if not os.path.exists(f)]
    if gone: L.fail(what,f'the table names files that are gone: {gone}')
def old(t):
    "Spark leaves files alone that are younger than a day."
    for d,_,fs in os.walk(f'{L.W}/d/{t}'):
        for f in fs: os.utime(os.path.join(d,f),(time.time()-9*86400,)*2)
L.ice("create table d.t (id bigint, body varchar, v float[4]) with ('format-version'='3')"); put('ice',200); put('spark',100)
L.ice('create index on d.t using text (body)'); L.ice("create index on d.t using ivf (v)")
ask('new indexes'); print('data files that the index answers for:',used(),len(files('t')),'Puffin files')
put('spark',50); ask('after an insert by Spark'); there('insert'); print('data files that the index answers for:',used())
L.spark('delete from d.t where id % 7 = 0'); ask('after a delete by Spark'); print('data files that the index answers for:',used())
L.spark("update d.t set body = concat(body, ' refund') where id % 11 = 0"); ask('after an update by Spark'); print('data files that the index answers for:',used())
L.spark("call l.system.rewrite_manifests('d.t')"); ask('after new manifests by Spark'); print('data files that the index answers for:',used())
L.ice('reindex d.t'); ask('after a reindex'); print('data files that the index answers for:',used(),len(files('t')),'Puffin files')
L.spark("call l.system.compute_table_stats(table => 'd.t', columns => array('id','body'))"); ask('after statistics by Spark'); there('statistics'); print('data files that the index answers for after statistics by Spark:',used())
L.ice('reindex d.t'); L.ice("call system.compute_table_stats('d.t')"); ask('after statistics by iceblood'); print('data files that the index answers for after statistics by iceblood:',used())
put('spark',5); L.spark("call l.system.expire_snapshots(table => 'd.t', older_than => timestamp '2100-01-01 00:00:00', retain_last => 1)"); there('expiry by Spark'); ask('after expiry by Spark'); print('data files that the index answers for after expiry by Spark:',used(),len(files('t')),'Puffin files')
L.ice('reindex d.t'); old('t'); L.spark("call l.system.remove_orphan_files(table => 'd.t')"); there('orphans by Spark'); ask('after Spark removed orphans'); print('data files that the index answers for:',used())
L.spark("call l.system.rewrite_data_files(table => 'd.t', options => map('rewrite-all','true'))"); ask('after compaction by Spark'); L.ice('reindex d.t'); ask('and a reindex'); print('data files that the index answers for:',used())
old('t'); L.ice("call system.remove_orphan_files('d.t')"); L.ice("call system.expire_snapshots(table => 'd.t', older_than => timestamp '2100-01-01 00:00:00', retain_last => 1)"); there('clean up by iceblood'); ask('after iceblood cleaned up')

# Numbers of distinct values: both make Theta sketches with the same hash.
T={'a':'int','b':'bigint','c':'varchar','d':'decimal(12,2)','e':'double','f':'date','g':'timestamptz','h':'boolean','i':'real'}
L.ice(f"create table d.s (p int, {', '.join(k+' '+v for k,v in T.items())}) partitioned by (p)")
for _ in range(3):
    L.ice('insert into d.s values '+', '.join(f"({R.randint(0,3)}, {R.randint(0,400)}, {R.randint(-10**12,10**12)}, 'w{R.randint(0,300)}', {R.randint(-900,900)/100}, {R.randint(0,90)/8}::double, date '2024-01-01' + {R.randint(0,300)}, timestamptz '2024-01-01 00:00:{R.randint(10,59)}+00', {R.choice(['true','false','null'])}, {R.randint(0,50)/2}::real)" for _ in range(700)))
def ndv(): m=meta('s'); return {(tuple(b['fields']),b['type']):b['properties'].get('ndv') for x in m['statistics'] if x['snapshot-id']==m['current-snapshot-id'] for b in x['blob-metadata']}
L.spark("call l.system.compute_table_stats('d.s')"); a=ndv(); L.ice("call system.compute_table_stats('d.s')"); b=ndv()
print('ndv by Spark   ',a); print('ndv by iceblood',b)
if a!=b: L.fail('distinct values',f'{a} by Spark, {b} by iceblood')
import pyarrow.parquet as pq
def parts():
    m=meta('s'); f=[x for x in m['partition-statistics'] if x['snapshot-id']==m['current-snapshot-id']][0]['statistics-path'].replace('file:','')
    t=pq.read_table(f); return t.schema.names,sorted(str(tuple(r.values())) for r in t.to_pylist())
L.spark("call l.system.compute_partition_stats('d.s')"); a=parts(); L.ice("delete from d.s where a = 1"); L.ice("call system.compute_partition_stats('d.s')"); b=parts(); L.spark("insert into d.s select * from d.s where a = 2"); L.spark("call l.system.compute_partition_stats('d.s')"); c=parts(); L.ice("call system.compute_partition_stats('d.s')"); d=parts()
if a[0]!=b[0]: L.fail('partition statistics',f'columns {a[0]} by Spark, {b[0]} by iceblood')
if c!=d: L.fail('partition statistics','\n   '.join(f'{x} by Spark, {y} by iceblood' for x,y in zip(c[1],d[1]) if x!=y))
L.same('partitions',('iceblood',L.ice('select partition.p, record_count, file_count from d.s.partitions')),('spark',L.spark('select partition.p, record_count, file_count from d.s.partitions')))
L.end(f'seed {seed}:')
