# stems.py BIN SEED [TEXTFILE]: the function stem against the snowballstemmer package, for every stemmer both have: the words of TEXTFILE,
# if there is one, and random ones, most with endings that the stemmers know.
import csv,io,os,random,re,subprocess,sys,tempfile,importlib,pyarrow as pa,pyarrow.parquet as pq,snowballstemmer
B,R=sys.argv[1],random.Random(int(sys.argv[2])); bad=0
had=re.findall(r'[^\W_]+',open(sys.argv[3],encoding='utf-8',errors='replace').read().lower()) if len(sys.argv)>3 else []
def one(q):
    r=subprocess.run([B,q],capture_output=True,text=True)
    if r.returncode: raise SystemExit(r.stderr)
    return r.stdout
CHANGES={'english':2}
names=[n for n in snowballstemmer.algorithms() if not subprocess.run([B,f"select stem('a', '{n}')"],capture_output=True).returncode]
for n in names:
    c=type(getattr(importlib.import_module(f'snowballstemmer.{n}_stemmer'),n.title().replace('_','')+'Stemmer')())
    ends={a.s for k in dir(c) if re.fullmatch(r'a_\d+',k) for a in getattr(c,k)}; ends={e if isinstance(e,str) else ''.join(e) for e in ends}|{''}; ends=sorted(ends); letters=sorted({x for e in ends for x in e}|set('abcdefghijklmnopqrstuvwxyz'))+['y','é','1','京']
    def made(): return (R.choice(ends) if R.random()<.15 else '')+''.join(R.choice('aeiouy' if R.random()<.45 else letters) for _ in range(R.randrange(0,6)))+''.join(R.choice(ends) for _ in range(R.choice([0,1,1,1,2,2,3])))
    words=sorted({w for w in had+[made() for _ in range(200000)] if w and w==w.lower() and re.fullmatch(r'[^\W_]+',w)}); s=snowballstemmer.stemmer(n)
    with tempfile.TemporaryDirectory() as d:
        f=os.path.join(d,'w.parquet'); pq.write_table(pa.table({'w':words}),f)
        got=[r[1] for r in list(csv.reader(io.StringIO(one(f"select w, stem(w, '{n}') s from '{f}' order by w"))))[1:]]
    want=s.stemWords(sorted(words,key=str.encode)); wrong=[(w,g,x) for w,g,x in zip(sorted(words,key=str.encode),got,want) if g!=x]
    # What Stemmer.changes in pkg/fts/stem.blood says: a search without an index passes over words that don't start so.
    far=[(w,x) for w,x in zip(sorted(words,key=str.encode),want) if not w.encode().startswith(x.encode()[:-CHANGES[n]])]
    if far: bad+=len(far); print(n,'changes more of',far[:12])
    if len(got)!=len(words): raise SystemExit(f'{n}: {len(got)} rows of {len(words)}')
    bad+=len(wrong); print(n,len(words),'words',len(wrong),'wrong',wrong[:12])
sys.exit(bad>0 or not names)
