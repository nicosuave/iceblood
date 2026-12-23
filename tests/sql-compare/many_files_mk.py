from place import TESTS
import os,shutil,struct,sys,uuid,pyarrow as pa,pyarrow.parquet as pq
from pyiceberg.catalog.sql import SqlCatalog
from pyiceberg.manifest import DataFile,DataFileContent,FileFormat
from pyiceberg.typedef import Record
w=f'{TESTS}/many/lake'; shutil.rmtree(w,ignore_errors=True); os.makedirs(w)
C=24; NM=40; PER=500
S=pa.schema([('id',pa.int64())]+[(f'c{i}',pa.int64() if i%3 else pa.string()) for i in range(1,C)])
cat=SqlCatalog('x',uri=f'sqlite:///{w}/cat.db',warehouse=f'file://{w}'); cat.create_namespace('m')
ice=cat.create_table('m.big',S,location=f'file://{w}/big')
one=pa.table({f.name:([5]*10 if f.type==pa.int64() else ['abc']*10) for f in S},schema=S)
os.makedirs(f'{w}/big/data',exist_ok=True)
with ice.transaction() as tx: pass
ice.append(one); real=list(ice.scan().plan_files())[0].file
size=real.file_size_in_bytes
f=1
for m in range(NM):
    with ice.transaction() as tx:
        with tx.update_snapshot().fast_append() as ap:
            for k in range(PER):
                b=f*100; lo={1:struct.pack('<q',b)}; hi={1:struct.pack('<q',b+99)}
                for i in range(2,C+1):
                    if (i-1)%3: lo[i]=struct.pack('<q',b); hi[i]=struct.pack('<q',b+99999)
                    else: lo[i]=b'aaaa%012d'%b; hi[i]=b'zzzz%012d'%b
                n={i:0 for i in range(1,C+1)}
                d=DataFile.from_args(content=DataFileContent.DATA,file_path=f'file://{w}/big/data/{uuid.UUID(int=f)}.parquet',file_format=FileFormat.PARQUET,partition=Record(),record_count=100,file_size_in_bytes=size,
                    column_sizes={i:1000 for i in n},value_counts={i:100 for i in n},null_value_counts=n,nan_value_counts={},lower_bounds=lo,upper_bounds=hi,split_offsets=[4],equality_ids=None,key_metadata=None,sort_order_id=None)
                d.spec_id=0; ap.append_data_file(d); f+=1
md=cat.load_table('m.big').metadata_location.replace('file://','')
shutil.copy(md,f'{w}/big/metadata/v1.metadata.json'); open(f'{w}/big/metadata/version-hint.text','w').write('1')
