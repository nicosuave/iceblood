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
    # /v1/server features
    c=http.client.HTTPConnection(*HOST); c.request('GET','/v1/server'); r=c.getresponse(); assert r.status==200
    info=json.loads(r.read()); assert 'types' in info.get('features',[]) and 'estimates' in info.get('features',[]), info
    # /v1/schema Iceblood-Estimated-Rows
    def schema_req(sql,**h):
        c=http.client.HTTPConnection(*HOST); c.request('POST','/v1/schema',sql.encode(),h); r=c.getresponse(); body=r.read()
        assert r.status==200,(r.status,body); return pa.ipc.open_stream(body).schema,r.getheader('Iceblood-Estimated-Rows'),body
    sch_li,est_li,raw_li=schema_req('select * from s.lineitem'); assert est_li=='6000000',est_li
    sch_k,est_k,_=schema_req('select * from s.kinds'); assert est_k=='200003',est_k
    _,est_lim,_=schema_req('select * from s.kinds limit 9'); assert est_lim=='9',est_lim
    _,est_zero,_=schema_req('select 1 where false'); assert est_zero=='0',est_zero
    _,est_agg,_=schema_req('select count(*) from s.lineitem'); assert est_agg=='1',est_agg
    # Iceblood-Types: sql on /v1/schema and /v1/query, and unchanged bytes without the header
    sql_q="select cast(1 as bigint) as bi, cast('{\"a\":1}' as json) as j, cast('1010' as bit) as bt, cast('550e8400-e29b-41d4-a716-446655440000' as uuid) as u, cast('12:34:56+02:00' as timetz) as tz, cast(42 as uhugeint) as uh, cast(99 as hugeint) as h, cast(12345 as bignum) as bn, cast('a' as enum('a','b')) as en, {'x': cast(1 as integer), 'y': cast(2.5 as float), 'tz': cast('01:02:03+00:00' as timetz)} as st, [cast(1 as integer), cast(2 as integer)]::integer[2] as arr"
    sch_plain,_,raw_plain=schema_req(sql_q)
    for f in sch_plain: assert not (f.metadata and b'iceblood:type' in f.metadata), f
    sch_sql,_,raw_sql=schema_req(sql_q,**{'Iceblood-Types':'sql'})
    assert raw_plain!=raw_sql
    def mtype(f): return f.metadata.get(b'iceblood:type').decode() if f.metadata and b'iceblood:type' in f.metadata else None
    assert mtype(sch_sql.field('bi')) is None
    assert mtype(sch_sql.field('j'))=='JSON'
    assert mtype(sch_sql.field('bt'))=='BIT'
    assert mtype(sch_sql.field('u'))=='UUID'
    assert mtype(sch_sql.field('tz'))=='TIME WITH TIME ZONE'
    assert mtype(sch_sql.field('uh'))=='UHUGEINT'
    assert mtype(sch_sql.field('h'))=='HUGEINT'
    assert mtype(sch_sql.field('bn'))=='BIGNUM'
    assert mtype(sch_sql.field('en'))=="ENUM('a', 'b')"
    st_f=sch_sql.field('st'); assert mtype(st_f.type.field('x'))=='INTEGER' and mtype(st_f.type.field('y'))=='FLOAT' and mtype(st_f.type.field('tz'))=='TIME WITH TIME ZONE'
    arr_f=sch_sql.field('arr'); assert mtype(arr_f)=='INTEGER[2]' and mtype(arr_f.type.value_field)=='INTEGER'
    _,bs_plain,_=q(sql_q); t_plain=table(bs_plain)
    for f in t_plain.schema: assert not (f.metadata and b'iceblood:type' in f.metadata), f
    _,bs_sql,_=q(sql_q,**{'Iceblood-Types':'sql'}); t_sql=table(bs_sql)
    assert t_sql.schema==sch_sql
    # Streaming query (> 65536 rows) with Iceblood-Types: sql preserves told-apart types across streams
    _,bs_stream,_=q("select cast(i as uhugeint) as uh, cast('a' as enum('a','b')) as en from range(70000) r(i)",streams=2,**{'Iceblood-Types':'sql'})
    t_stream=table(bs_stream); assert len(t_stream)==70000
    assert mtype(t_stream.schema.field('uh'))=='UHUGEINT' and mtype(t_stream.schema.field('en'))=="ENUM('a', 'b')"
    # Twins must not share a run between requests with and without Iceblood-Types: sql
    twin_sql="select cast('{\"k\":1}' as json) as j, count(*) as n from s.lineitem"
    with ThreadPoolExecutor(2) as ex:
        f1=ex.submit(q,twin_sql)
        f2=ex.submit(q,twin_sql,**{'Iceblood-Types':'sql'})
        _,b1,_=f1.result(); _,b2,_=f2.result()
    assert mtype(table(b1).schema.field('j')) is None and mtype(table(b2).schema.field('j'))=='JSON'
    # Secure view must omit Iceblood-Estimated-Rows over HTTP
    if os.environ.get('ICEBLOOD'):
        import socket, subprocess, tempfile
        with socket.socket() as sk:
            sk.bind(('127.0.0.1', 0)); sv_port = sk.getsockname()[1]
        with tempfile.TemporaryDirectory() as sv_dir:
            sv_proc = subprocess.Popen([os.environ['ICEBLOOD'], 'serve', '--allow-writes', '--folder', sv_dir, '--listen', f'127.0.0.1:{sv_port}'])
            try:
                for _ in range(100):
                    with socket.socket() as sk:
                        if sk.connect_ex(('127.0.0.1', sv_port)) == 0: break
                    time.sleep(0.05)
                def sv_post(path, sql):
                    c = http.client.HTTPConnection('127.0.0.1', sv_port)
                    c.request('POST', path, sql.encode()); r = c.getresponse(); body = r.read()
                    assert r.status == 200, (r.status, body); return r.getheader('Iceblood-Estimated-Rows')
                sv_post('/v1/query', 'create table t (id bigint)')
                sv_post('/v1/query', 'insert into t select i from range(25) r(i)')
                sv_post('/v1/query', 'create secure view sv as select id from t where id > 10')
                assert sv_post('/v1/schema', 'select * from t') == '25'
                assert sv_post('/v1/schema', 'select * from sv') is None
            finally:
                sv_proc.terminate(); sv_proc.wait()
    for e in ('selec 1','select 1 from s.nope','select x from "/etc/passwd"','select 1 from "../wh".s','select 1 from "http://x/y"'):
        r=q(e); print(r); assert r[0] in (400,404)
