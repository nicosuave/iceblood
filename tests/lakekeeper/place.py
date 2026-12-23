"""Where these scripts keep their files, and DuckDB with what they need."""
import os,sys,glob,tempfile,duckdb
T=os.path.abspath(os.environ.get('ICEBLOOD_TESTS') or os.path.join(tempfile.gettempdir(),'iceblood-tests'))+'/lakekeeper'
os.makedirs(T,exist_ok=True); os.environ['NO_PROXY']=os.environ['no_proxy']='127.0.0.1,localhost'
MOTO=os.environ.get('MOTO','http://127.0.0.1:9200'); LK='http://127.0.0.1:8181'
c=duckdb.connect(); c.execute(f"set extension_directory='{glob.glob(sys.prefix+'/lib/python3*/site-packages/.duckdb_extensions')[0]}'; load avro; load httpfs; load iceberg; load tpch; set threads=2")
