"""unchanged.py BIN: tables that haven't changed aren't sent again, and one that has changed is always read anew. Runs a session and
`iceblood serve` against ../writes/rest_catalog.py while other processes change its tables. Ends with an error if an answer is old, or
if a table was sent more or less often than it should have been."""
import contextlib, json, os, socket, subprocess, sys, tempfile, time, urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor
import boto3
import pyarrow as pa
from place import TESTS

HERE = os.path.dirname(os.path.abspath(__file__))
COMMITS = 40
bad = 0


def port():
    with socket.socket() as s: s.bind(('127.0.0.1', 0)); return s.getsockname()[1]


def up(p):
    for _ in range(200):
        try: socket.create_connection(('127.0.0.1', p)).close(); return
        except OSError: time.sleep(.1)
    sys.exit(f'nothing on port {p}')


def check(what, got, want):
    global bad
    if got != want: bad += 1; print(f'FAIL {what}: {got}, not {want}')


class World:
    """A catalog in one of its modes, its store and a server."""
    def __init__(w, store, binary, options=('--queries', '1'), **mode):
        w.binary = binary
        w.home = tempfile.mkdtemp(dir=TESTS); w.cat, w.serve = port(), port()
        quiet = dict(stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        w.env = {'PATH': os.environ['PATH'], 'HOME': w.home, 'AWS_EC2_METADATA_DISABLED': 'true', 'NO_PROXY': '127.0.0.1'}
        w.procs = [subprocess.Popen([sys.executable, HERE + '/../writes/rest_catalog.py', str(w.cat), store, 'lake'], env=os.environ | mode, **quiet)]
        up(w.cat)
        os.mkdir(w.home + '/.iceblood')
        open(w.home + '/.iceblood/init.sql', 'w').write(f"{w.attach()};\nUSE prod.default;\n")
        w.procs.append(subprocess.Popen([w.binary, 'serve', '--listen', f'127.0.0.1:{w.serve}', *options], env=w.env, **quiet))
        up(w.serve)

    def attach(w): return f"ATTACH '' AS prod (TYPE iceberg, URI 'http://127.0.0.1:{w.cat}')"

    def run(w, sql):
        r = subprocess.run([w.binary, sql], env=w.env, capture_output=True, text=True, timeout=60)
        if r.returncode: sys.exit(f'{sql}\n{r.stderr}')
        return r.stdout.split()

    def ask(w, sql):
        """The first value that the server answers."""
        r = urllib.request.urlopen(urllib.request.Request(f'http://127.0.0.1:{w.serve}/v1/query', sql.encode()))
        return pa.ipc.open_stream(r.read()).read_all().column(0)[0].as_py()

    def counts(w):
        return tuple(json.load(urllib.request.urlopen(f'http://127.0.0.1:{w.cat}/v1/stats')).values())

    def during(w, do):
        """How often tables were sent and found unchanged while `do` ran."""
        a = w.counts(); do(); b = w.counts()
        return b[0] - a[0], b[1] - a[1]

    def close(w):
        for p in reversed(w.procs): p.terminate(); p.wait()


def tables(w, name, reuses):
    count = 'select count(*) as n from t'
    w.run('create table t (a int); insert into t values (1), (2)')
    # In a session: once whole, then unchanged. Its own change is seen, and the table sent again after it.
    check(f'{name}: session', w.during(lambda: check('rows', w.run('; '.join([count] * 5)), ['n', '2'] * 5)), (1, 4) if reuses else (5, 0))
    check(f'{name}: own change', w.run(f'{count}; insert into t values (3); {count}; {count}'), ['n', '2', 'Count', '1', 'n', '3', 'n', '3'])
    # In a server, with every change made by another process.
    w.ask(count)
    check(f'{name}: server', w.during(lambda: [w.ask(count) for _ in range(5)]), (0, 5) if reuses else (5, 0))
    w.run('insert into t values (4)')
    # The answer that says that the table has changed is also what the query goes on with.
    check(f'{name}: loads after a change', w.during(lambda: check(f'{name}: server after a change', w.ask(count), 4)), (1, 0))
    w.run('drop table t; create table t (a varchar); insert into t values (\'new\')')
    check(f'{name}: server after a new table of the same name', w.ask('select max(a) from t'), 'new')


def race(w):
    """Another process commits all the time. A query that starts after a commit has to see it."""
    w.run('create table r (a int); create table s (a int); insert into s values (0)')
    old = []
    with ThreadPoolExecutor(1) as other:
        for i in range(1, COMMITS + 1):
            other.submit(w.run, f'insert into r values ({i})').result()
            if w.ask('select count(*) as n from r, s') != i: old.append(i)
    check('answers that miss a commit', old, [])


def earlier(w, name):
    """A server keeps earlier versions that were read, but a tag, a time or a table of the same name may stand for another one later."""
    w.run('create table e (a int); insert into e values (1)')
    first = w.ask("select max(snapshot_id) from e.snapshots")
    w.run('insert into e values (2)')
    w.run('alter table e create tag mark')
    both = f"select 10 * (select count(*) from e at (version => {first})) + (select count(*) from e at (tag => 'mark')) as n"
    now = "select count(*) as n from e at (timestamp => now()::timestamp)"
    check(f'{name}: earlier versions', [w.ask(both) for _ in range(3)] + [w.ask(now) for _ in range(2)], [12] * 3 + [2] * 2)
    # More versions than are kept, so that one falls out in a statement that also reads another.
    many = f"select 10 * (select count(*) from e at (timestamp => now()::timestamp)) + (select count(*) from e at (version => {first})) as n"
    check(f'{name}: many earlier versions', {w.ask(many) for _ in range(40)}, {21})
    w.run('insert into e values (3)')
    check(f'{name}: earlier versions after a change', [w.ask(both), w.ask(both), w.ask(now)], [12, 12, 3])
    w.run('alter table e create or replace tag mark')
    check(f'{name}: a tag that moved', [w.ask(both), w.ask(both)], [13, 13])
    w.run('drop table e; create table e (a int); insert into e values (1), (2), (3), (4)')
    try: got = w.ask(both)
    except urllib.error.HTTPError: got = 'refused'
    check(f'{name}: a snapshot of a dropped table', got, 'refused')


def ahead(w, name, expected):
    """Later statements of a session run on the metadata they have while the catalog is asked, so they open no table first."""
    out = w.home + '/profile.json'
    w.run('create table p (a int); insert into p values (1), (2)')
    r = subprocess.run([w.binary, '--profile-output', out, '; '.join(['select sum(a) from p'] * 3)], env=w.env, capture_output=True, text=True, timeout=60)
    if r.returncode: sys.exit(r.stderr)
    opens = [[s for s in json.loads(line)['spans'][0]['spans'] if s['name'] == 'open tables' and s['spans']] for line in open(out)]
    check(f'{name}: asks the catalog before it runs', [bool(o) for o in opens], [True] + [not expected] * 2)


@contextlib.contextmanager
def store():
    """The address of a store with the bucket `lake`."""
    p = port(); at = f'http://127.0.0.1:{p}'
    os.makedirs(TESTS, exist_ok=True)
    moto = subprocess.Popen(['moto_server', '-p', str(p)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        up(p)
        boto3.client('s3', endpoint_url=at, aws_access_key_id='test', aws_secret_access_key='test', region_name='us-east-1').create_bucket(Bucket='lake')
        yield at
    finally: moto.kill(); moto.wait()


def main():
    with store() as at:
        for name, mode, reuses in (('tags', {}, True), ('weak tags', {'ETAG': 'weak'}, True), ('tags without quotes', {'ETAG': 'bare'}, True), ('no tags', {'ETAG': 'none'}, False),
                                   ('keys for an hour', {'KEYS': '3600'}, True), ('keys for a minute', {'KEYS': '60'}, False),
                                   ('keys that may run out', {'KEYS': 'silent'}, False)):
            w = World(at, os.path.abspath(sys.argv[1]), **mode)
            try:
                tables(w, name, reuses)
                if name in ('tags', 'no tags', 'keys for an hour'): race(w)
                earlier(w, name)
                ahead(w, name, name not in ('keys for a minute', 'keys that may run out'))
            finally: w.close()
    print('wrong:', bad); sys.exit(bad > 0)


if __name__ == '__main__': main()
