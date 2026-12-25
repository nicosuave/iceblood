"""infinite_tables.py BINARY: infinite dates and timestamps in Iceberg tables, partitioned by each transform. 25 filters and a DELETE per table, compared
with DuckDB over the same rows."""
import subprocess, sys, tempfile, duckdb
B, D = sys.argv[1], tempfile.mkdtemp(); worst = 0
def ib(q):
    p=subprocess.run([B,'--no-init','--folder',D,q],capture_output=True,text=True); return p.stdout.strip() if p.returncode==0 else 'ERR '+p.stderr.strip()[:200]
src="select i, case i%50 when 0 then 'infinity'::timestamp when 1 then '-infinity' when 2 then null else '2024-01-01'::timestamp + i * interval 1 hour end as ts, case i%40 when 0 then 'infinity'::date when 3 then '-infinity' else '2024-01-01'::date + (i%900)::int end as d from range(2000) r(i)"
db=duckdb.connect(); db.sql(f'create table t as {src}')
for part in ['', 'year(ts)','month(ts)','day(ts)','hour(ts)','month(d)','day(d)','bucket(4, ts)','d','ts']:
    n='t_'+''.join(c for c in part if c.isalnum())
    if part=='ts' or part=='hour(ts)' or part=='d': lim=' where i<300'
    else: lim=''
    r=ib(f"create table {n} (i bigint, ts timestamp, d date){' partitioned by ('+part+')' if part else ''}"); r2=ib(f"insert into {n} {src}{lim}")
    if 'ERR' in r+r2: print(part,r,r2)
    bad=0
    for w in ["ts='infinity'","ts='-infinity'","ts>'2024-02-10'","ts<='2024-02-10'","year(ts)=2024","not (year(ts)=2024)","ts is null","year(ts) is null","date_trunc('month',ts)='2024-02-01'","date_trunc('month',ts)<>'2024-02-01'","d='infinity'","d>='2025-01-01'","d<'2025-01-01'","month(d)=3","d::timestamp>'2025-01-01'","ts::date='infinity'","ts::date='2024-02-03'","d+5>'2025-01-01'","isfinite(ts)","ts in ('infinity','2024-01-05 03:00:00')","ts<>'infinity'","ts between '2024-03-01' and 'infinity'","d not in ('infinity','2024-05-05')","hour(ts)<5", "ts - interval 1 day > '2024-02-01'"]:
        q="select count(*),sum(i),min(ts)::varchar,max(ts)::varchar,min(d)::varchar,max(d)::varchar from "
        want=','.join('NULL' if x is None else str(x) for x in db.sql(q+f"(from t{lim}) where {w}").fetchall()[0])
        got=ib(q+f"{n} where {w}").split('\n')[-1]
        if want!=got: bad+=1; print('BAD',part,w,want,got)
    ib(f"delete from {n} where ts='infinity' or year(ts) is null and d='infinity'"); 
    want=str(db.sql(f"select count(*) from (from t{lim}) where not coalesce(ts='infinity' or year(ts) is null and d='infinity',false)").fetchall()[0][0])
    got=ib(f"select count(*) from {n}").split('\n')[-1]
    bad += want != got; worst += bad; print(part or 'no partitions', bad, 'bad', want, got)
sys.exit(worst > 0)
