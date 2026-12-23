# The shredded files of apache/parquet-testing through a table each: vectors.py BIN PARQUET_TESTING_DIR
import sys,tempfile,json,subprocess,os,duckdb,concurrent.futures as cf
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
from tab import table
B,D=sys.argv[1:3]; D+='/shredded_variant/'; W=tempfile.mkdtemp(prefix='vectors')
F=[{'id':1,'name':'id','type':'int','required':False},{'id':2,'name':'var','type':'variant','required':False}]
def run(c):
    n=c['case_number']
    if 'parquet_file' not in c: return
    t=f'c{n}'; table(f'{W}/{t}',F,[D+c['parquet_file']])
    p=subprocess.run([B,'--warehouse',W,'--file','/dev/stdin'],input=f'select id,var,variant_typeof(var) from {t} order by id;',capture_output=True,text=True)
    return c,p
bad=0
with cf.ThreadPoolExecutor(4) as x:
    for r in x.map(run,json.load(open(D+'cases.json'))):
        if not r: continue
        c,p=r; err=p.returncode!=0; want='error_message' in c
        o=p.stdout.strip() if not err else p.stderr.strip().split('\n')[0][:150]
        if '-v' in sys.argv or err!=want: print(c['case_number'],c['test'],'\n   ours:',o,'\n   want:',c.get('error_message') or c.get('variant') or c.get('variants'))
        bad+=err!=want
print('wrong',bad)
