# Intervals, which Arrow has as months, days and nanoseconds: alone, in lists and structs, null, short, long and negative.
import pyarrow as pa
import http.client
def q(sql):
    c=http.client.HTTPConnection('127.0.0.1',8123); c.request('POST','/v1/query',sql.encode(),{'Accept':'application/vnd.apache.arrow.stream'}); r=c.getresponse(); return r.status,r.read()
def got(sql):
    s,b=q(sql); assert s==200,b; t=pa.ipc.open_stream(b).read_all(); t.validate(full=True); return t
M=lambda *x: pa.MonthDayNano(x)
t=got("select x from (values (1,interval '1 year 2 months 3 days 04:05:06.789'),(2,null),(3,interval '-1 month 5 days -00:00:01'),(4,interval '0 days')) v(i,x) order by i")
assert t.schema.types==[pa.month_day_nano_interval()] and t['x'].to_pylist()==[M(14,3,14706789000000),None,M(-1,5,-1000000000),M(0,0,0)],t
t=got("select to_hours(n) x from (values (1),(2),(-30)) v(n)")
assert t['x'].to_pylist()==[M(0,0,n*3600*10**9) for n in (1,2,-30)],t
t=got("select [interval '1 day',null,interval '2 months'] l, {'a':interval '1 week','b':1} s, map([1],[interval '1 minute']) m")
assert t.to_pylist()==[{'l':[M(0,1,0),None,M(2,0,0)],'s':{'a':M(0,7,0),'b':1},'m':[(1,M(0,0,60*10**9))]}],t.to_pylist()
# More hours than nanoseconds can count become days.
t=got("select to_hours(n) x from (values (100000001)) v(n)"); assert t['x'].to_pylist()==[M(0,100000001//24,100000001%24*3600*10**9)],t
t=got("select n%5 k, max(to_days(n)) x from (select unnest(range(100000)) n) group by k order by k"); assert t['x'].to_pylist()==[M(0,99995+k,0) for k in range(5)],t
print('intervals ok')
