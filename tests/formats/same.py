# Asks the same questions of tables with the same rows in Parquet, ORC and Avro and compares the answers.
# Usage: same.py BINARY WAREHOUSE KIND[,KIND] [extra iceblood options]; tables as Gen.java writes them.
import subprocess,sys,random,os
from concurrent.futures import ThreadPoolExecutor
BIN,W,KINDS,OPT=sys.argv[1],sys.argv[2],sys.argv[3].split(','),sys.argv[4:]
def ask(q):
    r=subprocess.run([BIN,*OPT,'--workers','3','--folder',W,q],env={**{k:v for k,v in os.environ.items() if k.startswith('AWS')},'PATH':'/usr/bin'},capture_output=True,text=True)
    return r.stdout if r.returncode==0 else 'ERR '+r.stderr.strip()
FLAT='id b i f d s low dt tm ts tz u fx bin d9 d18 d38 seq grow nul one'.split(); NEST='st li ls m mm'.split()
EVO=[{'s':'words'}.get(c,c) for c in FLAT if c!='b']+['fresh']
def qs(t):
    c=EVO if t=='evo' else FLAT
    s='words' if t=='evo' else 's'
    a='first' if t=='evo' else 'a'
    out=[f'select count(*) from {{t}}',f'select {",".join(f"count({x})" for x in c+NEST)} from {{t}}']
    out+=[f'select {",".join(f"min({x}),max({x})" for x in c if x not in("b","fx","bin","u"))} from {{t}}']
    out+=[f'select {x},id from {{t}} where id%7=3 order by id' for x in c]
    out+=[f'select id,{x}::varchar from {{t}} where id%5=1 order by id' for x in NEST]
    out+=[f'select id,st.{a},st.b,st.inn.x,st.inn.t from {{t}} where id%6=1 order by id',f'select sum(st.{a}),count(st.inn.t),max(st.b) from {{t}}',f'select id from {{t}} where st.{a}<20 order by id']
    out+=[f'select * from {{t}} order by id limit 50',f'select * from {{t}} where id between 12000 and 12050 order by id']
    out+=[f'select id from {{t}} where {p} order by id' for p in ("seq=77","seq between 40 and 42","id=12345","id>39000","id<100 and i<50","low='red'","low in ('blue','é')",f"{s} like 'ab%'",f"{s}>'漢'",f"{s} is null and i>90","dt>='2070-01-01'","ts<'1920-01-01'","tz between '2014-12-31' and '2015-01-02'","tm<'00:10:00'","d9<-9999","d18>99999999","d38 between -5 and 5","d38>12345678901234567890","f=1.5","d>3000","isnan(d)","d='-inf'","one=42 and seq=3","one=41","nul is not null","grow=7","u is null","d9 is null and d38 is null","ts='2015-01-01'")]
    out+=[f'select id,{s} from {{t}} order by {x}{o},id limit 20' for x in ('id','seq',s,'ts','d38','d','dt','grow') for o in ('',' desc')]
    out+=[f'select * from {{t}} order by seq desc,id limit 7',f'select low,count(*),sum(i),sum(d9),max(ts) from {{t}} group by low order by low nulls first',f'select seq,count(*) from {{t}} where i<10 group by seq order by seq',
      f'select count(*) from (select id from {{t}} limit 1000)',f'select sum(d38),sum(grow),avg(d18) from {{t}} where grow>50000',f'select count(*),sum(x) from {{t}},unnest(li) g(x)',f'select a.id from {{t}} a join {{t}} b on a.id=b.grow where b.seq=9 order by a.id']
    # rowid order depends on file paths, which differ between formats: check only uniqueness and consistency across scans.
    out+=[f'select count(distinct rowid),count(*),min(rowid)>=0 from {{t}}',f'select count(*),sum(a.id-b.id) from {{t}} a join {{t}} b on a.rowid=b.rowid where a.seq between 40 and 60',f'select id from {{t}} where rowid in (select rowid from {{t}} where id%4001=5) order by id',f'select a.id from {{t}} a join (select max(rowid) as r from {{t}} group by seq) b on a.rowid=b.r where a.id<>(select id from {{t}} where rowid=b.r)']
    return out
jobs=[(t,k,q) for t in ('v1','del','part','evo') for k in KINDS for q in qs(t)]
base={}
with ThreadPoolExecutor(4) as ex:
    ps=[(t,q) for t in ('v1','del','part','evo') for q in qs(t)]
    for key,r in zip(ps,ex.map(lambda p:ask(p[1].format(t=p[0]+'_parquet')),ps)): base[key]=r
    bad=0; shown={}
    for (t,k,q),r in zip(jobs,ex.map(lambda j:ask(j[2].format(t=j[0]+'_'+j[1])),jobs)):
        b=base[(t,q)]
        if r!=b:
            bad+=1; shown[(t,k)]=shown.get((t,k),0)+1
            if shown[(t,k)]<=4 and bad<=24:
                x,y=b.split('\n'),r.split('\n'); d=[(p,o) for p,o in zip(x,y) if p!=o][:2]
                print('DIFF',t,k,q[:150],'\n  want',len(x),'got',len(y),[(p[:200],o[:200]) for p,o in d])
errs={r[:120] for r in base.values() if r.startswith('ERR')}
print(len(jobs),'answers,',bad,'differ;',len(errs),'questions fail on Parquet',list(errs)[:5])
sys.exit(bool(bad))
