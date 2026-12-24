# events_small_mk.py OUT: adds the table `small` to the folder that events_mk.py made: the first hour of `mixed` as 40 files.
import pyarrow.parquet as pq, os, shutil, sys
from pyiceberg.catalog.sql import SqlCatalog
from pyiceberg.transforms import HourTransform
W=os.path.abspath(sys.argv[1]); cat=SqlCatalog('x',uri=f'sqlite:///{W}/cat.db',warehouse=f'file://{W}')
x=pq.ParquetFile(f'{W}/mixed/data/ts_hour=0/0.parquet').read(); T=cat.create_table('m.small',x.schema,location=f'file://{W}/small')
with T.update_spec() as u: u.add_field('ts',HourTransform(),'ts_hour')
d=f'{W}/small/data/ts_hour=0'; os.makedirs(d); fs=[]; n=x.num_rows//40
for i in range(40):
    f=f'{d}/{i:02}.parquet'; pq.write_table(x.slice(i*n,n),f,compression='zstd',row_group_size=500_000,write_page_index=True,data_page_size=1<<20,max_rows_per_page=20_000); fs.append('file://'+f)
T.add_files(fs); md=cat.load_table('m.small').metadata_location.replace('file://','')
shutil.copy(md,f'{W}/small/metadata/v1.metadata.json'); open(f'{W}/small/metadata/version-hint.text','w').write('1')
