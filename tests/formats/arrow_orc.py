# Writes ORC files with Arrow's writer, in versions and settings of many kinds. Usage: arrow_orc.py TABLES OUT_DIR; TABLES as Gen.java makes them.
import sys,os,pyarrow.parquet as pq,pyarrow.orc as po,pyarrow as pa,glob
t=pq.read_table(sorted(glob.glob(sys.argv[1]+'/v1_parquet/data/*.parquet'))[0])
t=t.select([c for c in t.column_names if not pa.types.is_time(t[c].type) and c not in('u','fx','one','nul','mm','ls','st')]).slice(0,25000)
t=t.cast(pa.schema([(f.name,f.type) for f in t.schema]))
OUT=sys.argv[2]; os.makedirs(OUT,exist_ok=True)
V={'a':{},'b':dict(file_version='0.11',compression='zlib'),'c':dict(compression='zstd',dictionary_key_size_threshold=1.0,row_index_stride=2000),'d':dict(compression='lz4',compression_block_size=65536,stripe_size=300000,row_index_stride=1000,dictionary_key_size_threshold=0.9),'e':dict(compression='snappy',row_index_stride=1000000)}
for k,o in V.items():
    po.write_table(t,f'{OUT}/py_{k}.orc',**o); f=po.ORCFile(f'{OUT}/py_{k}.orc'); print(k,f.nstripes,f.nrows,f.row_index_stride,f.file_version)
