from place import TESTS
import sys,duckdb,os,shutil,subprocess,re,pyarrow as pa,pyarrow.parquet as pq
from pyiceberg.catalog.sql import SqlCatalog
W=f'{TESTS}/nc'; shutil.rmtree(W,ignore_errors=True); os.makedirs(W); c=SqlCatalog('c',uri=f'sqlite:///{W}/c.db',warehouse=W); c.create_namespace('d')
a=pa.table(dict(id=pa.array(range(20480)),d=pa.array([float(i) for i in range(20480)])))
con=duckdb.connect(); con.register('a',a); con.execute(f"copy (select * from a order by id) to '{W}/x.parquet' (row_group_size 2048)"); print(con.execute(f"select * from parquet_metadata('{W}/x.parquet') where path_in_schema='d' limit 1").fetchall())
pq.write_table(a,W+'/y.parquet',row_group_size=2048,write_page_index=True,data_page_size=1024,use_dictionary=False)
for n in 'xy':
    t=c.create_table('d.'+n,schema=a.schema); t.add_files([f'{W}/{n}.parquet']); t=c.load_table('d.'+n); m=t.metadata_location; open(os.path.dirname(m)+'/version-hint.text','w').write(os.path.basename(m)[:-14])
    print(t.inspect.files()['nan_value_counts'])
    for w in ('d>19000','d<19','d=5000','d in (3,20000)'):
        r=subprocess.run([sys.argv[1],'--warehouse',W+'/d','--stats',f'select count(*) from {n} where {w}'],capture_output=True,text=True); print(n,w,r.stdout.split()[1:],re.findall(r'groups: \d+, groups_pruned: \d+, pages_pruned: \d+|bytes_read: \d+',r.stderr))
