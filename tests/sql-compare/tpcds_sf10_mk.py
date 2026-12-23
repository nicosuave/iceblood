# tpcds_sf10_mk.py: TPC-DS at SF10 as Iceberg tables, big ones in pieces of 3 million rows.
from place import TESTS,extensions
import duckdb,sys,os,shutil
from pyiceberg.catalog.sql import SqlCatalog
c=duckdb.connect(f'{TESTS}/ds10.db'); extensions(c,'tpcds'); c.execute("set memory_limit='7GB'")
if not c.execute("select count(*) from duckdb_tables()").fetchone()[0]: c.execute("call dsdgen(sf=10)"); print('made',flush=True)
w=f'{TESTS}/lake/ds10'; os.makedirs(w)
cat=SqlCatalog('x',uri=f'sqlite:///{w}/cat.db',warehouse=f'file://{w}'); cat.create_namespace('m')
import pyarrow as pa
for (t,) in c.execute("select table_name from duckdb_tables()").fetchall():
    n=c.cursor().execute(f'select count(*) from {t}').fetchone()[0]; ice=None
    for o in range(0,max(n,1),3_000_000):
        a=c.cursor().execute(f'select * from {t} where rowid>={o} and rowid<{o+3_000_000}').to_arrow_table()
        if ice is None: ice=cat.create_table(f'm.{t}',a.schema,location=f'file://{w}/{t}')
        ice.append(a); del a
    md=cat.load_table(f'm.{t}').metadata_location.replace('file://','')
    shutil.copy(md,f'{w}/{t}/metadata/v1.metadata.json'); open(f'{w}/{t}/metadata/version-hint.text','w').write('1')
    print(t,n,flush=True)
