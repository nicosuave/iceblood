"""changes.py WAREHOUSE BIN [K=V..]: views and table maintenance through Lakekeeper, and what other clients then see. K=V are
settings for iceblood. Random changes of rows and tables are in ../writes, with --catalog."""
import os,re,subprocess,sys
from place import LK,MOTO
from pyiceberg.catalog import load_catalog
W,B=sys.argv[1:3]; ENV={'PATH':'/usr/bin','ICEBERG_CATALOG_URI':LK+'/catalog','ICEBERG_CATALOG_WAREHOUSE':W}|dict(x.split('=',1) for x in sys.argv[3:]); N=f'changes{os.getpid()}'
def ice(q,fails=False):
    r=subprocess.run([B,q.replace('@',N+'.')],env=ENV,capture_output=True,text=True)
    if bool(r.returncode)!=fails: sys.exit(f'{"DID NOT FAIL" if fails else "FAILED"} {q}\n{r.stderr}{r.stdout}')
    return [l for l in (r.stderr if fails else r.stdout).split('\n') if l and 'time_us' not in l][0 if fails else 1:]
def same(q,want):
    got=ice(q)
    if got!=want: sys.exit(f'DIFFERENT {q}\n  got {got}\n  want {want}')
os.environ.setdefault('PYICEBERG_MAX_WORKERS','1') # with more, one in six or so runs of PyIceberg on `sign` had a HEAD of its own refused
k=load_catalog(W,type='rest',uri=ENV['ICEBERG_CATALOG_URI'],warehouse=W,**({'token':ENV['TOK']} if 'TOK' in ENV else {}),**{'s3.endpoint':MOTO,'header.X-Iceberg-Access-Delegation':'remote-signing' if W=='sign' else 'vended-credentials'})
rows=lambda t,**a: k.load_table(f'{N}.{t}').scan(**a).to_arrow().num_rows
ice(f'create schema {N}'); ice('create table @t (a int, b varchar) partitioned by (b)')
for i in range(4): ice(f"insert into @t values ({i}, 'x'), ({i+10}, 'y')")
# views
ice("create view @v (n, b) as select a, b from @t where b = 'x'"); same('select sum(n) from @v',['6'])
ice("create or replace view @v as select * from @t where a > 10"); same('select count(*) from @v',['3'])
assert (N,'v') in k.list_views(N),k.list_views(N)
ice('alter view @v rename to w'); same('select count(*) from @w',['3']); ice('select * from @v',True); ice('drop view @w'); assert not k.list_views(N)
# snapshots, branches and tags
second=ice(f"call system.ancestors_of('@t')")[2].split(',')[0]
ice(f'alter table @t create tag keep as of version {second} retain 5 days'); ice('alter table @t create branch dev'); ice('alter table @t write ordered by a desc')
ice("call system.rewrite_manifests('@t')"); same('select count(*) from @t',['8'])
ice(f"call system.rollback_to_snapshot('@t', {second})"); same('select count(*) from @t',['4']); assert rows('t')==4
ice("call system.fast_forward('@t', 'main', 'dev')"); same('select count(*) from @t',['8'])
ice("call system.expire_snapshots(table => '@t', older_than => timestamp '2099-01-01', retain_last => 1)"); same('select count(*), sum(a) from @t',['8,52'])
assert rows('t')==8 and rows('t',snapshot_id=int(second))==4
# tables made from queries, renamed and dropped
ice("create table @c as select b, count(*) n from @t group by b"); ice('alter table @c rename to d'); same('select * from @d order by b',['x,4','y,4']); assert rows('d')==2
ice('drop table @d'); ice('select * from @d',True); assert [t[-1] for t in k.list_tables(N)]==['t']
# Last, because of the known failure in README.md: with `sign` everything above has passed when this fails.
ice("call system.remove_orphan_files(table => '@t', dry_run => true)")
ice(f'drop schema {N}',True); ice(f'drop schema {N} cascade'); assert (N,) not in k.list_namespaces()
print(W,'changes: all as expected')
