"""keydrop.py BIN: an equality delete by a column that is dropped later, and then an expiry that also removes unused schemas.
The rows left must be the same before and after it."""
from fx import *
from pyiceberg.schema import Schema
from pyiceberg.types import *
BIN=os.path.abspath(sys.argv[1]); S3=store(); n='keydrop'
shutil.rmtree(R+'wh/'+n,ignore_errors=True)
tb=cat.create_table('d.'+n,schema=Schema(NestedField(1,'id',LongType()),NestedField(2,'k',LongType())),location='s3://wh/'+n)
tb.append(pa.table({'id':pa.array(range(100),pa.int64()),'k':pa.array([i%10 for i in range(100)],pa.int64())})); tb=cat.load_table('d.'+n)
w=Work(tb); q,sz=w.put('e.parquet',pa.table([pa.array([3,4],pa.int64())],schema=pa.schema([pa.field('k',pa.int64(),metadata={'PARQUET:field_id':'2'})])))
w.commit([w.dele(DataFileContent.EQUALITY_DELETES,q,sz,2,Record(),equality_ids=[2])]); w.finish()
def ice(s):
    r=subprocess.run([BIN,'--no-init','--folder','s3://wh',s],env=S3,capture_output=True,text=True)
    return [x for x in r.stdout.split('\n') if x] if r.returncode==0 else r.stderr.strip()
ice(f'alter table {n} drop column k'); ice(f'insert into {n} values (1000)')
ask=f'select count(*), sum(id) from {n}'; before=ice(ask)
ice(f"call expire_snapshots(table => '{n}', older_than => timestamp '2100-01-01', retain_last => 1, clean_expired_metadata => true)")
after=ice(ask); print('before:',before,'after:',after)
if before!=after: sys.exit('the expiry changed what can be read')
