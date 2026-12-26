"""replaced_race.py ICEBLOOD WRITERS EACH: writers that replace one table of a REST catalog and insert into it at once. Each statement writes rows with a number of its own.
Every snapshot must hold what the one before it held and the statement's rows, or those alone after a replacement; a statement that says it was made is in one snapshot, a failed one in none.
The catalog is that of ICEBERG_CATALOG_URI, as for replaced.py. If that is lossy.py, DIRECT names the catalog behind it. V=3 makes a table of version 3."""
import os,random,re,subprocess,sys,threading,uuid,collections
from pyiceberg.catalog import load_catalog
ICE,W,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]);E=os.environ;P={k:E['ICEBERG_CATALOG_'+k.upper()] for k in('warehouse','credential','scope') if 'ICEBERG_CATALOG_'+k.upper() in E}
if 'AWS_ENDPOINT_URL' in E:P|={'s3.endpoint':E['AWS_ENDPOINT_URL'],'s3.access-key-id':'test','s3.secret-access-key':'test','s3.region':'us-east-1'}
else:P['auth']={'type':'noop'}
direct=E.get('DIRECT',E['ICEBERG_CATALOG_URI']);C=load_catalog('c',uri=direct,**P);S='race_'+uuid.uuid4().hex[:6]
def ice(q,env=None):
    p=subprocess.run([ICE,'--no-init',q],capture_output=True,text=True,timeout=170,env=env);return p.returncode,p.stderr.strip()
D={**E,'ICEBERG_CATALOG_URI':direct}
for q in(f'create schema {S}',f"create table {S}.t with ('format-version'='{E.get('V','2')}') as select 0 as m, range::int as i from range(3)"):assert ice(q,D)[0]==0,q
kind={0:'r'};told={};said=[];ends=collections.Counter();L=threading.Lock()
def work(w):
    r=random.Random(w)
    for i in range(N):
        m=w*1000+i*2+1;k=r.random();rep=lambda m:f"create or replace table {S}.t{r.choice(['',' partitioned by (i)',''])} as select {m} as m, range::int as i from range({r.randint(1,4)})"
        ins=lambda m:f'insert into {S}.t (m, i) select {m}, range::int from range(2)'
        q,ks=(rep(m),{m:'r'}) if k<.35 else (ins(m),{m:'i'}) if k<.7 else (f'begin; {rep(m)}; {ins(m+1)}; commit',{m:'r',m+1:'i'}) if k<.9 else (f'begin; {ins(m)}; {rep(m+1)}; commit',{m:'i',m+1:'r'})
        c,e=ice(q);s='ok' if c==0 else 'unsure' if 'may or may not' in e else 'failed'
        with L:
            kind.update(ks);told.update({x:s for x in ks});ends[s]+=1
            if s=='failed':said.append(e[:200])
ts=[threading.Thread(target=work,args=(w,)) for w in range(1,W+1)];[t.start() for t in ts];[t.join() for t in ts]
t=C.load_table(f'{S}.t');bad=0;was=set();seen=collections.Counter()
for s in sorted(t.metadata.snapshots,key=lambda s:s.sequence_number):
    now=set(t.scan(snapshot_id=s.snapshot_id).to_arrow()['m'].to_pylist());new=now-was
    if len(new)!=1:bad+=1;print('WRONG snapshot',s.snapshot_id,was,now);was=now;continue
    m=new.pop();seen[m]+=1;want={m} if kind[m]=='r' else was|{m}
    if now!=want:bad+=1;print('WRONG',kind[m],m,now,want)
    was=now
for m,s in told.items():
    if s=='ok' and seen[m]!=1 or s=='failed' and seen[m] or seen[m]>1:bad+=1;print('WRONG',m,kind[m],s,seen[m])
q=subprocess.run([ICE,'--no-init',f'select distinct m from {S}.t order by m'],capture_output=True,text=True,env=D).stdout.split()[1:]
if [int(x) for x in q]!=sorted(was):bad+=1;print('WRONG at the end',q,was)
print(dict(ends),len(t.metadata.snapshots),'snapshots',bad,'wrong',collections.Counter(re.sub(r'race_\w+','S',x) for x in said).most_common(4));ice(f'drop schema {S} cascade',D);sys.exit(bad>0)
