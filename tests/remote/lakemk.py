"""lakemk.py DB BUCKET ROWS: every table of a DuckDB file as an Iceberg table in a bucket of the simulated store, ROWS rows a file.
DB can be tpch:SF, for TPC-H made on the spot."""
import sys,os; sys.path.insert(0,os.path.dirname(os.path.abspath(__file__))+'/../nested'); from fx import *
import duckdb,glob
db,B,N=sys.argv[1],sys.argv[2],int(sys.argv[3])
if db.startswith('tpch:'):
    c=duckdb.connect(); c.execute(f"set extension_directory='{glob.glob(sys.prefix+'/lib/python3*/site-packages/.duckdb_extensions')[0]}'; load tpch; call dbgen(sf={float(db[5:])})")
else: c=duckdb.connect(db,read_only=True)
c.execute("set memory_limit='5GB'")
for (t,) in c.execute("select table_name from duckdb_tables() where not internal").fetchall():
    d=R+B+'/'+t; shutil.rmtree(d,ignore_errors=True); T=None; n=c.cursor().execute(f'select count(*) from {t}').fetchone()[0]
    for o in range(0,max(n,1),N):
        a=c.cursor().execute(f'select * from {t} where rowid>={o} and rowid<{o+N}').to_arrow_table()
        if T is None: T=cat.create_table(f'd.{B}_{t}',a.schema,location=f's3://{B}/{t}',properties={'write.parquet.compression-codec':'zstd'})
        T.append(a); del a
    m=d+'/metadata/'; T=cat.load_table(f'd.{B}_{t}'); shutil.copy(R+T.metadata_location[5:],m+'v1.metadata.json'); open(m+'version-hint.text','w').write('1'); print(t,n,flush=True)
