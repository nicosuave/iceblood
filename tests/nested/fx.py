from place import DATA,S3SIM
import sys,os,atexit,socket,subprocess,shutil,struct,zlib,uuid,time,random
import pyarrow as pa, pyarrow.parquet as pq, pyarrow.compute as pc
from pyiceberg.catalog.memory import InMemoryCatalog
from pyiceberg.partitioning import PartitionSpec,PartitionField
from pyiceberg.transforms import *
from pyiceberg.manifest import *
import pyiceberg.manifest as M
from pyiceberg.table.snapshots import Snapshot,Summary,Operation
from pyiceberg.typedef import Record
from pyroaring import BitMap
R=DATA
cat=InMemoryCatalog('t',**{'warehouse':'s3://wh','py-io-impl':'mapio.MapIO'})
cat.create_namespace('d')
def load(p): 
    t=pq.read_table(p); return t.cast(pa.schema([pa.field(f.name,pa.string() if f.type==pa.string_view() else f.type,nullable=f.nullable) for f in t.schema]))
def mk(name,tab,spec=None,props={}):
    shutil.rmtree(R+'wh/'+name,ignore_errors=True)
    t=cat.create_table('d.'+name,tab.schema,location='s3://wh/'+name,properties={'write.parquet.compression-codec':'zstd',**props})
    if spec:
        with t.update_spec() as u:
            for s in spec: u.add_field(*s)
    return t
def pin(t):
    # what a filesystem catalog would leave: one stable name for the current metadata
    d=R+'wh/'+t.name()[-1]+'/metadata/'
    shutil.copy(R+t.metadata_location[5:],d+'v1.metadata.json'); open(d+'version-hint.text','w').write('1')
class DelW(ManifestWriterV2):
    def content(self): return ManifestContent.DELETES
    @property
    def _meta(self): return {**super()._meta,'content':'deletes'}

import json, pyiceberg.io.pyarrow as PA
_PW=pq.ParquetWriter
class PW(_PW):
    def __init__(self,*a,**k):
        if MODERN: k.update(write_page_index=True,store_decimal_as_integer=True)
        super().__init__(*a,**k)
MODERN=True
pq.ParquetWriter=PW
class DelW3(DelW):
    @property
    def version(self): return 3
    def new_writer(self):
        return AvroOutputFile(output_file=self._output_file,file_schema=self._with_partition(3),record_schema=self._with_partition(3),schema_name='manifest_entry',metadata=self._meta)
class Work:
    """Edits a table's metadata by hand to add snapshots pyiceberg can't write."""
    def __init__(s,t):
        s.t=t; s.name=t.name()[-1]; s.md=json.loads(open(R+t.metadata_location[5:]).read()); cur=t.current_snapshot()
        s.man=list(cur.manifests(t.io)); s.sid=cur.snapshot_id; s.ts=cur.timestamp_ms; s.seq=t.metadata.last_sequence_number; s.v=2
    def files(s): return [e.data_file for m in s.man if m.content==ManifestContent.DATA for e in m.fetch_manifest_entry(s.t.io)]
    def path(s,x): return f's3://wh/{s.name}/{x}'
    def commit(s,files,spec=None):
        s.parent=s.sid; s.sid=random.getrandbits(62); s.seq+=1; s.ts+=1000
        with (DelW3 if s.v==3 else DelW)(spec or s.t.spec(),s.t.schema(),s.t.io.new_output(s.path(f'metadata/del-{s.sid}.avro')),s.sid,'gzip') as w:
            for f in files: w.add_entry(ManifestEntry.from_args(s.v,status=ManifestEntryStatus.ADDED,snapshot_id=s.sid,data_file=f))
        s.man.append(w.to_manifest_file()); s.write_list()
    def write_list(s):
        ml=s.path(f'metadata/snap-{s.sid}.avro')
        W=ManifestListWriterV2(s.t.io.new_output(ml),s.sid,s.parent,s.seq,'gzip')
        with W as w:
            out=[w.prepare_manifest(m) for m in s.man]; s.man=out
            w.add_manifests(out)
        s.md['snapshots'].append({'snapshot-id':s.sid,'parent-snapshot-id':s.parent,'sequence-number':s.seq,'timestamp-ms':s.ts,'manifest-list':ml,'summary':{'operation':'delete'},'schema-id':s.md['current-schema-id']})
    def finish(s):
        m=s.md; m['current-snapshot-id']=s.sid; m['last-sequence-number']=s.seq; m['last-updated-ms']=s.ts; m['format-version']=s.v
        m['refs']={'main':{'snapshot-id':s.sid,'type':'branch'}}; m.pop('snapshot-log',None); m.pop('metadata-log',None)
        if s.v==3:
            n=0; m['next-row-id']=0
            for x in m['snapshots']: x['first-row-id']=n; x['added-rows']=0
        d=R+f'wh/{s.name}/metadata/'
        json.dump(m,open(d+'v1.metadata.json','w')); open(d+'version-hint.text','w').write('1')
    def put(s,name,tab,**k):
        p=s.path('data/'+name); _w=pq.write_table(tab,R+p[5:],**k); return p,os.path.getsize(R+p[5:])
    def dele(s,content,p,size,n,part,lo=None,hi=None,**k):
        return DataFile.from_args(s.v,content=content,file_path=p,file_format=k.pop('fmt',FileFormat.PARQUET),partition=part,record_count=n,file_size_in_bytes=size,lower_bounds=lo,upper_bounds=hi,**k)
def ids(names,types,fid): return pa.schema([pa.field(n,t,nullable=False,metadata={'PARQUET:field_id':str(i)}) for n,t,i in zip(names,types,fid)])
POS=ids(['file_path','pos'],[pa.string(),pa.int64()],[2147483546,2147483545])
def store():
    """Serves the buckets with s3sim until the script ends; answers the settings iceblood needs to read them."""
    with socket.socket() as k: k.bind(('127.0.0.1',0)); port=k.getsockname()[1]
    p=subprocess.Popen([S3SIM,'--port',str(port),DATA],stdout=subprocess.DEVNULL); atexit.register(p.kill); time.sleep(.5)
    return dict(AWS_ENDPOINT_URL=f'http://127.0.0.1:{port}',AWS_ACCESS_KEY_ID='x',AWS_SECRET_ACCESS_KEY='y',AWS_REGION='us-east-1')
