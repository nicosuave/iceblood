"""duck.py [more]: reads 'strict' in DuckDB. With an argument, makes tables with delete files of versions 2 and 3 in it, for iceblood to read."""
import sys,json
from place import c,T
k=json.load(open(T+'/key.json'))
c.execute(f"create or replace secret k(type s3,key_id '{k['AccessKeyId']}',secret '{k['SecretAccessKey']}',endpoint '127.0.0.1:9200',url_style 'path',use_ssl false,region 'us-east-1')")
c.execute("attach 'strict' as lk (type iceberg, endpoint 'http://127.0.0.1:8181/catalog', authorization_type 'none')")
print(c.execute("select count(*) from lk.tpch.lineitem").fetchall())
if len(sys.argv)>1:
    for v in (2,3):
        c.execute(f"create table lk.tpch.mor{v} with ('format-version'='{v}','write.delete.mode'='merge-on-read','write.update.mode'='merge-on-read') as select * from lk.tpch.lineitem where l_orderkey<400000")
        c.execute(f"delete from lk.tpch.mor{v} where l_orderkey%7=3")
        c.execute(f"update lk.tpch.mor{v} set l_quantity=l_quantity+1 where l_partkey%11=0")
        print(v,c.execute(f"select count(*),sum(l_quantity) from lk.tpch.mor{v}").fetchall())
