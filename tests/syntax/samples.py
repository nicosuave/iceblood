# samples.py BINARY: TABLESAMPLE and USING SAMPLE. How many rows each form gives, whether they are rows of the table and each only once, and whether every part of the table is drawn as often as the others.
import csv,io,os,subprocess,sys,tempfile
B=sys.argv[1]; ROWS=200000
D=os.path.join(tempfile.gettempdir(),'iceblood-samples'); os.makedirs(D,exist_ok=True)
def run(q,*more):
    p=subprocess.run([B,'--folder',D,*more,q],capture_output=True,text=True,timeout=60)
    return p.stderr.strip().split('\n')[0] if p.returncode else list(csv.reader(io.StringIO(p.stdout)))[1:]
if not os.path.exists(f'{D}/t/metadata/version-hint.text'): run(f"create table t as select i as id, i % 7 as g, 'row ' || i as s from range({ROWS}) v(i)")
bad=0
def check(ok,q,got):
    global bad
    if not ok: bad+=1; print(q,'\n  ',str(got)[:300])
# The form, how many rows it gives, and by how much that may be off.
FORMS=[('tablesample 10%',20000,700),('tablesample 10 percent (bernoulli)',20000,700),('tablesample system(10%)',20000,700),('tablesample reservoir(10%)',20000,0),('tablesample 5000',5000,0),
 ('tablesample reservoir(5000 rows) repeatable (3)',5000,0),('using sample 5000 rows',5000,0),('using sample 10% (bernoulli, 377)',20000,700),('using sample 0%',0,0),('using sample 100%',ROWS,0),('using sample 999999',ROWS,0)]
for f,n,off in FORMS:
    # All columns of a row come from the same row, and each tenth of the table has its share: 5 standard deviations are allowed.
    q=f"select count(*), count(distinct id), count(*) filter (g = id % 7 and s = 'row ' || id), min(p), max(p) from (select id, g, s, count(*) over (partition by id // {ROWS//10}) as p from (select * from t {f}) v) w"
    got=run(q)
    if isinstance(got,str): check(False,q,got); continue
    c=got[0]; share=n/10; wide=5*share**.5+1 if 0<n<ROWS else 0
    check(abs(int(c[0])-n)<=off and c[0]==c[1]==c[2] and (n==0 or share-wide<=int(c[3]) and int(c[4])<=share+wide),q,got)
# USING SAMPLE comes after joins and before WHERE; TABLESAMPLE is of its table alone.
for q,lo,hi in [("select count(*) from t a join t b using (id) using sample 100",100,100),("select count(*) from t where g = 0 using sample 7000",850,1150),("select count(*) from t a tablesample 100 join t b on b.id = a.id",100,100),("select count(*) from (select * from t where g = 0) tablesample 50",50,50),
 ("select count(*) from t tablesample 1% using sample 30",30,30),("with v as (select * from t tablesample 10%) select count(*) from v a join v b using (id) join v c using (id)",19300,20700)]:
    got=run(q); check(not isinstance(got,str) and lo<=int(got[0][0])<=hi,q,got)
# With one worker a seed gives the same rows again. Without one they differ.
for f,same in [('tablesample reservoir(20 rows) repeatable (5)',True),('tablesample 0.01% (bernoulli, 5)',True),('tablesample 20',False),('tablesample bernoulli(0.01%)',False)]:
    q=f'select id from t {f} order by id'; a,b=(run(q,'--workers','1') for _ in range(2)); check(not isinstance(a,str) and (a==b)==same,q,(a,b))
for q in ['select * from t tablesample bernoulli(5 rows)','select * from t tablesample 101%','select * from t tablesample cluster(10%)','select * from t tablesample -1','select * from t using sample 5 where g = 1']: check(isinstance(run(q),str),q,'should be refused')
print('samples',len(FORMS)+15,'bad',bad); sys.exit(bad>0)
