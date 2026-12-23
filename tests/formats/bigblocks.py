# Rewrites a table's Avro data files with blocks of about 6 MB, in place. Usage: bigblocks.py TABLE_DIR
import fastavro,glob,os,sys
d=sys.argv[1]; here=lambda u:u.replace('s3:/',os.environ.get('S3ROOT',''))
for m in glob.glob(d+'/metadata/*-m*.avro'):
    r=fastavro.reader(open(m,'rb')); rs=list(r); md={k:v for k,v in r.metadata.items() if k not in('avro.schema','avro.codec')}; sc=r.writer_schema
    for e in rs:
        p=here(e['data_file']['file_path']); q=fastavro.block_reader(open(p,'rb')); rows=fastavro.reader(open(p,'rb'))
        with open(p+'.new','wb') as f: fastavro.writer(f,rows.writer_schema,rows,codec='null',sync_interval=6_000_000)
        os.rename(p+'.new',p); e['data_file']['file_size_in_bytes']=os.path.getsize(p); print(p,os.path.getsize(p))
    with open(m,'wb') as f: fastavro.writer(f,sc,rs,metadata=md)
