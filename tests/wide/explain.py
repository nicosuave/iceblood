# explain.py BIN LAKE FILES...: EXPLAIN ANALYZE of every query must work and count as many rows as the query gives
import json,re,subprocess,sys,csv,io
b,lake=sys.argv[1:3]; bad=0
def run(q,*o):
    p=subprocess.run([b,'--warehouse',lake,*o,q],capture_output=True,text=True,timeout=120)
    if p.returncode: raise Exception(p.stderr.strip()[-200:])
    return p.stdout
for f in sys.argv[3:]:
    q=re.sub(r'^\s*--.*$','',open(f).read(),flags=re.M).strip().rstrip(';')
    for o in ([],['--memory','20','--temp','/tmp']):
        try:
            n=len(list(csv.reader(io.StringIO(run(q,*o)))))-1; j=json.loads(run('explain (analyze, format json) '+q,*o))
            why='' if j['rows']==n else f"{j['rows']} rows, not {n}"
        except Exception as e: why=str(e)
        if why: bad+=1; print(f,o,why)
print('queries',len(sys.argv)-3,'bad',bad)
