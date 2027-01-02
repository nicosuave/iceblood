"""Transactions over several tables of a DuckLake catalog: what others can do meanwhile, and what DuckDB reads afterwards.

    python3 tests/ducklake/transactions.py ICEBLOOD [--postgres 'host=.. port=.. user=.. dbname=..' | --mysql 'host=.. port=.. user=.. password=..']

An iceblood server holds the transactions open, and other processes, DuckDB's extension among them, write to the same catalog. The catalog is
a file of SQLite unless a server is given. DuckDB's extension can't read catalogs in MySQL, so there only iceblood is asked.
"""
import http.client, json, os, pathlib, re, shutil, socket, sqlite3, subprocess, sys, tempfile, threading, time
import duckdb

BIN = os.path.abspath(sys.argv[1])
T = tempfile.mkdtemp(prefix='iceblood-lake-transactions-')
SPACE = f'lake_transactions_{os.urandom(4).hex()}'


def given(name): return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else ''


def by_server(kind, at, q):
    c = duckdb.connect(); c.execute(f"load {kind}; attach '{at}' as s (type {kind})"); c.execute(f"call {kind}_execute('s', '{q}')"); c.close()


POSTGRES, MYSQL = given('--postgres'), given('--mysql')
FILE = not POSTGRES and not MYSQL
# DuckDB would put few rows into the catalog itself, which is tried below.
OPT = f"DATA_PATH '{T}/data/'" + ('' if FILE else f", META_SCHEMA '{SPACE}'")
if POSTGRES: AT = 'postgres:' + POSTGRES; by_server('postgres', POSTGRES, f'create schema {SPACE}')
elif MYSQL: AT = f'mysql:{MYSQL} db={SPACE}'; by_server('mysql', MYSQL, f'create database {SPACE}')
else: AT = f'sqlite:{T}/c.sqlite'
ATTACH = f"attach 'ducklake:{AT}' as lake ({OPT})"


def ice(q):
    """What a process of its own says to `q`."""
    p = subprocess.run([BIN, '--no-init', '--mode', 'csv', f'{ATTACH}; use lake; {q}'], capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, (q, p.stderr)
    return p.stdout.split()[1:]


def duck(q, inline=0):
    c = duckdb.connect(); c.execute(f"load ducklake; {ATTACH[:-1]}, DATA_INLINING_ROW_LIMIT {inline}); use lake")
    out = [','.join(map(str, r)) for r in c.execute(q).fetchall()]
    c.close()
    return out


def files(): return sorted(str(p) for p in pathlib.Path(T, 'data').rglob('*.parquet'))


class Server:
    def __init__(self, attach=ATTACH):
        pathlib.Path(T, 'init.sql').write_text(attach + ';\n')
        self.p = subprocess.Popen([BIN, 'serve', '--init', f'{T}/init.sql', '--allow-writes', '--listen', '127.0.0.1:0'], stderr=subprocess.PIPE, text=True)
        self.port = int(self.p.stderr.readline().split()[-1].rsplit(':', 1)[1])
        threading.Thread(target=self.p.stderr.read, daemon=True).start()

    def ask(self, path, body='', turn=None):
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=90)
        c.request('POST', '/v1/' + path, body.encode(), {'Accept': 'application/json', **({'Iceblood-Transaction': turn} if turn else {})})
        r = c.getresponse(); data = r.read()
        return r.status, data.decode('utf-8', 'replace')

    def begin(self, *statements):
        status, data = self.ask('transaction'); assert status == 200, data
        turn = json.loads(data)['id']
        for s in statements: self.run(s, turn)
        return turn

    def run(self, q, turn):
        status, data = self.ask('query', q, turn); assert status == 200, (q, status, data)
        return data

    def commit(self, turn):
        """Nothing, or the SQLSTATE."""
        status, data = self.ask('transaction/commit', '', turn)
        return None if status == 200 else json.loads(data)['error']['sqlstate']

    def rollback(self, turn): status, data = self.ask('transaction/rollback', '', turn); assert status == 200, data


class Cut:
    """Stands between iceblood and PostgreSQL. Once `how` is set, the client never hears of a COMMIT, which the server gets if it is 'after'."""
    def __init__(self, host, port):
        self.how, self.to = None, (host, port)
        self.s = socket.create_server(('127.0.0.1', 0)); self.port = self.s.getsockname()[1]
        threading.Thread(target=self.accept, daemon=True).start()

    def accept(self):
        while True:
            c = self.s.accept()[0]; up = socket.create_connection(self.to); cut = threading.Event()
            threading.Thread(target=self.up, args=(c, up, cut), daemon=True).start(); threading.Thread(target=self.down, args=(up, c, cut), daemon=True).start()

    def up(self, c, up, cut):
        try:
            while data := c.recv(65536):
                if self.how and re.search(rb'(?i)\bcommit\b[; ]*\0', data):
                    cut.set()
                    if self.how == 'after': up.sendall(data); time.sleep(1)
                    break
                up.sendall(data)
        except OSError: pass
        for x in (up, c):
            try: x.shutdown(socket.SHUT_RDWR)
            except OSError: pass

    def down(self, up, c, cut):
        try:
            while data := up.recv(65536):
                if not cut.is_set(): c.sendall(data)
        except OSError: pass


BOTH = 'select count(*) as n from orders union all select last_batch from imports where source_id = 7'


def same(want):
    assert ice(BOTH) == want, (ice(BOTH), want)
    if not MYSQL: assert duck(BOTH) == want, (duck(BOTH), want)


ice('create table orders (id bigint, note varchar); create table imports (source_id int, last_batch int)')
ice("insert into orders values (1, 'a'); insert into imports values (7, 41), (8, 3)")
S = Server()
try:
    change = ("insert into lake.orders select i + 2, 'n' from range(3) t(i)", 'update lake.imports set last_batch = 42 where source_id = 7')
    before = files()
    turn = S.begin(*change)
    assert len(files()) > len(before)
    same(['1', '41'])
    S.rollback(turn)
    same(['1', '41']); assert files() == before
    print('rollback: nothing is left')

    # An open transaction holds no lock: another process commits to the same tables without waiting.
    turn = S.begin(*change)
    if FILE:
        c = sqlite3.connect(f'{T}/c.sqlite', timeout=0); c.execute('begin exclusive'); c.execute('rollback'); c.close()
    at = time.monotonic(); ice("insert into orders values (100, 'other')"); took = time.monotonic() - at
    assert took < 10, took
    assert S.commit(turn) is None
    same(['5', '42'])
    print(f'idle: another process committed in {took:.2f} s, and then the transaction beside it')

    if not MYSQL:
        # One snapshot for all tables, as DuckDB makes.
        made = duck("select snapshot_id, changes::varchar from ducklake_snapshots('lake') order by 1 desc limit 2")
        assert 'tables_inserted_into=[1, 2]' in made[0] and 'tables_deleted_from=[2]' in made[0] and 'tables_inserted_into=[1]' in made[1], made
        last = int(made[0].split(',')[0])
        for v, want in ((last - 1, ['2', '41']), (last, ['5', '42'])):
            q = BOTH.replace('orders', f'orders at (version => {v})').replace('imports', f'imports at (version => {v})')
            assert duck(q) == ice(q) == want, (v, duck(q), ice(q))

        # Row ids stay unique and delete files name their data files, also those of the same transaction.
        turn = S.begin("insert into lake.orders select i + 200, 'x' from range(10) t(i)", 'delete from lake.orders where id between 201 and 203', "update lake.orders set note = 'y' where id = 204", 'delete from lake.orders where id = 1')
        assert S.commit(turn) is None
        q = 'select id, note from orders order by id'
        assert duck(q) == ice(q) and len(duck(q)) == 11, (duck(q), ice(q))
        n, ids = duck('select count(*), count(distinct rowid) from orders')[0].split(','); assert n == ids == '11', (n, ids)
        print('DuckDB reads the same rows, now and at each snapshot')

        # DuckDB's rows and deletes inside the catalog.
        duck("insert into orders values (300, 'in'), (301, 'in'), (302, 'in')", 10)
        turn = S.begin('delete from lake.orders where id = 300', "update lake.orders set note = 'z' where id = 301")
        assert S.commit(turn) is None
        q = 'select id, note from orders where id >= 300 order by id'
        assert duck(q) == ice(q) == ['301,z', '302,in'], (duck(q), ice(q))
        # DuckDB's UPDATE of a row in the catalog keeps its row id.
        for theirs in ("update orders set note = 'theirs' where id = 302", 'delete from orders where id = 302', "insert into orders values (303, 'in')", 'delete from orders where id = 205'):
            for mine in ("update lake.orders set note = 'mine' where id in (302, 206)",):
                before = files(); turn = S.begin('update lake.imports set last_batch = 77', mine)
                duck(theirs, 10); now = duck('select id, note from orders order by id'); others = files()
                assert S.commit(turn) == '40001', theirs
                assert duck('select id, note from orders order by id') == now and duck('select max(last_batch) from imports') != ['77']
                assert not set(others) - set(before) or len(files()) < len(others)
        print("rows and deletes that DuckDB keeps in the catalog are changed, and conflict")

        # DuckDB joins what others did after the transaction began with the files that it sees, before it comes to the table.
        for theirs, mine in (
            (["insert into late values (77, 'theirs')", "call ducklake_merge_adjacent_files('lake')"], "merge into lake.late using (select 77 as k) s on late.k = s.k when not matched then insert values (s.k, 'mine')"),
            (["insert into late values (77, 'theirs')", "call ducklake_merge_adjacent_files('lake')"], 'truncate lake.late'),
        ):
            duck('drop table if exists late'); duck('create table late (k int, v varchar)')
            for q in ("insert into late select i, 'old' from range(6) r(i)", "insert into late values (50, 'old')", '#delete from late where k = 1'): duck(q.lstrip('#'), 10 if q[0] == '#' else 0)
            turn = S.begin('select count(*) from lake.orders')
            for q in theirs: duck(q)
            now = duck('select * from late order by k')
            S.run(mine, turn); assert S.commit(turn) == '40001', (theirs, mine, duck('select * from late order by k'))
            assert duck('select * from late order by k') == now
        # A flushed file with deletes has those of later snapshots too. Its partial_max says so, unless the rows were still in the catalog.
        for inline, vectors, mine in (
            (0, False, "update lake.late set v = 'mine' where k = 2"),
            (10, False, "update lake.late set v = 'mine' where k = 2"),
            (10, False, 'delete from lake.late where k = 3'),
            (10, False, "merge into lake.late using (select 2 as k) s on late.k = s.k when matched then update set v = 'mine'"),
            (0, True, 'delete from lake.late where k = 3'),
            (10, True, 'delete from lake.late where k = 3'),
        ):
            duck('drop table if exists late'); duck('create table late (k int, v varchar)')
            if vectors: duck("call lake.set_option('write_deletion_vectors', true, table_name => 'late')")
            duck("insert into late select i, 'old' from range(6) r(i)", inline); duck('delete from late where k = 1', 10)
            turn = S.begin('select count(*) from lake.orders')
            for q in ('delete from late where k = 2', "call ducklake_flush_inlined_data('lake')"): duck(q, 10)
            now = duck('select * from late order by k')
            status, data = S.ask('query', mine, turn); assert status == 409 and '40001' in data, (inline, vectors, mine, status, data)
            S.rollback(turn); assert duck('select * from late order by k') == now
        print('changes that DuckDB has joined with older files conflict')

        # A row that the transaction deleted isn't back once DuckDB has moved it to another file.
        duck('drop table if exists merged'); duck('create table merged (k int)')
        for k in (1, 2): duck(f'insert into merged values ({k})')
        turn = S.begin('insert into lake.merged values (3)', 'delete from lake.merged where k = 1')
        duck("call ducklake_merge_adjacent_files('lake')")
        status, data = S.ask('query', 'insert into lake.merged select k + 10 from lake.merged', turn); assert status == 409 and '40001' in data, (status, data)
        S.rollback(turn); assert duck('select * from merged order by k') == ['1', '2']
        print('a transaction ends when rows that it deleted have moved')

    # Conflicts have the SQLSTATE of Iceberg's, and leave nothing.
    turn = S.begin(*change)
    ice('update imports set last_batch = 50 where source_id = 7')
    rows = ice(BOTH); assert S.commit(turn) == '40001'
    same(rows)
    turn = S.begin(*change); status, data = S.ask('query', 'create table lake.later (i int)', turn)
    assert status >= 400 and 'DDL on a DuckLake catalog in a transaction' in data, data
    S.rollback(turn); same(rows)
    print('conflict: 40001, and DDL is refused')

    if not MYSQL:
        # Rows that go by others of the table conflict with the deletes of those, wherever they are. DuckDB refuses every insert into a table
        # from which others deleted, also those that go by nothing.
        new = "when not matched then insert values (s.k, 'mine')"
        looks = (
            f'merge into lake.seen t using (values (5), (50)) s(k) on t.k = s.k {new}',
            f"merge into lake.seen t using (values (2), (50)) s(k) on t.k = s.k when matched then update set v = 'mine' {new}",
            "insert into lake.seen select k + 100, v from lake.seen",
            "insert into lake.seen select k + 100, v from LAKE.Main.SEEN",
            "insert into lake.seen select 70, 'mine' where (select count(*) from lake.seen) = 6",
            "with w as (from lake.seen) insert into lake.seen select k + 100, v from w",
            "insert into lake.seen select k + 100, v from lake.all_seen",
            "update lake.seen set v = (select max(k)::varchar from lake.seen) where k = 2",
            "delete from lake.seen where k < (select count(*) - 4 from lake.seen)",
        )
        beside = ("insert into lake.seen values (70, 'mine')", "insert into lake.seen select id, note from lake.orders", "update lake.seen set v = 'mine' where k = 2", "delete from lake.seen where k = 2")
        for inline in (0, 10):
            for mine, theirs in [(m, t) for m in looks + beside for t in ('delete from seen where k = 5', 'delete from seen where k > 3', "update seen set v = 'theirs' where k = 5")]:
                # DuckDB adds the row that it updates, which UPDATE and DELETE don't go beside. In the catalog itself it keeps the row's id, which
                # isn't told from the old row yet.
                if theirs[0] == 'u' and (inline or mine in beside[2:]): continue
                duck('drop view if exists all_seen'); duck('drop table if exists seen'); duck('create table seen (k int, v varchar)'); duck('create view all_seen as from seen')
                for q in ("insert into seen select i, 'old' from range(1, 4) r(i)", "insert into seen select i, 'old' from range(4, 7) r(i)"): duck(q, inline)
                turn = S.begin(mine); duck(theirs, inline); now = duck('from seen order by all')
                said = S.commit(turn); after = duck('from seen order by all')
                assert said == ('40001' if mine in looks else None) and (after == now) == (mine in looks), (inline, mine, theirs, said, after)
            # A statement that changed nothing went by the rows as well. Rows that others add don't matter to INSERT, as in DuckDB.
            turn = S.begin(f'merge into lake.seen t using (values (1)) s(k) on t.k = s.k {new}', "insert into lake.seen values (71, 'mine')")
            duck('delete from seen where k = 1', inline); assert S.commit(turn) == '40001', duck('from seen')
            turn = S.begin(looks[2]); duck("insert into seen values (9, 'theirs')", inline); assert S.commit(turn) is None
            assert '9,theirs' in duck('from seen') and '109,theirs' not in duck('from seen')
        print('rows that go by rows which others delete conflict')

    if FILE:
        # Another connection that keeps the file locked delays COMMIT, and doesn't fail it.
        turn = S.begin(*change)
        c = sqlite3.connect(f'{T}/c.sqlite', check_same_thread=False, isolation_level=None); c.execute('begin immediate')
        threading.Timer(2, lambda: c.execute('rollback')).start()
        at = time.monotonic(); assert S.commit(turn) is None
        assert time.monotonic() - at > 1.5
        print('COMMIT waits for the lock of another connection')
    else:
        # One that loses the next snapshot for 30 seconds gives up, and can be run again.
        if POSTGRES:
            by_server('postgres', POSTGRES, f'create function {SPACE}.lose() returns trigger language plpgsql as $$begin raise unique_violation; end$$')
            by_server('postgres', POSTGRES, f'create trigger lose before insert on {SPACE}.ducklake_snapshot for each row execute function {SPACE}.lose()')
        else: by_server('mysql', MYSQL, f"create trigger {SPACE}.lose before insert on {SPACE}.ducklake_snapshot for each row signal sqlstate ''23000''")
        rows = ice(BOTH); before = files(); said = {}
        def loses(q): status, data = S.ask('query', q); said[q] = json.loads(data)['error']['sqlstate'] if status != 200 else status
        both = [threading.Thread(target=loses, args=(q,)) for q in ("insert into lake.orders values (800, 'l')", 'create table lake.lost (i int)')]
        for t in both: t.start()
        for t in both: t.join()
        if POSTGRES: by_server('postgres', POSTGRES, f'drop function {SPACE}.lose() cascade')
        else: by_server('mysql', MYSQL, f'drop trigger {SPACE}.lose')
        assert set(said.values()) == {'40001'}, said
        same(rows); assert files() == before
        print('a statement that always loses: 40001')
    if POSTGRES:
        # Without an answer to COMMIT nobody knows whether the catalog names the files, so they stay.
        at = dict(re.findall(r'(\w+)=(\S+)', POSTGRES)); cut = Cut(at['host'], int(at.get('port', 5432)))
        through = re.sub(r'host=\S+', f'host=127.0.0.1 port={cut.port} sslmode=disable', re.sub(r'port=\S+', '', POSTGRES))
        other = Server(ATTACH.replace(POSTGRES, through))
        try:
            for how in ('before', 'after'):
                rows = ice(BOTH); turn = other.begin("insert into lake.orders values (900, 'u')", 'update lake.imports set last_batch = last_batch + 1 where source_id = 7')
                before = files(); cut.how = how
                said = other.commit(turn); cut.how = None
                assert said == '08007', (how, said)
                assert files() == before
                same(rows if how == 'before' else [str(int(r) + 1) for r in rows])
                # A statement outside of a transaction says so too.
                rows = ice(BOTH); cut.how = how
                status, data = other.ask('query', "insert into lake.orders values (901, 'u')"); cut.how = None
                assert json.loads(data)['error']['sqlstate'] == '08007', (how, data)
                same(rows if how == 'before' else [str(int(rows[0]) + 1), rows[1]])
        finally: other.p.terminate(); other.p.wait(20)
        print('unknown outcome: 08007, and the files stay')
finally:
    S.p.terminate(); S.p.wait(20)
shutil.rmtree(T)
if POSTGRES: by_server('postgres', POSTGRES, f'drop schema {SPACE} cascade')
if MYSQL: by_server('mysql', MYSQL, f'drop database {SPACE}')
print('all right')
