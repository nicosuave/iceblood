from place import TESTS
import os,shutil,random,subprocess,sys,duckdb,decimal,pyarrow as pa
from pyiceberg.catalog.sql import SqlCatalog
from pyiceberg.transforms import *
D=decimal.Decimal; decimal.getcontext().prec=60; rnd=random.Random(3); W=f'{TESTS}/dpart'; shutil.rmtree(W,ignore_errors=True); os.makedirs(W)
c=SqlCatalog('c',uri=f'sqlite:///{W}/c.db',warehouse=W); c.create_namespace('d'); con=duckdb.connect()
vals=[D(x).scaleb(-2) for x in [0,1,-1,2**63-1,2**63,-2**63,-2**63-1,10**30,-10**30,12345,99]]
n=5000; t=pa.table({'id':pa.array(range(n),pa.int64()),'b':pa.array([rnd.choice(vals+[None]) for _ in range(n)],pa.decimal128(38,2))}); con.register('t',t)
bad=0
for nm,tr in [('i',IdentityTransform()),('bk',BucketTransform(4)),('tr',TruncateTransform(100))]:
    tb=c.create_table('d.'+nm,schema=t.schema)
    with tb.update_spec() as u: u.add_field('b',tr,'p')
    try: tb.append(t)
    except Exception as e: print(nm,'pyiceberg cannot write',str(e)[:80]); continue
    m=c.load_table('d.'+nm).metadata_location; open(os.path.dirname(m)+'/version-hint.text','w').write(os.path.basename(m)[:-14])
    for v in vals+[D(5)]:
        for op in ['=','<=','>','<>','in']:
            w=f'b {op} {v:f}' if op!='in' else f'b in ({v:f},0.99)'
            q=f'select count(*),sum(id),min(b),count(b) from {nm} where {w}'
            r=subprocess.run([sys.argv[1],'--warehouse',W+'/d',q],env={},capture_output=True,text=True); g=(r.stdout.strip().split('\n')[1:] or [r.stderr[:150]])[0]
            e=','.join('NULL' if x is None else format(x,'f') if isinstance(x,D) else str(x) for x in con.execute(q.replace(f'from {nm}','from t')).fetchone())
            if g!=e: bad+=1; print(nm,w,g,'|',e) if bad<8 else 0
    r=subprocess.run([sys.argv[1],'--warehouse',W+'/d',f'select b,count(*) from {nm} group by b order by b nulls last'],env={},capture_output=True,text=True).stdout.strip().split('\n')[1:]
    e=[f"{'NULL' if a is None else format(a,'f')},{k}" for a,k in con.execute('select b,count(*) from t group by b order by b nulls last').fetchall()]
    print(nm,r==e)
print('bad',bad)
sys.exit(bool(bad))
