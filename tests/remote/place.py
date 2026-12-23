"""Where the tables, the test certificates and DuckDB's extensions are."""
import os,sys,glob,tempfile
TESTS=os.path.abspath(os.environ.get('ICEBLOOD_TESTS') or os.path.join(tempfile.gettempdir(),'iceblood-tests'))
HERE=os.path.dirname(os.path.abspath(__file__)); DATA=TESTS+'/buckets/'; TLS=TESTS+'/tls'
EXT=(glob.glob(sys.prefix+'/lib/python3*/site-packages/.duckdb_extensions') or [''])[0]
