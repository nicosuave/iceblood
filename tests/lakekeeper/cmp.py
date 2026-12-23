"""cmp.py WAREHOUSE BIN [K=V..]: 32 queries through iceblood and DuckDB. K=V are settings for iceblood; TOK=.. is a token for DuckDB."""
import sys,subprocess,random,re,csv,io
from place import c,LK
W=sys.argv[1]; B=sys.argv[2]; EXTRA=dict(x.split('=',1) for x in sys.argv[3:])
c.execute("drop secret if exists k"); c.execute("attach 'strict' as lk (type iceberg, endpoint 'http://127.0.0.1:8181/catalog', authorization_type 'none')") if not EXTRA else c.execute(f"create or replace secret o(type iceberg, token '{EXTRA['TOK']}')") and c.execute("attach 'strict' as lk (type iceberg, endpoint 'http://127.0.0.1:8181/catalog', secret o)")
F=["l_shipdate >= date '1994-01-01' and l_shipdate < date '1995-01-01'","l_orderkey > 0","l_orderkey in (1,5,7,1400000)","l_shipmode in ('MAIL','SHIP')","(l_shipdate < date '1993-01-01' or l_shipdate > date '1998-06-01')","l_partkey in (3, 150000, 77)","l_discount > 0.09","l_shipdate = date '1996-02-29'"]
A=["count(*)","sum(l_quantity)","min(l_shipdate)","max(l_comment)","sum(l_extendedprice*(1-l_discount))","max(l_receiptdate)","min(l_partkey)"]
random.seed(5); Q=[]
for i in range(30):
    f=random.choice(F); f=f if random.random()<.5 else f"({f}) {random.choice(['and','or'])} {random.choice(F)}"
    Q.append(f"select l_returnflag, {', '.join(random.sample(A,3))} from tpch.lineitem where {f} group by 1")
Q.append("select o_orderpriority,count(*) from tpch.orders, tpch.lineitem where o_orderkey=l_orderkey and l_receiptdate>=date '1994-01-01' and l_receiptdate<date '1995-01-01' and l_shipdate<l_commitdate group by 1")
Q.append("select count(*),sum(o_totalprice) from deep.er.orders")
def norm(rows): return sorted(tuple('' if v is None else (f'{float(v):.6g}' if re.fullmatch(r'-?\d+(\.\d+)?(e[-+]?\d+)?',str(v)) else str(v)) for v in r) for r in rows)
bad=0
for q in Q:
    env={'PATH':'/usr/bin','ICEBERG_CATALOG_URI':'http://127.0.0.1:8181/catalog','ICEBERG_CATALOG_WAREHOUSE':W}; env.update({k:v for k,v in EXTRA.items() if k!='TOK'})
    r=subprocess.run([B,q],env=env,capture_output=True,text=True)
    try: want=norm(c.execute(re.sub(r'\b(from |, )(tpch\.|deep\.er\.)',lambda m:m[1]+('lk.tpch.' if m[2]=='tpch.' else 'lk."deep.er".'),q)).fetchall())
    except Exception as e: want=None; bad+=1; print('DUCK',str(e)[:200])
    got=norm(list(csv.reader(io.StringIO(r.stdout)))[1:]) if r.returncode==0 else r.stderr[-300:]
    if want is not None and got!=want: bad+=1; print('DIFF',q,got[:3],want[:3])
print(W,'queries',len(Q),'bad',bad)
sys.exit(bool(bad))
