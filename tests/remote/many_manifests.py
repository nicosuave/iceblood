"""Makes a table with many manifests out of one with few: the same data files, each listed under many names of
rows that they don't hold, so that only a few of the files match a filter on the first column.

usage: many_manifests.py BUCKETS SOURCE_BUCKET TABLE NEW_BUCKET MANIFESTS FILES_A_MANIFEST
BUCKETS is the directory that s3sim serves."""
import copy,json,os,shutil,struct,sys
from pyiceberg.table import StaticTable
from pyiceberg.io import load_file_io
from pyiceberg.io.pyarrow import PyArrowFileIO
from pyiceberg.manifest import DataFile,ManifestEntry,ManifestEntryStatus,write_manifest,write_manifest_list

buckets,source,table,new,manifests,files=sys.argv[1:5]+[int(x) for x in sys.argv[5:7]]
class Local(PyArrowFileIO):
    def new_input(self,where): return super().new_input(where.replace('s3://',os.path.abspath(buckets)+'/'))
    def new_output(self,where): return super().new_output(where.replace('s3://',os.path.abspath(buckets)+'/'))
io=Local()
meta=f'{buckets}/{source}/{table}/metadata'
newest=max(n for n in os.listdir(meta) if n.endswith('.metadata.json'))
doc=json.load(open(f'{meta}/{newest}'))
import pyiceberg.serializers as s
from pyiceberg.table.metadata import TableMetadataUtil
tm=TableMetadataUtil.parse_obj(doc)
snap=tm.current_snapshot()
old=[e for m in snap.manifests(io) for e in m.fetch_manifest_entry(io)]
at=f's3://{new}/{table}/metadata'
shutil.rmtree(f'{buckets}/{new}/{table}',ignore_errors=True); os.makedirs(f'{buckets}/{new}/{table}/metadata')
spec=tm.spec(); schema=tm.schema(); first=schema.fields[0].field_id
made=[]; n=0
for k in range(manifests):
    with write_manifest(tm.format_version,spec,schema,io.new_output(f'{at}/m{k}.avro'),snap.snapshot_id,'deflate') as w:
        for _ in range(files):
            f=copy.deepcopy(old[n%len(old)].data_file)
            if n>=len(old):
                # Rows that no query asks for.
                far=struct.pack('<q',10**12+n*1000); f.lower_bounds[first]=far; f.upper_bounds[first]=struct.pack('<q',10**12+n*1000+999)
            w.add_entry(ManifestEntry.from_args(status=ManifestEntryStatus.ADDED,snapshot_id=snap.snapshot_id,sequence_number=1,file_sequence_number=1,data_file=f)); n+=1
    made.append(w.to_manifest_file())
with write_manifest_list(tm.format_version,io.new_output(f'{at}/list.avro'),snap.snapshot_id,None,1,'deflate') as w: w.add_manifests(made)
for x in doc['snapshots']:
    if x['snapshot-id']==snap.snapshot_id: x['manifest-list']=f'{at}/list.avro'; x['sequence-number']=1; doc['snapshots']=[x]; break
doc['location']=f's3://{new}/{table}'; doc['snapshot-log']=[]; doc['metadata-log']=[]; doc['last-sequence-number']=1
doc['refs']={'main':{'snapshot-id':snap.snapshot_id,'type':'branch'}}
json.dump(doc,open(f'{buckets}/{new}/{table}/metadata/v1.metadata.json','w'))
open(f'{buckets}/{new}/{table}/metadata/version-hint.text','w').write('1')
print(n,'files in',manifests,'manifests,',sum(m.manifest_length for m in made)>>20,'MB of manifests')
