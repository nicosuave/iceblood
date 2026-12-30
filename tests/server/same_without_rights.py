"""What a caller without rights learns of tables under access rules: python3 same_without_rights.py ICEBLOOD [SEED SHARE [ONLY]]

One server has tables, sequences, indexes, triggers and comments that the caller has no right on, another lacks them. Both
have to give the caller the same rows, schemas and errors, which name no such table that the statement doesn't, for about 2,200 reads, changes and listings over HTTP, /v1/schema,
PostgreSQL's protocol and Flight SQL, the listings of HTTP, ADBC and MCP. A second server like the first tells what differs by itself. SHARE is
the percentage of statements to run, chosen by SEED; ONLY keeps those that contain a text. Needs pyarrow, psycopg2 and
adbc-driver-flightsql."""
import sys,os,json,shutil,subprocess,tempfile,time,socket,re,http.client,random
import pyarrow as pa, pyarrow.flight as fl, psycopg2, itertools
B=os.path.abspath(sys.argv[1]); D=tempfile.mkdtemp(prefix='nonint-'); SEED,SHARE=int((sys.argv+['0']*2)[2]),int((sys.argv[3:]+['100'])[0]); ONLY=sys.argv[4] if len(sys.argv)>4 else ''
def port():
    with socket.socket() as s: s.bind(('127.0.0.1',0)); return s.getsockname()[1]
KEY='ak_alice_access_key_0001'
pw=json.loads(subprocess.run([B,'auth','hash-password'],input='alice-pass-123\n',capture_output=True,text=True,check=True).stdout)
sc=['query:execute','query:mutate','transaction:manage']
cfg={'api_keys':{KEY:{'subject':'alice','groups':['eng'],'scopes':sc}},'users':{'alice':{**pw,'groups':['eng'],'scopes':sc}},'access':[
 {'subject':'alice','tables':['iceberg.main.a','iceberg.main.v_a','iceberg.main.mine','iceberg.main.mine2','iceberg.main.trg'],'rights':['select','insert','change','own']},
 {'subject':'alice','tables':['iceberg.main.v_secret','iceberg.main.v_join','iceberg.main.v_hid','iceberg.sales.*'],'rights':['select']},{'subject':'alice','tables':['iceberg.main.ins'],'rights':['insert']}]}
open(D+'/auth.json','w').write(json.dumps(cfg))
SEEN="""create table a (id bigint, val varchar); insert into a values (1,'a1'),(2,'a2'); create index idx_a on a(id); create table trg (id bigint, val varchar); insert into trg values (1,'t');
 create table ins (id bigint, body varchar); insert into ins values (7,'secretbody'); create schema sales; create table sales.orders (id bigint, amt bigint); insert into sales.orders values (10,100); create schema hr; create view v_a as select id,val from a;"""
HID="""create table hr.payroll (id bigint primary key, salary bigint not null check (salary > 5), who varchar default 'nn', x2 bigint generated always as (salary * 2)); insert into hr.payroll (id,salary,who) values (1,90000,'zoe'),(2,120000,'yan');
 insert into hr.payroll (id,salary,who) values (3,150000,'xia'); create index idx_pay on hr.payroll (id); comment on table hr.payroll is 'topsecret'; comment on column hr.payroll.salary is 'topsecretcol'; create table hid (id bigint, k varchar); insert into hid values (5,'hh');
 create sequence hr.seq start 471108151; create sequence hidseq start 471208152; create view hr.v_pay as select salary from hr.payroll; create trigger trg_h after insert on hr.payroll for each statement insert into hid values (9,'x'); alter table hr.payroll create branch dev; alter table hr.payroll create tag old;"""
VIEWS="create view v_secret as select id,salary from hr.payroll; create view v_join as select a.id,p.salary from a join hr.payroll p on a.id=p.id; create view v_hid as select * from hid;"
class World:
    def __init__(s,n,hidden):
        s.f=f'{D}/{n}'; os.mkdir(s.f); q=SEEN+HID+VIEWS+(''if hidden else " drop trigger trg_h on hr.payroll; drop index idx_pay on hr.payroll; drop view hr.v_pay; drop table hr.payroll; drop table hid; drop sequence hr.seq; drop sequence hidseq;")
        for st in [x.strip() for x in q.split(';') if x.strip()]:
            r=subprocess.run([B,'--no-init','--folder',s.f,st],capture_output=True,text=True)
            if r.returncode: print('SETUP',n,st[:100],r.stderr[:300])
        s.h,s.p,s.fp=port(),port(),port(); s.log=open(f'{D}/{n}.log','w')
        s.srv=subprocess.Popen([B,'serve','--no-init','--allow-writes','--allow-paths','--folder',s.f,'--auth-config',D+'/auth.json','--listen',f'127.0.0.1:{s.h}','--pg-listen',f'127.0.0.1:{s.p}','--flight-listen',f'127.0.0.1:{s.fp}'],env={**os.environ,'ICEBLOOD_TOKEN':'root'},stdout=s.log,stderr=s.log)
        for _ in range(200):
            try: [socket.create_connection(('127.0.0.1',x),1).close() for x in (s.h,s.p,s.fp)]; break
            except OSError: time.sleep(.05)
        s.fl=fl.FlightClient(f'grpc://127.0.0.1:{s.fp}'); s.o=fl.FlightCallOptions(headers=[(b'authorization',b'Bearer '+KEY.encode())]); s.sess()
    def sess(s): s.pg=psycopg2.connect(host='127.0.0.1',port=s.p,user='alice',password='alice-pass-123',dbname='iceberg'); s.pg.autocommit=True
    def http(s,m,path,body=b'',tok=KEY,**h):
        c=http.client.HTTPConnection('127.0.0.1',s.h,timeout=60); c.request(m,path,body,{'Authorization':'Bearer '+tok,**h}); r=c.getresponse(); b=r.read(); c.close()
        if r.status==200 and path in('/v1/query','/v1/schema') and b[:1]!=b'{': t=pa.ipc.open_stream(b).read_all(); return 200,str(t.schema),str(t.to_pylist())
        return r.status,b.decode(errors='replace')
    def pgq(s,q):
        try:
            if s.pg.closed: s.sess()
            with s.pg.cursor() as c: c.execute(q); return ([(d.name,d.type_code) for d in c.description],c.fetchall()) if c.description else c.statusmessage
        except Exception as e: return type(e).__name__,getattr(e,'pgcode',''),str(e)
    def flq(s,q):
        try: i=s.fl.get_flight_info(fl.FlightDescriptor.for_command(q.encode()),s.o); t=s.fl.do_get(i.endpoints[0].ticket,s.o).read_all(); return str(i.schema),str(t.to_pylist())
        except Exception as e: return type(e).__name__,re.sub(r'gRPC client debug context.*|Client context.*','',str(e),flags=re.S)
    def mcp(s,tool,args): return s.http('POST','/mcp',json.dumps({'jsonrpc':'2.0','id':1,'method':'tools/call','params':{'name':tool,'arguments':args}}).encode(),**{'Content-Type':'application/json','Accept':'application/json'})
def mask(x): return re.sub(r'\d{4}-\d\d-\d\d[T ][\d:.+]*|[0-9a-f]{8}-[0-9a-f-]{27}|\b\d{12,}\b|datetime\.[a-z]*\([^)]*\)|time_us=\d+|\b\d+(\.\d+)? ?(ms|µs|us|s)\b|/tmp/nonint-\w+/\w+','#',str(x))
X=['hr.payroll','iceberg.hr.payroll','HR.PayRoll','"hr"."payroll"','hid','main.hid','hr.v_pay','hr.seq','hidseq','v_secret','v_join','v_hid']
READ=['select * from {x}','select count(*) from {x}','select nosuch from {x}','select {x}.salary from a','select * from a join {x} using(id)','select * from a where id in (select id from {x})','select (select max(id) from {x})','with {l} as (select 1 z) select * from {x}',
 'select * from {x} at (version => 1)',"select * from {x} at (timestamp => now())","select * from {x} for version as of 'dev'",'select * from {x}.snapshots','select * from {x}.files','select * from {x}.history','select * from {x}.refs','select * from {x}.partitions','select * from {x}.manifests',
 "select * from table_changes('{x}')","select * from iceberg_snapshots('{x}')","select * from iceberg_scan('{x}')","select * from query('select * from {x}')","select * from query_table('{x}')","select * from query_table(['a','{x}'])",'describe {x}','summarize {x}','explain select * from {x}','explain analyze select * from {x}','show indexes from {x}',
 "select * from pragma_table_info('{x}')",'pragma table_info({x})',"pragma show('{x}')",'show {x}','show create table {x}','from {x} select 1','table {x}','pivot {x} on id using count(*)','unpivot {x} on id into name n value v','select * from a, lateral (select * from {x} y where y.id=a.id)',"select '{x}'::regclass","select to_regclass('{x}')","select pg_total_relation_size('{x}')","select pg_relation_size('{x}')","select has_table_privilege('{x}','select')","select nextval('{x}')","select currval('{x}')","select setval('{x}', 5)","select * from {x}","select last_value from {x}","select pg_get_serial_sequence('{x}','id')","select pg_get_viewdef('{x}'::regclass)","select obj_description('{x}'::regclass)","select col_description('{x}'::regclass,2)",'select * from {x} tablesample 1 rows','select * from a union all select id, null from {x}','values ((select count(*) from {x}))',"select * from {x} where 1/0=1",'select columns(*) from {x}','select struct_pack(a:={x}) from a','select exists(from {x})','select * from a semi join {x} using(id)','select * from {x} limit 0','select * from search({x}, \'x\')']
WRITE=['insert into {x} values (99,1)','insert into {x} default values','insert into {x}(nosuch) values (1)','insert into {x}(id) values (1) on conflict do nothing','insert into {x} select * from a','insert overwrite {x} select 1,2','insert into {x} values (1,1) returning *','update {x} set salary=0','update {x} set nosuch=0','update a set val=(select who from {x} limit 1)','update a set val=y.who from {x} y where y.id=a.id','delete from {x}','delete from a using {x} y where y.id=a.id','truncate {x}','merge into {x} t using a s on t.id=s.id when matched then delete','merge into a t using {x} s on t.id=s.id when matched then delete',
 'alter table {x} add column q bigint','alter table {x} drop column salary','alter table {x} rename to mine2','alter table {x} rename column salary to z','alter table {x} drop constraint nosuch',"alter table {x} set ('a'='b')",'alter table {x} drop branch dev','alter table {x} create branch b2','alter table {x} drop tag old','alter table {x} execute rollback_to_snapshot(1)','alter view {x} rename to mine2','alter sequence {x} owned by none','drop table {x}','drop table if exists {x}','drop view {x}','drop view if exists {x}','drop sequence {x}','drop sequence if exists {x}','drop table {x} cascade',
 'create table {x} (id bigint)','create table if not exists {x} (id bigint)','create or replace table {x} as select 1 a','create view {x} as select 1 a','create or replace view {x} as select 1 a','create view if not exists {x} as select 1 a','create sequence {x}','create sequence if not exists {x}','create table mine as select * from {x}','create table mine (like {x})','create table mine like {x}','create table mine (id bigint references {x}(id))','create view mine as select * from {x}','select * from mine','describe mine','drop view if exists mine','drop table if exists mine','create or replace view v_a as select id,val from a','create temp view tv as select * from {x}','select * from tv','drop view if exists tv','create temp table tt as select * from {x}','drop table if exists tt',
 'create index i2 on {x}(id)','drop index idx_pay on {x}','drop index idx_pay','drop index if exists idx_pay','drop index nosuch','reindex {x}','create trigger t2 after insert on {x} for each statement insert into a values (9,\'x\')','drop trigger trg_h on {x}','drop trigger if exists trg_h on {x}','create trigger t3 after insert on trg for each statement insert into {x} values (77,77)','insert into trg values (2,\'u\')','drop trigger if exists t3 on trg','create trigger t4 after insert on trg for each statement insert into a select id, null from {x}','insert into trg values (3,\'u\')','drop trigger if exists t4 on trg',"comment on table {x} is 'q'","comment on view {x} is 'q'","comment on sequence {x} is 'q'",'comment on column {x}.salary is \'q\'','explain update {x} set salary=0','explain delete from {x}','explain insert into {x} values (1,2)','explain analyze delete from {x}','vacuum {x}','analyze {x}','checkpoint {x}','refresh {x}','copy {x} to stdout','copy (select * from {x}) to stdout','copy {x} from stdin','alter table a rename to {l}','alter table a add constraint fk foreign key (id) references {x}(id)','prepare p1 as select * from {x}','execute p1','deallocate p1','create macro m1() as table select * from {x}','from m1()','drop macro table if exists m1','create macro m2() as (select max(id) from {x})','select m2()','drop macro if exists m2','grant select on {x} to alice','call {x}()','lock table {x}','alter table {x} set schema main','begin; delete from {x}; commit','rollback']
CAT=['duckdb_tables','duckdb_views','duckdb_columns','duckdb_schemas','duckdb_databases','duckdb_constraints','duckdb_triggers','duckdb_types','duckdb_indexes','duckdb_sequences','duckdb_dependencies','duckdb_functions','duckdb_settings','duckdb_variables','duckdb_secrets','duckdb_logs','duckdb_temporary_files','duckdb_memory','duckdb_extensions','duckdb_approx_database_count','pragma_database_list','pragma_storage_info','pragma_database_size','pragma_collations','pragma_metadata_info']
IS=['tables','columns','schemata','views','table_constraints','key_column_usage','constraint_column_usage','referential_constraints','check_constraints','sequences','triggers','routines','table_privileges','role_table_grants','character_sets','view_table_usage','column_privileges']
PGC=[l for l in 'pg_class pg_attribute pg_attrdef pg_constraint pg_index pg_indexes pg_tables pg_views pg_matviews pg_sequence pg_sequences pg_trigger pg_description pg_depend pg_namespace pg_type pg_proc pg_rewrite pg_rules pg_inherits pg_statistic_ext pg_stat_user_tables pg_stat_all_tables pg_statio_user_tables pg_stats pg_statistic pg_database pg_roles pg_settings pg_enum pg_policy pg_publication_tables pg_foreign_table pg_tablespace pg_am pg_opclass pg_locks pg_stat_activity pg_prepared_statements pg_cursors pg_shdescription pg_largeobject'.split()]
LIST=[f'select * from {c}()' for c in CAT]+[f'select * from {c}' for c in CAT]+[f'select * from information_schema.{c}' for c in IS]+[f'select * from pg_catalog.{c}' for c in PGC]+[f'select count(*) from pg_catalog.{c}' for c in PGC]+['show tables','show all tables','show tables from hr','show schemas','show databases','show views','show indexes','show sequences','pragma show_tables','pragma show_tables_expanded','pragma database_size','describe','summarize a','explain select * from a','select * from v_a','use hr','select * from payroll','describe payroll','show tables','insert into payroll values (1,1)','use main','set search_path=\'hr,main\'','select * from payroll','select * from hid','create temp table payroll as select 5 q','select * from payroll','drop table payroll','select nextval(\'seq\')','reset search_path',"set schema='hr'",'select * from payroll','show tables','use main','drop schema hr','drop schema hr cascade','drop schema if exists hr','create schema hr','create schema if not exists hr','alter schema hr rename to h2',"comment on schema hr is 'x'",'select * from payrol','select * from hr.payrol','select * from hr.payrolls','select * from hi','select * from hidd','select pyroll.id from a','insert into ins values (1,\'q\') returning *','insert into ins select id,val from a','select * from ins','update ins set body=1','select nextval(\'nosuch\')','select * from main.payroll','select oid,relname,reltuples from pg_class','select sum(estimated_size), count(*) from duckdb_tables()','select max(oid) from pg_class','select schema_name,sql from duckdb_schemas()']
def wrapped(q,r):
    e="EXCEPTION WHEN OTHERS THEN RAISE EXCEPTION 'caught %', SQLERRM; END $x$"; t="'"+q.replace("'","''")+"'"; k=r.randrange(5)
    if k==0: return 'DO $x$ BEGIN '+(q if not q.startswith('select') else 'perform'+q[6:])+'; '+e
    if k==1: return 'DO $x$ BEGIN EXECUTE '+t+'; '+e
    if k==2: return "DO $x$ DECLARE r record; o text := ''; BEGIN FOR r IN EXECUTE "+t+" LOOP o := o || '1'; END LOOP; RAISE EXCEPTION 'rows %', o; "+e
    if k==3: return 'DO $x$ DECLARE v text; BEGIN EXECUTE '+t+" INTO v; RAISE EXCEPTION 'got %', v; "+e
    return "DO $x$ BEGIN BEGIN EXECUTE "+t+"; EXCEPTION WHEN OTHERS THEN RAISE EXCEPTION 'inner: %', SQLERRM; END; "+e
def stmts():
    r=random.Random(SEED+1)
    for q in plain(): yield wrapped(q,r) if os.environ.get('DO') else q
def plain():
    r=random.Random(SEED)
    for q in LIST:
        if r.random()*100<SHARE: yield q
    for x in X:
        for q in READ+WRITE:
            if r.random()*100<SHARE: yield q.replace('{x}',x).replace('{l}',x.split('.')[-1].strip('"'))
A1,A2,N=World('a1',1),World('a2',1),World('b',0)
try:
    state=A1.http('POST','/v1/query',b"select count(*), sum(salary) from hr.payroll",tok='root'); bad=n=noise=0; ok={}; NAMES=['payroll','hid','v_pay','hidseq']; SECRETS=['90000','120000','topsecret','secretbody','471108151','471208152','idx_pay','trg_h','150000']
    for how in ('http','schema','pg','flight'):
        f={'http':lambda w,q:w.http('POST','/v1/query',q.encode()),'schema':lambda w,q:w.http('POST','/v1/schema',q.encode()),'pg':lambda w,q:w.pgq(q),'flight':lambda w,q:w.flq(q)}[how]; seen=set()
        for q in stmts():
            if ONLY and ONLY not in q: continue
            a,b=f(A1,q),f(N,q); n+=1; ma,mb=mask(a),mask(b)
            c=f(A2,q)
            for w,r in (('A',a),('B',b)):
                for z in SECRETS:
                    if z in str(r) and z not in q: print('SECRET',how,w,z,q,str(r)[:300]); bad+=1
            for z in NAMES:
                if re.search(rf'\b{z}\b',str(a)) and z not in q.lower(): print('NAME',how,z,q,str(a)[:300]); bad+=1
            if ma!=mb:
                if mask(c)!=ma: noise+=1; print('NOISE',how,q[:120]) if noise<30 else 0; continue
                bad+=1; k=(q.split(' ')[0],ma[:60])
                if k not in seen or bad<20: seen.add(k); i=next((i for i,(u,v) in enumerate(zip(ma,mb)) if u!=v),min(len(ma),len(mb))); print('DIFF',how,q,'\n   A',ma[max(0,i-150):i+200],'\n   B',mb[max(0,i-150):i+200],flush=True)
            ok[how]=ok.get(how,0)+(1 if (how in('http','schema') and a[0]==200) else 0)
    for nm,g in [('v1/tables',lambda w:w.http('GET','/v1/tables')),('v1/tables hr',lambda w:w.http('GET','/v1/tables?namespace=hr')),('v1/server',lambda w:w.http('GET','/v1/server')),('v1/namespaces',lambda w:w.http('GET','/v1/namespaces')),('listflights',lambda w:sorted(str(i.descriptor)+str(i.schema)+str(i.total_records)+str(i.total_bytes) for i in w.fl.list_flights(b'',w.o))),('listflights pay',lambda w:[str(i.descriptor) for i in w.fl.list_flights(b'pay',w.o)]),('listflights hi',lambda w:[str(i.descriptor) for i in w.fl.list_flights(b'hi',w.o)])]+[(f'mcp {t} {a}',lambda w,t=t,a=a:w.mcp(t,a)) for t,a in [('list_tables',{}),('list_tables',{'schema':'hr'}),('describe_table',{'table':'hr.payroll'}),('describe_table',{'table':'hid'}),('describe_table',{'table':'v_secret'}),('list_schemas',{}),('query',{'sql':'select * from hid'}),('explain',{'sql':'select * from v_secret'})]]+[(f'path {p}',lambda w,p=p:[str(w_i) for w_i in [w.fl.get_schema(fl.FlightDescriptor.for_path(*p),w.o).schema]]) for p in (['hr','payroll'],['hid'],['v_secret'])]:
        r=[]
        for w in (A1,N):
            try: r.append(mask(g(w)))
            except Exception as e: r.append(mask(re.sub(r'gRPC client debug context.*|Client context.*','',repr(e),flags=re.S)))
        n+=1
        if r[0]!=r[1]: bad+=1; print('DIFF',nm,'\n   A',r[0][:500],'\n   B',r[1][:500])
    import adbc_driver_flightsql.dbapi as F
    for d in ('catalogs','db_schemas','tables','columns','all'):
        r=[]
        for w in (A1,N):
            with F.connect(f'grpc://127.0.0.1:{w.fp}',db_kwargs={'adbc.flight.sql.authorization_header':'Bearer '+KEY},autocommit=True) as c: r.append(mask(c.adbc_get_objects(depth=d).read_all().to_pylist()))
        n+=1
        if r[0]!=r[1]: bad+=1; print('DIFF adbc',d,r[0][:600],r[1][:600])
    end=A1.http('POST','/v1/query',b"select count(*), sum(salary) from hr.payroll",tok='root'); print('state',state[2:],end[2:])
    for q in ("select last_value from duckdb_sequences() where sequence_name in ('seq','hidseq')","select * from hid","select count(*) from duckdb_indexes()","select count(*) from duckdb_triggers()","select trigger_name from duckdb_triggers()","select count(*) from hr.v_pay"): print(q,A1.http('POST','/v1/query',q.encode(),tok='root')[-1][:300])
    for w,nme in ((A1,'a1'),(N,'b')): print(nme,'server alive',w.srv.poll() is None)
    print(n,'statements',bad,'bad',noise,'noise',ok)
finally:
    for w in (A1,A2,N): w.srv.terminate()
    shutil.rmtree(D, ignore_errors=True)
sys.exit(1 if bad else 0)
