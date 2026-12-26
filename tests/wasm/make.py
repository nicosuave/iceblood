# make.py h1|h0.1|ds1 ...: TPC-H (h) or TPC-DS (ds) at a scale factor under $ICEBLOOD_TESTS/wasm: Iceberg tables with s3://lake/
# locations, the same rows as one Parquet file a table, and the queries.
import os,sys,shutil; sys.path.insert(0,os.path.join(os.path.dirname(os.path.abspath(__file__)),'..','sql-compare'))
from place import TESTS,extensions
import duckdb,pyarrow.fs as pf,pyarrow.parquet as pq,pyiceberg.io.pyarrow as pio
from pyiceberg.catalog.sql import SqlCatalog
root=f'{TESTS}/wasm'
# s3:// goes to the directory that run.py serves as a path-style endpoint.
usual=pio.PyArrowFileIO._initialize_fs
pio.PyArrowFileIO._initialize_fs=lambda s,scheme,*a,**k: pf.SubTreeFileSystem(root,pf.LocalFileSystem()) if scheme=='s3' else usual(s,scheme,*a,**k)
for name in sys.argv[1:]:
    kind,sf=('tpcds',name[2:]) if name.startswith('ds') else ('tpch',name[1:])
    # An underscore keeps a fractional scale factor valid as an unquoted catalog namespace.
    sf=sf.replace('_','.')
    for d in (f'{root}/plain/{name}',f'{root}/lake/{name}',f'{root}/queries/{name}'): shutil.rmtree(d,ignore_errors=True); os.makedirs(d)
    c=duckdb.connect(); extensions(c,kind); c.execute(f"call {'dsdgen' if kind=='tpcds' else 'dbgen'}(sf={sf})")
    for n,q in c.execute(f'select query_nr,query from {kind}_queries()').fetchall(): open(f'{root}/queries/{name}/{n:02}.sql','w').write(q)
    db=f'{root}/{name}.db'; os.path.exists(db) and os.remove(db)
    cat=SqlCatalog('x',uri=f'sqlite:///{db}',warehouse='s3://lake'); cat.create_namespace('m')
    for (t,) in c.execute('select table_name from duckdb_tables() where not internal').fetchall():
        c.execute(f"copy {t} to '{root}/plain/{name}/{t}.parquet' (compression zstd)")
        at=f'{root}/lake/{name}/{t}'; os.makedirs(at+'/metadata'); os.makedirs(at+'/data')
        a=c.execute(f'select * from {t}').to_arrow_table(); x=cat.create_table(f'm.{t}',a.schema,location=f's3://lake/{name}/{t}'); x.append(a)
        shutil.copy(x.metadata_location.replace('s3://',root+'/'),at+'/metadata/v1.metadata.json'); open(at+'/metadata/version-hint.text','w').write('1')
    c.close(); print(name,flush=True)
