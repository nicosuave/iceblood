"""A DuckDB with the iceberg extension from PyPI (duckdb-core-ext-iceberg and -avro)."""
import duckdb,glob,sys
def connect():
    c=duckdb.connect(); c.execute(f"set extension_directory='{glob.glob(sys.prefix+'/lib/python3*/site-packages/.duckdb_extensions')[0]}'"); c.execute("load avro; load iceberg"); return c
