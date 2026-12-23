"""write.py IB NAME WAREHOUSE [K=V...]: create, insert 3 million rows, 8 writers at once, then read."""
from place import T
import sys,os,subprocess,time,concurrent.futures as cf
IB,NAME,WH=sys.argv[1:4]; env={'PATH':os.environ['PATH'],'HOME':'/nonexistent','NO_PROXY':'127.0.0.1','AWS_EC2_METADATA_DISABLED':'true'}|dict(x.split('=',1) for x in sys.argv[4:])
SRC=T+'/src3m/t'; T='w'+str(int(time.time()*1000))[-7:]
def q(s):
    r=subprocess.run([IB,'--warehouse',WH,s],env=env,capture_output=True,text=True,timeout=120); return (r.stdout+r.stderr).strip().replace('\n',' ')[:260]
def show(*a): print(NAME,'|',*a,flush=True)
show(q(f'create table {T} (id bigint, s varchar)')); show('again:',q(f'create table {T} (id bigint)'))
show(q(f'insert into {T} select id, s from "{SRC}"'))
with cf.ThreadPoolExecutor(8) as ex: rs=list(ex.map(lambda i:q(f"insert into {T} values ({-1-i}, 'é {i}')"),range(8)))
good=[i for i,r in enumerate(rs) if r.startswith('Count 1')]; show('writers at once:',len(good),'of 8 said yes;',set(r[:120] for i,r in enumerate(rs) if i not in good))
a=q(f'select count(*), sum(id), count(distinct s) from {T}'); want=f'{3000000+len(good)},{4499998500000-sum(i+1 for i in good)},{2995434+len(good)}'
show('ok  ' if want in a else 'FAIL',a,'want',want)
