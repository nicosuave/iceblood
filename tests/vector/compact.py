# compact.py BIN SEED N: N random tables with vector indexes, some of whose files no index covers and some of whose rows are deleted, which are
# compacted in one of several ways: all files or some, in order or sorted, into one file or many, by a commit or several. After each a search
# of all clusters that ranks every row must say the same as the exact one, and where all files were compacted all must be covered. It prints
# how many parts were made by renumbering rows. OPTIONS in the environment goes to every call: with "--memory 1" larger parts are made in
# temporary files.
import os,random,subprocess,sys,tempfile
B,S,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); R=random.Random(S); OPTS=os.environ.get('OPTIONS','').split(); D=tempfile.mkdtemp(prefix='veccompact')
def run(q,*o):
    with open(D+'/q.sql','w') as f: f.write(q)
    r=subprocess.run([B,'--folder',D,*OPTS,*o,'--file',D+'/q.sql'],capture_output=True,text=True)
    if r.returncode: raise SystemExit(f'seed {S}: {q[:300]}\n{r.stderr}')
    return [l for l in r.stdout.split('\n') if not l.startswith('time_us')],r.stderr
bad=renumbered=read=0
for k in range(N):
    t=f't{k}'; v=R.choice([2,3]); last=0; dims=R.choice([2,8,70]); typ=R.choice(['float','float','double'])
    def vec():
        q=R.random()
        if q<.05: return 'null'
        if q<.07: return '['+', '.join(['1e30']+['0']*(dims-1))+']'
        return '['+', '.join(str(round(R.gauss(R.choice([-4,0,4]),1),2)) for _ in range(dims))+']'
    run(f"create table {t} (id int, g int, v {typ}[]) "+R.choice(['','partitioned by (g) '])+f"with ('format-version' = '{v}', 'iceblood.index.follow' = 'false')")
    def add(n):
        global last
        run(f'insert into {t} values '+', '.join(f'({last+i}, {R.randrange(3)}, {vec()})' for i in range(n))); last+=n
    def gone():
        a=R.randrange(last); run(f'delete from {t} where '+R.choice([f'id between {a} and {a+60}',f'id % {R.randint(3,30)} = 1']))
    add(40)
    for _ in range(R.randint(0,3)): add(R.choice([1,40,300]))
    metrics=R.sample(['l2','cosine','ip'],R.randint(1,2))
    for m in metrics: run(f"create index on {t} using ivf (v) with (metric = '{m}', lists = {R.choice([1,4,20])}, vectors = {R.choice(['true','true','false'])})")
    for _ in range(R.randint(0,5)): R.choice([lambda: add(R.choice([1,40,300])),gone,lambda: run(f'reindex {t}')])()
    run(f"alter table {t} set tblproperties ('iceblood.index.follow' = 'true')")
    how=R.choice(["","strategy => 'sort', sort_order => 'id desc', ","strategy => 'sort', sort_order => 'zorder(g, id)', ","where => 'g = 1', "])
    opts=["'rewrite-all','true'"]+R.choice([[],["'target-file-size-bytes','3000'","'min-file-size-bytes','1'","'max-file-size-bytes','9000'"],["'partial-progress.enabled','true'","'max-file-group-size-bytes','4000'"]])
    e=run(f"call system.rewrite_data_files(table => '{t}', {how}options => map({', '.join(opts)}))",'--profile')[1]
    renumbered+=e.count('renumber index parts'); read+=e.count('index vectors')
    for l in run(f'show indexes from {t}')[0][1:]:
        c=l.split(',')
        if l and how[:5]!='where' and c[-4]!=c[-3]: bad+=1; print(f'BAD seed {S} table {k}: files that no index covers after a compaction ({how}): {l}')
    n=int(run(f'select count(*) from {t}')[0][1])
    for m in metrics:
        f={'l2':'list_distance','cosine':'list_cosine_distance','ip':'list_negative_inner_product'}[m]
        for _ in range(3):
            u='['+', '.join(str(round(R.gauss(R.choice([-4,0,4]),1),2)) for _ in range(dims))+']'
            q=lambda a,l: run(f"select id, round({a}{f}(v, {u}{l}), 6) as x from {t} where v is not null order by {a}{f}(v, {u}{l}), id limit {n//2+1}")[0]
            if q('approx_',', 5000')!=q('',''): bad+=1; print(f'BAD seed {S} table {k} ({how}{opts}): {m} {u[:80]}')
print(f'seed {S}: {N} tables {bad} bad, {renumbered} parts by renumbering, {read} times that vectors were read')
sys.exit(bad>0)
