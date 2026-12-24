# ORDER BY and windows over text against DuckDB: shared prefixes, strings that start others, NUL bytes, empty strings, nulls.
# BIN SEED N. Data: 5 tables of up to 200,000 rows in a temporary directory.
import sys,os,random,subprocess,tempfile,csv,io,duckdb
B,seed,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); R=random.Random(seed); con=duckdb.connect()
def text(kind):
    if kind==0: return ''.join(R.choice('ab') for _ in range(R.randrange(0,24)))
    if kind==1: return 'https://example.com/shop/items/'+str(R.randrange(10**R.randrange(1,9)))
    if kind==2: return R.choice(['','a','é','日本'])+chr(0)*R.randrange(0,12)+R.choice(['','','x','\x01'])
    if kind==3: return 'x'*R.randrange(0,300)+R.choice(['','y'])
    return ''.join(chr(R.randrange(32,0x250)) for _ in range(R.randrange(0,30)))
bad=ok=0
with tempfile.TemporaryDirectory() as d:
    sizes=[70000,200000,3000,100000,400]
    for t,n in enumerate(sizes):
        kinds=[R.randrange(5) for _ in range(R.randrange(1,4))]
        with open(f'{d}/{t}.csv','w',newline='') as f:
            for i in range(n):
                s='\\N' if R.random()<.03 else text(R.choice(kinds)).encode().hex()
                f.write(f'{i},{s},{text(0)[:R.randrange(1,5)].encode().hex()},{R.randrange(50)}\n')
        con.execute(f"""copy (select i, decode(unhex(s)) s, decode(unhex(t)) t, k from read_csv('{d}/{t}.csv', header=false, nullstr='\\N',
            columns={{'i':'INT','s':'VARCHAR','t':'VARCHAR','k':'INT'}})) to '{d}/{t}.parquet' (format parquet, row_group_size 30000)""")
        os.remove(f'{d}/{t}.csv')
    for _ in range(N):
        way=lambda: R.choice(['',' desc'])+R.choice([' nulls first',' nulls last'])
        by=', '.join(x+way() for x in R.sample(['s','t','k'],R.randrange(1,4)))+', i'
        part=R.choice(['','','partition by k ','partition by t '])
        rank=R.choice(['row_number','rank','dense_rank'])
        by_text=f's{way()}'
        src=f"'{d}/{R.randrange(len(sizes))}.parquet'"
        q=R.choice([f"select i, row_number() over ({part}order by {by}) r from {src} order by i",
            f"select i, {rank if rank!='row_number' else 'rank'}() over ({part}order by {by_text}) r from {src} order by i",
            f"select i from (select i, s, t, k from {src} order by {by} limit {R.randrange(1,150000)}) z",
            f"select i from {src} order by {by}"])
        want=con.execute(q).fetchall()
        p=subprocess.run([B,'--workers',str(R.choice([1,3,4])),q],capture_output=True,text=True)
        got=[tuple(map(int,x)) for x in csv.reader(io.StringIO(p.stdout)) if x[0].isdigit()]
        if p.returncode or got!=want: bad+=1; print('BAD',q,p.stderr[-300:],len(got),len(want),next((x for x in zip(got,want) if x[0]!=x[1]),None),flush=True)
        else: ok+=1
print(seed,'ok',ok,'bad',bad); sys.exit(bool(bad))
