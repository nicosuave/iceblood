from place import ADBC,TESTS
import sys,subprocess,time,urllib.request,glob,re,random,duckdb,pyarrow as pa,pyarrow.parquet as pq
import adbc_driver_manager.dbapi as db
port=8199; wrong=0
for seed in sys.argv[2:]:
    W=f'{TESTS}/nests{seed}'; s=subprocess.Popen([sys.argv[1],'serve','--listen',f'127.0.0.1:{port}','--warehouse',W+'/d'],env={'PATH':'/usr/bin'},stderr=subprocess.DEVNULL,stdout=subprocess.DEVNULL); time.sleep(.7); bad=n=0
    try:
        conn=db.connect(driver=ADBC,db_kwargs={'uri':f'http://127.0.0.1:{port}'},autocommit=True)
        for d in sorted(glob.glob(W+'/d/t*')):
            t=d.split('/')[-1]; f=f'{W}/raw/{t}.parquet'
            import os
            if not os.path.exists(f): f=glob.glob(d+'/data/*.parquet')[0]
            for q in(f'select * from {t} order by id',f'select * from {t} where id%7=2 and id<2000 order by id',f'select * from {t} where id<0'):
                want=duckdb.sql(q.replace(f'from {t}',f"from '{f}'")).to_arrow_table()
                for how in('http','adbc'):
                    n+=1
                    try:
                        if how=='http':
                            r=urllib.request.Request(f'http://127.0.0.1:{port}/v1/query',data=q.encode(),headers={'Accept':'application/vnd.apache.arrow.stream; codecs="zstd"'}); got=pa.ipc.open_stream(urllib.request.urlopen(r).read()).read_all()
                        else:
                            with conn.cursor() as c: c.execute(q); got=c.fetch_arrow_table()
                        got.validate(full=True)
                        if got.to_pylist()!=want.to_pylist(): bad+=1; print('BAD',seed,how,q,got.schema)
                    except Exception as e: bad+=1; print('ERR',seed,how,q,str(e)[:300])
    finally: s.kill(); s.wait()
    print(seed,n,'results',bad,'wrong'); wrong+=bad or n==0
sys.exit(bool(wrong))
