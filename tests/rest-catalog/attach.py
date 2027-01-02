"""attach.py BIN: several REST catalogs at once, set up by init.sql, ATTACH and USE. Starts moto as the store and two of
../writes/rest_catalog.py. Ends with an error if a statement answers something else than it should."""
import json, sys, os, socket, subprocess, tempfile, time, urllib.request
from place import TESTS
BIN = os.path.abspath(sys.argv[1]); HERE = os.path.dirname(os.path.abspath(__file__))
HOME = tempfile.mkdtemp(dir=TESTS); os.mkdir(HOME + '/.iceblood'); INIT = HOME + '/.iceblood/init.sql'
def port():
    with socket.socket() as s: s.bind(('127.0.0.1', 0)); return s.getsockname()[1]
S3, A, B, FLAT, CAPS, SERVE = port(), port(), port(), port(), port(), port()
env = {'PATH': os.environ['PATH'], 'HOME': HOME, 'AWS_EC2_METADATA_DISABLED': 'true', 'NO_PROXY': '127.0.0.1'}
procs = []
def nested(): return json.load(urllib.request.urlopen(f'http://127.0.0.1:{FLAT}/v1/stats'))['nested']
def start(*a, **k):
    p = subprocess.Popen(a, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **k); procs.append(p); return p
def up(p):
    for _ in range(200):
        try: socket.create_connection(('127.0.0.1', p)).close(); return
        except OSError: time.sleep(.1)
    sys.exit(f'nothing on port {p}')
bad = n = 0
def run(sql, *opts, **more):
    r = subprocess.run([BIN, *opts, sql], env=env | more, capture_output=True, text=True, timeout=60)
    return r.stdout.replace('\n', '|').strip('|'), r.stderr
def same(sql, want, *opts, **more):
    """`want` is the rows after the names, or what the error has in it if it starts with `!`."""
    global bad, n; n += 1
    out, err = run(sql, *opts, **more)
    ok = want[1:] in err if want.startswith('!') else out.split('|', 1)[-1] == want if out else want == ''
    if not ok: bad += 1; print('FAIL', sql, '\n  want', want, '\n  got ', out, err[:300])
try:
    start('moto_server', '-p', str(S3)); up(S3)
    import boto3
    boto3.client('s3', endpoint_url=f'http://127.0.0.1:{S3}', aws_access_key_id='test', aws_secret_access_key='test', region_name='us-east-1').create_bucket(Bucket='lake')
    boto3.client('s3', endpoint_url=f'http://127.0.0.1:{S3}', aws_access_key_id='test', aws_secret_access_key='test', region_name='us-east-1').create_bucket(Bucket='other')
    start(sys.executable, HERE + '/../writes/rest_catalog.py', str(A), f'http://127.0.0.1:{S3}', 'lake')
    start(sys.executable, HERE + '/../writes/rest_catalog.py', str(B), f'http://127.0.0.1:{S3}', 'other'); up(A); up(B)
    start(sys.executable, HERE + '/../writes/rest_catalog.py', str(FLAT), f'http://127.0.0.1:{S3}', 'other', env=os.environ | {'FLAT': '1'}); up(FLAT)
    start(sys.executable, HERE + '/../writes/rest_catalog.py', str(CAPS), f'http://127.0.0.1:{S3}', 'other', env=os.environ | {'NO_VIEWS': '1'}); up(CAPS)
    a, b = f"ATTACH '' AS prod (TYPE iceberg, URI 'http://127.0.0.1:{A}')", f"ATTACH '' AS dev (TYPE iceberg, ENDPOINT 'http://127.0.0.1:{B}', DEFAULT_SCHEMA 'work')"
    # Without anything set up.
    same('select 1 as x', '1')
    same('select * from sales.orders', '!no catalog is attached')
    same('create table t (a int)', '!no catalog is attached')
    same('show tables', '!no catalog is attached')
    # In one go, without a file. The first catalog attached is the current one.
    same(f"{a}; create schema sales; create table sales.orders (id int, item text); insert into sales.orders values (1, 'a;b'), (2, 'c'); select count(*) as n from sales.orders", 'Success|Count|2|n|2')
    # The file.
    open(INIT, 'w').write(f"-- both of them\n{a};\n{b};\nUSE prod.sales;\n")
    same('select item from orders order by id', 'a;b|c')
    same('select item from sales.orders where id = 2', 'c')
    same('select o.item from prod.sales.orders o where id = 2', 'c')
    same('create schema dev.work; create table dev.work.items (id int, price int); insert into dev.work.items values (1, 10), (3, 30)', 'Success|Count|2')
    same('select o.item, i.price from orders o join dev.work.items i using (id)', 'a;b,10')
    same('select orders.item, items.price from orders, dev.work.items where orders.id = items.id', 'a;b,10')
    same('insert into dev.work.items select id + 10, 7 from orders', '2')
    same('use dev; select sum(price) as s from items', '54')
    same('update dev.work.items set price = 0 where id in (select id + 10 from orders)', '2')
    same('delete from dev.work.items where price = 0', '2')
    same('show databases', 'prod|dev')
    same('show tables', 'orders'); same('show tables from dev.work', 'items')
    same('show schemas from dev', 'dev,default,false|dev,work,false')
    same('show schemas', 'prod,default,false|prod,sales,true')
    same('describe dev.work.items', 'id,INTEGER,YES,NULL,NULL,NULL|price,INTEGER,YES,NULL,NULL,NULL')
    # Tab in the shell.
    if os.name == 'posix':
        sys.path.insert(0, HERE + '/../shell')
        from terminal import Terminal
        t = Terminal(BIN, home=HOME, env=env); t.prompt()
        for typed, want in [('from or', 'from orders'), ('from prod.sa', 'from prod.sales.'), ('from dev.work.i', 'from dev.work.items'), ('select i.p from dev.work.items i' + '\x1b[D' * 22, 'select i.price'), ('from dev', 'from dev.')]:
            t.send(typed + '\t', .3); n += 1
            got = t.lines()[t.screen.cursor.y][:t.screen.cursor.x]
            if got != 'prod.sales> ' + want: bad += 1; print('FAIL Tab after', typed, '\n', t.text())
            t.send('\x05\x15')
        t.send('\x04'); t.end()
    # A view reads its own catalog, whichever is the current one.
    same('use dev; create view v as select id, price from items; create view w as select v.id from work.v join work.items using (id)', 'Success')
    same('select * from dev.work.v order by id', '1,10|3,30')
    same('select count(*) as n from dev.work.w', '2')
    same('create view dev.work.x as select * from orders', "!isn't the current catalog")
    same('alter table dev.work.items rename to things; select count(*) as n from dev.work.things', 'n|2')
    same('drop view dev.work.v; drop view dev.work.w; drop schema dev.work', "!1:45: schema dev.work isn't empty")
    same('drop schema dev.work cascade; show schemas from dev', 'database_name,schema_name,current|dev,default,false')
    # DuckDB reserves `default`, but it is the usual name of a catalog's first namespace.
    same('create table default.first (id int); insert into default.first values (7); select id from default.first; drop table default.first', 'Count|1|id|7|Success')
    same('use dev.default; drop schema if exists default; create schema default', 'Success')
    # Mistakes.
    same('select * from dev.work.items', '!there is no table dev.work.items')
    same('detach prod', '!current catalog'); same('detach dev; show databases', 'prod'); same('detach nobody', '!no catalog called nobody')
    same("attach '' as prod (type iceberg, uri 'http://x')", '!already')
    same("attach '' as x (type iceberg, uri 'http://x', colour 'red')", "!1:47: this setting isn't supported")
    same("attach '' as x (type iceberg)", "!give the catalog's address")
    same("attach '' as x (type iceberg, uri 'http://x', token getenv('NOT_SET'))", "!NOT_SET isn't set")
    # A folder of tables beside catalogs.
    d = tempfile.mkdtemp(dir=TESTS)
    same('create table mine as select 5 as id; select id from mine', '1|id|5', '--folder', d)
    same("insert into prod.sales.orders select id, 'moved' from mine; select item from prod.sales.orders where id = 5", '1|item|moved', '--folder', d)
    # Variables beat the file, and an option beats both.
    e = {'ICEBERG_CATALOG_URI': f'http://127.0.0.1:{B}'}
    same('select count(*) as n from prod.sales.orders; show schemas', '3|database_name,schema_name,current|iceberg,default,true', **e)
    same('show databases', 'iceberg', '--no-init', **e)
    # A catalog with one level of namespaces, which refuses to be asked for those in another. It is asked once in a session.
    flat = f"ATTACH '' AS flat (TYPE iceberg, URI 'http://127.0.0.1:{FLAT}'); USE flat; "
    same(flat + 'create schema f; create schema g; create table f.t (id int, item text); create view g.v as select 1 as a', 'Success|Success|Success', '--no-init')
    for q, want in [('select schema_name, table_name, column_name from duckdb_columns() order by all', 'f,t,id|f,t,item|g,v,a'), ('select schema_name, table_name from duckdb_tables()', 'f,t'),
        ('select table_name, column_name, data_type from information_schema.columns order by all', 't,id,INTEGER|t,item,VARCHAR|v,a,INTEGER'), ('select table_schema, table_name from information_schema.tables order by all', 'f,t|g,v'), ('show schemas', 'flat,default,true|flat,f,false|flat,g,false')]:
        before = nested(); same(flat + q, want, '--no-init'); same(flat + 'select 1 as x', '1', '--no-init'); n += 1
        if nested() - before > 1: bad += 1; print('FAIL asked for nested namespaces', nested() - before, 'times:', q)
    same(flat + 'drop schema f cascade; show schemas', 'database_name,schema_name,current|flat,default,true|flat,g,false', '--no-init')
    # Names in capitals, in a catalog that isn't the current one and refuses to list views, as Snowflake Horizon does.
    caps = f"ATTACH '' AS caps (TYPE iceberg, URI 'http://127.0.0.1:{CAPS}'); "
    same(caps + 'use caps; create schema "UP"; create table "UP"."T" (id int); insert into "UP"."T" values (1)', 'Success|Count|1', '--no-init')
    same(caps + 'select id from caps.up.t', '1'); same(caps + 'select id from caps."UP"."T"', '1'); same(caps + 'show tables from caps."UP"', 'T')
    same(caps + 'select id from caps.up.none', '!there is no table caps.up.none')
    # What DuckDB's documentation tells its readers to run.
    r2 = f"INSTALL iceberg; LOAD httpfs; CREATE SECRET r2_secret (TYPE iceberg, TOKEN 'x',); ATTACH '' AS r2 (TYPE iceberg, ENDPOINT 'http://127.0.0.1:{A}', SECRET r2_secret, SUPPORT_NESTED_NAMESPACES);"
    same(r2 + 'select count(*) as n from r2.sales.orders', '3')
    chain = "CREATE SECRET (TYPE s3, PROVIDER credential_chain, REGION 'us-east-2');"
    same(chain + "ATTACH '123456789012' AS glue_catalog (TYPE iceberg, URI 'glue.us-east-1.amazonaws.com/iceberg', AUTHORIZATION_TYPE 'sigv4'); ATTACH '123456789012' AS g (TYPE iceberg, ENDPOINT_TYPE 'glue'); show databases", 'prod|dev|glue_catalog|g', AWS_REGION='', AWS_DEFAULT_REGION='')
    # A catalog that is for reading only: every statement that changes something is refused, before it does anything.
    ro = f"ATTACH '' AS r (TYPE iceberg, URI 'http://127.0.0.1:{A}', READ_ONLY); "
    same(ro + 'select count(*) as n from r.sales.orders', '3')
    same(ro + 'show tables from r.sales', 'orders')
    before = run("select id, item from prod.sales.orders order by id; select snapshot_id from prod.sales.orders.snapshots")[0]
    calls = {'rollback_to_snapshot': ', snapshot_id => 1', 'rollback_to_timestamp': ", timestamp => TIMESTAMP '2020-01-01'", 'set_current_snapshot': ', snapshot_id => 1', 'cherrypick_snapshot': ', snapshot_id => 1',
        'publish_changes': ", wap_id => 'x'", 'fast_forward': ", branch => 'main', to => 'x'", 'expire_snapshots': '', 'remove_orphan_files': '', 'rewrite_data_files': '', 'rewrite_position_delete_files': '',
        'convert_equality_deletes': '', 'rewrite_manifests': '', 'compute_table_stats': '', 'compute_partition_stats': '', 'add_files': ", source_table => '`parquet`.`/tmp/none`'", 'register_table': ", metadata_file => 's3://lake/x.json'",
        'repair_table': '', 'rewrite_table_path': ", source_prefix => 'a', target_prefix => 'b'"}
    refused = ['create table T2 (a int)', 'create or replace table T as select 1 as a', 'create table if not exists T2 as select 1 as a', 'create schema r.more', 'drop schema r.sales cascade', 'drop schema if exists r.sales',
        'create view r.sales.v as select 1 as a', 'drop view r.sales.v', 'alter view r.sales.v rename to w', 'drop table T', 'drop table if exists T', 'alter table T rename to other', 'alter table T add column x int', 'alter table T drop column item',
        "alter table T set ('a' = 'b')", 'alter table T create branch b', 'alter table T create tag x', 'alter table T drop branch b', 'alter table T write ordered by id', 'insert into T values (9, \'x\')', 'insert into T select * from T returning id',
        'insert into T.branch_main values (9, \'x\')', 'with q as (select 1 as i) insert into T select i, \'x\' from q', 'delete from T', 'delete from T where id = 1', 'update T set item = \'x\'', 'truncate table T',
        'merge into T using (select 1 as id) s on T.id = s.id when matched then delete', 'create index i on T using fts (item)', 'drop index i on T', 'reindex T', "copy T from 's3://lake/none.parquet'"]
    for s in refused: same(ro + s.replace('T2', 'r.sales.new').replace('T.id', 'orders.id').replace('T', 'r.sales.orders'), '!the catalog r is attached READ_ONLY')
    for c, more in calls.items(): same(ro + f"call system.{c}(table => 'r.sales.orders'{more})", '!the catalog r is attached READ_ONLY')
    same(ro + "use r.sales; insert into orders values (9, 'x')", '!the catalog r is attached READ_ONLY'); same(ro + "use r.sales; call system.expire_snapshots('orders')", '!the catalog r is attached READ_ONLY')
    n += 1
    if before.count("|") < 5 or before != run("select id, item from prod.sales.orders order by id; select snapshot_id from prod.sales.orders.snapshots")[0]: bad += 1; print('FAIL a READ_ONLY catalog changed')
    for c in ["ancestors_of(table => 'r.sales.orders')", "maintenance_report(table => 'r.sales.orders')", "remove_orphan_files(table => 'r.sales.orders', dry_run => true)", "repair_table(table => 'r.sales.orders', dry_run => true)"]:
        n += 1; out, err = run(ro + 'call system.' + c)
        if 'time_us' not in err or 'READ_ONLY' in err: bad += 1; print('FAIL', c, err[:300])
    # Its rows can go elsewhere, and it can be attached for writing again.
    same(ro + "create table prod.sales.copied as select * from r.sales.orders; select count(*) as n from prod.sales.copied; drop table prod.sales.copied", '3|n|3|Success')
    same(ro.replace('READ_ONLY', 'READ_ONLY false') + 'create schema r.more; drop schema r.more', 'Success'); same(ro.replace('READ_ONLY', 'READ_WRITE') + 'create schema r.more; drop schema r.more', 'Success')
    same('LOAD spatial', '!the extension spatial')
    # No catalog is asked anything before something in it is needed.
    open(HOME + '/dead.sql', 'w').write(f"attach '' as gone (type iceberg, uri 'http://127.0.0.1:9'); {a}; use prod.sales")
    same('select count(*) as n from orders', '3', '--init', HOME + '/dead.sql')
    open(HOME + '/bad.sql', 'w').write('use a.b;\nselect 1')
    same('select 1', '!bad.sql:1:1: no catalog is attached', '--init', HOME + '/bad.sql')
    same('select 1', "!can't read", '--init', HOME + '/none.sql')
    # The server reads the same file, and its clients can't attach anything.
    open(INIT, 'a').write(ro)
    start(BIN, 'serve', '--allow-writes', '--listen', f'127.0.0.1:{SERVE}', env=env); up(SERVE)
    import urllib.request, urllib.error, pyarrow as pa
    def ask(q):
        try: return pa.ipc.open_stream(urllib.request.urlopen(f'http://127.0.0.1:{SERVE}/v1/query', q.encode()).read()).read_all().to_pylist()
        except urllib.error.HTTPError as x: return x.read().decode()
    for q, want in [('select count(*) as n from orders', "[{'n': 3}]"), ('select count(*) as n from prod.sales.orders', "[{'n': 3}]"), ("attach '' as x (type iceberg, uri 'http://x')", 'init.sql'), ('use dev', 'init.sql'),
        ("create secret (type s3, key_id 'k', secret 'tok-en/123')", 'init.sql'), ("insert into r.sales.orders values (9, 'x')", 'the catalog r is attached READ_ONLY')]:
        n += 1; got = str(ask(q))
        if want not in got or 'tok-en/123' in got: bad += 1; print('FAIL server', q, got[:300])
finally:
    for p in procs: p.kill()
print(n, 'checks,', bad, 'wrong'); sys.exit(bool(bad))
