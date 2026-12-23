# plain_queries.py QDIR LAKE OUT: each query with its tables as WITH queries over the lake's own Parquet files
import sys,glob,os,re
qd,lake,out=sys.argv[1:]; os.makedirs(out,exist_ok=True)
T={os.path.basename(d):sorted(glob.glob(d+'/data/**/*.parquet',recursive=True)) for d in glob.glob(lake+'/*') if os.path.isdir(d)}
for f in sorted(glob.glob(qd+'/*.sql')):
    s=open(f).read().strip(); used=[t for t in T if re.search(rf'\b{t}\b',s,re.I)]
    w=',\n'.join(f"{t} AS (SELECT * FROM read_parquet({T[t]!r}))" for t in used)
    m=re.match(r'\s*with\s+',s,re.I)
    s='WITH '+w+(',\n'+s[m.end():] if m else '\n'+s)
    open(out+'/'+os.path.basename(f),'w').write(s)
