"""repeats.py ICEBLOOD SEED N: a session asks N queries about tables with many files, over and over and in any order, so that later ones
read what earlier ones left of the manifests, for the same columns or others. Every answer is compared with DuckDB's, and how many files
are read and skipped with a process that runs the query alone. Needs the table of deletes_mk.py, and makes one of 900 files of 40 columns in two
manifests, large enough for several workers."""
from place import TESTS
import datetime,json,os,random,shutil,subprocess,sys,tempfile,duckdb,pyarrow as pa,pyarrow.parquet as pq
from pyiceberg.catalog.sql import SqlCatalog
from pyiceberg.transforms import IdentityTransform
B,SEED,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); R=random.Random(SEED); W=f'{TESTS}/tx/dl'; COLS=38; FILES=900; ROWS=20
def make():
    """Table `rp`: column `k` ascends through the files, `p` is the partition, and `c0` to `c37` have narrow ranges in some files."""
    g=random.Random(5); at=f'{W}/rp'; shutil.rmtree(at,ignore_errors=True); os.makedirs(at+'/data'); home=tempfile.mkdtemp()
    cat=SqlCatalog('x',uri=f'sqlite:///{home}/cat.db',warehouse=f'file://{W}'); cat.create_namespace('m')
    s=pa.schema([('k',pa.int64()),('p',pa.int32())]+[(f'c{i}',pa.string() if i%3==0 else pa.int64()) for i in range(COLS)])
    t=cat.create_table('m.rp',s,location=f'file://{at}',properties={'format-version':'2'})
    with t.update_spec() as u: u.add_field('p',IdentityTransform(),'p')
    paths=[]
    for f in range(FILES):
        lo=[g.randrange(1000) for _ in range(COLS)]
        def value(i): v=lo[i]+g.randrange(9); return None if g.random()<.05 or (f+i)%50==0 else f'v{v:04}' if i%3==0 else v
        paths.append(f'{at}/data/{f}.parquet'); pq.write_table(pa.table([[f*ROWS+j for j in range(ROWS)],[f%7]*ROWS]+[[value(i) for _ in range(ROWS)] for i in range(COLS)],schema=s),paths[-1])
    t.add_files([f'file://{p}' for p in paths[:FILES*2//3]]); t.add_files([f'file://{p}' for p in paths[FILES*2//3:]])
    m=t.metadata_location.replace('file://',''); shutil.copy(m,os.path.dirname(m)+'/v1.metadata.json'); open(os.path.dirname(m)+'/version-hint.text','w').write('1'); shutil.rmtree(home)
if not os.path.exists(f'{W}/rp/metadata/version-hint.text'): make()
con=duckdb.connect(); con.execute(f"create table rp as from read_parquet('{W}/rp/data/*.parquet'); create table u4 as from '{W}/u4.parquet'")
def atom():
    c=R.randrange(COLS); v=R.randrange(1000); k=R.randrange(6)
    if k==0: a=R.randrange(FILES*ROWS); return f'k between {a} and {a+R.randrange(2000)}'
    if k==1: return f'p = {R.randrange(8)}'
    if k==2: return f'c{c} is null'
    x=f"'v{v:04}'" if c%3==0 else v
    return f"c{c} {R.choice(['<','>=','='])} {x}"
def query():
    c=R.randrange(COLS)
    if R.random()<.2: return f"select count(*), sum(id), min(s) from u4 where id >= {R.randrange(9000)} and t {R.choice(['=','<>'])} 'q'"
    where=' and '.join(atom() for _ in range(R.randrange(1,4))); r=R.random()
    if r<.7: return f'select count(*), sum(k), max(c{c}) from rp where {where}'
    if r<.85: return f'select count(*), sum(a.k), max(b.c{c}) from rp a join rp b on a.k = b.k + 1 where a.{where.replace(" and c"," and a.c").replace(" and k"," and a.k").replace(" and p"," and a.p")}'
    return f'select count(*), max(c{c}), min(c{c}) from rp'
some=[query() for _ in range(max(N//3,1))]; asked=[R.choice(some) if R.random()<.8 else query() for _ in range(N)]
def ours(qs,*options):
    with tempfile.NamedTemporaryFile() as f:
        r=subprocess.run([B,*options,'--folder',W,'--profile-output',f.name,'; '.join(qs)],capture_output=True,text=True,timeout=300)
        if r.returncode: sys.exit(r.stderr)
        files=[]
        for l in open(f.name):
            seen=[]
            def walk(s):
                a=s.get('attributes',{})
                if 'iceblood.files_skipped' in a: seen.append((a.get('iceblood.files',0),a['iceblood.files_skipped']))
                for x in s['spans']: walk(x)
            walk(json.loads(l)['spans'][0]); files.append(sorted(seen))
    # A header and a row for each.
    return [l.split(',') for l in r.stdout.strip().split('\n')[1::2]],files
# Reuse may omit a build scan. Compare every answer with and without reuse,
# and keep the exact manifest pruning check on the run that performs every scan.
answers,_=ours(asked)
uncached,files=ours(asked,'--without','join-cache'); bad=0; alone={}
for i,q in enumerate(asked):
    want=['' if v is None else str(v) for v in con.execute(q).fetchone()]
    got=['' if v=='NULL' else v for v in answers[i]]
    if q not in alone and len(alone)<25: alone[q]=ours([q],'--without','join-cache')[1][0]
    if got!=want or answers[i]!=uncached[i] or files[i]!=alone.get(q,files[i]):
        bad+=1
        if bad<5: print('BAD',i,q,want,got,uncached[i],files[i],alone.get(q))
print(f'{SEED}: {N} queries, {len(alone)} also alone, {bad} bad'); sys.exit(bad>0)
