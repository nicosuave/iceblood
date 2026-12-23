# Makes fts/lake/docs in the temporary directory: 8 files of text with common and rare words, nulls, position and equality deletes. ARGS: rows per file.
import json,os,shutil,sys,tempfile,random,bisect,itertools,struct,pyarrow as pa,pyarrow.parquet as pq
from pyiceberg.catalog.sql import SqlCatalog
from pyiceberg.manifest import *
from pyiceberg.manifest import ManifestWriterV2
from pyiceberg.typedef import Record
N=int(sys.argv[1]) if len(sys.argv)>1 else 4000; F=8
R=random.Random(5); D=os.path.join(tempfile.gettempdir(),'fts'); w=D+'/lake'; shutil.rmtree(D,ignore_errors=True); os.makedirs(w)
V=[''.join(R.choice('abcdefghijklmnoprstuvwyz') for _ in range(R.randrange(1,9))) for _ in range(20000)]
# Forms of words before them, for stems.
E=random.Random(6)
for i in range(50,20000,3): V[i]=V[E.randrange(i)]+E.choice(['s','es','ed','ing','ly','ness','ation','ational','y','ies','er'])
V[3]='Éa'; V[7]='x1'; V[40]='東京'; V[90]='ケース'; V[300]='İz'; V[700]='ΣΟΦΙΑ'
C=list(itertools.accumulate(1/(i+2) for i in range(len(V))))
def word(): return V[bisect.bisect(C,R.random()*C[-1])]
SEP=[' ']*12+[', ','. ','-','_',"'",'\n','  ',' (','\u00a0','']
def doc():
    if R.random()<.03: return None
    if R.random()<.02: return ''
    out=''
    for _ in range(R.randrange(1,40)):
        x=word(); out+=(x.upper() if R.random()<.05 else x.capitalize() if R.random()<.1 else x)+R.choice(SEP)
    return out
S=pa.schema([('id',pa.int64()),('g',pa.int64()),('s',pa.string())])
rows=[(i,R.randrange(10),doc()) for i in range(N*F)]
T=lambda rs:pa.Table.from_pylist([dict(id=a,g=b,s=c) for a,b,c in rs],schema=S)
cat=SqlCatalog('x',uri=f'sqlite:///{D}/cat.db',warehouse=f'file://{w}'); cat.create_namespace('m')
ice=cat.create_table('m.docs',S,location=f'file://{w}/docs',properties={'format-version':'2','write.parquet.row-group-limit':'3000'})
for p in range(F): ice.append(T(rows[p*N:p*N+N]))
io=ice.io; snap=ice.current_snapshot(); ms=snap.manifests(io)
files=[e.data_file.file_path for m in ms for e in m.fetch_manifest_entry(io)]
at={pq.read_table(f.replace('file://',''),columns=['id']).column('id')[0].as_py()//N:f for f in files}
gone=set(); pos=sorted(R.sample(range(N),N//8)); gone|={N+x for x in pos}
pf=f'{w}/docs/data/pos.parquet'
ps=pa.schema([pa.field('file_path',pa.string(),False,{b'PARQUET:field_id':b'2147483546'}),pa.field('pos',pa.int64(),False,{b'PARQUET:field_id':b'2147483545'})])
pq.write_table(pa.table({'file_path':[at[1]]*len(pos),'pos':pos},schema=ps),pf)
eqs=R.sample(range(N*F),N//10); ef=f'{w}/docs/data/eq.parquet'; es=pa.schema([pa.field('id',pa.int64(),True,{b'PARQUET:field_id':b'1'})])
pq.write_table(pa.table({'id':sorted(eqs)},schema=es),ef); gone|=set(eqs)
class DW(ManifestWriterV2):
    def content(self): return ManifestContent.DELETES
    @property
    def _meta(self): return {**super()._meta,'content':'deletes'}
def df(content,path,cnt,eq,lo,hi):
    d=DataFile.from_args(content=content,file_path='file://'+path,file_format=FileFormat.PARQUET,partition=Record(),record_count=cnt,file_size_in_bytes=os.path.getsize(path),column_sizes={},value_counts={k:cnt for k in lo},null_value_counts={k:0 for k in lo},nan_value_counts={},lower_bounds=lo,upper_bounds=hi,split_offsets=None,equality_ids=eq,key_metadata=None,sort_order_id=None); d.spec_id=0; return d
seq=snap.sequence_number+1; p=f'{w}/docs/metadata/del-m0.avro'
with DW(ice.spec(),ice.schema(),io.new_output('file://'+p),snap.snapshot_id,'deflate') as mw:
    for d in (df(DataFileContent.POSITION_DELETES,pf,len(pos),None,{2147483546:at[1].encode()},{2147483546:at[1].encode()}),df(DataFileContent.EQUALITY_DELETES,ef,len(eqs),[1],{1:struct.pack('<q',min(eqs))},{1:struct.pack('<q',max(eqs))})):
        mw.add_entry(ManifestEntry.from_args(status=ManifestEntryStatus.ADDED,snapshot_id=snap.snapshot_id,sequence_number=None,file_sequence_number=None,data_file=d))
mf=mw.to_manifest_file(); lp=f'{w}/docs/metadata/snap-del.avro'
with write_manifest_list(2,io.new_output('file://'+lp),snap.snapshot_id,snap.parent_snapshot_id,seq,'deflate') as lw: lw.add_manifests([mf]+ms)
md=json.load(open(cat.load_table('m.docs').metadata_location.replace('file://','')))
for s in md['snapshots']:
    if s['snapshot-id']==md['current-snapshot-id']: s['manifest-list']='file://'+lp; s['sequence-number']=seq
md['last-sequence-number']=seq
json.dump(md,open(f'{w}/docs/metadata/v1.metadata.json','w')); open(f'{w}/docs/metadata/version-hint.text','w').write('1')
pq.write_table(T([r for r in rows if r[0] not in gone]),D+'/docs.parquet')
json.dump(V,open(D+'/vocab.json','w'))
