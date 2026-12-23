from place import TESTS
import numpy as np,pyarrow as pa,pyarrow.parquet as pq,os,shutil,random,subprocess,duckdb,sys,glob,csv,io
from pyiceberg.catalog.sql import SqlCatalog
w=f'{TESTS}/onegroup/lake'; n=700000; R=np.random.default_rng(1); N=['v1','v2','plain']
if not os.path.exists(w+'/v2'):
    os.makedirs(w,exist_ok=True); cat=SqlCatalog('x',uri=f'sqlite:///{w}/cat.db',warehouse=f'file://{w}'); cat.create_namespace('m')
    m=lambda p:R.random(n)<p
    a=pa.table(dict(id=np.arange(n),s=pa.array(np.char.add('s',R.integers(0,400000,n).astype(str)),mask=m(.1)),few=pa.array(np.char.add('f',R.integers(0,50,n).astype(str)),mask=m(.02)),x=pa.array(R.integers(-10**12,10**12,n),mask=m(.3)),d=pa.array(R.random(n)),k=pa.array(np.sort(R.integers(0,1000,n))),z=pa.array([None]*n,pa.int64())))
    for t in N:
        ice=cat.create_table(f'm.{t}',a.schema,location=f'file://{w}/{t}',properties={'write.parquet.row-group-limit':'2000000','write.parquet.compression-codec':'zstd'}); ice.append(a)
        f=glob.glob(f'{w}/{t}/data/*.parquet')[0]
        # The same rows in other page layouts. pyiceberg can't write these, and the manifest's size is only a hint.
        tb=pq.read_table(f)
        pq.write_table(tb.replace_schema_metadata(tb.schema.metadata),f,row_group_size=n,compression='zstd',data_page_version='2.0' if t=='v2' else '1.0',use_dictionary=t!='plain',data_page_size=200000)
        md=cat.load_table(f'm.{t}').metadata_location.replace('file://',''); shutil.copy(md,f'{w}/{t}/metadata/v1.metadata.json'); open(f'{w}/{t}/metadata/version-hint.text','w').write('1')
c=duckdb.connect(); B=sys.argv[1]; r=random.Random(int(sys.argv[2])); ok=bad=0
for t in N: c.execute(f"create view {t} as from '{w}/{t}/data/*.parquet'")
for i in range(int(sys.argv[3])):
    t=r.choice(N); a=r.sample(['count(*)','count(s)','min(s)','max(s)','sum(x)','min(x)','count(z)','count(few)','sum(id)','max(id)','count(distinct few)','sum(k)','max(few)','sum(length(s))'],r.randrange(1,5))
    p=r.sample([f'k={r.randrange(1000)}',f'k<{r.randrange(1000)}',f'x>{r.randrange(-10**12,10**12)}',f"few in ('f{r.randrange(50)}','f3')",f"s like 's{r.randrange(100)}%'",'x is null','s is not null',f'id%{r.randrange(2,9)}=1',f'id between {r.randrange(n)} and {r.randrange(n)}','d<0.01'],r.randrange(0,3))
    g=r.choice(['','','few','k']); q=f"select {g+', ' if g else ''}{', '.join(a)} from {t}{' where '+' and '.join(p) if p else ''}{' group by '+g if g else ''}"
    f=lambda rows: sorted([['NULL' if v is None else str(v) for v in x] for x in rows])
    o=subprocess.run([B,'--warehouse',w,q],capture_output=True,text=True); got=f(list(csv.reader(io.StringIO(o.stdout)))[1:]); want=f(c.execute(q).fetchall())
    if got==want: ok+=1
    else: bad+=1; print('BAD',q,got[:2],want[:2],o.stderr[:200])
print('ok',ok,'bad',bad)
sys.exit(bool(bad))
