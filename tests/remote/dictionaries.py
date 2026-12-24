"""Checks scans that leave out the dictionary page of a column chunk because the pages they read come after the ones that use it.

usage: dictionaries.py ICEBLOOD BUCKETS [SEED [N]]
BUCKETS is the folder that a running s3sim serves; AWS_ENDPOINT_URL and keys must be set for it. Writes files whose writer gave the
dictionary up part of the way, and copies of them whose footers claim that no page uses it, so that dictionaries have to be fetched
after all. Compares random range queries with DuckDB, and the bytes read with those of --without dictionaries. Needs pyarrow and duckdb."""
import duckdb,numpy as np,os,pyarrow as pa,pyarrow.parquet as pq,random,re,shutil,subprocess,sys
BIN,ROOT=os.path.abspath(sys.argv[1]),os.path.abspath(sys.argv[2]); seed=int(sys.argv[3]) if len(sys.argv)>3 else 1; N=int(sys.argv[4]) if len(sys.argv)>4 else 40
R=random.Random(seed); g=np.random.default_rng(seed); D=f'{ROOT}/dictionaries'; shutil.rmtree(D,ignore_errors=True); os.makedirs(D)
n=400_000; f=g.integers(0,300_000,n)
t=pa.table({'k':np.sort(g.integers(0,1_000_000,n)),'num':pa.array(f*7919,mask=g.random(n)<.1),'txt':pa.array([None if x%11==0 else f'text {x*104729%10**9}' for x in f.tolist()]),
    'real':g.integers(0,200_000,n)/8,'few':pa.array([f'v{x}' for x in range(50)]).take(pa.array(g.integers(0,50,n)))})
def varint(n):
    out=b''
    while True:
        if n<128: return out+bytes([n])
        out+=bytes([n&127|128]); n>>=7
def misstated(b):
    # Moves the count of dictionary-encoded data pages to the plain ones. Thrift: page type 0, encoding 8 or 0, count.
    size=int.from_bytes(b[-8:-4],'little'); foot=b[-8-size:-8]; found=0
    def moved(m):
        nonlocal found
        num=lambda x: sum((c&127)<<7*i for i,c in enumerate(x))//2
        found+=1; return m[1]+varint(0)+b'\0'+m[3]+varint(2*(num(m[2])+num(m[4])))+b'\0'
    one=rb'(\x15\x00\x15\x10\x15)([\x80-\xff]*[\x00-\x7f])\x00'; two=rb'(\x15\x00\x15\x00\x15)([\x80-\xff]*[\x00-\x7f])\x00'
    foot=re.sub(one+two,moved,foot,flags=re.S)
    def swapped(m):
        nonlocal found
        num=lambda x: sum((c&127)<<7*i for i,c in enumerate(x))//2
        found+=1; return m[1]+varint(2*(num(m[2])+num(m[4])))+b'\0'+m[3]+varint(0)+b'\0'
    foot=re.sub(two+one,swapped,foot,flags=re.S)
    assert found>0,'no chunk gave its dictionary up'
    return b[:-8-size]+foot+len(foot).to_bytes(4,'little')+b'PAR1'
for v,codec in (('1.0','zstd'),('2.0','snappy')):
    name=f'v{v[0]}'; p=f'{D}/{name}.parquet'
    pq.write_table(t,p,compression=codec,row_group_size=150_000,write_page_index=True,data_page_version=v,max_rows_per_page=5_000,dictionary_pagesize_limit=200_000)
    open(f'{D}/{name}_misstated.parquet','wb').write(misstated(open(p,'rb').read()))
# Units that are retried from memory: a scan that may end early must not count them twice, or it waits forever.
small=t.slice(0,200_000); p=f'{D}/groups.parquet'
pq.write_table(small,p,compression='zstd',row_group_size=5_000,write_page_index=True,max_rows_per_page=500,dictionary_pagesize_limit=20_000)
open(f'{D}/groups_misstated.parquet','wb').write(misstated(open(p,'rb').read()))
one="select num, txt from 's3://dictionaries/groups_misstated.parquet' limit "
for lim in (190_000,3_000):
    try: out=subprocess.run([BIN,'--workers','2',f'{one}{lim}; {one}{lim}; {one}{lim}'],capture_output=True,text=True,timeout=60)
    except subprocess.TimeoutExpired: sys.exit(f'HANGS: LIMIT {lim} over data in memory')
    assert out.stdout.count('\n')>=3*lim,out.stderr[-500:]
files=['v1','v2','v1_misstated','v2_misstated']; c=duckdb.connect(); bad=0; read={x:[0,0,0] for x in files}
def run(sql,*o):
    p=subprocess.run([BIN,*o,'--stats',sql],capture_output=True,text=True)
    rows=[l for l in p.stdout.splitlines() if l.startswith('R|') or '|R|' in l or ' R|' in l]
    m=re.search(r'TransportStats \{ requests: (\d+).*? bytes: (\d+)',p.stdout+p.stderr); return (rows[0].strip() if rows else (p.stdout+p.stderr)[-600:]),int(m[2]) if m else 0,int(m[1]) if m else 0
for i in range(N):
    lo=R.randrange(1_000_000); hi=lo+R.choice([100,5_000,60_000,400_000]); w=[f'k between {lo} and {hi}']
    if R.random()<.4: w.append(R.choice([f'num > {R.randrange(2_000_000_000)}',"txt like '%7%'",f'real < {R.randrange(25_000)}',"few = 'v7'",'txt is not null']))
    x=R.sample(['count(num)','sum(num)','min(txt)','max(txt)','count(distinct txt)','sum(real)','max(few)','min(real)'],R.randrange(1,5))
    sql=lambda f: "select 'R|' || "+" || '|' || ".join(f"coalesce(cast({e} as varchar), '-')" for e in ['count(*)']+x)+f" as r from '{f}' where "+' and '.join(w)
    for f in files:
        want=c.execute(sql(f'{D}/v1.parquet')).fetchone()[0]
        (a,n1,gets),(b,n2,_)=(run(sql(f's3://dictionaries/{f}.parquet'),*o) for o in ([],['--without','dictionaries'])); read[f][0]+=n1; read[f][1]+=n2; read[f][2]+=gets
        if a!=want or b!=want: bad+=1; print('DIFFERS',f,sql(f),'\n want',want,'\n got ',a,'\n without',b)
for f in files: print(f'{f}: {read[f][0]/1e6:.1f} MB, {read[f][1]/1e6:.1f} MB without the shortcut, {read[f][2]} requests')
if N>=20:
  for f in files[:2]: assert read[f][0]<read[f][1]*.95,'dictionaries were read all the same'
  for f in files[2:]: assert read[f][2]>read[f[:2]][2],'no dictionary was fetched after all'
shutil.rmtree(D); print(f'{seed}: {N*len(files)} queries, {bad} differ'); sys.exit(bad>0)
