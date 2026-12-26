#!/usr/bin/env python3
"""Cold queries over tables that views have opened: the time of the query alone, for two or more builds.

usage: opened.py LAKE_DIR LAKE_URL SQL_DIR ICEBLOOD OTHER_ICEBLOOD [--queries 3,18] [--rounds N] [--workers N]

LAKE_DIR holds a directory for each Iceberg table, with metadata/v1.metadata.json, and is served at LAKE_URL by the store that AWS_ENDPOINT_URL names,
such as s3sim. SQL_DIR holds queries as NUMBER.sql. Prints medians in ms, how much faster each build is than the first, and MB. Checks that builds agree."""
import argparse,math,os,re,statistics,subprocess,tempfile
ap=argparse.ArgumentParser(); ap.add_argument('dir'); ap.add_argument('url'); ap.add_argument('sql'); ap.add_argument('bins',nargs='+')
ap.add_argument('--queries'); ap.add_argument('--rounds',type=int,default=3); ap.add_argument('--workers',default='4'); a=ap.parse_args()
names=a.queries.split(',') if a.queries else sorted((f[:-4] for f in os.listdir(a.sql) if re.fullmatch(r'\d+\.sql',f)),key=int)
tables=sorted(os.listdir(a.dir)); gains=[[] for _ in a.bins]; total=[0]*len(a.bins); bad=0
with tempfile.TemporaryDirectory(prefix='iceblood-opened-') as d:
    for q in names:
        sql=open(f'{a.sql}/{q}.sql').read().strip().rstrip(';')+';\n'
        views=''.join(f"CREATE TEMP VIEW {t} AS SELECT * FROM iceberg_scan('{a.url}/{t}/metadata/v1.metadata.json');\n" for t in tables if re.search(rf'\b{t}\b',sql))
        open(f'{d}/q.sql','w').write(views+sql); took=[[] for _ in a.bins]; rows=[None]*len(a.bins); mb=[0]*len(a.bins)
        for r in range(a.rounds):
            for i in range(len(a.bins))[::-1 if r%2 else 1]:
                o=subprocess.run([a.bins[i],'--no-init','--folder',d,'--workers',a.workers,'--stats','--file',f'{d}/q.sql'],capture_output=True,text=True); out=o.stdout+o.stderr
                if o.returncode: raise SystemExit(out)
                took[i].append(int(re.findall(r'time_us=(\d+)',out)[-1])/1e3); rows[i]=re.sub(r'time_us=.*','',o.stdout); mb[i]=int(re.findall(r'TransportStats \{.*? bytes: (\d+)',out)[-1])/1e6
        m=[statistics.median(x) for x in took]; same=len(set(rows))==1; bad+=not same
        for i,x in enumerate(m): gains[i].append(m[0]/x); total[i]+=mb[i]
        print(f'{q:4}',*(f'{x:7.0f}' for x in m),' ',*(f'{m[0]/x:.2f}x' for x in m[1:]),' ',*(f'{x:.0f}' for x in mb),'MB','' if same else 'ANSWERS DIFFER',flush=True)
print('all',*(f'{math.exp(statistics.mean(map(math.log,g))):.3f}x' for g in gains),*(f'{x:.0f}' for x in total),'MB')
raise SystemExit(1 if bad else 0)
