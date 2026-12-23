# keys.py BIN LAKE TABLE N [URL]: adds an equality delete file with N of a table's `id`s to it, as a CDC writer would, for timing searches of such a table. LAKE
# is a directory, which the table's metadata calls URL if that is given (a bucket that a simulated store serves from there). It writes the next version of the
# metadata, so putting version-hint.text back undoes it.
import json,os,struct,subprocess,sys,time,pyarrow as pa,pyarrow.parquet as pq
from pyiceberg.io.pyarrow import PyArrowFile,PyArrowFileIO
from pyarrow import fs
from pyiceberg.manifest import *
from pyiceberg.manifest import ManifestWriterV2
from pyiceberg.table.metadata import TableMetadataUtil
from pyiceberg.typedef import Record
B,lake,name,n=sys.argv[1],sys.argv[2],sys.argv[3],int(sys.argv[4])
lake=os.path.abspath(lake); url=sys.argv[5] if len(sys.argv)>5 else 'file://'+lake; m=f'{url}/{name}/metadata'
class Local(PyArrowFileIO):
    """Files called by their URL that are read and written in the directory."""
    def new_input(self,at): return PyArrowFile(at,at.replace(url,lake,1).removeprefix('file://'),fs.LocalFileSystem())
    new_output=new_input
fio=Local()
def read(f): return open(f'{lake}/{name}/metadata/{f}','rb').read()
def write(f,b):
    with open(f'{lake}/{name}/metadata/{f}','wb') as o: o.write(b)
    return len(b)
r=subprocess.run([B,'--folder',lake if url.startswith('file:') else url,f'select id from {name} order by hash(id) limit {n}'],capture_output=True,text=True)
ids=sorted({int(x) for x in r.stdout.split() if x.isdigit()})
if len(ids)<n*.9: sys.exit(f'{len(ids)} ids\n'+r.stderr)
v=int(read('version-hint.text')); md=json.loads(read(f'v{v}.metadata.json'))
# PyIceberg 0.12.0 takes no statistics but its own kinds.
t=TableMetadataUtil.parse_obj({**md,'statistics':[]}); s=t.current_snapshot(); f=t.schema().find_field('id'); k=f.field_id; sid=int(time.time()*1000); seq=s.sequence_number+1
o=pa.BufferOutputStream(); pq.write_table(pa.table({'id':ids},schema=pa.schema([pa.field('id',pa.int64(),True,{b'PARQUET:field_id':str(k).encode()})])),o); size=write(f'keys-{sid}.parquet',o.getvalue().to_pybytes())
class Deletes(ManifestWriterV2):
    def content(self): return ManifestContent.DELETES
    @property
    def _meta(self): return {**super()._meta,'content':'deletes'}
d=DataFile.from_args(content=DataFileContent.EQUALITY_DELETES,file_path=f'{m}/keys-{sid}.parquet',file_format=FileFormat.PARQUET,partition=Record(),record_count=len(ids),file_size_in_bytes=size,column_sizes={},value_counts={k:len(ids)},null_value_counts={k:0},nan_value_counts={},
    lower_bounds={k:struct.pack('<q',ids[0])},upper_bounds={k:struct.pack('<q',ids[-1])},split_offsets=None,equality_ids=[k],key_metadata=None,sort_order_id=None); d.spec_id=0
with Deletes(t.spec(),t.schema(),fio.new_output(f'{m}/keys-{sid}-m0.avro'),sid,'deflate') as w:
    w.add_entry(ManifestEntry.from_args(status=ManifestEntryStatus.ADDED,snapshot_id=sid,sequence_number=None,file_sequence_number=None,data_file=d))
mf=w.to_manifest_file(); all=f'{m}/keys-{sid}-list.avro'
with write_manifest_list(2,fio.new_output(all),sid,s.snapshot_id,seq,'deflate') as w: w.add_manifests([mf]+s.manifests(fio))
old=next(x for x in md['snapshots'] if x['snapshot-id']==s.snapshot_id); at=md['last-updated-ms']+1
md['snapshots'].append({**old,'snapshot-id':sid,'parent-snapshot-id':s.snapshot_id,'sequence-number':seq,'timestamp-ms':at,'manifest-list':all,'summary':{'operation':'overwrite'}})
md['current-snapshot-id']=sid; md['last-sequence-number']=seq; md['last-updated-ms']=at; md.get('refs',{}).get('main',{})['snapshot-id']=sid
md['snapshot-log']=md.get('snapshot-log',[])+[{'snapshot-id':sid,'timestamp-ms':at}]
write(f'v{v+1}.metadata.json',json.dumps(md).encode()); write('version-hint.text',str(v+1).encode()); print(len(ids),'keys')
