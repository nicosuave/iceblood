"""A small Iceberg REST catalog for tests that write, over any S3. Its metadata comes from pyiceberg, so a commit
that pyiceberg finds wrong is refused. rest_catalog.py PORT S3_ENDPOINT BUCKET ; needs keys test/test. Port 0 is any free one,
which it prints as `Running on http://127.0.0.1:PORT`.
With a folder in place of S3_ENDPOINT, tables are in its subfolder BUCKET, for writers on the same machine.
FLAKY=N in the environment: every Nth commit is made but answered with 500.
Tables have ETags. ETAG=weak makes them weak ones, ETAG=bare has no quotes around them, ETAG=none leaves them out. KEYS=N gives keys that last N seconds, and
KEYS=silent keys that may run out without saying when. SNAPSHOTS=N sends each snapshot N times more, as old ones. FLAT=1 refuses to list
the namespaces in a namespace, as S3 Tables does. GET /v1/stats counts tables sent, those that hadn't changed, and such listings.
S3TABLES=yes has the paths of S3 Tables, below /iceberg, and its call for the place of a table's metadata, whose answers and refusals are counted
too: see H.place. SNAPSHOTS are in the metadata file as well then, which has line breaks and indentation like the service's own, and a load with snapshots=refs leaves them out. LOAD_MS=N delays each table sent.
TOLD=FILE gets a line for each change of a table or view, in their order, see Told. KEPT=FOLDER gets a link to each file of a
table in a folder, so that all of its versions can be read after files were removed. For tables in a store DISK=FOLDER says where that has its buckets.
REFUSE=NAME answers a commit to one table with 409 if it has a requirement or an update of that type, as a catalog that finds it wrong may.
ODD=SEED writes the metadata files as other writers might, see odd(), and sometimes the call for their place fails."""
import gzip,sys,json,os,random,threading,time,uuid
from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
from urllib.parse import quote,unquote,urlsplit
import boto3
import pyiceberg.table.update as updates
from pyiceberg.schema import Schema
from pyiceberg.partitioning import PartitionSpec
from pyiceberg.table.sorting import SortOrder
from pyiceberg.table.metadata import TableMetadataV3,new_table_metadata
from pyiceberg.table.update import update_table_metadata
from pyiceberg.table import CommitTableRequest
# PyIceberg knows version 3 but refuses to write it, for want of row ids, which numbered() keeps.
updates.SUPPORTED_TABLE_FORMAT_VERSION=3
if 'model_dump_json' in vars(TableMetadataV3): del TableMetadataV3.model_dump_json
@updates._apply_table_update.register(updates.RemovePropertiesUpdate)
def without(update,md,context):
    """Iceberg's own catalogs take the removal of a property that is gone, as when two clients drop a trigger at once. PyIceberg raises KeyError."""
    if not update.removals: return md
    context.add_update(update); return md.model_copy(update={'properties':{k:v for k,v in md.properties.items() if k not in update.removals}})
def numbered(m): return m if m.format_version<3 else m.model_copy(update={'next_row_id':max([0,m.next_row_id or 0]+[(x.first_row_id or 0)+(x.added_rows or 0) for x in m.snapshots])})
PORT,S3,BUCKET=int(sys.argv[1]),sys.argv[2],sys.argv[3]
class Disk:
    def put_object(s,Bucket,Key,Body):
        os.makedirs(os.path.dirname('/'+Key),exist_ok=True)
        with open('/'+Key,'wb') as f: f.write(Body)
LOCAL=S3.startswith('/'); ROOT=f'{S3}/{BUCKET}' if LOCAL else f's3://{BUCKET}'
s3=Disk() if LOCAL else boto3.client('s3',endpoint_url=S3,aws_access_key_id='test',aws_secret_access_key='test',region_name='us-east-1')
FLAKY=int(os.environ.get('FLAKY','0')); ETAG=os.environ.get('ETAG',''); KEYS=os.environ.get('KEYS',''); BODY={}; SENT={'sent':0,'unchanged':0,'nested':0}; FLAT=os.environ.get('FLAT'); NO_VIEWS=os.environ.get('NO_VIEWS'); MORE=int(os.environ.get('SNAPSHOTS','0')); DROP_UNKNOWN=bool(os.environ.get('DROP_UNKNOWN'))
def clean_vv(v): return {x:y for x,y in v.items() if x!='storage-table'} if DROP_UNKNOWN else v
S3T=os.environ.get('S3TABLES',''); ARN='arn:aws:s3tables:us-east-1:123456789012:bucket/lake'; PLACES=[0,0]; ODD=random.Random(os.environ['ODD']) if 'ODD' in os.environ else None; GZ=ODD and ODD.random()<.5; LOAD_MS=float(os.environ.get('LOAD_MS','0'))
class Told(dict):
    """Tables or views. Lines of TOLD: the number of the request, the moment before the change and the one after it (CLOCK_MONOTONIC), the name, and where the
    table's metadata is now, or the SQL of a view, and what the request asked for. Nobody reads in between, as every request holds the lock."""
    file=open(os.environ['TOLD'],'a',buffering=1) if 'TOLD' in os.environ else None; request=0; what=[]; kept=os.environ.get('KEPT')
    def tell(s,change,k):
        a=time.monotonic(); r=change()
        if s.file: s.file.write(json.dumps([Told.request,a,time.monotonic(),'.'.join(k),s.now(s[k]) if k in s else None,Told.what])+'\n')
        if s.kept and k in s and type(s[k]) is tuple: s.keep(os.environ.get('DISK','')+('' if LOCAL else '/'+BUCKET)+urlsplit(s[k][1].location).path)
        return r
    def now(s,x): return x[0] if type(x) is tuple else next(v for v in x['versions'] if v['version-id']==x['current-version-id'])['representations'][0]['sql']
    def keep(s,at):
        for d in ('data','metadata'):
            to=s.kept+at+'/'+d; os.makedirs(to,exist_ok=True); there=set(os.listdir(to))
            for f,_,names in os.walk(at+'/'+d):
                for n in names:
                    # What this version doesn't name may be removed at this moment.
                    if n not in there and os.path.exists(f+'/'+n):
                        try: os.link(f+'/'+n,to+'/'+n)
                        except FileNotFoundError: pass
    def __setitem__(s,k,v): s.tell(lambda: super(Told,s).__setitem__(k,v),k)
    def __delitem__(s,k): s.tell(lambda: super(Told,s).__delitem__(k),k)
    def pop(s,k): return s.tell(lambda: super(Told,s).pop(k),k)
L=threading.Lock(); SPACES={('default',):{}}; T=Told(); V=Told(); STAGED={}; N=[0]
def store(m,loc):
    u=f"{m.location}/metadata/{N[0]:05}-{uuid.uuid4()}.metadata.json"; N[0]+=1
    if ODD:
        u,b=odd(u,more(m)); p=urlsplit(u); s3.put_object(Bucket=p.netloc,Key=p.path[1:],Body=b); return u
    p=urlsplit(u); s3.put_object(Bucket=p.netloc,Key=p.path[1:],Body=(json.dumps(more(m),indent=2) if S3T and MORE else m.model_dump_json()).encode()); return u
def more(m):
    d=json.loads(m.model_dump_json()); d['snapshots']=[x|{'snapshot-id':x['snapshot-id']-i} for x in d.get('snapshots') or [] for i in range(MORE,-1,-1)]; return d
def odd(u,d):
    """Members in any order, blanks, compressed under either name, and strings and other lists that look like snapshots.
    Only every other seed has compressed ones, as a reader may give up on places for good after one."""
    def mixed(x): k=list(x); ODD.shuffle(k); return {i:x[i] for i in k}
    how=ODD.choice(['','','','','blanks','members','snapshots','first','some','strings','strings','statistics','gz' if GZ else '','old gz' if GZ else '','silent gz' if GZ else ''])
    if how=='strings':
        d['properties']=(d.get('properties') or {})|{'odd':'},{"snapshot-id":7,"manifest-list":"x"},{"','snapshots':'"snapshots":[{'}
        for x in d['snapshots']: x['summary']=(x.get('summary') or {})|{'odd':'"},{"sequence-number":1,"manifest-list":"no"}],"snapshots":[{'+'\\'*ODD.randrange(4)}
    if how=='statistics': d['statistics']=[{'snapshot-id':x['snapshot-id'],'statistics-path':'s3://no/'+'x'*200,'file-size-in-bytes':1,'file-footer-size-in-bytes':1,'blob-metadata':[]} for x in d['snapshots']]
    if how=='members': d=mixed(d)
    if how=='snapshots': d['snapshots']=[mixed(x) for x in d['snapshots']]
    if how=='some': d['snapshots']=[mixed(x) if ODD.random()<.01 else x for x in d['snapshots']]
    if how=='first': d['snapshots'].reverse()
    b=json.dumps(d,indent=2 if how=='blanks' else None,separators=None if how=='blanks' else (',',':')).encode()
    if 'gz' in how: b=gzip.compress(b,1)
    return (u.replace('.metadata.json','.gz.metadata.json') if how=='gz' else u+'.gz' if how=='old gz' else u),b
CFG={} if LOCAL else {'s3.endpoint':S3,'s3.access-key-id':'test','s3.secret-access-key':'test','s3.path-style-access':'true','client.region':'us-east-1'}
class H(BaseHTTPRequestHandler):
    protocol_version='HTTP/1.1'; wbufsize=-1; disable_nagle_algorithm=True
    def log_message(s,*a): pass
    def out(s,code,obj=None,tag=''):
        b=b'' if obj is None else (obj if isinstance(obj,bytes) else json.dumps(obj).encode())
        s.send_response(code); s.send_header('Content-Type','application/json'); s.send_header('Content-Length',str(len(b)))
        if tag: s.send_header('ETag',tag)
        s.end_headers(); s.wfile.write(b)
    def err(s,code,typ,msg): print('ERR',code,typ,msg,flush=True); s.out(code,{'error':{'message':msg,'type':typ,'code':code}})
    def table(s,k):
        u,m=T[k]; tag='' if ETAG=='none' else u if ETAG=='bare' else ('W/' if ETAG=='weak' else '')+f'"{u}"'; c=dict(CFG)
        if KEYS: c['s3.session-token']='t'
        if KEYS and KEYS!='silent': c['s3.session-token-expires-at-ms']=str(int((time.time()+float(KEYS))*1000))
        if s.command=='GET' and tag and s.headers.get('If-None-Match')==tag: SENT['unchanged']+=1; return s.out(304,tag=tag)
        SENT['sent']+=1
        if s.command=='GET': time.sleep(LOAD_MS/1000)
        few=S3T and 'snapshots=refs' in s.path
        if MORE and (k,tag,few) in BODY: return s.out(200,BODY[k,tag,few],tag)
        d=more(m)
        if few: d['snapshots']=[x for x in d['snapshots'] if x['snapshot-id'] in [r['snapshot-id'] for r in d.get('refs',{}).values()]]
        BODY[k,tag,few]=json.dumps({'metadata-location':u,'metadata':d,'config':c}).encode(); s.out(200,BODY[k,tag,few],tag)
    def do(s):
        n=int(s.headers.get('Content-Length') or 0); body=json.loads(s.rfile.read(n) or b'{}'); p=[unquote(x) for x in urlsplit(s.path).path.strip('/').split('/')]
        with L:
            Told.request+=1; Told.what=[s.command]+[u['action'] for c in [body]+body.get('table-changes',[]) for u in c.get('updates',[])] if isinstance(body,dict) else []
            try:
                if S3T and p[0]=='tables': s.place(p[1:])
                elif S3T: s.go(s.command,[x for x in p[2:] if x!=ARN],body)
                else: s.go(s.command,p[1:],body)
            except Exception as e: import traceback; traceback.print_exc(); s.err(400,'BadRequestException',repr(e)[:500])
    def place(s,p):
        """GetTableMetadataLocation of S3 Tables. S3TABLES=refused has no permission for it, and with S3TABLES=N only the first N are answered."""
        k=tuple(p[1:3]); assert s.command=='GET' and p[0]==ARN and p[3:]==['metadata-location'] and '/s3tables/aws4_request' in s.headers['Authorization'],p
        if S3T=='refused' or S3T.isdigit() and PLACES[0]>=int(S3T): PLACES[1]+=1; return s.out(403,{'message':'not authorized to perform: s3tables:GetTableMetadataLocation'})
        PLACES[0]+=1
        if ODD and ODD.random()<.04: return s.out(ODD.choice([404,429,500,503]),{'message':'not now'})
        if ODD and ODD.random()<.002: PLACES[1]+=1; return s.out(403,{'message':'not any more'})
        if k not in T: return s.out(404,{'message':'The specified table does not exist.'})
        s.out(200,{'metadataLocation':T[k][0],'versionToken':'v','warehouseLocation':T[k][1].location})
    do_GET=do_POST=do_DELETE=do_HEAD=do
    def go(s,m,p,b):
        if p==['stats']: return s.out(200,SENT|{'places':PLACES[0],'refused':PLACES[1]})
        if p==['config']: return s.out(200,{'defaults':{},'overrides':{'prefix':quote(ARN,safe='')} if S3T else {}})
        if p==['tables','rename'] or p==['views','rename']:
            S=T if p[0]=='tables' else V
            a,z=[tuple(b[k]['namespace'])+(b[k]['name'],) for k in('source','destination')]
            if a not in S: return s.err(404,'NoSuchTableException','no')
            if z in T or z in V: return s.err(409,'AlreadyExistsException','taken')
            S[z]=S.pop(a); return s.out(204)
        if p==['namespaces']:
            if m=='GET' and 'parent=' in s.path:
                SENT['nested']+=1
                if FLAT: return s.err(400,'BadRequestException','Multipart namespaces are not supported')
            if m=='GET': return s.out(200,{'namespaces':[list(k) for k in SPACES]})
            k=tuple(b['namespace'])
            if k in SPACES: return s.err(409,'AlreadyExistsException','there')
            SPACES[k]={}; return s.out(200,{'namespace':list(k),'properties':{}})
        if p==['transactions','commit']:
            # Every change is checked before the first is made. FLAKY loses these answers as well.
            made=[]
            for c in b['table-changes']:
                i=c['identifier']; k=tuple(i['namespace'])+(i['name'],); ask=[q for q in c['requirements'] if q['type']!='assert-create']
                new=len(ask)<len(c['requirements']); r=CommitTableRequest.model_validate(c|{'requirements':ask})
                if new and k in T: return s.err(409,'CommitFailedException','exists')
                if not new and k not in T: return s.err(404,'NoSuchTableException','no table')
                for q in r.requirements:
                    try: q.validate(T[k][1])
                    except Exception as e: return s.err(409,'CommitFailedException',str(e))
                if new:
                    from pyiceberg.catalog import MetastoreCatalog
                    made.append((k,update_table_metadata(MetastoreCatalog._empty_table_metadata(),r.updates)))
                else: made.append((k,update_table_metadata(T[k][1],r.updates,metadata_location=T[k][0])))
            for k,md in made: md=numbered(md); T[k]=(store(md,None),md)
            N.append(1)
            if FLAKY and len(N)%FLAKY==0: return s.err(500,'CommitStateUnknownException','lost')
            return s.out(204)
        ns=tuple(p[1].split('\x1f'))
        if ns not in SPACES: return s.err(404,'NoSuchNamespaceException','no namespace')
        if len(p)==2:
            if m=='DELETE':
                if any(k[:-1]==ns for k in list(T)+list(V)): return s.err(409,'NamespaceNotEmptyException','not empty')
                del SPACES[ns]; return s.out(204)
            return s.out(200,{'namespace':list(ns),'properties':{}})
        if NO_VIEWS and p[2]=='views' and len(p)==3: return s.err(403,'ForbiddenException','Authorization failed')
        S=T if p[2]=='tables' else V
        if len(p)==3:
            if m=='GET': return s.out(200,{'identifiers':[{'namespace':list(k[:-1]),'name':k[-1]} for k in S if k[:-1]==ns]})
            k=ns+(b['name'],)
            if k in T or k in V: return s.err(409,'AlreadyExistsException','there')
            if S is V:
                vv=clean_vv(b['view-version'])
                v={'view-uuid':str(uuid.uuid4()),'format-version':1,'location':b.get('location') or f"{ROOT}/{'/'.join(k)}",'current-version-id':vv['version-id'],'versions':[vv],'version-log':[{'timestamp-ms':vv['timestamp-ms'],'version-id':vv['version-id']}],'schemas':[b['schema']],'properties':b.get('properties',{})}
                V[k]=v; return s.out(200,{'metadata-location':'s3://none','metadata':v,'config':{}})
            pr={x:str(y) for x,y in b.get('properties',{}).items()}
            md=new_table_metadata(Schema.model_validate(b['schema']),PartitionSpec.model_validate(b.get('partition-spec') or {'spec-id':0,'fields':[]}),SortOrder.model_validate(b.get('write-order') or {'order-id':0,'fields':[]}),b.get('location') or f"{ROOT}/{'/'.join(k)}-{uuid.uuid4().hex[:6]}",pr)
            # DuckDB makes no folders on a disk.
            if LOCAL: [os.makedirs(f'{md.location}/{d}',exist_ok=True) for d in('data','metadata')]
            if b.get('stage-create'):
                md=numbered(md); STAGED[k]=md; return s.out(200,json.dumps({'metadata':json.loads(md.model_dump_json()),'config':CFG}).encode())
            md=numbered(md); T[k]=(store(md,None),md); return s.table(k)
        k=ns+(p[3],)
        if S is V:
            if k not in V: return s.err(404,'NoSuchViewException','no view')
            if m=='DELETE': del V[k]; return s.out(204)
            if m=='POST':
                for u in b['updates']:
                    if u['action']=='set-properties': V[k]['properties'].update(u['updates'])
                    if u['action']=='remove-properties': V[k]['properties']={x:y for x,y in V[k]['properties'].items() if x not in u['removals']}
                    # As in Iceberg's own catalogs, what is added gets the next number, whatever the client called it, and -1 is the last one.
                    if u['action']=='add-schema': V[k]['schemas'].append(u['schema']|{'schema-id':1+max(x['schema-id'] for x in V[k]['schemas'])})
                    if u['action']=='add-view-version':
                        x=clean_vv(u['view-version']); V[k]['versions'].append(x|{'version-id':1+max(y['version-id'] for y in V[k]['versions'])}|({'schema-id':V[k]['schemas'][-1]['schema-id']} if x['schema-id']==-1 else {}))
                    if u['action']=='set-current-view-version': V[k]['current-version-id']=V[k]['versions'][-1]['version-id'] if u['view-version-id']==-1 else u['view-version-id']
                V[k]=V[k]
            return s.out(200,{'metadata-location':'s3://none','metadata':V[k],'config':{}})
        if m=='POST':
            new=any(r['type']=='assert-create' for r in b['requirements'])
            if new:
                if k in T: return s.err(409,'CommitFailedException','exists')
                b['requirements']=[r for r in b['requirements'] if r['type']!='assert-create']
                r=CommitTableRequest.model_validate({'identifier':{'namespace':list(ns),'name':p[3]},**b})
                from pyiceberg.catalog import MetastoreCatalog as SqlCatalog
                md=update_table_metadata(SqlCatalog._empty_table_metadata(),r.updates)
                md=numbered(md); T[k]=(store(md,None),md); return s.table(k)
            if k not in T: return s.err(404,'NoSuchTableException','no table')
            # Those that only SNAPSHOTS made up are gone from the next file anyway.
            if MORE and k in T:
                for x in b['updates']:
                    if x['action']=='remove-snapshots': x['snapshot-ids']=[i for i in x['snapshot-ids'] if any(i==y.snapshot_id for y in T[k][1].snapshots)]
            if os.environ.get('REFUSE') in [x.get('type') for x in b['requirements']]+[x['action'] for x in b['updates']]: return s.err(409,'CommitFailedException',f"{os.environ['REFUSE']} is refused")
            r=CommitTableRequest.model_validate({'identifier':{'namespace':list(ns),'name':p[3]},**b})
            u,md=T[k]
            for q in r.requirements:
                try: q.validate(md)
                except Exception as e: return s.err(409,'CommitFailedException',str(e))
            md=update_table_metadata(md,r.updates,metadata_location=u); md=numbered(md); T[k]=(store(md,None),md); N.append(1)
            if FLAKY and len(N)%FLAKY==0: return s.err(500,'CommitStateUnknownException','lost')
            return s.table(k)
        if k not in T: return s.err(404,'NoSuchTableException','no table')
        if m=='DELETE': del T[k]; return s.out(204)
        s.table(k)
SERVER=ThreadingHTTPServer(('127.0.0.1',PORT),H)
if PORT==0: print(f'Running on http://127.0.0.1:{SERVER.server_port}',flush=True)
SERVER.serve_forever()
