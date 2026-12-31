import http.client,pyarrow as pa,io,datetime as D,decimal,sys
def ipc(vals,types,rows=1,**o):
    a=[pa.array([v]*rows,t) for v,t in zip(vals,types)]
    b=pa.record_batch(a,names=['x']*len(a)); s=io.BytesIO()
    with pa.ipc.new_stream(s,b.schema,options=pa.ipc.IpcWriteOptions(**o)) as w: w.write_batch(b)
    return s.getvalue()
def q(sql,vals=(),types=(),path='/v1/query',rows=1,**o):
    s=sql.encode(); body=s+(ipc(vals,types,rows,**o) if vals else b'')
    c=http.client.HTTPConnection('127.0.0.1',8123,timeout=60); c.request('POST',path,body,{'Iceblood-Sql-Length':str(len(s))}); r=c.getresponse(); d=r.read()
    if r.status!=200: return r.status,d.decode()
    t=pa.ipc.open_stream(d).read_all(); return (str(t.schema).replace('\n',', '),t.to_pylist())
d=decimal.Decimal
allv=[1,-2,300,-70000,2**40,255,65535,2**32-1,2**64-1,True,1.5,-0.25,d('123.45'),d('12345678901234567890123.4'),D.date(2020,2,29),D.date(1960,1,1),D.datetime(2021,3,4,5,6,7),D.datetime(2021,3,4,5,6,7,89000),D.datetime(2021,3,4,5,6,7,89),"it's 'é'; drop","big",None]
allt=[pa.int8(),pa.int8(),pa.int16(),pa.int32(),pa.int64(),pa.uint8(),pa.uint16(),pa.uint32(),pa.uint64(),pa.bool_(),pa.float32(),pa.float64(),pa.decimal128(5,2),pa.decimal128(38,1),pa.date32(),pa.date64(),pa.timestamp('s'),pa.timestamp('ms'),pa.timestamp('us'),pa.utf8(),pa.large_utf8(),pa.null()]
sql='select '+', '.join(f'${i+1} as c{i}' for i in range(len(allv)))
for comp in (None,'zstd','lz4'):
    r=q(sql,allv,allt,compression=comp); 
    row=r[1][0]; bad=[(i,allv[i],row[f'c{i}']) for i in range(len(allv)) if row[f'c{i}']!=allv[i]]; print(comp,'mismatch',bad); assert not bad
print(r[0])
print('select ? + ?',q('select ? + ? as s',[1,2],[pa.int32(),pa.int64()]))
def ns(v):   # to_pylist can't show nanoseconds
    b=b'select ? as t'; c=http.client.HTTPConnection('127.0.0.1',8123); c.request('POST','/v1/query',b+ipc([v],[pa.timestamp('ns')]),{'Iceblood-Sql-Length':str(len(b))})
    return pa.ipc.open_stream(c.getresponse().read()).read_all()['t'].cast(pa.int64()).to_pylist()
assert ns(1001)==[1001] and ns(1614834367000001000)==[1614834367000001000]
w=(q('select count(*) n from s.lineitem where mode = ? and price < ? and d >= ?',['AIR',500.0,D.date(1995,1,1)],[pa.utf8(),pa.float64(),pa.date32()]), q("select count(*) n from s.lineitem where mode = 'AIR' and price < 500.0 and d >= date '1995-01-01'"))
print('where',w); assert w[0]==w[1]
print('limit',q('select k from s.lineitem order by k limit ?',[2],[pa.int64()]))
print('schema',q('select ? as a, k from s.lineitem where k = $1'.replace('$1','?'),[1.5,3],[pa.float64(),pa.int64()],'/v1/schema'))
# Parameterized /v1/schema and /v1/query with Iceblood-Types: sql and Iceblood-Estimated-Rows
def qh(sql,vals,types,path,**extra):
    s=sql.encode(); body=s+ipc(vals,types)
    c=http.client.HTTPConnection('127.0.0.1',8123,timeout=60)
    c.request('POST',path,body,{'Iceblood-Sql-Length':str(len(s)),**extra}); r=c.getresponse(); d=r.read()
    assert r.status==200,(r.status,d); return pa.ipc.open_stream(d).read_all(),r.getheader('Iceblood-Estimated-Rows')
p_sch,p_est=qh('select cast(? as json) as j, k from s.lineitem where k = ?',['{"x":1}',3],[pa.utf8(),pa.int64()],'/v1/schema',**{'Iceblood-Types':'sql'})
assert p_sch.schema.field('j').metadata.get(b'iceblood:type')==b'JSON' and p_est is not None and int(p_est)>=1
p_res,_=qh('select cast(? as json) as j, k from s.lineitem where k = ?',['{"x":1}',3],[pa.utf8(),pa.int64()],'/v1/query',**{'Iceblood-Types':'sql'})
assert p_res.schema.field('j').metadata.get(b'iceblood:type')==b'JSON' and p_res['j'].to_pylist()==['{"x":1}']
p_plain,_=qh('select cast(? as json) as j, k from s.lineitem where k = ?',['{"x":1}',3],[pa.utf8(),pa.int64()],'/v1/query')
assert not (p_plain.schema.field('j').metadata and b'iceblood:type' in p_plain.schema.field('j').metadata)
for a in [('select ?',),('select 1',[1],[pa.int64()]),('select ? as a',[1],[pa.int64()],'/v1/query',2),('select ? as a',[b'x'],[pa.binary()]),('select ? as a, $2',[1,2],[pa.int64()]*2),('select ? as a',[d('100')],[pa.decimal128(3,-2)]),('select ? as a',[[1]],[pa.list_(pa.int64())]),('select ? as a',['s'],[pa.string_view()])]: r=q(*a); print(a[0],r); assert r[0] in (400,501)
def raw(b,n):
    c=http.client.HTTPConnection('127.0.0.1',8123,timeout=60); c.request('POST','/v1/query',b,{'Iceblood-Sql-Length':n}); r=c.getresponse(); return r.status,r.read()
print(raw(b'select ?garbage','8'),raw(b'select 1','99'),raw(b'select 1','x'),raw(b'select 1','8')[0])
full=ipc([1,'abc'],[pa.int64(),pa.utf8()]); st={}
import random; random.seed(1)
for i in range(300):
    b=bytearray(full); b[random.randrange(len(b))]^=1<<random.randrange(8); s=raw(b'select ?, ?'+bytes(b),'11'); k=(s[0],b'crashed' in s[1]); st[k]=st.get(k,0)+1
print('one bit flipped',st); assert not any(crashed or code==500 for code,crashed in st)
