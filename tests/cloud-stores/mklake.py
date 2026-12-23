"""mklake.py: the same 3 million rows as Iceberg tables whose paths are those of S3, Google Cloud Storage, Azure and a web
server, in the folders that strict.py and aws/awsim.py serve, and one with local paths for write.py. Also makes the throwaway
key and token files that strict.py checks."""
import sys,os,json,types,shutil,secrets,pyarrow as pa,numpy as np
from cryptography.hazmat.primitives import serialization as S
from cryptography.hazmat.primitives.asymmetric import rsa
from place import T
m=types.ModuleType('cloudio'); sys.modules['cloudio']=m
from pyiceberg.io.pyarrow import PyArrowFileIO
LAKES={'az':('abfss://lake@devstoreaccount1.dfs.core.windows.net/','wh','lake/az/lake/'),'gs':('gs://lake/','wh','lake/gs/lake/'),
 's3':('s3://lake/','s3','lake/gs/lake/'),'web':('http://127.0.0.1:19999/web/lake/','web','lake/gs/lake/')}
class IO(PyArrowFileIO):
    @staticmethod
    def parse_location(l,properties={}):
        for prefix,_,folder in LAKES.values():
            if l.startswith(prefix): return 'file','',f'{T}/{folder}{l[len(prefix):]}'
        return 'file','',l
m.IO=IO
from pyiceberg.catalog.sql import SqlCatalog
n=3_000_000; r=np.random.default_rng(1)
t=pa.table({'id':np.arange(n),'k':r.integers(0,1000,n),'v':r.random(n),'s':pa.array([f'item number {i} ' for i in r.integers(0,10**9,n)])})
def make(name,loc,path,hint):
    shutil.rmtree(path,ignore_errors=True); os.makedirs(path+'/data'); os.makedirs(path+'/metadata')
    db=f'{T}/{name}.db'
    if os.path.exists(db): os.remove(db)
    c=SqlCatalog('c',uri='sqlite:///'+db,**{'py-io-impl':'cloudio.IO'}); c.create_namespace('d')
    x=c.create_table('d.t',t.schema,location=loc,properties={'write.parquet.compression-codec':'zstd'})
    for i in range(3): x.append(t.slice(i*1000000,1000000))
    if hint: # a store that can't list needs the name of the current metadata
        shutil.copy(f'{path}/metadata/{os.path.basename(x.metadata_location)}',path+'/metadata/v3.metadata.json'); open(path+'/metadata/version-hint.text','w').write('3')
    print(name,x.metadata_location,flush=True)
for k,(prefix,top,folder) in LAKES.items(): make(k,f'{prefix}{top}/t x',f'{T}/{folder}{top}/t x',k in('s3','web'))
make('local',f'{T}/src3m/t',f'{T}/src3m/t',True)
key=rsa.generate_private_key(65537,2048)
open(T+'/sa.pub','wb').write(key.public_key().public_bytes(S.Encoding.PEM,S.PublicFormat.SubjectPublicKeyInfo))
json.dump({'type':'service_account','client_email':'sa@x.iam.gserviceaccount.com','private_key_id':'kid1','private_key':key.private_bytes(S.Encoding.PEM,S.PrivateFormat.PKCS8,S.NoEncryption()).decode(),'token_uri':'https://oauth2.googleapis.com/token'},open(T+'/sa.json','w'))
open(T+'/fed','w').write(secrets.token_urlsafe(40))
