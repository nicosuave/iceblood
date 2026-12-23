from place import T
import os,sys,pyarrow as pa,pyarrow.compute as pc,numpy as np
os.environ['NO_PROXY']=os.environ['no_proxy']='127.0.0.1,localhost'
from pyiceberg.catalog.sql import SqlCatalog
AK='devstoreaccount1';KEY='Eby8vdM02xNOcqFlqUwJPLlmEtlCDXJ1OUzFT50uSRZ6IFsuFq2UVErCz4I6tq/K1SZFPTOtr/KBHBeksoGMGw=='
cs=f'DefaultEndpointsProtocol=http;AccountName={AK};AccountKey={KEY};BlobEndpoint=http://127.0.0.1:10000/{AK};'
n=3_000_000; r=np.random.default_rng(1)
t=pa.table({'id':np.arange(n),'k':r.integers(0,1000,n),'v':r.random(n),'s':pa.array([f'item number {i} ' for i in r.integers(0,10**9,n)])})
kind=sys.argv[1]
if kind=='az':
    from azure.storage.blob import BlobServiceClient
    b=BlobServiceClient.from_connection_string(cs)
    try: b.create_container('lake')
    except Exception as e: print(type(e))
    p={'adls.connection-string':cs,'adls.account-name':AK,'adls.account-key':KEY}; loc=f'abfss://lake@{AK}.dfs.core.windows.net/wh/t x'
else:
    import gcsfs; _i=gcsfs.GCSFileSystem.__init__
    def ini(s,*a,**k): k['token']='anon'; _i(s,*a,**k)
    gcsfs.GCSFileSystem.__init__=ini
    import urllib.request,json
    try: urllib.request.urlopen(urllib.request.Request('http://127.0.0.1:4443/storage/v1/b?project=x',data=b'{"name":"lake"}',headers={'Content-Type':'application/json'}))
    except Exception as e: print(e)
    p={'py-io-impl':'pyiceberg.io.fsspec.FsspecFileIO','gcs.service.host':'http://127.0.0.1:4443','gcs.project-id':'x'}; loc='gs://lake/wh/t x'
f=f'{T}/{kind}.db'; os.path.exists(f) and os.remove(f)
c=SqlCatalog('c',uri='sqlite:///'+f,warehouse=loc,**p); c.create_namespace('d')
T=c.create_table('d.t',t.schema,location=loc,properties={'write.parquet.compression-codec':'zstd'})
for i in range(3): T.append(t.slice(i*1000000,1000000))
print(T.metadata_location)
