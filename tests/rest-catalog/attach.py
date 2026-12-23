"""attach.py BIN: several REST catalogs at once, set up by init.sql, ATTACH and USE. Starts moto as the store and two of
../writes/rest_catalog.py. Ends with an error if a statement answers something else than it should."""
import sys, os, socket, subprocess, tempfile, time
from place import TESTS
BIN = os.path.abspath(sys.argv[1]); HERE = os.path.dirname(os.path.abspath(__file__))
HOME = tempfile.mkdtemp(dir=TESTS); os.mkdir(HOME + '/.iceblood'); INIT = HOME + '/.iceblood/init.sql'
def port():
    with socket.socket() as s: s.bind(('127.0.0.1', 0)); return s.getsockname()[1]
S3, A, B, SERVE = port(), port(), port(), port()
env = {'PATH': os.environ['PATH'], 'HOME': HOME, 'AWS_EC2_METADATA_DISABLED': 'true', 'NO_PROXY': '127.0.0.1'}
procs = []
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
    same("attach '' as x (type iceberg, uri 'http://x', colour 'red')", '!1:47: the setting COLOUR isn\'t supported')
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
    # What DuckDB's documentation tells its readers to run.
    r2 = f"INSTALL iceberg; LOAD httpfs; CREATE SECRET r2_secret (TYPE iceberg, TOKEN 'x',); ATTACH '' AS r2 (TYPE iceberg, ENDPOINT 'http://127.0.0.1:{A}', SECRET r2_secret, SUPPORT_NESTED_NAMESPACES);"
    same(r2 + 'select count(*) as n from r2.sales.orders', '3')
    chain = "CREATE SECRET (TYPE s3, PROVIDER credential_chain, REGION 'us-east-2');"
    same(chain + "ATTACH '123456789012' AS glue_catalog (TYPE iceberg, URI 'glue.us-east-1.amazonaws.com/iceberg', AUTHORIZATION_TYPE 'sigv4'); ATTACH '123456789012' AS g (TYPE iceberg, ENDPOINT_TYPE 'glue'); show databases", 'prod|dev|glue_catalog|g', AWS_REGION='', AWS_DEFAULT_REGION='')
    same("CREATE SECRET (TYPE s3, KEY_ID 'a', SECRET 'b')", "!a secret for S3 can't have KEY_ID")
    same(f"ATTACH '' AS r (TYPE iceberg, URI 'http://127.0.0.1:{A}', READ_ONLY)", "!the setting READ_ONLY isn't supported")
    same('LOAD spatial', '!the extension spatial')
    # No catalog is asked anything before something in it is needed.
    open(HOME + '/dead.sql', 'w').write(f"attach '' as gone (type iceberg, uri 'http://127.0.0.1:9'); {a}; use prod.sales")
    same('select count(*) as n from orders', '3', '--init', HOME + '/dead.sql')
    open(HOME + '/bad.sql', 'w').write('use a.b;\nselect 1')
    same('select 1', '!bad.sql:1:1: no catalog is attached', '--init', HOME + '/bad.sql')
    same('select 1', "!can't read", '--init', HOME + '/none.sql')
    # The server reads the same file, and its clients can't attach anything.
    start(BIN, 'serve', '--listen', f'127.0.0.1:{SERVE}', env=env); up(SERVE)
    import urllib.request, urllib.error, pyarrow as pa
    def ask(q):
        try: return pa.ipc.open_stream(urllib.request.urlopen(f'http://127.0.0.1:{SERVE}/v1/query', q.encode()).read()).read_all().to_pylist()
        except urllib.error.HTTPError as x: return x.read().decode()
    for q, want in [('select count(*) as n from orders', "[{'n': 3}]"), ('select count(*) as n from prod.sales.orders', "[{'n': 3}]"), ("attach '' as x (type iceberg, uri 'http://x')", 'init.sql'), ('use dev', 'init.sql')]:
        n += 1; got = str(ask(q))
        if want not in got: bad += 1; print('FAIL server', q, got[:300])
finally:
    for p in procs: p.kill()
print(n, 'checks,', bad, 'wrong'); sys.exit(bool(bad))
