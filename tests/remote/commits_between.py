"""commits_between.py ICEBLOOD...: times a query about one day that a session repeats while others commit to the table, with one commit of a
small manifest between any two repeats, on the table of large_metadata.py BUCKETS even, which up.sh serves from BUCKETS. The files
that the commits add are of another day. Prints for each binary medians of the later repeats, in milliseconds, and fails if answers differ."""
from place import TESTS
import copy,json,os,statistics,subprocess,sys,tempfile,fastavro
ROOT=os.environ.get('BUCKETS',f'{TESTS}/buckets'); TABLE=f'{ROOT}/cat/v1/namespaces/d/tables/events'; M=f'{ROOT}/big/events/metadata'; N=30
text=open(TABLE).read(); answer=json.loads(text); meta=answer['metadata']; snap=[s for s in meta['snapshots'] if s['snapshot-id']==meta['current-snapshot-id']][0]
path=lambda url: url.replace('s3://',ROOT+'/')
def rewrite(source,to,rows):
    with open(path(source),'rb') as f: r=fastavro.reader(f); had=list(r); ws=r.writer_schema; m={k:v for k,v in r.metadata.items() if not k.startswith('avro.')}
    with open(path(to),'wb') as f: fastavro.writer(f,ws,rows(had),codec='deflate',metadata=m)
    return os.path.getsize(path(to))
with open(path(snap['manifest-list']),'rb') as f: listed=list(fastavro.reader(f))
small=[m for m in listed if '/small-0.' in m['manifest_path']][0]; versions=[]; more=[]
for i in range(N):
    # Five files of another day.
    url=small['manifest_path'].replace('small-0.',f'commit-{i}.')
    size=rewrite(small['manifest_path'],url,lambda rows: [{**r,'data_file':{**r['data_file'],'file_path':r['data_file']['file_path'].replace('/data/',f'/data/c{i}-')}} for r in rows[1:6]])
    more.append({**small,'manifest_path':url,'manifest_length':size,'sequence_number':small['sequence_number']+200+i,'added_files_count':5})
    at=snap['manifest-list'].replace('/snap-',f'/commit-{i}-snap-'); rewrite(snap['manifest-list'],at,lambda rows: rows+more)
    a=copy.deepcopy(answer); s=[x for x in a['metadata']['snapshots'] if x['snapshot-id']==snap['snapshot-id']][0]
    s['manifest-list']=at; s['snapshot-id']=a['metadata']['current-snapshot-id']=a['metadata']['refs']['main']['snapshot-id']=9*10**17+i
    a['metadata-location']=a['metadata-location'].replace('/metadata/',f'/metadata/commit-{i}-'); versions.append(json.dumps(a,separators=(',',':')))
def put(t): open(TABLE+'.new','w').write(t); os.replace(TABLE+'.new',TABLE)
QUERY="select count(*) as n, sum(property_3_of_the_event) as s from big.d.events where ts >= timestamptz '2025-11-07 00:00:00+00' and ts < timestamptz '2025-11-08 00:00:00+00';\n"
PAUSE='select count(*) as pause from range(40000000);\n'
def session(b):
    with tempfile.TemporaryDirectory() as d:
        open(f'{d}/init.sql','w').write("ATTACH '' AS big (TYPE iceberg, URI 'https://localhost:9443/cat', AUTHORIZATION_TYPE 'none');")
        env={'TZ':'UTC','HOME':d,'PATH':'/usr/bin','AWS_ENDPOINT_URL':'https://localhost:9443','AWS_CA_BUNDLE':f'{TESTS}/tls/ca.pem','AWS_ACCESS_KEY_ID':'x','AWS_SECRET_ACCESS_KEY':'y','AWS_REGION':'us-east-1'}
        p=subprocess.Popen(['taskset','-c','0-2',b,'--init',f'{d}/init.sql','--profile-output',f'{d}/p.json'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,env=env)
        # A shell reads its whole input first, so the next version comes while it counts.
        put(versions[0]); p.stdin.write((QUERY+PAUSE)*N); p.stdin.close(); answers=[]
        for v in versions[1:]+[None]:
            lines=[]
            while not lines or not lines[-1].startswith('time_us'):
                lines.append(p.stdout.readline())
                if not lines[-1]: sys.exit(f'{b} ended')
            if v: put(v)
            answers.append(lines[:-1])
            while not p.stdout.readline().startswith('time_us'): pass
        p.wait()
        return answers,[json.loads(l)['spans'][0] for l in list(open(f'{d}/p.json'))[::2]]
def total(s,n): return sum((c['elapsed_ns'] if c['name']==n else 0)+total(c,n) for c in s['spans'])
def reads(s): return sum(total(c,'')+(c['name']=='GET')+reads(c) for c in s['spans'])
seen=[]
try:
    for b in sys.argv[1:]:
        answers,spans=session(b); seen+=answers; late=spans[-N+8:]
        ms=lambda n: statistics.median(total(s,n)/1e6 for s in late)
        print(f"{b}: statement {statistics.median(s['elapsed_ns'] for s in late)/1e6:.1f}, statistics {ms('read statistics'):.1f}, decode manifests {ms('decode manifests'):.1f}, requests {statistics.median(reads(s) for s in late)}")
finally: put(text)
if any(a!=seen[0] for a in seen): print('BAD: answers differ',seen[0],[a for a in seen if a!=seen[0]][0]); sys.exit(1)
