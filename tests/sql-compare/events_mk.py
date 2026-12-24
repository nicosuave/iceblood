# events_mk.py OUT: synthetic events tables of 26 columns partitioned by hour, three hours of 1.5M rows, one file each, in the new folder OUT.
# `mixed` is in time order, `byevent` sorted by event name. Needs pyiceberg.
import numpy as np, pyarrow as pa, pyarrow.parquet as pq, os, shutil, sys
from pyiceberg.catalog.sql import SqlCatalog
from pyiceberg.partitioning import PartitionSpec, PartitionField
from pyiceberg.transforms import HourTransform
W=os.path.abspath(sys.argv[1]); os.makedirs(W)
cat=SqlCatalog('x',uri=f'sqlite:///{W}/cat.db',warehouse=f'file://{W}'); cat.create_namespace('m')
g=np.random.default_rng(1); H=3; N=1_500_000
names=[f'{a}_{b}' for a in ['page','button','product','cart','session','order','email','account'] for b in ['viewed','clicked','started','completed','failed','dismissed','loaded','shared']]
p=1/np.arange(1,65)**1.1; p/=p.sum()
def table(h):
    ev=g.choice(64,N,p=p); us=g.zipf(1.3,N)%400_000; se=g.integers(0,900_000,N)
    ts=np.sort(g.integers(0,3_600_000_000,N))+1_760_000_400_000_000//3_600_000_000*3_600_000_000+h*3_600_000_000
    hexa=lambda x:[f'{int(v)*2654435761%2**64:016x}-{int(v)*40503%2**32:08x}' for v in x]
    ui=pa.array(hexa(range(400_000))).take(pa.array(us)); si=pa.array(hexa(range(1_000_000,1_900_000))).take(pa.array(se))
    r=g.integers(0,1000,(N,4)); amt=g.integers(0,100000,N)
    js=pa.array([f'{{"product_id":"p_{a}","screen":"scr_{b%40}","variant":"{"ABC"[c%3]}","position":{d%20},"amount":{m/100},"request_id":"{m*7919%2**40:010x}"}}' for (a,b,c,d),m in zip(r.tolist(),amt.tolist())])
    c={'event_id':pa.array(hexa(np.arange(N)+h*N)),'ts':pa.array(ts,pa.timestamp('us')),'event':pa.array(names).take(pa.array(ev)),'user_id':ui,'session_id':si,'properties':js}
    for k in range(20): c[f'col_{k}']=pa.array([f'v{x}' for x in range(500)]).take(pa.array(g.integers(0,500,N)))
    return pa.table(c)
T={}
for h in range(H):
    t=table(h)
    for n in ['mixed','byevent']:
        x=t.sort_by([('event','ascending')]) if n=='byevent' else t
        if n not in T: T[n]=cat.create_table(f'm.{n}',x.schema,location=f'file://{W}/{n}'); 
        if h==0:
            with T[n].update_spec() as u: u.add_field('ts',HourTransform(),'ts_hour')
        d=f'{W}/{n}/data/ts_hour={h}'; os.makedirs(d); f=f'{d}/{h}.parquet'
        pq.write_table(x,f,compression='zstd',row_group_size=500_000,write_page_index=True,data_page_size=1<<20,max_rows_per_page=20_000)
        T[n].add_files([f])
    print(h,flush=True)
for n in T:
    md=cat.load_table(f'm.{n}').metadata_location.replace('file://','')
    shutil.copy(md,f'{W}/{n}/metadata/v1.metadata.json'); open(f'{W}/{n}/metadata/version-hint.text','w').write('1')
