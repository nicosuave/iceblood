# An Iceberg v3 table over Parquet files that exist: table(dir, fields, files). `fields` are Iceberg's JSON.
# Without field ids in the files a name mapping goes along.
import json,os,shutil,subprocess,sys
from pyiceberg.manifest import write_manifest,write_manifest_list,DataFile,DataFileContent,FileFormat,ManifestEntry,ManifestEntryStatus
from pyiceberg.partitioning import UNPARTITIONED_PARTITION_SPEC
from pyiceberg.schema import Schema
from pyiceberg.types import NestedField,LongType
from pyiceberg.io.pyarrow import PyArrowFileIO
from pyiceberg.typedef import Record
import pyarrow.parquet as pq
def names(fs): 
    out=[]
    for f in fs:
        m={'field-id':f['id'],'names':[f['name']]}; t=f['type']
        if isinstance(t,dict): m['fields']=names(t['fields']) if t['type']=='struct' else names([{'id':t['element-id'],'name':'element','type':t['element']}]) if t['type']=='list' else names([{'id':t['key-id'],'name':'key','type':t['key']},{'id':t['value-id'],'name':'value','type':t['value']}])
        out.append(m)
    return out
# `at` is where the table says it is, if that is elsewhere than `d`.
def table(d,fields,files,bounds=None,rows=None,at=None):
    at=at or d
    shutil.rmtree(d,ignore_errors=True); os.makedirs(d+'/metadata'); os.makedirs(d+'/data'); io=PyArrowFileIO(); es=[]; many=rows; rows=0
    for i,f in enumerate(files):
        x=f.split('.')[-1]; p=f'{d}/data/{i}.{x}'; shutil.copy(f,p); n=many or pq.ParquetFile(p).metadata.num_rows; rows+=n
        b=(bounds or {}).get(i,({},{}))
        es.append(ManifestEntry.from_args(status=ManifestEntryStatus.ADDED,snapshot_id=1,data_file=DataFile.from_args(content=DataFileContent.DATA,file_path=p.replace(d,at,1),file_format=FileFormat[x.upper()],partition=Record(),record_count=n,file_size_in_bytes=os.path.getsize(p),lower_bounds=b[0],upper_bounds=b[1])))
    s=Schema(NestedField(1,'id',LongType()))
    with write_manifest(2,UNPARTITIONED_PARTITION_SPEC,s,io.new_output(d+'/metadata/m0.avro'),1,'null') as w:
        for e in es: w.add_entry(e)
    m=w.to_manifest_file(); m[0]=m.manifest_path.replace(d,at,1)
    with write_manifest_list(2,io.new_output(d+'/metadata/snap.avro'),1,None,1,'null') as w: w.add_manifests([m])
    json.dump({'format-version':3,'table-uuid':'00000000-0000-0000-0000-000000000001','location':at,'last-sequence-number':1,'last-updated-ms':1,'last-column-id':99,'current-schema-id':0,'next-row-id':rows,
      'schemas':[{'type':'struct','schema-id':0,'fields':fields}],'default-spec-id':0,'partition-specs':[{'spec-id':0,'fields':[]}],'last-partition-id':999,'default-sort-order-id':0,'sort-orders':[{'order-id':0,'fields':[]}],
      'properties':{'schema.name-mapping.default':json.dumps(names(fields))},'current-snapshot-id':1,'refs':{'main':{'type':'branch','snapshot-id':1}},
      'snapshots':[{'snapshot-id':1,'sequence-number':1,'timestamp-ms':1,'manifest-list':at+'/metadata/snap.avro','schema-id':0,'summary':{'operation':'append'}}]},open(d+'/metadata/v1.metadata.json','w'))
    open(d+'/metadata/version-hint.text','w').write('1')
# The rows of table `t` in warehouse `w` written by iceblood itself, as a table `t` of `cols` in a warehouse beside it, a file
# for each `step` ids. DuckDB has to read the same from the files, down to the type of each value. Returns the new warehouse.
def written(b,w,cols,total,step,c,part=''):
    o=w+'/ours'; shutil.rmtree(o,ignore_errors=True); os.makedirs(o)
    def run(x):
        p=subprocess.run([b,'--warehouse',w,'--file','/dev/stdin'],input=x,capture_output=True,text=True)
        if p.returncode: sys.exit('DIFF '+x[:200]+'\n'+p.stderr[:500])
    run(f'create table "{o}/t" ({cols}){part}')
    for i in range(0,total,step): run(f'insert into "{o}/t" select * from t where id>={i} and id<{i+step} order by id')
    read=f"(from read_parquet('{o}/t/data/**/*.parquet'))"; bad=0
    tidy=lambda e: f"regexp_replace({e},'(^|[^0-9.])\\.([0-9])','\\10.\\2','g')" # DuckDB prints 0.25 as .25 when its type has only two digits, and has whole numbers without a sign that Parquet hasn't. Those of several sizes share the widest in a column, and how many digits a decimal could have isn't kept.
    for x in [k.strip().split()[0] for k in cols.split(',') if k.strip().split()[0] in ('id','v','s','l')]:
        for e in ([f'{x}::varchar']+([f'{x}::json::varchar',"regexp_replace(regexp_replace(variant_typeof(v),'^U?INT[0-9]*','INT'),'[(][0-9]+,','(')"] if x=='v' else [])):
            n=c.sql(f"select count(*),min(id) from (select id,{tidy(e)} e from t) a full join (select id,{tidy(e)} e from {read}) b using(id) where a.e is distinct from b.e").fetchall()[0]
            if n[0]: bad+=1; print('DIFF written',e,n,c.sql(f"select (select {e} from t where id={n[1]}),(select {e} from {read} where id={n[1]})").fetchall())
    return o,bad
