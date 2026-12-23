s=open(__import__('os').path.dirname(__import__('os').path.abspath(__file__))+'/d.py').read(); i=s.index("rng=np")
exec(s[:i].replace('/lake/dec','/lake/eqd').replace('/c.db','/e.db'))
import json, uuid
from pyiceberg.manifest import *
from pyiceberg.manifest import ManifestWriterV2, write_manifest_list
from pyiceberg.typedef import Record
rng=np.random.default_rng(5); N=300000
def tab(k):
    st=[None if i%997==0 else ['DONE','OPEN','LATE'][min(i//100000,2)]+('X' if i%5003==0 else '') for i in range(N)]
    return pa.table({'id':np.arange(N)+k*N,'st':pa.array(st,pa.string()),'r':rng.integers(0,1000,N),'x':rng.random(N),'k2':pa.array([None if i%1000==1 else int(i%700) for i in range(N)],pa.int64())})
try: cat.drop_table('n.lineitem')
except Exception: pass
t=cat.create_table('n.lineitem',schema=tab(0).schema,location='s3://lake/eqd/lineitem',properties={'write.parquet.row-group-limit':'100000','write.parquet.page-row-limit':'2000'})
for k in range(3): t.append(tab(k))
sch=t.schema(); ids={f.name:f.field_id for f in sch.fields}
L='s3://lake/eqd/lineitem/'; P=root+'/lineitem/'
def eq(cols,tb,name):
    flds=[pa.field(c,tb.schema.field(c).type,True,{b'PARQUET:field_id':str(ids[c]).encode()}) for c in cols]
    f='data/'+name+'.parquet'; _W(P+f,pa.schema(flds)).__class__
    pq.write_table(pa.table([tb[c] for c in cols],schema=pa.schema(flds)),P+f)
    return DataFile.from_args(content=DataFileContent.EQUALITY_DELETES,file_path=L+f,file_format=FileFormat.PARQUET,partition=Record(),record_count=len(tb),file_size_in_bytes=os.path.getsize(P+f),column_sizes={},value_counts={},null_value_counts={},nan_value_counts={},lower_bounds={},upper_bounds={},key_metadata=None,split_offsets=None,equality_ids=[ids[c] for c in cols],sort_order_id=None)
dels=[eq(['id'],pa.table({'id':np.arange(0,900000,7)}),'d1'),
      eq(['st'],pa.table({'st':pa.array(['OPENX'])}),'d2'),
      eq(['r','k2'],pa.table({'r':pa.array(list(range(0,1000,3))*2),'k2':pa.array([5]*334+[None]*334,pa.int64())}),'d3')]
class DW(ManifestWriterV2):
    def content(self): return ManifestContent.DELETES
    @property
    def _meta(self): return {**super()._meta,'content':'deletes'}
io=t.io; sid=int(rng.integers(1<<40,1<<50)); seq=t.metadata.last_sequence_number+1
mf=L+'metadata/'+str(uuid.uuid4())+'-m0.avro'
import inspect
a=inspect.signature(ManifestWriterV2.__init__).parameters
kw=dict(spec=t.spec(),schema=sch,output_file=io.new_output(mf),snapshot_id=sid)
if 'avro_compression' in a: kw['avro_compression']='deflate'
w=DW(**kw)
with w:
    for d in dels: w.add_entry(ManifestEntry.from_args(status=ManifestEntryStatus.ADDED,snapshot_id=sid,sequence_number=None,file_sequence_number=None,data_file=d))
man=w.to_manifest_file()
cur=t.current_snapshot(); ml=L+f'metadata/snap-{sid}.avro'
b=inspect.signature(write_manifest_list).parameters
kw=dict(format_version=2,output_file=io.new_output(ml),snapshot_id=sid,parent_snapshot_id=cur.snapshot_id,sequence_number=seq)
if 'avro_compression' in b: kw['avro_compression']='deflate'
with write_manifest_list(**kw) as lw: lw.add_manifests([man]+cur.manifests(io))
t.refresh(); mp=t.metadata_location.replace('s3://lake',S3+'/lake'); m=json.load(open(mp))
m['last-sequence-number']=seq; m['current-snapshot-id']=sid
sn=dict(m['snapshots'][-1]); sn.update({'snapshot-id':sid,'parent-snapshot-id':cur.snapshot_id,'sequence-number':seq,'manifest-list':ml,'summary':{'operation':'delete'}}); m['snapshots'].append(sn)
m.get('refs',{}).get('main',{})['snapshot-id']=sid
json.dump(m,open(P+'metadata/v1.metadata.json','w')); open(P+'metadata/version-hint.text','w').write('1'); print('ok')
