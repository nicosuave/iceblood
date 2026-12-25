import http.client,pyarrow as pa,io
def q(s,p='/v1/query',full=True):
    c=http.client.HTTPConnection('127.0.0.1',8123); c.request('POST',p,s.encode()); r=c.getresponse(); b=r.read()
    if r.status!=200: return r.status,b
    t=pa.ipc.open_stream(b).read_all(); t.validate(full=full); return t.schema.to_string().replace('\n',', '),t.to_pylist()
big="(values (9223372036854775807, 9000000000000000.25), (9223372036854775807, 9000000000000000.25)) t(x, d)"
from decimal import Decimal as D
r=q(f'select sum(x) a, -sum(x) b, sum(d) c, max(x) e from {big}'); print(r)
assert r[1]==[{'a':D(2**64-2),'b':D(2-2**64),'c':D('18000000000000000.50'),'e':2**63-1}]
# A HUGEINT of 39 digits has the bits it needs, as in DuckDB, though Arrow's type promises 38.
r=q(f'select sum(x) * 9223372036854775807 a from {big}',full=False); print(r); assert r[1]==[{'a':D((2**64-2)*(2**63-1))}]
r=q(f'select sum(x)::decimal(38,0) * 9223372036854775807 a from {big}'); print(r); assert r[0]==400 and b'22003' in r[1]
