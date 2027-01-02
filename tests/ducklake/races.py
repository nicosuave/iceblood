"""One statement of iceblood that is overtaken by another writer: what it read isn't true any more when it commits.

    python3 tests/ducklake/races.py ICEBLOOD [--postgres 'host=.. port=.. user=.. dbname=..' | --mysql 'host=.. port=.. user=.. password=..'] [NAME..]

Each statement also reads a file over HTTP, which isn't sent before the other writer has committed. By then iceblood has loaded the table, so
the order is the same each time. The other writer is DuckDB's extension, with its deletes and rows inside the catalog or in files, or iceblood for
MySQL, which DuckDB's extension can't use. The catalog is a file of SQLite unless a server is given. With NAMEs only those cases run.
"""
import http.server, os, pathlib, re, shutil, subprocess, sys, tempfile, threading, traceback
import duckdb

ARGS = sys.argv[2:]
BIN = os.path.abspath(sys.argv[1])
T = tempfile.mkdtemp(prefix='iceblood-lake-races-')
SPACE = f'lake_races_{os.urandom(4).hex()}'


def given(name):
    if name not in ARGS: return ''
    i = ARGS.index(name); value = ARGS[i + 1]; del ARGS[i:i + 2]
    return value


def by_server(kind, at, q):
    c = duckdb.connect(); c.execute(f"load {kind}; attach '{at}' as s (type {kind})"); c.execute(f"call {kind}_execute('s', $q${q}$q$)"); c.close()


POSTGRES, MYSQL = given('--postgres'), given('--mysql')
OPT = f"DATA_PATH '{T}/data/'" + (f", META_SCHEMA '{SPACE}'" if POSTGRES or MYSQL else '')
if POSTGRES: AT = 'postgres:' + POSTGRES; by_server('postgres', POSTGRES, f'create schema {SPACE}')
elif MYSQL: AT = f'mysql:{MYSQL} db={SPACE}'; by_server('mysql', MYSQL, f'create database {SPACE}')
else: AT = f'sqlite:{T}/c.sqlite'
ATTACH = f"attach 'ducklake:{AT}' as lake ({OPT})"


class Gate(http.server.ThreadingHTTPServer):
    """Has a file with the numbers 1 to 3, and sends it only while it's open."""
    daemon_threads = True

    def __init__(self):
        self.reached, self.free = threading.Event(), threading.Event()
        self.ahead = 0  # how many requests it lets through before
        gate = self

        class Handler(http.server.SimpleHTTPRequestHandler):
            protocol_version = 'HTTP/1.1'

            def log_message(self, *_): pass

            def do_GET(self, body=b'k\n1\n2\n3\n'):
                if gate.ahead: gate.ahead -= 1
                else: gate.reached.set(); gate.free.wait(60)
                part = re.fullmatch(r'bytes=(\d*)-(\d*)', self.headers.get('Range') or '')
                whole = len(body)
                if part:
                    a, b = part.groups()
                    a, b = (int(a), min(int(b or whole - 1), whole - 1)) if a else (max(whole - int(b), 0), whole - 1)
                    self.send_response(206); self.send_header('Content-Range', f'bytes {a}-{b}/{whole}'); body = body[a:b + 1]
                else: self.send_response(200)
                self.send_header('Content-Length', str(len(body))); self.send_header('ETag', '"1"'); self.end_headers()
                if self.command == 'GET': self.wfile.write(body)

            do_HEAD = do_GET

        super().__init__(('127.0.0.1', 0), Handler)
        threading.Thread(target=self.serve_forever, daemon=True).start()
        self.keys = f"read_csv('http://127.0.0.1:{self.server_address[1]}/keys.csv')"


GATE = Gate()


def start(q): return subprocess.Popen([BIN, '--no-init', '--mode', 'csv', f'{ATTACH}; use lake; {q}'], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def ice(q):
    p = start(q); out, err = p.communicate(timeout=120)
    assert p.returncode == 0, (q, err)
    return out.split('\n')[1:-1]


def duck(q, inline=0):
    if MYSQL: return ice(q)
    c = duckdb.connect(); c.execute(f"load ducklake; {ATTACH[:-1]}, DATA_INLINING_ROW_LIMIT {inline}); use lake")
    try: return [','.join(map(str, r)) for r in c.execute(q).fetchall()]
    finally: c.close()


def overtaken(mine, theirs, ahead=0):
    """Runs `mine`, which reads KEYS, and the function `theirs` once it has read the table. Returns what `mine` said if it failed."""
    GATE.reached.clear(); GATE.free.clear(); GATE.ahead = ahead
    p = start(mine.replace('KEYS', GATE.keys))
    try:
        assert GATE.reached.wait(60), 'the statement never asked for the file: ' + (p.communicate()[1] if p.poll() is not None else '')
        theirs()
    finally: GATE.free.set()
    err = p.communicate(timeout=120)[1]
    return err.strip() if p.returncode else ''


def is_now(t, want):
    q = f'select * from {t} order by all'
    for who, got in (('iceblood', ice(q)), ('DuckDB', duck(q))): assert got == want, f'{who} reads {got}, not {want}'


CASES = {}


def case(f): CASES[f.__name__] = f; return f


def both_ways(run):
    """The other writer keeps its change in files, and then in the catalog."""
    for inline in (0,) if MYSQL else (0, 10):
        try: run(inline)
        except AssertionError as e: raise AssertionError(f'{"rows in the catalog" if inline else "files"}: {e}') from None


@case
def merge_that_only_inserts():
    def run(inline):
        for more in ('', 'when matched then update set v = excluded.v '):
            ice("create or replace table t (k int, v varchar); insert into t values (9, 'old')")
            said = overtaken(f"merge into t using (select k, 'mine' as v from KEYS) s on t.k = s.k {more.replace('excluded', 's')}when not matched then insert values (s.k, s.v)",
                             lambda: duck("insert into t values (2, 'theirs')", inline))
            assert not said, said
            is_now('t', ['1,mine', '2,' + ('mine' if more else 'theirs'), '3,mine', '9,old'])
    both_ways(run)


@case
def changes_inside_with():
    """They are a transaction, which fails rather than run again, and leaves nothing."""
    def run(inline):
        ice("create or replace table t (k int, v varchar); create or replace table log (k int); insert into t values (1, 'old'), (2, 'old')")
        said = overtaken("with gone as (delete from t where k in (select k from KEYS) returning k) insert into log select k from gone", lambda: duck("insert into t values (3, 'theirs')", inline))
        assert 'another writer changed' in said, said
        is_now('t', ['1,old', '2,old', '3,theirs']); is_now('log', [])
    both_ways(run)


@case
def overwrite_of_an_empty_table():
    def run(inline):
        ice('create or replace table t (k int)')
        said = overtaken('insert overwrite t select k from KEYS', lambda: duck('insert into t values (7)', inline))
        assert not said, said
        is_now('t', ['1', '2', '3'])
    both_ways(run)


@case
def update_of_a_row_that_is_deleted():
    def run(inline):
        for mine, want in (("update t set v = 'mine' where k in (select k from KEYS)", ['1,mine', '3,mine', '4,old']),
                           ("merge into t using KEYS s on t.k = s.k when matched then update set v = 'mine'", ['1,mine', '3,mine', '4,old']),
                           ('delete from t where k in (select k from KEYS where k < 3)', ['3,old', '4,old'])):
            ice("create or replace table t (k int, v varchar); insert into t values (1, 'old'), (2, 'old'), (3, 'old'), (4, 'old')")
            said = overtaken(mine, lambda: duck('delete from t where k = 2', inline))
            assert not said, said
            is_now('t', want)
    both_ways(run)


@case
def merge_beside_a_delete():
    """The deleted row's key is free again, so MERGE has to insert it."""
    def run(inline):
        ice("create or replace table t (k int, v varchar); insert into t values (2, 'old'), (4, 'old')")
        said = overtaken("merge into t using KEYS s on t.k = s.k when matched then do nothing when not matched then insert values (s.k, 'mine')", lambda: duck('delete from t where k = 2', inline))
        assert not said, said
        is_now('t', ['1,mine', '2,mine', '3,mine', '4,old'])
    both_ways(run)


@case
def insert_of_rows_that_are_deleted():
    """A statement that copies rows of the table runs again once one of them is deleted. It asks for the columns of KEYS before it opens the table."""
    def run(inline):
        ice("create or replace table t (k int, v varchar); insert into t values (1, 'old'), (2, 'old'), (4, 'old')")
        said = overtaken("insert into t select k + 100, 'mine' from t where k in (select k from KEYS)", lambda: duck('delete from t where k = 2', inline), ahead=1)
        assert not said, said
        is_now('t', ['1,old', '4,old', '101,mine'])
    both_ways(run)


@case
def deletion_vectors_of_duckdb():
    """No race: the statement has to add to the deletes that DuckDB wrote as a deletion vector, in a file that has one for each of several snapshots."""
    if MYSQL: return
    for turn in ('', 'in a transaction'):
        for mine, want in (("update t set v = 'mine' where k in (1, 5)", ['0,old', '1,mine', '4,old', '5,mine']), ('delete from t where k = 5', ['0,old', '1,old', '4,old']), ('delete from t where k >= 0', []),
                           ("merge into t using (values (2), (4)) s(k) on t.k = s.k when matched then delete when not matched then insert values (s.k, 'mine')", ['0,old', '1,old', '2,mine', '5,old'])):
            duck('drop table if exists t'); duck('create table t (k int, v varchar)'); duck("call lake.set_option('write_deletion_vectors', true, table_name => 't')")
            duck("insert into t select i, 'old' from range(6) r(i)"); duck('delete from t where k = 2'); duck('delete from t where k = 3')
            last = int(duck("select max(snapshot_id) from ducklake_snapshots('lake')")[0])
            ice(mine if turn == '' else f'begin; {mine}; delete from t where k = 4; commit'); want = [r for r in want if not turn or r[0] != '4']; is_now('t', want)
            for v, gone in ((last - 1, (2,)), (last, (2, 3))): is_now(f't at (version => {v})', [f'{k},old' for k in range(6) if k not in gone])
            # DuckDB goes on from iceblood's delete file, and iceblood from DuckDB's vector again.
            duck('delete from t where k = 0'); want = [r for r in want if r[0] != '0']; is_now('t', want)
            ice('delete from t where k = 1'); is_now('t', [r for r in want if r[0] != '1'])


if __name__ == '__main__':
    bad = 0
    for name, f in CASES.items():
        if ARGS and name not in ARGS: continue
        try: f(); print('ok ', name, flush=True)
        except Exception as e:
            bad += 1; print('BAD', name, '\n   ', str(e)[:1500] if isinstance(e, AssertionError) else traceback.format_exc(), flush=True)
    shutil.rmtree(T)
    if POSTGRES: by_server('postgres', POSTGRES, f'drop schema {SPACE} cascade')
    if MYSQL: by_server('mysql', MYSQL, f'drop database {SPACE}')
    print(f'{bad} wrong' if bad else 'all right')
    sys.exit(bool(bad))
