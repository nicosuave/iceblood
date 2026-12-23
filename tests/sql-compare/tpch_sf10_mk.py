# tpch_sf10_mk.py: TPC-H at SF10 as Iceberg tables, a tenth at a time.
from place import TESTS,extensions
import duckdb,sys,os,shutil
from pyiceberg.catalog.sql import SqlCatalog
w=f'{TESTS}/lake/h10'; os.makedirs(w)
cat=SqlCatalog('x',uri=f'sqlite:///{w}/cat.db',warehouse=f'file://{w}'); cat.create_namespace('m'); T={}
for step in range(10):
    c=duckdb.connect(); extensions(c,'tpch'); c.execute(f'call dbgen(sf=10,children=10,step={step})')
    for (t,) in c.execute("select table_name from duckdb_tables() where not internal").fetchall():
        a=c.execute(f'select * from {t}').to_arrow_table()
        if a.num_rows==0: continue
        if t not in T: T[t]=cat.create_table(f'm.{t}',a.schema,location=f'file://{w}/{t}')
        T[t].append(a); del a
    c.close(); print(step,flush=True)
for t in T:
    md=cat.load_table(f'm.{t}').metadata_location.replace('file://','')
    shutil.copy(md,f'{w}/{t}/metadata/v1.metadata.json'); open(f'{w}/{t}/metadata/version-hint.text','w').write('1')
