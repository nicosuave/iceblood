from place import TESTS
import json,os,shutil,sys,random,pyarrow as pa,pyarrow.parquet as pq
from pyiceberg.catalog.sql import SqlCatalog
from pyiceberg.manifest import *
from pyiceberg.manifest import ManifestWriterV2
from pyiceberg.typedef import Record
R=random.Random(3); w=f'{TESTS}/tx/dl'; shutil.rmtree(w,ignore_errors=True); os.makedirs(w)
cat=SqlCatalog('x',uri=f'sqlite:///{w}/cat.db',warehouse=f'file://{w}'); cat.create_namespace('m')
S=pa.schema([('id',pa.int64()),('s',pa.string()),('t',pa.string())]); n=9000
rows=[(i,R.choice('abcm')+R.choice('xyz'),R.choice('pqr')) for i in range(n)]
T=lambda rs:pa.Table.from_pylist([dict(id=a,s=b,t=c) for a,b,c in rs],schema=S)
ice=cat.create_table('m.u4',S,location=f'file://{w}/u4',properties={'format-version':'2'})
for p in range(3): ice.append(T(rows[p*3000:p*3000+3000]))
io=ice.io; snap=ice.current_snapshot(); ms=snap.manifests(io)
files=[(e.data_file.file_path,e.sequence_number) for m in ms for e in m.fetch_manifest_entry(io)]
at={}
for f,_ in files: at[pq.read_table(f.replace('file://','')).column('id')[0].as_py()//3000]=f
gone=set()
pos=sorted(R.sample(range(3000),500)); gone|={3000+x for x in pos}
pf=f'{w}/u4/data/pos.parquet'
ps=pa.schema([pa.field('file_path',pa.string(),False,{b'PARQUET:field_id':b'2147483546'}),pa.field('pos',pa.int64(),False,{b'PARQUET:field_id':b'2147483545'})])
pq.write_table(pa.table({'file_path':[at[1]]*500,'pos':pos},schema=ps),pf)
eqs=R.sample(range(n),400)+[7777777]; ef=f'{w}/u4/data/eq.parquet'; es=pa.schema([pa.field('id',pa.int64(),True,{b'PARQUET:field_id':b'1'})])
pq.write_table(pa.table({'id':sorted(eqs)},schema=es),ef); gone|=set(eqs)
import struct
class DW(ManifestWriterV2):
    def content(self): return ManifestContent.DELETES
    @property
    def _meta(self): return {**super()._meta,'content':'deletes'}
def df(content,path,cnt,eq,lo,hi):
    d=DataFile.from_args(content=content,file_path='file://'+path,file_format=FileFormat.PARQUET,partition=Record(),record_count=cnt,file_size_in_bytes=os.path.getsize(path),column_sizes={},value_counts={k:cnt for k in lo},null_value_counts={k:0 for k in lo},nan_value_counts={},lower_bounds=lo,upper_bounds=hi,split_offsets=None,equality_ids=eq,key_metadata=None,sort_order_id=None); d.spec_id=0; return d
seq=snap.sequence_number+1
p=f'{w}/u4/metadata/del-m0.avro'
with DW(ice.spec(),ice.schema(),io.new_output('file://'+p),snap.snapshot_id,'deflate') as mw:
    for d in (df(DataFileContent.POSITION_DELETES,pf,500,None,{2147483546:at[1].encode()},{2147483546:at[1].encode()}),df(DataFileContent.EQUALITY_DELETES,ef,401,[1],{1:struct.pack('<q',min(eqs))},{1:struct.pack('<q',max(eqs))})):
        mw.add_entry(ManifestEntry.from_args(status=ManifestEntryStatus.ADDED,snapshot_id=snap.snapshot_id,sequence_number=None,file_sequence_number=None,data_file=d))
mf=mw.to_manifest_file()
lp=f'{w}/u4/metadata/snap-del.avro'
with write_manifest_list(2,io.new_output('file://'+lp),snap.snapshot_id,snap.parent_snapshot_id,seq,'deflate') as lw: lw.add_manifests([mf]+ms)
md=json.load(open(cat.load_table('m.u4').metadata_location.replace('file://','')))
for s in md['snapshots']:
    if s['snapshot-id']==md['current-snapshot-id']: s['manifest-list']='file://'+lp; s['sequence-number']=seq
md['last-sequence-number']=seq
json.dump(md,open(f'{w}/u4/metadata/v1.metadata.json','w')); open(f'{w}/u4/metadata/version-hint.text','w').write('1')
pq.write_table(T([r for r in rows if r[0] not in gone]),f'{w}/u4.parquet')
