# events_keys_mk.py LAKE [SHARE]: adds an equality delete file on event_id to the table day_any of events_day_mk.py. It deletes
# SHARE of the rows, by default 0.2, and as many keys that no row has. Needs pyiceberg.
import json,os,random,sys,pyarrow as pa,pyarrow.parquet as pq,pyarrow.compute as pc
from pyiceberg.catalog.sql import SqlCatalog
from pyiceberg.manifest import *
from pyiceberg.manifest import ManifestWriterV2
W=os.path.abspath(sys.argv[1]); share=float(sys.argv[2]) if len(sys.argv)>2 else .2; w=f'{W}/day_any'; rnd=random.Random(5)
ice=SqlCatalog('x',uri=f'sqlite:///{W}/cat.db',warehouse=f'file://{W}').load_table('m.day_any'); io=ice.io; snap=ice.current_snapshot(); ms=snap.manifests(io)
files=[e.data_file for m in ms for e in m.fetch_manifest_entry(io)]; fid=ice.schema().find_field('event_id').field_id
ids=pa.concat_tables(pq.read_table(f.file_path.replace('file://',''),columns=['event_id']) for f in files)['event_id'].to_pylist()
keys=sorted(rnd.sample(ids,int(len(ids)*share))+['f'*8+f'{i:016x}' for i in range(int(len(ids)*share))])
ef=f'{w}/data/keys.parquet'; pq.write_table(pa.table({'event_id':keys},schema=pa.schema([pa.field('event_id',pa.string(),True,{b'PARQUET:field_id':str(fid).encode()})])),ef,compression='zstd')
class DW(ManifestWriterV2):
    def content(self): return ManifestContent.DELETES
    @property
    def _meta(self): return {**super()._meta,'content':'deletes'}
n=len(keys)
d=DataFile.from_args(content=DataFileContent.EQUALITY_DELETES,file_path='file://'+ef,file_format=FileFormat.PARQUET,partition=files[0].partition,record_count=n,file_size_in_bytes=os.path.getsize(ef),column_sizes={},value_counts={fid:n},null_value_counts={fid:0},nan_value_counts={},lower_bounds={fid:keys[0].encode()},upper_bounds={fid:keys[-1].encode()},split_offsets=None,equality_ids=[fid],key_metadata=None,sort_order_id=None); d.spec_id=files[0].spec_id
p=f'{w}/metadata/del-m0.avro'
with DW(ice.spec(),ice.schema(),io.new_output('file://'+p),snap.snapshot_id,'deflate') as mw: mw.add_entry(ManifestEntry.from_args(status=ManifestEntryStatus.ADDED,snapshot_id=snap.snapshot_id,sequence_number=None,file_sequence_number=None,data_file=d))
lp=f'{w}/metadata/snap-del.avro'; seq=snap.sequence_number+1
with write_manifest_list(2,io.new_output('file://'+lp),snap.snapshot_id,snap.parent_snapshot_id,seq,'deflate') as lw: lw.add_manifests([mw.to_manifest_file()]+ms)
md=json.load(open(ice.metadata_location.replace('file://','')))
for s in md['snapshots']:
    if s['snapshot-id']==md['current-snapshot-id']: s['manifest-list']='file://'+lp; s['sequence-number']=seq
md['last-sequence-number']=seq; json.dump(md,open(f'{w}/metadata/v1.metadata.json','w'))
