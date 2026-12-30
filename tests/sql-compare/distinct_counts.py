# distinct_counts.py [--parquet] BIN SEED N: several distinct counts with and without GROUP BY over uneven inputs,
# with 2, 4 and 16 workers, against DuckDB. With --parquet, inputs are written to Parquet files first (covering
# dictionary and plain pages, integers, dates, 64-bit decimals, doubles, nulls, runs, and texts) so the Parquet scan runs.
import argparse,concurrent.futures as cf,duckdb,os,random,shutil,subprocess,sys,tempfile

ap=argparse.ArgumentParser()
ap.add_argument("--parquet",action="store_true",help="read inputs from Parquet files instead of range()")
ap.add_argument("bin")
ap.add_argument("seed",type=int)
ap.add_argument("n",type=int)
args=ap.parse_args()
B,S,N,USE_PARQUET=args.bin,args.seed,args.n,args.parquet

def make(r):
    k=r.randint(2,4); parts=[]
    lows=[r.choice([1,3,10,60,200,1000,5000]) for _ in range(k)]
    offs=[r.choice([0,0,-5,100,10**6]) for _ in range(k)]
    hot=r.randrange(k); lows[hot]=r.choice([10**9,20000,3000])
    groups=r.choice([1,1,2,5,40,1000])
    for _ in range(r.randint(2,6)):
        n=r.choice([1,1,2,7,40,300,2048,30000,65536,65537,131072,200000])
        cs=[f"(({off}) + (i*{r.choice([1,7,31])}+{r.choice([0,0,1,3,99])}) % {m})::bigint c{j}" for j,(m,off) in enumerate(zip(lows,offs))]
        parts.append(f"select i%{groups} g, {', '.join(cs)} from range({n}) t(i)")
    ty=r.choice(["","","::varchar","::integer"])
    ag=', '.join(f"count(distinct c{j}{ty if j!=hot else ''}) d{j}" for j in range(k))
    if r.random()<.3: ag+=", count(*) n"
    gb=r.random()<.75
    return f"select {'g, ' if gb else ''}{ag} from ({' union all '.join(parts)}) {'group by g order by g' if gb else ''}"

def make_parquet_query(r, workdir, seed):
    kind=r.choice(["int64_wide","int64_shifted","int32","date","dec64","double_negzero","double_dense","varchar","runs_plain"])
    n_files=r.choice([1,1,2,4])
    n_rows=r.choice([1,7,4095,4096,4097,65536,65537,140000])
    null_mod=r.choice([0,0,7,101])
    with_gb=r.random()<.35
    groups=r.choice([1,2,17,500]) if with_gb else 1
    files=[]
    con=duckdb.connect(config={'threads':1})
    for fidx in range(n_files):
        base=fidx*n_rows
        if kind=="int64_wide":
            m=r.choice([10,1000,50000,10**9])
            expr=f"(CAST(hash(({base}+i) % {m}) >> 1 AS BIGINT) - 4611686018427387904)"
        elif kind=="int64_shifted":
            off=r.choice([-10**12,-5000,10**12,9*10**15])
            span=r.choice([5,200,5000,500000,10**10])
            expr=f"(({off}) + (({base}+i) * {r.choice([1,7,31])}) % {span})::BIGINT"
        elif kind=="int32":
            off=r.choice([-100000,0,50000])
            span=r.choice([1,10,5000,200000])
            expr=f"(({off}) + (({base}+i) * {r.choice([1,13])}) % {span})::INTEGER"
        elif kind=="date":
            span=r.choice([1,30,3650,20000])
            expr=f"(DATE '1990-01-01' + CAST((({base}+i) * {r.choice([1,5])}) % {span} AS INTEGER))"
        elif kind=="dec64":
            span=r.choice([5,500,80000,500000])
            expr=f"(CAST((({base}+i) * 17) % {span} - 25000 AS DECIMAL(15,2)) / 100.0)::DECIMAL(15,2)"
        elif kind=="double_negzero":
            span=r.choice([5,500,70000])
            expr=f"(CASE WHEN ({base}+i) % 5 = 0 THEN -0.0::DOUBLE WHEN ({base}+i) % 5 = 1 THEN 0.0::DOUBLE ELSE (CAST((({base}+i) * 13) % {span} AS DOUBLE) - 100.5) END)"
        elif kind=="double_dense":
            # The first values differ in their lowest 32 bits only, later ones don't.
            expr=f"(CASE WHEN {base}+i < {r.choice([5000,70000])} THEN 1.0 + ({base}+i)::DOUBLE * 1e-13 ELSE (hash({base}+i) % 9000000)::DOUBLE END)"
        elif kind=="varchar":
            span=r.choice([5,500,30000])
            expr=f"('v_' || CAST((({base}+i) * 7) % {span} AS VARCHAR))"
        else:
            run_len=r.choice([2,8,37])
            expr=f"(CAST(hash(({base}+i) // {run_len}) >> 1 AS BIGINT) - 4611686018427387904)"
        if null_mod:
            expr=f"(CASE WHEN ({base}+i) % {null_mod} = 0 THEN NULL ELSE {expr} END)"
        path=os.path.join(workdir,f"s{seed}_{fidx}.parquet")
        rg_size=r.choice([4096,65536,122880])
        comp=r.choice(["SNAPPY","UNCOMPRESSED"])
        sql_copy=f"COPY (SELECT (({base}+i) % {groups})::INTEGER g, {expr} x FROM range({n_rows}) t(i)) TO '{path}' (FORMAT PARQUET, COMPRESSION {comp}, ROW_GROUP_SIZE {rg_size})"
        con.execute(sql_copy)
        files.append(path)
    con.close()
    src=f"'{files[0]}'" if len(files)==1 else f"'{os.path.join(workdir, f's{seed}_*.parquet')}'"
    if with_gb:
        return f"select g, count(distinct x) d from {src} group by g order by g", files
    if r.random()<.2:
        return f"select count(distinct x) d, count(*) n from {src}", files
    return f"select count(distinct x) d from {src}", files

def one(s):
    r=random.Random(s)
    files=[]
    tmpdir=None
    try:
        if USE_PARQUET:
            tmpdir=tempfile.mkdtemp(prefix=f"dc_{s}_")
            q,files=make_parquet_query(r,tmpdir,s)
        else:
            q=make(r)
        want=[','.join(map(str,x)) for x in duckdb.connect(config={'threads':1}).execute(q).fetchall()]
        for th in (2,4,16):
            p=subprocess.run([B,'--no-init','--workers',str(th),q],capture_output=True,text=True,timeout=60)
            got=[l for l in p.stdout.split('\n')[1:] if l and not l.startswith('time_us')]
            if got!=want: return s,th,q,got[:3] or p.stderr[:200],want[:3]
        return None
    finally:
        if tmpdir: shutil.rmtree(tmpdir,ignore_errors=True)

bad=0
with cf.ThreadPoolExecutor(3) as ex:
    for x in ex.map(one,range(S,S+N)):
        if x: bad+=1; bad<4 and print(*x,sep='\n  ')
print("bad",bad,"of",N)
sys.exit(bool(bad))
