import subprocess,sys,re,statistics as st
B=sys.argv[1]
def run(s,*x):
    r=subprocess.run([B,'--folder','s3://wh','--workers','4','--no-init',*x,';'.join(s)],capture_output=True,text=True)
    if r.returncode: raise SystemExit(r.stderr[:600])
    return [int(y)/1e3 for y in re.findall(r'time_us=(\d+)',r.stdout+r.stderr)]
K={'1 group':"1",'64 groups':"event",'960 groups':"event,date_trunc('day',ts)",'23k groups':"event,date_trunc('hour',ts)",'200k groups':"user_id",'10k groups':"amount"}
print('never seen before, all pages warm: without / making entries')
for n,k in K.items():
    cols=len(k.split(',')) if n not in('1 group',) else 1
    q=[f"select {k} k0,count(*),sum(amount),max(price) from ev2 where price>{i/10} group by all" if n!='1 group' else f"select count(*),sum(amount),max(price) from ev2 where price>{i/10}" for i in range(10)]
    q=[f"select count(*) from ({x.replace(' k0','')})" if n!='1 group' else x for x in q]
    a=run(q,'--without','partials'); b=run(q); c=run([q[0]]*6)
    print(f'{n:12} {st.median(a[3:]):.0f} / {st.median(b[3:]):.0f}   repeated {st.median(c[2:]):.0f}',flush=True)
