# events_day_mk.py OUT: a wide events table partitioned by day and sorted by event, three files of 1.2M rows in row groups of 440k.
# `day_any` has the rows of an event in arbitrary order, `day_time` in time order. Needs pyiceberg.
import numpy as np, pyarrow as pa, pyarrow.parquet as pq, os, shutil, sys
from pyiceberg.catalog.sql import SqlCatalog
from pyiceberg.transforms import DayTransform
W=os.path.abspath(sys.argv[1]); os.makedirs(W)
cat=SqlCatalog('x',uri=f'sqlite:///{W}/cat.db',warehouse=f'file://{W}'); cat.create_namespace('m')
g=np.random.default_rng(2); F=3; N=1_200_000; DAY=1_760_054_400_000_000
names=pa.array([f'{a}_{b}' for a in ['page','button','offer','survey','session','reward','push','account'] for b in ['viewed','clicked','started','completed','failed','dismissed','loaded','shared']])
p=1/np.arange(1,65)**1.1; p/=p.sum()
hexa=lambda n,k:pa.array([f'{v*2654435761%2**64:016x}-{v*40503%2**32:08x}' for v in range(k,k+n)])
users,sessions,vals=hexa(400_000,0),hexa(900_000,1_000_000),pa.array([f'v{x}' for x in range(500)])
T={}
for i in range(F):
    ts=DAY+g.integers(0,86_400_000_000,N); r=g.integers(0,1000,(N,4))
    js=pa.array([f'{{"offer_id":"off_{a}","screen":"scr_{b%40}","variant":"{"ABC"[c%3]}","position":{d%20}}}' for a,b,c,d in r.tolist()])
    c={'event_id':hexa(N,2_000_000+i*N),'ts':pa.array(ts,pa.timestamp('us')),'event':names.take(pa.array(g.choice(64,N,p=p))),'user_id':users.take(pa.array(g.zipf(1.3,N)%400_000)),'session_id':sessions.take(pa.array(g.integers(0,900_000,N))),'properties':js}
    for k in range(20): c[f'col_{k}']=vals.take(pa.array(g.integers(0,500,N)))
    t=pa.table(c)
    for n in ['day_any','day_time']:
        x=t.sort_by([('event','ascending')]+([('ts','ascending')] if n=='day_time' else []))
        if n not in T:
            T[n]=cat.create_table(f'm.{n}',x.schema,location=f'file://{W}/{n}')
            with T[n].update_spec() as u: u.add_field('ts',DayTransform(),'ts_day')
        d=f'{W}/{n}/data'; os.makedirs(d,exist_ok=True); f=f'{d}/{i}.parquet'
        pq.write_table(x,f,compression='zstd',row_group_size=440_000,write_page_index=True,data_page_size=1<<20,max_rows_per_page=20_000)
        T[n].add_files([f])
for n in T:
    md=cat.load_table(f'm.{n}').metadata_location.replace('file://','')
    shutil.copy(md,f'{W}/{n}/metadata/v1.metadata.json'); open(f'{W}/{n}/metadata/version-hint.text','w').write('1')
