"""mk.py: tables ev (appends only) and evd (each late commit also has an equality delete), 14 days of 2 files of 1M rows sorted by event,
then 20 commits of 20,000 rows. Metadata v1 has the base, v(1+c) the first c commits."""
import sys,os,json,shutil,datetime
sys.path.insert(0,os.path.join(os.path.dirname(os.path.abspath(__file__)),'../nested'))
import fx,numpy as np,pyarrow as pa
from pyiceberg.conversions import to_bytes
from pyiceberg.schema import Schema
from pyiceberg.types import *
from pyiceberg.transforms import DayTransform
from pyiceberg.manifest import ManifestWriterV2
R=fx.R; os.makedirs(R+'wh',exist_ok=True); g=np.random.default_rng(3)
S=Schema(NestedField(1,'id',LongType()),NestedField(2,'ts',TimestampType()),NestedField(3,'event',StringType()),NestedField(4,'user_id',StringType()),NestedField(5,'amount',LongType()),NestedField(6,'price',DoubleType()))
names=pa.array([f'{a}_{b}' for a in ['page','button','product','cart','session','order','email','account'] for b in ['viewed','clicked','started','completed','failed','dismissed','loaded','shared']])
p=1/np.arange(1,65)**1.1; p/=p.sum()
users=pa.array([f'{v*2654435761%2**64:016x}-{v*40503%2**32:08x}' for v in range(200_000)])
D0=datetime.date(2026,1,1); E=(D0-datetime.date(1970,1,1)).days; DAY=86_400_000_000
perm=g.permutation(29_000_000).astype(np.int64)
sch=pa.schema([pa.field(n,t,metadata={'PARQUET:field_id':str(i)}) for n,t,i in [('id',pa.int64(),1),('ts',pa.timestamp('us'),2),('event',pa.string(),3),('user_id',pa.string(),4),('amount',pa.int64(),5),('price',pa.float64(),6)]])
def rows(ids,lo,hi):
    n=len(ids); t=pa.table([ids,pa.array(np.sort(g.integers(lo,hi,n)) if n<1e5 else g.integers(lo,hi,n),pa.timestamp('us')),names.take(pa.array(g.choice(64,n,p=p))),users.take(pa.array(g.zipf(1.3,n)%200_000)),g.integers(0,10000,n),g.random(n)*100],schema=sch)
    return t.sort_by('event')
t=fx.cat.create_table('d.ev',S,location='s3://wh/ev')
with t.update_spec() as u: u.add_field('ts',DayTransform(),'ts_day')
t.append(rows(perm[:10],E*DAY,E*DAY+DAY).cast(pa.schema([pa.field(f.name,f.type) for f in sch]))); t=fx.cat.load_table('d.ev'); w=fx.Work(t)
def stats(x,cols): 
    q=lambda c,f:(f(c).as_py()); lo,hi={},{}
    for c in cols:
        a=x[c]; mm=pa.compute.min_max(a).as_py(); f=S.find_field(c)
        conv=lambda v:(int((v-datetime.datetime(1970,1,1))/datetime.timedelta(microseconds=1)) if c=='ts' else v)
        lo[f.field_id]=to_bytes(f.field_type,conv(mm['min'])); hi[f.field_id]=to_bytes(f.field_type,conv(mm['max']))
    return dict(lo=lo,hi=hi,value_counts={S.find_field(c).field_id:len(x) for c in cols},null_value_counts={S.find_field(c).field_id:0 for c in cols})
base,late,dels=[],[],[]
for d in range(14):
    for k in range(2):
        i=d*2+k; x=rows(perm[i*1_000_000:(i+1)*1_000_000],(E+d)*DAY,(E+d+1)*DAY)
        path,size=w.put(f'b{i}.parquet',x,compression='zstd',row_group_size=500_000,data_page_size=1<<20,max_rows_per_page=20_000)
        base.append(dict(content=fx.DataFileContent.DATA,p=path,size=size,n=len(x),part=fx.Record(E+d),**stats(x,x.schema.names)))
for c in range(20):
    ids=np.concatenate([perm[28_000_000+c*18_000:28_000_000+(c+1)*18_000],g.choice(perm[26_000_000:28_000_000],2000,replace=False)])
    lo=(E+14)*DAY+c*10**9; x=rows(ids,lo,lo+10**9)
    path,size=w.put(f'l{c}.parquet',x,compression='zstd',max_rows_per_page=20_000)
    late.append(dict(content=fx.DataFileContent.DATA,p=path,size=size,n=len(x),part=fx.Record(E+14),**stats(x,x.schema.names)))
    y=pa.table([np.sort(ids)],schema=fx.ids(['id'],[pa.int64()],[1])); path,size=w.put(f'e{c}.parquet',y,compression='zstd')
    dels.append(dict(content=fx.DataFileContent.EQUALITY_DELETES,p=path,size=size,n=len(y),part=fx.Record(E+14),equality_ids=[1],**stats(y,['id'])))
# unpartitioned spec for the deletes makes them reach every day
from pyiceberg.partitioning import UNPARTITIONED_PARTITION_SPEC
md0=json.loads(json.dumps(w.md))
def table(name,deletes):
    dst=R+f'wh/{name}/metadata/'; os.makedirs(dst,exist_ok=True)
    md=json.loads(json.dumps(md0)); md['location']=f's3://wh/{name}'; md['snapshots']=[]; md['format-version']=2
    if deletes: md['partition-specs']=md['partition-specs']+[{'spec-id':7,'fields':[]}]
    for k in ('snapshot-log','metadata-log'): md.pop(k,None)
    mans=[]; parent=None
    def man(files,seq,sid,delete):
        spec=UNPARTITIONED_PARTITION_SPEC.model_copy(update={'spec_id':7}) if delete else t.spec()
        with (fx.DelW if delete else ManifestWriterV2)(spec,S,t.io.new_output(f's3://wh/{name}/metadata/m{seq}-{int(delete)}.avro'),sid,'gzip') as o:
            for f in files:
                f=dict(f); 
                if delete: f['part']=fx.Record()
                x=w.dele(**f); x.spec_id=spec.spec_id
                o.add_entry(fx.ManifestEntry.from_args(status=fx.ManifestEntryStatus.EXISTING,snapshot_id=sid,sequence_number=seq,file_sequence_number=seq,data_file=x))
        return o.to_manifest_file()
    for c in range(21):
        sid,seq=1000+c,c+1
        mans.append(man(base if c==0 else [late[c-1]],seq,sid,False))
        if c and deletes: mans.append(man([dels[c-1]],seq,sid,True))
        ml=f's3://wh/{name}/metadata/snap-{sid}.avro'
        with fx.ManifestListWriterV2(t.io.new_output(ml),sid,parent,seq,'gzip') as o:
            mans=[o.prepare_manifest(m) for m in mans]; o.add_manifests(mans)
        md['snapshots'].append({'snapshot-id':sid,'parent-snapshot-id':parent,'sequence-number':seq,'timestamp-ms':w.ts+seq*1000,'manifest-list':ml,'summary':{'operation':'append'},'schema-id':md['current-schema-id']})
        parent=sid; md['current-snapshot-id']=sid; md['last-sequence-number']=seq; md['last-updated-ms']=w.ts+seq*1000; md['refs']={'main':{'snapshot-id':sid,'type':'branch'}}
        json.dump(md,open(dst+f'v{c+1}.metadata.json','w'))
    open(dst+'version-hint.text','w').write('21')
table('ev2',False); table('evd',True)
