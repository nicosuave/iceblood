import os, http.client, pyarrow as pa, glob, json, time, sys, io, threading
import pyarrow.parquet as pq, polars as pl, duckdb
from concurrent.futures import ThreadPoolExecutor
HOST=('127.0.0.1',8123)
def q(sql,streams=1,codecs='',path='/v1/query',**h):
    c=http.client.HTTPConnection(*HOST); a='application/vnd.apache.arrow.stream'+(f'; codecs="{codecs}"' if codecs else '')
    c.request('POST',path,sql.encode(),{'Accept':a,'Iceblood-Max-Streams':str(streams),**h}); r=c.getresponse()
    if r.status!=200: return r.status,json.loads(r.read())
    n=int(r.getheader('Iceblood-Streams') or 1); i=r.getheader('Iceblood-Query-Id')
    def rd(k):
        if k==0: return r.read()
        d=http.client.HTTPConnection(*HOST); d.request('GET',f'/v1/query/{i}/{k}'); x=d.getresponse(); assert x.status==200,(x.status,x.read()); return x.read()
    with ThreadPoolExecutor(n) as p: bs=list(p.map(rd,range(n)))
    return n,bs,i
def table(bs):
    ts=[pa.ipc.open_stream(b) for b in bs]; sch=ts[0].schema; bl=[list(t) for t in ts]
    out=[];k=0
    while k//len(bl)<len(bl[k%len(bl)]): out.append(bl[k%len(bl)][k//len(bl)]);k+=1
    assert sum(map(len,bl))==k; assert all(t.schema==sch for t in ts)
    t=pa.Table.from_batches(out,sch); t.validate(full=True); return t
if __name__=='__main__':
    src=pq.read_table(glob.glob(os.environ.get('ICEBLOOD_TEST_WAREHOUSE','/tmp/iceblood-test-warehouse')+'/s/kinds/data/*.parquet')[0])
    for s in (1,3,8):
        for c in ('','lz4','zstd','br, lz4'):
            n,bs,_=q('select * from s.kinds order by id',s,c); t=table(bs)
            want=src.cast(t.schema); assert t.equals(want),(s,c); print(s,c,n,len(t),sum(map(len,bs)),'ok',flush=True)
            if s==1:
                p=pl.read_ipc_stream(io.BytesIO(bs[0])); assert p.equals(pl.from_arrow(want)); 
                r=pa.ipc.open_stream(bs[0]); assert duckdb.sql('select count(*),count(t) from r').fetchall()[0]==(len(want),len(want)-want['t'].null_count)
    print(t.schema)
    for sql in ("select null as x, true b, date '2020-02-29' d, timestamp '1969-12-31 23:59:59.999999' ts, 1.5 dec, 1e3 f, '' e, 'é' u","select * from s.kinds where id<0","select 1 where false","select b from s.kinds order by id limit 9","select sum(q),avg(q),min(price) from s.lineitem"):
        n,bs,_=q(sql,4); t=table(bs); print(sql,'->',t.to_pylist()[:9],t.schema.types)
        print(pl.read_ipc_stream(io.BytesIO(bs[0])).shape)
    n,bs,_=q('select * from s.lineitem',path='/v1/schema'); print(table(bs).schema.names)
    for e in ('selec 1','select 1 from s.nope','select x from "/etc/passwd"','select 1 from "../wh".s','select 1 from "http://x/y"'):
        r=q(e); print(r); assert r[0] in (400,404)
