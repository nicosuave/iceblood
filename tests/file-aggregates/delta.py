import subprocess,sys,re,statistics as st
B=sys.argv[1]
def ms(s,*x):
    r=subprocess.run([B,'--folder','s3://wh','--workers','4','--no-init',*x,';'.join(s)],capture_output=True,text=True)
    if r.returncode: raise SystemExit(r.stderr[:600])
    return [int(y)/1e3 for y in re.findall(r'time_us=(\d+)',r.stdout+r.stderr)]
warm="select event,count(*),sum(amount),min(ts),max(ts) from evd at (version=>1000) group by 1"
def take(c): return f"select event,count(*),sum(amount),min(ts),max(ts) from evd at (version=>{1000+c}) where id in (select id from read_parquet('s3://wh/ev/data/e{c}.parquet')) group by event"
def full(c): return f"select event,count(*),sum(amount),min(ts),max(ts) from evd at (version=>{1000+c}) group by 1"
idw="select count(id) , max(id) from evd at (version=>1000) where id%7=3"
a=ms([warm,idw]+[q for c in range(20) for q in (take(c),)],'--without','partials')
print('rows taken by one new delete file, snapshot before it: ',[round(x) for x in a[2:]])
b=ms([warm,idw]+[full(c) for c in range(20)],'--without','partials'); print('full: ',[round(x) for x in b[2:]])
r=[take(5)]*6; print('same repeated',[round(x) for x in ms([warm,idw]+r,'--without','partials')[2:]])
r=[take(0).replace('evd at (version=>1000)','ev2 at (version=>1000)')]*6; print('no earlier deletes',[round(x) for x in ms([warm,idw]+r,'--without','partials')[2:]])
