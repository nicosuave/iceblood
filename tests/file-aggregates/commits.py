import subprocess,re,sys,statistics as st
B=sys.argv[1]
Q={'event':"select event,count(*) c,sum(amount) s,min(ts) a,max(ts) b from {t} group by 1 order by 1",
'day+event':"select date_trunc('day',ts) d,event,count(*) c,sum(amount) s,max(price) p from {t} group by 1,2 order by 1,2",
'user':"select user_id,count(*) c,sum(amount) s from {t} group by 1 order by 2 desc,1 limit 5",
'moving 7d':"select event,count(*) c,sum(amount) s from {t} where ts>=timestamp '2026-01-08 13:00:00'+interval ({i}) minute group by 1 order by 1"}
def run(sqls,*x):
    r=subprocess.run([B,'--folder','s3://wh','--workers','4','--no-init',*x,';'.join(sqls)],capture_output=True,text=True)
    if r.returncode: sys.exit(r.stderr[:500])
    ms=[int(y)/1e3 for y in re.findall(r'time_us=(\d+)',r.stdout+r.stderr)]
    return ms,re.sub(r'time_us=\d+\n?','',r.stdout)
for t in ('ev2','evd'):
  for n,q in Q.items():
    s=[q.format(t=f'{t} at (version => {1000+c})',i=c) for c in (0,0,*range(21))]
    a,ra=run(s); b,rb=run(s,'--without','partials')
    print(f'{t} {n:10} first {a[0]:.0f}/{b[0]:.0f}  each commit, kept {st.median(a[4:]):.0f} today {st.median(b[4:]):.0f} ms ',ra==rb,flush=True)
