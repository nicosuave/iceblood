s=open(__import__('os').path.dirname(__import__('os').path.abspath(__file__))+'/d.py').read(); i=s.index("rng=np")
exec(s[:i].replace('/lake/dec','/lake/nest').replace('/c.db','/n.db'))
N=30000
def tab(k):
    r=range(N)
    return pa.table({'id':np.arange(N)+k*N,
     'l':pa.array([None if (k==1 and i%7==0) else ([] if i%5==0 else [i,None] if k==2 else [i]) for i in r],pa.list_(pa.int64())),
     's':pa.array([None if (k==1 and i%9==0) else {'a':None if (k==2 and i%4==0) else i,'t':None if (k==0 and i%6==0) else ('DONE' if k==3 else 'x%d'%(i%50))} for i in r],pa.struct([('a',pa.int64()),('t',pa.string())])),
     't':pa.array([None if (k==2 and i>25000) else 'DONE' if k!=1 else 'OPEN%d'%i for i in r],pa.string())})
os.makedirs(root+'/lineitem/data',exist_ok=True)
try: cat.drop_table('n.lineitem')
except Exception: pass
t=cat.create_table('n.lineitem',schema=tab(0).schema,location='s3://lake/nest/lineitem',properties={'write.parquet.row-group-limit':'10000','write.parquet.page-row-limit':'1000'})
for k in range(4): t.append(tab(k))
m=t.metadata_location; v=m.split('/')[-1]; d=root+'/lineitem/metadata/'
shutil.copy(d+v,d+'v1.metadata.json'); open(d+'version-hint.text','w').write('1'); print('ok')
