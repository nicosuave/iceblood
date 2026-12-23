# mk.py tpch|tpcds DIR [EXTENSIONS]: DIR/lake/tpch or DIR/lake/tpcds at SF1, as Iceberg tables sorted by date
import duckdb,sys,os,shutil
from pyiceberg.catalog.sql import SqlCatalog
import pyarrow as pa
s,W=sys.argv[1],os.path.abspath(sys.argv[2]); ext=sys.argv[3] if len(sys.argv)>3 else ''; os.makedirs(W,exist_ok=True)
c=duckdb.connect(f'{W}/{s}.db'); c.execute(f"set extension_directory='{ext}'; load {s}" if ext else f"install {s}; load {s}")
if not c.execute("select count(*) from duckdb_tables()").fetchone()[0]: c.execute("call dsdgen(sf=1)" if s=='tpcds' else "call dbgen(sf=1)")
w=f'{W}/lake/{s}'; shutil.rmtree(w,ignore_errors=True); os.makedirs(w)
cat=SqlCatalog('x',uri=f'sqlite:///{w}/cat.db',warehouse=f'file://{w}'); cat.create_namespace('m')
sort=dict(store_sales='ss_sold_date_sk',catalog_sales='cs_sold_date_sk',web_sales='ws_sold_date_sk',lineitem='l_shipdate',orders='o_orderdate',inventory='inv_date_sk')
for (t,) in c.execute("select table_name from duckdb_tables()").fetchall():
    o=f' order by {sort[t]}' if t in sort else ''
    a=c.execute(f'select * from {t}{o}').to_arrow_table()
    ice=cat.create_table(f'm.{t}',a.schema,location=f'file://{w}/{t}',properties={'write.parquet.row-group-limit':'100000','write.parquet.page-row-limit':'10000'})
    k=max(1,min(8,a.num_rows//100000))
    for i in range(k): ice.append(a.slice(a.num_rows*i//k,a.num_rows*(i+1)//k-a.num_rows*i//k))
    md=cat.load_table(f'm.{t}').metadata_location.replace('file://','')
    shutil.copy(md,f'{w}/{t}/metadata/v1.metadata.json'); open(f'{w}/{t}/metadata/version-hint.text','w').write('1')
print(s,'done')
