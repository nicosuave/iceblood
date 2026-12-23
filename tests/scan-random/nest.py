from place import TESTS
import os,shutil,random,subprocess,sys,duckdb,pyarrow as pa,pyarrow.parquet as pq
from pyiceberg.catalog.sql import SqlCatalog
W=f'{TESTS}/nest'; shutil.rmtree(W,ignore_errors=True); os.makedirs(W+'/raw')
c=SqlCatalog('c',uri=f'sqlite:///{W}/c.db',warehouse=W); c.create_namespace('d'); con=duckdb.connect(); rnd=random.Random(5)
F=lambda n,t,o=True: pa.field(n,t,nullable=o)
names=[]
for v,(o1,o2,o3) in enumerate([(1,1,1),(1,0,1),(0,1,0),(1,1,0),(0,0,1),(1,0,0)]):
  sch=pa.schema([F('id',pa.int64(),False),F('l',pa.list_(pa.struct([F('q',pa.int32())]))),
    F('st',pa.struct([F('a',pa.int64(),o3),F('s',pa.string(),o3),F('in',pa.struct([F('d',pa.float64(),o3),F('k',pa.int32()),F('m',pa.map_(pa.string(),pa.int32())),F('t',pa.string())]),o2)]),o1),F('z',pa.int32())])
  n=30000; rows=[]; p=rnd.choice([.02,.5])
  N=lambda o,x: None if o and rnd.random()<p else x
  for i in range(n):
    rows.append(dict(id=i,l=N(1,[{'q':j} for j in range(rnd.randrange(4))]),st=N(o1,{'a':N(o3,i//7),'s':N(o3,f's{i%50}'),'in':N(o2,{'d':N(o3,i/8),'k':N(1,rnd.randrange(100)),'m':N(1,[('k',1)]),'t':N(1,f't{rnd.randrange(9999)}')})}),z=N(1,i%13)))
  t=pa.Table.from_pylist(rows,schema=sch)
  for w in('1.0','2.0','ids'):
    nm=f'n{v}_{w[0]}'; tb=c.create_table('d.'+nm,schema=sch)
    if w=='ids': tb.append(t); f=tb.inspect.files()['file_path'][0].as_py()
    else:
      f=f'{W}/raw/{nm}.parquet'; pq.write_table(t,f,data_page_version=w,data_page_size=4000,row_group_size=11000,write_page_index=True,use_dictionary=rnd.choice([True,False,['st.s']]),compression='zstd'); tb.add_files([f])
    m=c.load_table('d.'+nm).metadata_location; open(os.path.dirname(m)+'/version-hint.text','w').write(os.path.basename(m)[:-len('.metadata.json')])
    con.execute(f"create view {nm} as select * from read_parquet('{f}')"); names.append(nm)
cols=['id','z','st.a','st.s','st."in".d','st."in".k','st."in".t']; num=[0,1,2,4,5]
def pred():
    k=rnd.randrange(7); c=cols[k]
    if rnd.random()<.15: return f'{c} is {rnd.choice(["","not "])}null'
    if k in(3,6): return f"{c} {rnd.choice(['=','<>','>'])} '{rnd.choice(['s7','s33','t12','t5000','zz'])}'"
    hi={0:30000,1:13,2:4300,4:3750,5:100}[k]; a=rnd.randrange(hi); return rnd.choice([f'{c} = {a}',f'{c} < {a}',f'{c} between {a} and {a+hi//50}'])
bad=0; Q=int(sys.argv[2])
for i in range(Q):
    w=' and '.join(pred() for _ in range(rnd.randrange(3))) or '1=1'; nm=rnd.choice(names)
    if rnd.random()<.5: q=f"select count(*),"+','.join(f'count({x}),min({x}),max({x})' for x in rnd.sample(cols,3))+f" from {nm} where {w}"
    elif rnd.random()<.5: q=f"select {','.join(rnd.sample(cols,3))},id from {nm} where {w} order by id limit 20"
    else: q=f"select st.s,count(*),sum(st.a),sum(z) from {nm} x where {w} group by 1 order by 1 nulls last"
    r=subprocess.run([sys.argv[1],'--warehouse',W+'/d',q],env={'PATH':'/usr/bin'},capture_output=True,text=True)
    want=[['NULL' if x is None else str(x) for x in y] for y in con.execute(q).fetchall()]; got=[l.split(',') for l in r.stdout.strip().split('\n')[1:]]
    if got!=want: bad+=1; print('BAD',q,'\n',want[:2],got[:2],r.stderr[:200]) if bad<6 else 0
print(Q,'queries',bad,'wrong')
sys.exit(bool(bad))
