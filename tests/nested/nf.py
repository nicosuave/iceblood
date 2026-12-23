"""The small table that u.py and hand.py ask about: a list, a map, and a struct with a list of structs."""
import duckdb
from place import TESTS
PATH=f'{TESTS}/nf.parquet'
duckdb.sql(f"""copy (from (values
 (0,[1,2,3],map {{'a':1,'b':2}},{{'a':1,'d':[{{'x':1}},{{'x':2}}]}}),
 (1,[]::int[],map {{}}::map(varchar,int),{{'a':null,'d':[]}}),
 (2,null,null,null),
 (3,[3,null],map {{'c':null}},{{'a':3,'d':[{{'x':null}},null]}})) t(id,l,m,s)) to '{PATH}'""")
