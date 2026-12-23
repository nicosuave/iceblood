"""load.py WAREHOUSE: fills 'strict' or 'sign' with orders and lineitem of TPC-H at scale factor 0.25, through PyIceberg: partitions,
deleted rows, and a table in a namespace of two levels. 'sign' goes through s3fs, and moto's checks have to be off for it."""
import sys,time
from place import c,MOTO,LK
from pyiceberg.catalog import load_catalog
from pyiceberg.transforms import MonthTransform
w=sys.argv[1]; c.execute('call dbgen(sf=0.25)'); t=time.time()
li=c.execute('from lineitem').to_arrow_table(); od=c.execute('from orders').to_arrow_table()
k=load_catalog(w,**{'type':'rest','uri':LK+'/catalog','warehouse':w,'s3.endpoint':MOTO,'header.X-Iceberg-Access-Delegation':'remote-signing' if w=='sign' else 'vended-credentials'})
k.create_namespace_if_not_exists('tpch'); k.create_namespace_if_not_exists(('deep',)); k.create_namespace_if_not_exists(('deep','er'))
a=k.create_table('tpch.orders',schema=od.schema); a.append(od)
b=k.create_table('tpch.lineitem',schema=li.schema)
with b.update_spec() as u: u.add_field('l_shipdate',MonthTransform(),'ship_month')
b.append(li.slice(0,li.num_rows//2)); b.append(li.slice(li.num_rows//2))
b.delete("l_orderkey < 1000")
d=k.create_table(('deep','er','orders'),schema=od.schema); d.append(od.slice(0,1000))
print(w,b.metadata_location,round(time.time()-t),'s')
