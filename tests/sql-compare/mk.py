from place import TESTS
import random,datetime as D,decimal,os,shutil,pyarrow as pa,pyarrow.parquet as pq
from pyiceberg.catalog.sql import SqlCatalog
R=random.Random(5)
W=['a','b','ab','abc','B','','zed','Ünï',"o'k",'a b','%','abcd','long text that goes on for a while']
def tab(n,nulls,span,sort):
    o=lambda f: None if R.random()<nulls else f()
    base=D.date(2023,11,1)
    rows=[dict(id=i,k=o(lambda:R.randrange(-5,span)),g=o(lambda:R.randrange(4)),d=o(lambda:base+D.timedelta(days=R.randrange(span*3))),ts=o(lambda:D.datetime(2023,12,30)+D.timedelta(seconds=R.randrange(span*40000),microseconds=R.choice([0,0,500000]))),
      m=o(lambda:decimal.Decimal(R.randrange(-5000,9000)).scaleb(-2)),x=o(lambda:R.choice([0.0,1.5,-2.25,R.randrange(-40,90)/8])),s=o(lambda:R.choice(W)),b=o(lambda:R.random()<.5)) for i in range(n)]
    if sort: rows.sort(key=lambda r:(r['d'] is None,r['d'] or base))
    for i,r in enumerate(rows): r['id']=i
    return rows
S=pa.schema([('id',pa.int64()),('k',pa.int64()),('g',pa.int32()),('d',pa.date32()),('ts',pa.timestamp('us')),('m',pa.decimal128(9,2)),('x',pa.float64()),('s',pa.string()),('b',pa.bool_())])
w=f'{TESTS}/fuzz/lake'; shutil.rmtree(w,ignore_errors=True); os.makedirs(w)
cat=SqlCatalog('x',uri=f'sqlite:///{w}/cat.db',warehouse=f'file://{w}'); cat.create_namespace('m')
for name,n,nl,sp,so,parts in (('t1',40,.15,12,False,3),('t2',25,.1,9,False,1),('t3',9000,.05,300,True,6),('t4',0,0,1,False,0),('t5',6000,0,2500,False,2)):
    a=pa.Table.from_pylist(tab(n,nl,sp,so),schema=S); pq.write_table(a,f'{w}/{name}.parquet')
    ice=cat.create_table(f'm.{name}',S,location=f'file://{w}/{name}',properties={'write.parquet.row-group-limit':'700'})
    for p in range(parts):
        q=n*p//parts; ice.append(a.slice(q,n*(p+1)//parts-q))
    md=cat.load_table(f'm.{name}').metadata_location.replace('file://','')
    shutil.copy(md,f'{w}/{name}/metadata/v1.metadata.json'); open(f'{w}/{name}/metadata/version-hint.text','w').write('1')
