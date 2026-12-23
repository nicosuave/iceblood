"""Where the scripts keep their tables: $ICEBLOOD_TESTS, else iceblood-tests in the temporary directory."""
import os,sys,glob,tempfile
TESTS=os.path.abspath(os.environ.get('ICEBLOOD_TESTS') or os.path.join(tempfile.gettempdir(),'iceblood-tests'))
HERE=os.path.dirname(os.path.abspath(__file__))
os.makedirs(TESTS,exist_ok=True)
def extensions(c,*names):
    """Loads DuckDB extensions that were installed from PyPI (duckdb-core-ext-NAME)."""
    c.execute(f"set extension_directory='{glob.glob(sys.prefix+'/lib/python3*/site-packages/.duckdb_extensions')[0]}'")
    for n in names: c.execute(f'load {n}')
