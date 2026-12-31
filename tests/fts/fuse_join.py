# fuse_join.py BIN SEED N: N random queries that join a fused ranking to its table and take the best rows, over a table of 130,000 rows in several
# files whose ids repeat, are null or were deleted. Each runs as it is, without the shortcut `late-joins`, and without its limit: scores have to be the
# same in order, and so do all rows better than the last score. Rows with that score may be any of those that have it. It prints how many
# joined the first rows of a ranking only.
import collections,csv,io,os,random,shutil,subprocess,sys,tempfile
B,S,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); R=random.Random(S); D=tempfile.mkdtemp(prefix='fusejoin'); FILES=R.choice([1,3,6]); ROWS=130000
def run(q,*o):
    r=subprocess.run([B,'--folder',D,*o,q],capture_output=True,text=True)
    if r.returncode: raise SystemExit(f'seed {S}: {q}\n{r.stderr}')
    return [tuple(x) for x in csv.reader(io.StringIO('\n'.join(l for l in r.stdout.split('\n') if not l.startswith('time_us'))))],r.stderr+r.stdout
run('create table docs (id int, place int, body varchar, title varchar, v float[])')
repeat,null=R.choice([0,3,50]),R.choice([0,7])
key=f"case when {null} > 0 and i % {null or 1} = 0 then null when {repeat} > 0 and i % 2 = 0 then i // {repeat or 1} else i end"
if R.random()<.5: key=key.replace('i //','(i * 7919 % 130000) //').replace('else i end','else i * 7919 % 130000 end')
for k in range(FILES):
    run(f"insert into docs select {key}, i, 'w' || (i * 31 % 97) || ' w' || (i * 17 % 1009) || ' w' || (i % 5), 'title ' || i, [sin(i), cos(i * 3), sin(i * 5), cos(i * 11)]::float[] from range({ROWS*k//FILES}, {ROWS*(k+1)//FILES}) t(i)")
run('create index on docs using text (body)'); run('create index on docs using ivf (v)')
if R.random()<.6: run(f'delete from docs where place % {R.choice([2,9,100])} = 1')
bad=first=0
for k in range(N):
    n,m=R.choice([5,60,300]),R.choice([5,60,300]); limit=R.choice([1,3,10,25]); offset=R.choice([0,0,0,4]); w=' '.join('w%d'%R.randrange(R.choice([5,97,1009])) for _ in range(R.choice([1,2])))
    v='['+', '.join('%.2f'%R.uniform(-1,1) for _ in range(4))+']'; how=R.choice(['',", method => 'rrf'",', weight => 0.5'])
    f=f"fuse((select id, bm25(body, '{w}') as s from docs order by s desc, id limit {n}), (select id, approx_list_distance(v, {v}::float[]) as dist from docs order by dist, id limit {m}){how})"
    join=R.choice(['f join docs d using (id)','f join docs d on f.id = d.id','f left join docs d on f.id = d.id','f join docs d on f.id = d.id and d.place % 5 = 0','f join docs d on d.id = f.id + 1','f, docs d where f.id = d.id and d.place > 100000'])
    order=R.choice(['f.score desc','f.score desc nulls last, f.id','f.first_score desc nulls last, f.score','-f.score'])
    items=', '.join(R.sample(['d.title','d.place','f.id as fid','d.id as did','length(d.body) as n'],3))
    rank=f'f.score as s1, f.first_score as s2, f.id as s3'; by={'f.score desc':[0],'f.score desc nulls last, f.id':[0,2],'f.first_score desc nulls last, f.score':[1,0],'-f.score':[0]}[order]
    q=f'select {rank}, {items} from {f} {join} order by {order}'; some=f'{q} limit {limit} offset {offset}'
    (a,told),(z,_),(all,_)=run(some,'--stats'),run(some,'--without','late-joins'),run(q,'--without','late-joins')
    first+='joined the first' in told; rows=lambda t:[(tuple(r[i] for i in by),r) for r in t[1:]]
    a,z,all=rows(a),rows(z),rows(all); left=collections.Counter(all); last=a[-1][0] if a else None
    ok=[x for x,_ in a]==[x for x,_ in z]==[x for x,_ in all][offset:offset+limit] and not collections.Counter(a)-left
    if offset==0: ok=ok and collections.Counter(r for r in a if r[0]!=last)==collections.Counter(r for r in all[:len(a)] if r[0]!=last)
    if not ok: bad+=1; print(f'BAD seed {S}: {some}')
print(f'seed {S}: {N} joins, {bad} bad, {first} of the first rows only; {FILES} files, ids repeat {repeat} times'); shutil.rmtree(D); sys.exit(bad>0)
