"""large_metadata.py BUCKETS [SCALE|even]: a table whose metadata is large and whose query is small, behind a REST catalog. One day of 8 data files is
real. The others exist only in manifests: 10,000 files on 400 days, 120 columns, 90 with bounds, in one manifest of 8 MB and 96 small
ones, 92 delete manifests, 5,200 snapshots and 80 schemas in a metadata file of 7 MB. SCALE divides the numbers. With `even`
it has 10 manifests of 1 MB, each with files of every day, so that a query of one day reads them all and wants few of the files.

BUCKETS is the directory that s3sim serves. The table goes to the bucket `big`, and the catalog's answers to the bucket `cat`, which
s3sim serves as they are: ATTACH '' AS big (TYPE iceberg, URI 'https://localhost:9443/cat', ...). It answers `snapshots=refs`
with every snapshot, as catalogs may. large_metadata_time.py times it."""
import io,json,os,random,shutil,struct,sys,uuid
import fastavro,numpy as np,pyarrow as pa,pyarrow.parquet as pq
from pyiceberg.io.pyarrow import PyArrowFileIO
from pyiceberg.manifest import DataFile,DataFileContent,FileFormat,ManifestContent,ManifestEntry,ManifestEntryStatus,PartitionFieldSummary,write_manifest,write_manifest_list,ManifestFile
from pyiceberg.partitioning import PartitionField,PartitionSpec
from pyiceberg.schema import Schema
from pyiceberg.transforms import DayTransform
from pyiceberg.typedef import Record
from pyiceberg.types import DoubleType,LongType,NestedField,StringType,TimestamptzType

root=os.path.abspath(sys.argv[1]); even=sys.argv[2:]==['even']; scale=int(sys.argv[2]) if len(sys.argv)>2 and not even else 1
FILES,SNAPS,SCHEMAS,COLS,DAYS=(10000,600,3,120,400) if even else (10000//scale,5200//scale,80,120,400)
DAY0=20000; ROWS=5000; US=86400*10**6; R=random.Random(1); AT='s3://big/events'; M=f'{root}/big/events/metadata'
for d in(f'{root}/big',f'{root}/cat'): shutil.rmtree(d,ignore_errors=True)
os.makedirs(M); os.makedirs(f'{root}/big/events/data')
class Local(PyArrowFileIO):
    def new_input(s,u): return super().new_input(u.replace('s3://',root+'/'))
    def new_output(s,u): return super().new_output(u.replace('s3://',root+'/'))
fio=Local()
TYPES=[LongType(),StringType(),DoubleType()]
schema=Schema(NestedField(1,'ts',TimestamptzType(),required=False),NestedField(2,'id',LongType(),required=False),
    *[NestedField(i,f'property_{i}_of_the_event',TYPES[i%3],required=False) for i in range(3,COLS+1)])
spec=PartitionSpec(PartitionField(1,1000,DayTransform(),'ts_day'),spec_id=0)
SNAP=7*10**18

# The files of the last day.
days=[DAY0+i for i in range(DAYS)]; real=[]
for k in range(8):
    rng=np.random.default_rng(k); at=np.sort(rng.integers(0,US,ROWS))+days[-1]*US
    cols={'ts':pa.array(at,pa.timestamp('us','UTC')),'id':pa.array(np.arange(ROWS)+k*ROWS)}
    for f in schema.fields[2:]:
        x=rng.integers(0,1000,ROWS); cols[f.name]=pa.array(x if f.field_type==LongType() else x/7. if f.field_type==DoubleType() else [f'value {v}' for v in x])
    t=pa.table(cols); t=t.cast(pa.schema([pa.field(f.name,t.schema.field(f.name).type,metadata={'PARQUET:field_id':str(f.field_id)}) for f in schema.fields]))
    n=f'data/{k}.parquet'; pq.write_table(t,f'{root}/big/events/{n}',compression='zstd'); real.append((f'{AT}/{n}',os.path.getsize(f'{root}/big/events/{n}'),at[0],at[-1]))

def bound(f,v): return struct.pack('<d',v/7) if f.field_type==DoubleType() else f'value {v:09}'[:16].encode() if f.field_type==StringType() else struct.pack('<q',v)
def entry(day,at=None,deletes=False):
    url,size,lo,hi=at or (f"{AT}/data/ts_day={day}/{uuid.UUID(int=R.getrandbits(128))}{'-deletes' if deletes else ''}.parquet",R.randrange(1<<27,1<<29),day*US+R.randrange(10**9),day*US+US-R.randrange(10**9)-1)
    rows=ROWS if at else R.randrange(10**5,10**6); ids=range(1,91)  # A writer keeps metrics of the first columns only.
    if deletes: return DataFile.from_args(content=DataFileContent.POSITION_DELETES,file_path=url,file_format=FileFormat.PARQUET,partition=Record(day),record_count=rows,file_size_in_bytes=size)
    los,his={},{}
    for f in schema.fields[:len(ids)]:
        a,b=(lo,hi) if f.field_id==1 else (0,10**12) if f.field_id==2 else (R.randrange(8),999-R.randrange(8))
        # The bounds of the real files are the widest there can be.
        if at and f.field_id>2: continue
        los[f.field_id],his[f.field_id]=bound(f,int(a)),bound(f,int(b))
    return DataFile.from_args(content=DataFileContent.DATA,file_path=url,file_format=FileFormat.PARQUET,partition=Record(day),record_count=rows,file_size_in_bytes=size,
        column_sizes={i:(size//200//i>>12<<12)+R.randrange(64) for i in ids},value_counts={i:rows for i in ids},null_value_counts={i:0 for i in ids},nan_value_counts={},lower_bounds=los,upper_bounds=his,split_offsets=[4],sort_order_id=0)

made=[]
def manifest(name,files,deletes=False):
    """Its schema and header come from pyiceberg, its rows from fastavro in blocks of 64 KB, as Iceberg's Java library writes them."""
    url=f'{AT}/metadata/{name}.avro'; path=url.replace('s3://',root+'/')
    with write_manifest(2,spec,schema,fio.new_output(url),SNAP,'deflate') as w:
        if deletes: w.content=lambda: ManifestContent.DELETES
        w._meta['content']='deletes' if deletes else 'data'
        w.add_entry(ManifestEntry.from_args(status=ManifestEntryStatus.ADDED,snapshot_id=SNAP,data_file=files[0]))
    with open(path,'rb') as f: r=fastavro.reader(f); one=next(r); ws=r.writer_schema; meta={k:v for k,v in r.metadata.items() if not k.startswith('avro.')}
    pairs=lambda m: None if m is None else [{'key':k,'value':v} for k,v in m.items()]
    def row(d):
        f=dict(one['data_file'])
        f.update(file_path=d.file_path,partition={'ts_day':d.partition[0]},record_count=d.record_count,file_size_in_bytes=d.file_size_in_bytes)
        if not deletes:
            for k in('column_sizes','value_counts','null_value_counts','nan_value_counts','lower_bounds','upper_bounds'): f[k]=pairs(getattr(d,k))
        return one|{'data_file':f}
    with open(path,'wb') as f: fastavro.writer(f,ws,(row(d) for d in files),codec='deflate',sync_interval=64000,metadata=meta)
    ds=[d.partition[0] for d in files]
    made.append(ManifestFile.from_args(manifest_path=url,manifest_length=os.path.getsize(path),partition_spec_id=0,content=ManifestContent.DELETES if deletes else ManifestContent.DATA,
        sequence_number=len(made)+1,min_sequence_number=1,added_snapshot_id=SNAP,added_files_count=len(files),existing_files_count=0,deleted_files_count=0,added_rows_count=sum(d.record_count for d in files),existing_rows_count=0,deleted_rows_count=0,
        partitions=[PartitionFieldSummary(False,False,struct.pack('<i',min(ds)),struct.pack('<i',max(ds)))]))
small,few=(9,1000) if even else (96,max(FILES//50//10,2))
manifest('rewritten-m0',[entry(days[i*(DAYS-1)//(FILES-small*few)]) for i in range(FILES-small*few-8)]+[entry(days[-1],x) for x in real])
for k in range(small): manifest(f'small-{k}',[entry((days[(j*7+k)%(DAYS-1)] if j else days[-1]+5) if even else days[-2-k%300]) for j in range(few)])
for k in range(92): manifest(f'deletes-{k}',[entry(days[-2-k%300],deletes=True) for _ in range(3 if even else few*5)],True)
with write_manifest_list(2,fio.new_output(f'{AT}/metadata/snap-{SNAP}-1-{uuid.UUID(int=1)}.avro'),SNAP,None,len(made),'deflate') as w: w.add_manifests(made)

js=json.loads(schema.model_dump_json()); now=1790000000000
def snap(i):
    last=i==SNAPS-1; sid=SNAP if last else SNAP-R.randrange(1,10**17)
    return {'sequence-number':i+1,'snapshot-id':sid,**({'parent-snapshot-id':SNAP-R.randrange(1,10**17)} if i else {}),'timestamp-ms':now+i*60000,'schema-id':SCHEMAS-1,
        'manifest-list':f'{AT}/metadata/snap-{sid}-1-{uuid.UUID(int=1 if last else R.getrandbits(128))}.avro',
        'summary':{'operation':'append','added-data-files':str(R.randrange(99)),'added-records':str(R.randrange(10**7)),'added-files-size':str(R.randrange(10**10)),'changed-partition-count':'2',
            'total-records':str(R.randrange(10**10)),'total-files-size':str(R.randrange(10**13)),'total-data-files':str(FILES),'total-delete-files':'92','total-position-deletes':str(R.randrange(10**6)),'total-equality-deletes':'0',
            'manifests-created':'2','manifests-kept':'187','manifests-replaced':'0','entries-processed':'0','spark.app.id':f'spark-{R.getrandbits(100):032x}','commit-message':f'load of batch {R.getrandbits(100):032x} by the scheduler, attempt 1',
            'job':'events_loader','source':'s3://landing/events/'+str(uuid.UUID(int=R.getrandbits(128))),'engine-name':'spark','engine-version':'3.5.6','app-id':f'application_{R.getrandbits(40)}','iceberg-version':'Apache Iceberg 1.10.0'}}
snaps=[snap(i) for i in range(SNAPS)]
doc={'format-version':2,'table-uuid':str(uuid.UUID(int=2)),'location':AT,'last-sequence-number':SNAPS,'last-updated-ms':now,'last-column-id':COLS,'current-schema-id':SCHEMAS-1,
    'schemas':[{**js,'schema-id':k,'fields':js['fields'][:COLS-SCHEMAS+1+k]} for k in range(SCHEMAS)],'default-spec-id':0,'partition-specs':[json.loads(spec.model_dump_json())],'last-partition-id':1000,'default-sort-order-id':0,'sort-orders':[{'order-id':0,'fields':[]}],
    'properties':{'owner':'etl'},'current-snapshot-id':SNAP,'refs':{'main':{'snapshot-id':SNAP,'type':'branch'}},'snapshots':snaps,'statistics':[],'partition-statistics':[],
    'snapshot-log':[{'timestamp-ms':s['timestamp-ms'],'snapshot-id':s['snapshot-id']} for s in snaps],'metadata-log':[{'timestamp-ms':now+i,'metadata-file':f'{AT}/metadata/{i:05}-{uuid.UUID(int=R.getrandbits(128))}.metadata.json'} for i in range(100)]}
name='05200-00000000-0000-0000-0000-000000000003.metadata.json'
text=json.dumps(doc,separators=(',',':')); open(f'{M}/{name}','w').write(text)
at=f'{root}/cat/v1/namespaces/d/tables'; os.makedirs(at)
open(f'{root}/cat/v1/config','w').write('{"defaults":{},"overrides":{}}')
open(f'{at}/events','w').write(json.dumps({'metadata-location':f'{AT}/metadata/{name}','metadata':doc,'config':{}},separators=(',',':')))
size=lambda d: sum(m.manifest_length for m in made if (m.content==ManifestContent.DELETES)==d)/1e6
print(f'{FILES} files, metadata {len(text)/1e6:.2f} MB, largest manifest {made[0].manifest_length/1e6:.2f} MB, data manifests {size(False):.2f} MB, delete manifests {size(True):.2f} MB, list {os.path.getsize(f"{M}/snap-{SNAP}-1-{uuid.UUID(int=1)}.avro")/1e3:.0f} KB')
