# pyiceberg_opens.py BIN: PyIceberg opens, reads and adds to a table that has text and vector indexes, and these still serve what they cover. Then the same
# for a table whose metadata lists the indexes' blobs as this engine used to write them: PyIceberg up to 0.12.0 refuses it until REINDEX.
import json,os,re,shutil,subprocess,sys,tempfile
import pyarrow as pa
from pyiceberg.catalog.sql import SqlCatalog
B=sys.argv[1]; D=tempfile.mkdtemp(prefix='opens'); m=f'{D}/t/metadata/'
def run(q,*o):
    r=subprocess.run([B,'--folder',D,*o,q],capture_output=True,text=True)
    if r.returncode: raise SystemExit(f'{q}\n{r.stderr}')
    return [l for l in r.stdout.split('\n')[1:] if l and not l.startswith('time_us')]
def newest(): return m+max((f for f in os.listdir(m) if f.endswith('.metadata.json') and f[0]=='v'),key=lambda f:int(f[1:-14]))
def opens(n):
    "PyIceberg reads the table and adds a row; gives the metadata it wrote."
    cat=SqlCatalog('x',uri='sqlite://',warehouse='file://'+D); cat.create_namespace('m'); t=cat.register_table('m.t','file://'+newest())
    a=t.scan().to_arrow(); assert a.num_rows==n,(a.num_rows,n)
    t.append(pa.table({'id':[1000+n],'s':['disk from PyIceberg'],'v':[[9.0,9.0]]},schema=a.schema)); return t.metadata_location.replace('file://','')
def take(f):
    "What PyIceberg wrote becomes the table's next version."
    v=int(os.path.basename(newest())[1:-14])+1; shutil.copy(f,f'{m}v{v}.metadata.json'); open(m+'version-hint.text','w').write(str(v))
def served(n,rows):
    s=run('show indexes from t'); assert len(s)==2 and all(x.endswith(f'|{rows}|{n}'.replace('|',',')) for x in s),s
    assert run("select id from t where hasToken(s, 'disk') order by id")==run("select id from t where hasToken(s, 'disk') order by id",'--without','text-index')
run("create table t (id bigint, s varchar, v float[]); insert into t select range, case when range % 9 = 0 then 'a disk' else 'none' end, [range, 1] from range(300); create index on t using text (s); create index on t using ivf (v) with (lists = 2)")
served(300,300); take(opens(300)); served(300,301); run('reindex t'); served(301,301); take(opens(301)); served(301,302); print('PyIceberg opens, reads and adds to a table with indexes')
d=json.load(open(newest())); K='iceblood.blobs.'
for s in d['statistics']: s['blob-metadata']+=json.loads(d['properties'].pop(K+s['statistics-path'].split('/')[-1],'[]'))
v=int(os.path.basename(newest())[1:-14])+1; json.dump(d,open(f'{m}v{v}.metadata.json','w')); open(m+'version-hint.text','w').write(str(v)); served(301,302)
try: opens(302); print('this PyIceberg opens the old form too')
except Exception as e: print('the old form:',type(e).__name__)
run('reindex t'); served(302,302); opens(302); print('and opens after REINDEX'); shutil.rmtree(D)
