# compact.py BIN SEED N: N random tables with text indexes, some of whose files no index covers and some of whose rows are deleted, which are
# compacted in one of several ways: all files or some, in order or sorted, into one file or many, by a commit or several. After each the
# searches and rankings must say the same with the index and without, and where all files were compacted all must be covered. It prints how
# many parts were made by renumbering rows.
import os,random,re,subprocess,sys,tempfile
B,S,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); R=random.Random(S); D=tempfile.mkdtemp(prefix='ftscompact')
V=['w%d'%i for i in range(60)]+['Ünder','数据','a1','running','runs']
def run(q,*o):
    r=subprocess.run([B,'--folder',D,*o,q],capture_output=True,text=True)
    if r.returncode: raise SystemExit(f'seed {S}: {q}\n{r.stderr}')
    return [l for l in r.stdout.split('\n') if not l.startswith('time_us')],r.stderr
def words(n): return ' '.join(R.choices(V,[1/(i+1) for i in range(len(V))],k=n))
def text(): return 'null' if R.random()<.06 else "'"+words(R.choice([0,1,3,8,30]))+"'"
bad=renumbered=read=0
for k in range(N):
    t=f't{k}'; v=R.choice([2,3]); last=0
    run(f"create table {t} (id int, g int, s varchar, x varchar) "+R.choice(['','partitioned by (g) '])+f"with ('format-version' = '{v}', 'iceblood.index.follow' = 'false')")
    def add(n):
        global last
        run(f'insert into {t} values '+', '.join(f'({last+i}, {R.randrange(3)}, {text()}, {text()})' for i in range(n))); last+=n
    def gone():
        a=R.randrange(last); run(f'delete from {t} where '+R.choice([f'id between {a} and {a+60}',f'id % {R.randint(3,30)} = 1']))
    for _ in range(R.randint(1,4)): add(R.choice([1,40,300]))
    run(f'create index on {t} using text (s)'); run(f"create index on {t} using text (x) with (positions = false, stemmer = 'english')")
    for _ in range(R.randint(0,5)): R.choice([lambda: add(R.choice([1,40,300])),gone,lambda: run(f'reindex {t}')])()
    run(f"alter table {t} set tblproperties ('iceblood.index.follow' = 'true')")
    how=R.choice(["","strategy => 'sort', sort_order => 'id desc', ","strategy => 'sort', sort_order => 'zorder(g, id)', ","where => 'g = 1', "])
    opts=["'rewrite-all','true'"]+R.choice([[],["'target-file-size-bytes','3000'","'min-file-size-bytes','1'","'max-file-size-bytes','9000'"],["'partial-progress.enabled','true'","'max-file-group-size-bytes','4000'"]])
    e=run(f"call system.rewrite_data_files(table => '{t}', {how}options => map({', '.join(opts)}))",'--profile')[1]
    renumbered+=e.count('renumber index parts'); read+=e.count('index texts')
    for l in run(f'show indexes from {t}')[0][1:]:
        c=l.split(',')
        if l and how[:5]!='where' and c[-4]!=c[-3]: bad+=1; print(f'BAD seed {S} table {k}: files that no index covers after a compaction ({how}): {l}')
    for c in 'sx':
        by=", 'english'" if c=='x' else ''
        for w in [words(1),words(2),words(3)]:
            r=f"bm25({c}, '{w}'{by})"
            for q in [f'select id, {r} r from {t} order by r desc nulls last, id limit {R.choice([1,5,20])}',*(f"select id from {t} where {f}({c}, '{w}'{by}) order by id" for f in ['hasAnyTokens','hasPhrase'])]:
                if run(q)[0]!=run(q,'--without','text-index')[0]: bad+=1; print(f'BAD seed {S} table {k} ({how}{opts}):',q)
print(f'seed {S}: {N} tables {bad} bad, {renumbered} parts by renumbering, {read} times that texts were read')
sys.exit(bad>0)
