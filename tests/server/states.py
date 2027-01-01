"""Many clients read, write and alter the same tables while engines are killed. Every answer has to fit a state that it could have seen.

    states.py ICEBLOOD [--folder | --store S3SIM] [SEED [SECONDS [READERS [WRITERS]]]]        needs duckdb, pyarrow and pyiceberg

Two tables, a and b, are in the REST catalog of tests/writes/rest_catalog.py, which notes when each of its commits was made. Clients send random statements: rows
come, change and go, by statements alone and in transactions over both tables; columns are added, dropped, renamed and widened; tables are compacted,
replaced, dropped, renamed to c and back, and made again; their old snapshots expire; a view over them is replaced and dropped; columns get and lose
defaults; triggers write what was inserted, changed and deleted to table l. Table k has a primary key, and rows come to it with ON CONFLICT. Engines get
SIGKILL meanwhile, and queries are cancelled. With --folder there is no catalog, and the time of a commit is that of its file. Transactions change one
table then, there are no triggers and no table c, and nothing is dropped or expires, as its files would be gone. With --store the tables are in the simulated
object store of apps/s3sim, whose program that names, and each of its answers takes 3 ms.

Afterwards PyIceberg reads the tables as they were after each commit, and DuckDB says what is right:
- A query sees each table as it was at one moment between its start and its end. All it reads of one table is of the same moment. What was committed before
  the query was sent, by whomever, is never missing.
- A commit makes of the table before it what its statement makes of it in DuckDB, with its defaults, triggers and key, so no change of another writer
  is lost or half there, and no key is there twice. What a statement reads of the other table is from one moment while it ran. A transaction changes both tables in one commit.
- The queries of a transaction see one moment of each table, with the changes of the transaction itself.
- A statement that succeeded has made one commit, one that failed none. One whose outcome is unknown, as its engine was killed, may have made one.
- A statement that fails because a table, view or column isn't there must have had a moment to say so. One that reads a snapshot whose files an expiry
  removes may fail, but never answer with less.
With KEEP=yes the tables stay in /tmp/states-*. Linux only."""
import collections, http.client, itertools, json, os, pathlib, random, re, signal, socket, subprocess, sys, tempfile, threading, time
import duckdb, pyarrow as pa
from pyiceberg.table import StaticTable

FOLDER = '--folder' in sys.argv
S3SIM = sys.argv.pop(sys.argv.index('--store') + 1) if '--store' in sys.argv else None
ICE, *numbers = [x for x in sys.argv[1:] if x not in ('--folder', '--store')]
numbers += ['1', '40', '10', '8'][len(numbers):]
SEED, SECONDS, READERS, WRITERS = int(numbers[0]), float(numbers[1]), int(numbers[2]), int(numbers[3])
HERE = pathlib.Path(__file__).resolve().parent
# c is a or b while it is renamed, k has a key, and l gets what triggers write.
TABLES = 'abk' if FOLDER else 'abckl'
OTHER = {'a': 'b', 'b': 'a', 'c': 'a'}
# How long a commit may still take after the engine that asked for it was killed.
LATE = 5
clock, over, bad, tally = time.monotonic, threading.Event(), [], collections.Counter()
reads, writes, lock, numbered = [], [], threading.Lock(), [0]


def free():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


PORT, CATALOG, STORE = free(), free(), free()


def wrong(what):
    bad.append(what)
    if len(bad) <= 20: print('BAD', what, flush=True)


def number():
    """One that no other statement has."""
    with lock:
        numbered[0] += 1
        return numbered[0]


# ---- the clients

def ask(method, path, body=b'', turn=None, **headers):
    c = http.client.HTTPConnection('127.0.0.1', PORT, timeout=100)
    if turn: headers['Iceblood-Transaction'] = turn
    try:
        c.request(method, path, body, headers)
        r = c.getresponse()
        return r.status, r.read()
    except TimeoutError:
        wrong(f'no answer within 100 s: {body}')
        return 0, b''
    except (OSError, http.client.HTTPException): return 0, b''
    finally: c.close()


class Said:
    """A statement, when it was sent and answered, and the answer: how is ok, unknown or the SQLSTATE of an error. A mark like {a_whole} is sent as the
    table's name with its schema, and means the same."""
    def __init__(self, text, turn=None, cancel=None):
        self.text, headers = text.replace('_whole}', '}'), {}
        text = re.sub(r'\{(\w)_whole\}', ('main' if FOLDER else 'default') + r'.\1', text)
        if cancel is not None:
            headers['Iceblood-Query-Id'] = f'q{number()}'
            stop = threading.Timer(cancel, ask, ('DELETE', '/v1/query/' + headers['Iceblood-Query-Id']))
            stop.start()
        self.start = clock()
        status, data = ask('POST', '/v1/query', re.sub(r'\{(\w)\w*\}', r'\1', text).encode(), turn, **headers)
        self.end = clock()
        if cancel is not None: stop.cancel()
        self.names, self.rows, self.error = None, None, ''
        self.how = self.judge(status, data)

    def judge(self, status, data):
        if status == 200:
            try: t = pa.ipc.open_stream(data).read_all()
            except (pa.ArrowInvalid, OSError): return 'unknown'
            self.names, self.rows = t.column_names, in_order(zip(*[c.to_pylist() for c in t.columns]))
            return 'ok'
        if status == 0: return 'unknown'
        e = json.loads(data)['error']
        self.error = f"{e['sqlstate']} {e['message']}"
        if 'after it had made its change' in e['message']: return 'ok'
        if 'another writer' in e['message']: return '40001'
        if e['sqlstate'] in ('08007', 'XX000') or 'may have' in e['message'] or 'may or may not' in e['message']: return 'unknown'
        return e['sqlstate']


def in_order(rows): return sorted((tuple(int(x) if hasattr(x, 'as_tuple') else x for x in r) for r in rows), key=repr)


def values(rnd, n, more=0): return ', '.join(f"({rnd.randrange(400)}, {rnd.randrange(6)}, {rnd.randrange(100)}, {n}{f', {rnd.randrange(100)}' * more})" for _ in range(rnd.randint(1, 12)))


def some(rnd, t=''):
    lo = rnd.randrange(400)
    return rnd.choice([f'{t}id between {lo} and {lo + rnd.randrange(60)}', f'{t}id = {lo}', f'{t}g = {rnd.randrange(6)}', f'{t}g = {rnd.randrange(6)} and {t}v > {rnd.randrange(100)}', f'{t}id % 11 = {rnd.randrange(11)}', f'{t}tag % 7 = {rnd.randrange(7)}'])


def question(rnd):
    """{a} and {b} are the tables, and {w} a view. In the answers of DuckDB each is replaced by the table at one moment."""
    t = '{' + rnd.choice('ab' if FOLDER else 'aaabbbc') + '}'
    if rnd.random() < .12: return rnd.choice([
        'select * from {k}', 'select count(*), count(distinct id), sum(v), max(tag) from {k}', f'select * from {{k}} where id = {rnd.randrange(80)}',
        'select count(*), sum(p.v) from {k} p join {a} q on p.id = q.id', 'select id, count(*) from {k} group by id having count(*) > 1'])
    if not FOLDER and rnd.random() < .06: return rnd.choice(['select op, count(*), sum(v) from {l} group by op', 'select count(*), max(tag) from {l}', 'select * from {l} where op % 5 = 2'])
    if rnd.random() < .12: return rnd.choice(['select * from {w}', 'select made, count(*), sum(v) from {w} group by made', 'select count(*) from {w} join {a} on {w}.id = {a}.id'.replace('{w}.', 'p.').replace('{a}.', 'q.').replace('{w} ', '{w} p ').replace('{a} ', '{a} q ')])
    return rnd.choice([
        lambda: f'select * from {t}',
        lambda: f'select * from {t} where {some(rnd)}',
        lambda: f'select count(*) from {t}',
        lambda: f'select count(*), sum(v), min(id), max(id), max(tag), count(distinct tag) from {t}',
        lambda: f'select min(tag), max(tag) from {t}',
        lambda: f'select g, count(*), sum(v), max(tag) from {t} group by g',
        lambda: f'select count(*), sum(v) from {t} where {some(rnd)}',
        lambda: f'select x, count(*) from {t} group by x',
        lambda: f'select id, y from {t} where y is not null',
        lambda: f'select count(x), count(y) from {t}',
        lambda: f'select count(*), sum(p.v - q.v) from {t} p join {t} q on p.id = q.id and p.tag = q.tag and p.g = q.g',
        lambda: f'select (select count(*) from {t}) - (select count(*) from {t} where v >= 0), (select sum(v) from {t}) - (select sum(s) from (select sum(v) s from {t} group by g))',
        lambda: f'select count(*) from (select * from {t} except all select * from {t})',
        lambda: f'select count(*), sum(p.v - q.v) from {t} p join {t[:-1]}_whole}} q on p.id = q.id and p.tag = q.tag and p.g = q.g',
        lambda: 'select count(*), sum({a}.v), sum({b}.v) from {a} join {b} on {a}.id = {b}.id'.replace('{a}.', 'p.').replace('{b}.', 'q.').replace('{a} ', '{a} p ').replace('{b} ', '{b} q '),
        lambda: "select 'a' t, id, tag from {a} union all select 'b', id, tag from {b}",
        lambda: 'select g, count(*) from {a} where id in (select id from {b}) group by g',
        lambda: f'select distinct id from {t} order by id desc limit 7',
    ])()


def keyed(rnd, n):
    """A change of table k, whose ids are few, so that writers often have the same."""
    rows = ', '.join(f'({i}, {rnd.randrange(100)}, {n})' for i in rnd.sample(range(80), rnd.randint(1, 8)))
    at, back = f'id between {(lo := rnd.randrange(80))} and {lo + rnd.randrange(12)}', rnd.choice(['', '', ' returning id, v, tag'])
    return rnd.choice([
        f'insert into {{k}} values {rows} on conflict (id) do update set v = excluded.v, tag = {n}{back}',
        f'insert into {{k}} values {rows} on conflict (id) do update set v = {{k}}.v + 1, tag = {n}{back}',
        f'insert into {{k}} values {rows} on conflict (id) do update set v = excluded.v, tag = {n} where {{k}}.v < excluded.v',
        f'insert into {{k}} values {rows} on conflict do nothing{back}',
        f'insert into {{k}} values {rows} on conflict do nothing',
        f'insert or replace into {{k}} values {rows}',
        f'insert into {{k}} values {rows}',
        f'insert into {{k}} values ({rnd.randrange(80)}, 0, {n})',
        f'update {{k}} set id = {rnd.randrange(80)}, tag = {n} where id = {rnd.randrange(80)}',
        f'update {{k}} set v = v + 1, tag = {n} where {at}{back}',
        f'delete from {{k}} where {at}{back}',
        f'delete from {{k}} where {at}'])


# What a trigger does, by its name: the event, and what it calls the rows. Its number goes into column op.
TRIGGERS = {'ins': ('insert', 'new'), 'upd': ('update', 'new'), 'del': ('delete', 'old')}


def trigger(name, t, log, n): return f'trigger {name} after {TRIGGERS[name][0]} on {t} referencing {TRIGGERS[name][1]} table as z for each statement insert into {log} select id, v, tag, {n} from z'


def change(rnd, t, n, alone=True):
    """Text, where {a} and {b} are the tables that the statement changes, and {a_any} and {b_any} what it only reads, at any moment while it runs."""
    if rnd.random() < .2: return keyed(rnd, n)
    to, name = '{' + rnd.choice([x for x in 'abc' if x != t]) + '}', rnd.choice(list(TRIGGERS))
    o, any_t, any_o = '{' + OTHER[t] + '}', '{' + t + '_any}', '{' + OTHER[t] + '_any}'
    t = '{' + t + '}'
    back = rnd.choice(['', '', '', ' returning id, v, tag'])
    rows = [
        (14, lambda: f'insert into {t} (id, g, v, tag) values {values(rnd, n)}{back}'),
        (4, lambda: f'insert into {t} (id, g, v, tag, x) values {values(rnd, n, 1)}'),
        (12, lambda: f'update {t} set v = v + 1, tag = {n} where {some(rnd)}{back}'),
        (4, lambda: f'update {t} set x = {n}, tag = {n} where {some(rnd)}'),
        (12, lambda: f'delete from {t} where {some(rnd)}{back}'),
        (8, lambda: f'merge into {t} using (select * from (values {", ".join(f"({i}, {rnd.randrange(6)})" for i in rnd.sample(range(400), 8))}) s(id, g)) s on {t}.id = s.id when matched then update set v = v + 7, tag = {n} when not matched then insert (id, g, v, tag) values (s.id, s.g, 0, {n})'.replace(t + '.', 't.').replace(t + ' using', t + ' t using')),
    ]
    if alone: rows += [
        (4, lambda: f'insert into {t} (id, g, v, tag) select id, g, v, {n} from {any_o} where {some(rnd)}'),
        (3, lambda: f'insert into {t} (id, g, v, tag) select {n}, count(*), sum(v), {n} from {any_t}'),
        (3, lambda: f'delete from {t} where id in (select id from {any_o} where {some(rnd)})'),
        (3, lambda: f'update {t} set tag = {n}, v = (select count(*) from {any_o}) where {some(rnd)}'),
        (3, lambda: f"call system.rewrite_data_files('{rnd.choice([t, t, '{k}'] + ['{l}'] * (not FOLDER))}', options => map('rewrite-all', 'true'))"),
        (2, lambda: f'alter table {t} add column {rnd.choice("xy")} integer'),
        (2, lambda: f'alter table {t} add column {rnd.choice("xy")} integer default {n}'),
        (2, lambda: f'alter table {t} alter column {rnd.choice("xy")} {rnd.choice([f"set default {n}", f"set default {n}", "drop default"])}'),
        (2, lambda: f'alter table {t} drop column {rnd.choice("xy")}'),
        (1, lambda: f'insert into {{k}} select distinct id, 0, {n} from {any_t} where {some(rnd)} and id < 80 on conflict do nothing'),
        (0 if FOLDER else 4 if t != '{c}' else 40, lambda: f'alter table {t} rename to {to}'),
        (0 if FOLDER else 3, lambda: f'create or replace {trigger(name, t, "{l}", n)}'),
        (0 if FOLDER else 2, lambda: f'drop trigger {name} on {t}'),
        (0 if FOLDER else 1, lambda: f'delete from {{l}} where op % 3 = {n % 3}'),
        (2, lambda: f'alter table {t} rename column {rnd.choice(["x to y", "y to x"])}'),
        (1, lambda: f'alter table {t} alter column v type bigint'),
        (1, lambda: f'create or replace table {t} {rnd.choice(["", "partitioned by (g)"])} as select id, g, v::integer v, tag from {any_t} where id % 3 <> 0'),
        (1, lambda: f'truncate {t}'),
        (0 if FOLDER else 3, lambda: f"call system.expire_snapshots(table => '{rnd.choice([t, t, '{k}', '{l}'])}', older_than => timestamp '2100-01-01', retain_last => {rnd.choice([1, 1, 3])})"),
        (3, lambda: 'create or replace view {w} as ' + rnd.choice([f'select id, v, {n} as made from {t} where {some(rnd)}', f'select id, v, {n} as made from {t} union all select id, tag, {n} from {o}', f'select g as id, count(*) as v, {n} as made from {t} group by g'])),
        (0 if FOLDER else 1, lambda: 'drop view {w}'),
        (1, lambda: f'alter table {t} set partitioned by ({rnd.choice(["g", "bucket(3, id)", "g, truncate(100, id)"])})'),
        (1, lambda: f'alter table {t} reset partitioned by'),
        (0 if FOLDER else 1, lambda: f'drop table {t}'),
        (0 if FOLDER else 8, lambda: f'create table {t} (id integer, g integer, v integer, tag integer) {rnd.choice(["", "partitioned by (g)"])}' + rnd.choice(['', " with ('format-version' = '3')"])),
    ]
    elif not FOLDER: rows += [(12, lambda: f'insert into {o} (id, g, v, tag) select id, g, v, {n} from {t} where id = {n % 400}; delete from {t} where id = {n % 400}')]
    return rnd.choices([f for _, f in rows], [w for w, _ in rows])[0]()


def reader(me, rnd):
    while not over.is_set():
        reads.append(Said(question(rnd), cancel=rnd.uniform(0, .05) if rnd.random() < .03 else None))


def writer(me, rnd):
    while not over.is_set():
        writes.append([Said(change(rnd, rnd.choice('ab' if FOLDER else 'aaabbbc'), number()), cancel=rnd.uniform(0, .1) if rnd.random() < .05 else None)])
        if rnd.random() < .3: time.sleep(rnd.uniform(0, .2))


class Turn(list):
    """The statements of a transaction. How it ended is the answer to its COMMIT."""
    def __init__(self): self.start, self.how, self.error = clock(), 'rolled back', ''


def within(rnd, t, n):
    """A change for a transaction, which in a folder can't be of table k beside another."""
    while (text := change(rnd, t, n, False)).find('{k}') >= 0 and FOLDER: pass
    return text


def turner(me, rnd):
    while not over.is_set():
        turn = Turn()
        status, data = ask('POST', '/v1/transaction')
        if status != 200:
            tally['transactions not begun'] += 1
            time.sleep(.1)
            continue
        id, fine, only = json.loads(data)['id'], True, rnd.choice('abk')
        for _ in range(rnd.randint(1, 6)):
            for text in (question(rnd) if rnd.random() < .5 else keyed(rnd, number()) if only == 'k' and FOLDER else within(rnd, only if FOLDER and only != 'k' else rnd.choice('ab'), number())).split('; '):
                if fine: turn.append(Said(text, id))
                fine = fine and turn[-1].how == 'ok'
            if not fine: break
        if fine and rnd.random() < .85:
            end = Said.__new__(Said)
            status, data = ask('POST', '/v1/transaction/commit', turn=id)
            turn.how, turn.error = ('ok', '') if status == 200 else (end.judge(status, data), end.__dict__.get('error', ''))
        else: ask('POST', '/v1/transaction/rollback', turn=id)
        turn.end = clock()
        writes.append(turn)


def engines(): return [int(x) for x in subprocess.run(['pgrep', '-P', str(server.pid)], capture_output=True, text=True).stdout.split()]


def killer(me, rnd):
    while not over.is_set():
        over.wait(rnd.uniform(.3, 3))
        if es := engines():
            try: os.kill(rnd.choice(es), signal.SIGKILL)
            except ProcessLookupError: continue
            tally['engines killed'] += 1


# How far the clock of files was ahead of `clock`, and when: a new machine's is still being set.
drift = []


def watch():
    while True:
        drift.append((time.time(), time.time() - clock()))
        time.sleep(.02)


if FOLDER: threading.Thread(target=watch, daemon=True).start()
tmp = tempfile.TemporaryDirectory(prefix='states-', delete=not os.environ.get('KEEP'))
env = {k: v for k, v in os.environ.items() if not k.startswith('ICEBERG_')} | {'ICEBERG_CATALOG_URI': f'http://127.0.0.1:{CATALOG}', 'TOLD': tmp.name + '/told', 'KEPT': tmp.name + '/kept'}
log = open(tmp.name + '/catalog.log', 'w')
if FOLDER: os.makedirs(tmp.name + '/lake')
if S3SIM: os.makedirs(tmp.name + '/disk/lake'); env['DISK'] = tmp.name + '/disk'
store = subprocess.Popen([S3SIM, '--port', str(STORE), '--latency-us', '3000', tmp.name + '/disk'], env=env, stdout=log, stderr=log) if S3SIM else None
where = ['--folder', tmp.name + '/lake'] if FOLDER else ['--namespace', 'default']
catalog = None if FOLDER else subprocess.Popen([sys.executable, HERE.parent / 'writes/rest_catalog.py', str(CATALOG), f'http://127.0.0.1:{STORE}' if S3SIM else tmp.name, 'lake'], env=env, stdout=log, stderr=log)
server = None
try:
    for _ in range(0 if FOLDER else 100):
        try: socket.create_connection(('127.0.0.1', CATALOG)).close()
        except OSError: time.sleep(.1)
        else: break
    server = subprocess.Popen([os.path.abspath(ICE), 'serve', '--listen', f'127.0.0.1:{PORT}', '--no-init', *where, '--temp', tmp.name, '--allow-writes', '--transactions', '16'], env=env)
    for _ in range(100):
        if ask('GET', '/v1/server')[0] == 200: break
        time.sleep(.1)
    for x in ["create table {a} as select r::integer id, (r % 6)::integer g, (r % 100)::integer v, 0 tag from range(400) x(r)", "create table {b} partitioned by (g) as select r::integer id, (r % 6)::integer g, (r % 100)::integer v, 0 tag from range(0, 400, 2) x(r)",
              "create table {k} (id integer primary key, v integer, tag integer)", "insert into {k} select r::integer, 0, 0 from range(0, 80, 2) x(r)"] + ["create table {l} (id integer, v bigint, tag integer, op integer)"] * (not FOLDER):
        writes.append([Said(x)])
        assert writes[-1][0].how == 'ok', writes[-1][0].error
    crew = [threading.Thread(target=f, args=(k, random.Random(f'{SEED} {f.__name__} {k}'))) for f, n in [(reader, READERS), (writer, WRITERS), (turner, max(1, WRITERS // 3)), (killer, 1)] for k in range(n)]
    for t in crew: t.start()
    time.sleep(SECONDS)
    over.set()
    for t in crew: t.join(120)
    if any(t.is_alive() for t in crew): wrong('a request is never answered')
    if server.poll() is not None: wrong(f'the server ended with {server.returncode}')
    time.sleep(1)
finally:
    for p in (server, catalog):
        if p: p.terminate()
        if p: p.wait(20)


# ---- what is right

# Every file that a table ever had is back in its place.
for at, _, names in os.walk(tmp.name + '/kept'):
    for n in names:
        place = at.removeprefix(tmp.name + '/kept') + '/' + n
        if not os.path.exists(place): os.makedirs(os.path.dirname(place), exist_ok=True); os.link(at + '/' + n, place)
duck = duckdb.connect(config={'threads': 1})
known, contents = {None: None}, {}
# By the names of tables in DuckDB: the defaults of their columns, and their triggers with their numbers.
defaults, fires = {}, {}
# By the same names: the field ids of their columns.
ids = {}


def table_at(place):
    """The name in DuckDB of what the table was with this metadata, None if there was none."""
    if place in known: return known[place]
    t, name = StaticTable.from_metadata(place, {'s3.endpoint': f'http://127.0.0.1:{STORE}', 's3.access-key-id': 'test', 's3.secret-access-key': 'test', 's3.region': 'us-east-1'} if S3SIM else {}), f's{len(known)}'
    keep(name, t.scan().to_arrow())
    has = {int(k.rsplit('.', 1)[1]): int(v) for k, v in t.properties.items() if k.startswith('iceblood.default-sql.')}
    defaults[name] = {f.name: has.get(f.field_id, f.write_default) for f in t.schema().fields if has.get(f.field_id, f.write_default) is not None}
    ids[name] = {f.name: f.field_id for f in t.schema().fields}
    fires[name] = {k.rsplit('.', 1)[1]: int(re.search(r'tag, (\d+) from z', v)[1]) for k, v in t.properties.items() if k.startswith('iceblood.trigger.')}
    known[place] = name
    return name


def keep(name, t):
    duck.register('arrived', t)
    duck.execute(f'create or replace table {name} as from arrived')
    duck.unregister('arrived')
    contents[name] = look(name)


def look(name):
    r = duck.execute(f'from {name}')
    return [d[0] for d in r.description], in_order(r.fetchall())


class State:
    """From `sure` on everybody has to see it, and nobody could before `first`."""
    def __init__(self, first, sure, places, changed): self.first, self.sure, self.changed, self.tables = first, sure, changed, {t: p if t == 'w' else table_at(p) for t, p in places.items()}


def told_by_files():
    """What the catalog would have told. A metadata file is written, linked to its name and then unlinked from the first one: it appears between its two
    times, and before a later version does. The kernel's times of files are up to 10 ms behind."""
    for d in [*pathlib.Path(tmp.name, 'lake').glob('*/metadata'), pathlib.Path(tmp.name, 'lake/w/view/metadata')]:
        latest = float('inf')
        for f in sorted(d.glob('v*.metadata.json'), key=lambda f: -int(f.name[1:].split('.')[0])):
            at = f.stat(); latest = min(latest, at.st_ctime)
            ahead = [a for t, a in drift if abs(t - latest) < 1] or [a for _, a in drift]
            name, now = d.parent.name, str(f)
            if name == 'view': name, view = 'w', json.loads(f.read_text()); now = next(v for v in view['versions'] if v['version-id'] == view['current-version-id'])['representations'][0]['sql']
            yield str(f), min(at.st_mtime, latest) - max(ahead) - .001, latest - min(ahead) + .011, name, now, []


states, places = [], dict.fromkeys(TABLES + 'w')
for request, first, sure, table, place, what in sorted(told_by_files(), key=lambda x: (x[2], len(x[0]), x[0])) if FOLDER else map(json.loads, open(tmp.name + '/told')):
    places[table.split('.')[-1]] = place
    if states and states[-1].request == request: states[-1] = State(states[-1].first, sure, places, states[-1].changed | {table[-1]})
    else: states.append(State(first, sure, places, {table[-1]}))
    states[-1].request, states[-1].what = request, what
nothing = State(0, 0, dict.fromkeys(TABLES + 'w'), set())


def moments(t, start, end):
    """The names of a table's states between two moments."""
    out = []
    for s in [nothing] + states:
        if s.sure <= start: out = [s.tables[t]]
        elif s.first <= end and s.tables[t] not in out: out.append(s.tables[t])
    return out


# What the clients said that the view is, by the number in it.
bodies = {int(re.search(r'(\d+) as made', w[0].text)[1]): w[0].text.split(' as ', 1)[1] for w in writes if w and w[0].text.startswith('create or replace view')}


def body(sql): return bodies[int(re.search(r'(\d+) as made', sql, re.I)[1])]


answers = {}


def answer(text, tables):
    """What DuckDB says: names and rows, or None where a table or column isn't there."""
    for t, name in tables.items(): text = text.replace('{' + t + '}', name or 'missing')
    if text not in answers:
        try:
            r = duck.execute(text)
            answers[text] = [d[0] for d in r.description], in_order(r.fetchall())
        except duckdb.Error as e:
            if not isinstance(e, (duckdb.BinderException, duckdb.CatalogException)): raise RuntimeError(f'{text}: {e}')
            answers[text] = None
    return answers[text]


def pairs(text, start, end, mark=''):
    """Every choice of moments for the tables that a text reads."""
    out = [{}]
    if '{w}' in text and text.startswith('select'):
        return [{'w': f'({body(m)})' if m else None} | o for m in moments('w', start, end) for o in pairs(text.replace('{w}', f'({body(m)})' if m else ''), start, end)]
    for t in TABLES:
        if '{' + t + mark + '}' in text: out = [o | {t + mark: m} for o in out for m in moments(t, start, end)]
    return out


def fits(said, right):
    # Only `select *` depends on names, and an expression has another one in DuckDB as the tables have there.
    if said.how == 'ok': return right is not None and said.rows == right[1] and (said.names == right[0] or not said.text.startswith('select * '))
    return right is None


def shown(said): return f"{said.text}\n      answer {said.error or (said.names, said.rows if len(said.rows or []) < 12 else f'{len(said.rows)} rows')}, {said.end - said.start:.3f} s from {said.start - states[0].first:.3f}"


def expired(said):
    """Whether it failed as a file is gone that an expiry removed meanwhile."""
    if said.how == 'ok' or not re.search('404|No such file|does not exist|expired|there is no (table|file) at|can.t read', said.error): return False
    return any(w[0].text.startswith('call system.expire') and w[0].start <= said.end and said.start <= w[0].end for w in writes if w)


# 25P02: the engine that had the transaction was killed.
def told(how): return how if how == 'rolled back' else 'ok' if how == 'ok' else 'unknown' if how == 'unknown' else how if how[:2] in ('40', '57', '42', '0A') or how == '25P02' else 'failed'


REFUSED = {'BinderException': '42', 'CatalogException': '42', 'ConstraintException': '42', 'NotImplementedException': '0A'}
refusal = ['', '']


def run(text, tables):
    """A change in DuckDB, of tables that are named like the marks: what it says of the rows, None if it can't be made, and `refusal` why."""
    if text.startswith('call '): return []
    if text.startswith('alter') and 'partitioned' in text: text = f'from {text.split()[2]} limit 0'
    text = re.sub(r"partitioned by \(g\)|with \('format.*?\)", '', text)
    names = [tables.get(t) or 'missing' for t in re.findall(r'\{(\w+)\}', text)]
    for t, name in tables.items(): text = text.replace('{' + t + '}', name or 'missing')
    try:
        # DuckDB doesn't alter a table that has triggers, so it gets them only for the changes that fire them.
        if m := re.match(r'(create or replace|drop) trigger (\w+)', text):
            duck.execute(f'from {names[0]} limit 0')
            if m[1] == 'drop' and m[2] not in fires[names[0]]: raise duckdb.CatalogException('no such trigger')
            if m[1] == 'drop': del fires[names[0]][m[2]]
            else: fires[names[0]][m[2]] = int(re.search(r'tag, (\d+) from z', text)[1])
            return []
        here = dict(fires.get(names[0], {})) if re.match('insert|update|delete|merge|truncate', text) else {}
        for k, n in here.items(): duck.execute('create ' + trigger(k, names[0], tables['l'], n))
        try: rows = in_order(duck.execute(text).fetchall())
        finally:
            for k in here: duck.execute(f'drop trigger {k} on {names[0]}')
        if ' rename to ' in text: fires[names[1]] = fires.pop(names[0])
        if re.match('drop table|create', text): fires[names[0]] = {}
        return rows
    except duckdb.Error as e:
        if type(e).__name__ not in REFUSED: raise RuntimeError(f'{text}: {e}')
        refusal[:] = REFUSED[type(e).__name__], str(e)
        return None


def seconds(before, start, end, touched):
    """The defaults and triggers that the touched tables had at other moments than `before`, as dicts of pairs of tables' names. A change looks for
    triggers once, before it reads, but for defaults each time that it tries to commit, so the two may be of different moments."""
    def other(t, of): return [n for n in moments(t, start, end) if n and of[n] != of[before.tables[t]]]
    each = [list(itertools.product(*([now, *other(t, of)] for of in (defaults, fires)))) if (now := before.tables[t]) and t in touched else [None] for t in TABLES]
    return [dict(zip(TABLES, ns)) for ns in itertools.product(*each)][1:]


def ruled(tables, rules=None):
    """Gives the copies of tables the defaults and triggers that the pairs of tables in `rules` have, or their own, for columns that those have too.
    A column that was renamed meanwhile is still the same."""
    for t, name in tables.items():
        if t not in TABLES or not name: continue
        at, fired = rules and rules.get(t) or (name, name)
        fires[f'now_{t}'] = dict(fires[fired])
        had = {i: c for c, i in ids[at].items()}
        for c in contents[name][0]:
            if was := had.get(ids[name][c]): duck.execute(f'alter table now_{t} alter {c} ' + (f'set default {defaults[at][was]}' if was in defaults[at] else 'drop default'))


def copies(tables, rules=None):
    """Copies of tables, to be changed, and an empty l if there is none."""
    for t in TABLES + 'l' * FOLDER:
        name, of = f'now_{t}', tables.get(t)
        duck.execute(f'drop table if exists {name}')
        fires[name] = dict(fires.get(of, {}))
        if of: duck.execute(f'create table {name} as from {of}')
        elif t == 'l' and 'l' not in tables: duck.execute(f'create table {name} (id integer, v bigint, tag integer, op integer)')
        for c, v in defaults.get(of, {}).items(): duck.execute(f'alter table {name} alter {c} set default {v}')
        if of and t == 'k': duck.execute(f'alter table {name} add primary key (id)')
    if rules: ruled(tables, rules)
    return {t: f'now_{t}' for t in TABLES + 'l' * FOLDER}


def whole(name):
    """All that has to be right of a table in DuckDB, None if there is none."""
    if name not in contents and not duck.execute('select 1 from duckdb_tables() where table_name = ?', [name]).fetchall(): return None
    if name in contents: return contents[name], defaults[name], fires[name]
    has = duck.execute('select column_name, column_default from duckdb_columns() where table_name = ? and column_default is not null', [name]).fetchall()
    return look(name), {c: int(re.sub(r"\D", '', v)) for c, v in has if v != 'NULL'}, fires.get(name, {})


def same(said, rows):
    """Whether a change that DuckDB answers with `rows` was answered so. Only these say what they did."""
    return rows is not None and (said.how != 'ok' or said.rows is None or not re.match('insert|update|delete|merge', said.text) or said.rows == rows)


def spellings(said):
    """How a change may read that writes to column x. If another client renamed or dropped it meanwhile, the value went where the column went."""
    text = said.text
    # Which keys are there is looked up at one moment while it runs, and the rows go on top of what others removed since.
    if m := re.fullmatch(r'insert into \{k\} (.*) on conflict do nothing(.*)', text): return [text, f'insert into {{k}} select * from ({m[1]}) z(id, v, tag) where id not in (select id from {{k_any}}){m[2]}']
    if text.startswith('insert') and ', x) values' in text: return [text, text.replace(', x) values', ', y) values'), re.sub(r', \d+\)', ')', text.replace(', x) values', ') values'))]
    if text.startswith('update') and ' set x = ' in text: return [text, text.replace(' set x = ', ' set y = '), re.sub(r'x = \d+, ', '', text)]
    return [text]


def makes(turn, before, state):
    """Whether the statements make this state of the one before."""
    # As in every snapshot isolation, a change that found no row in a transaction isn't one, whatever others added since.
    said = [s for s in turn if not s.text.startswith('select') and not (len(turn) > 1 and s.rows in ([(0,)], []))]
    texts = [s.text for s in said]
    if not texts or any('{w}' in x for x in texts): return False
    if not state.changed <= {t for x in texts for t in re.findall(r"(?:into|update|from|table|truncate|files\('|table => '| on|rename to) ?\{(\w)\}", x)} | {'l'}: return False
    touched = set(re.findall(r'\{(\w)\}', ' '.join(texts))) | {'l'} & set(TABLES)
    # Defaults and triggers are the ones of when it began, as if it came before the statement that changed them.
    old = [None] + ([] if re.search('alter|create|drop', texts[0]) else seconds(before, turn[0].start, state.sure, touched))
    for read, rules, spelt in itertools.product(pairs(' '.join(y for x in said for y in spellings(x)), turn[0].start, state.sure, '_any'), old, itertools.product(*map(spellings, said))):
        work = copies(before.tables, rules)
        if not all(same(x, run(text, work | read)) for x, text in zip(said, spelt)): continue
        if rules: ruled(before.tables)
        # Nor does a table that takes the place of another lose the triggers that were made while it was written.
        if m := re.match(r'create or replace table \{(\w)\}', texts[0]):
            made = [{k: n for k, n in fires[before.tables[m[1]]].items() if fires[x].get(k) != n} for x in moments(m[1], turn[0].start, state.sure) if x and before.tables[m[1]]]
            fires[work[m[1]]] = next((x for x in made if x == fires[state.tables[m[1]]]), {})
        if all(whole(work[t]) == (whole(state.tables[t]) if state.tables[t] else None) for t in TABLES if state.tables[t] != before.tables[t] or t in touched): return True
    return False


def again(turn, before, state):
    """Whether a DROP TRIGGER made this commit, which changes nothing, as another client dropped that trigger or replaced its table while it ran. A catalog
    takes the removal of a property that is gone, and Iceberg has no requirement that a property is there, so both are told that it's done."""
    m = re.fullmatch(r'drop trigger (\w+) on \{(\w)\}', turn[0].text)
    if not m or turn.how not in ('ok', 'unknown') or len(turn) > 1 or state.what[1:] != ['remove-properties'] or state.changed != {m[2]} or not state.tables[m[2]] or not before.tables[m[2]]: return False
    return whole(state.tables[m[2]]) == whole(before.tables[m[2]]) and any(n and m[1] in fires[n] for n in moments(m[2], turn[0].start, state.sure))


def too_late(turn, before, state):
    """Whether a default was set or dropped here for a column that another client dropped meanwhile. In format 2 it is a property under the column's
    number, which needs no schema to be the current one, so the commit may follow the one that dropped the column, and changes nothing. A statement that
    failed has no commit: one that changes nothing beside it is another's, such as a compaction's."""
    m = re.fullmatch(r'alter table \{(\w)\} alter column (\w+) (?:set default \d+|drop default)', turn[0].text)
    if not m or turn.how not in ('ok', 'unknown') or len(turn) > 1 or state.changed != {m[1]} or not state.tables[m[1]] or not before.tables[m[1]]: return False
    if state.what[1:] not in ([], ['set-properties'], ['remove-properties']) or whole(state.tables[m[1]]) != whole(before.tables[m[1]]): return False
    if m[2] in whole(state.tables[m[1]])[0][0] or not any(n and m[2] in whole(n)[0][0] for n in moments(m[1], turn[0].start, state.sure)): return False
    # Another statement made this one if there is a commit that did set or drop the default.
    return not any(turn.start <= y.sure and y.first <= turn.end and makes(turn, x, y) for x, y in zip(states, states[1:]))


def once_more(turn, before, state):
    """Whether a CREATE OR REPLACE TRIGGER that has its commit made this one, too. If the answer to the first was lost and another client replaced
    the trigger meanwhile, the table doesn't tell that it was made, so it is asked for again. Iceberg can't require what a property is."""
    if len(turn) > 1 or not turn.made or turn.how not in ('ok', 'unknown') or not turn[0].text.startswith('create or replace trigger') or state.what[1:] != ['set-properties']: return False
    return turn.start <= state.sure and state.first <= turn.end + LATE * (turn.how == 'unknown') and makes(turn, before, state)


# Each commit belongs to one statement or transaction. Those whose number is new in the table come first.
turns = []
for w in writes:
    t = w
    if not isinstance(w, Turn):
        t = Turn()
        t.append(w[0])
        t.start, t.end, t.how, t.error = w[0].start, w[0].end, w[0].how, w[0].error
    t.made = []
    turns.append(t)
    tally[('transactions ' if isinstance(w, Turn) else 'changes ') + told(t.how)] += 1


def tags(s):
    return {r[c.index('tag')] for t, n in s.tables.items() if t not in 'wl' and n for c, rows in [contents[n]] for r in rows}


before = nothing
for s in states:
    new = tags(s) - tags(before)
    could = [t for t in turns if t.start <= s.sure and s.first <= t.end + LATE * (t.how == 'unknown') and (not t.made or t[0].text.startswith('call '))]
    named = [t for t in could if any(str(n) in re.findall(r'\d+', x.text) for n in new for x in t)]
    order = named if new else sorted(could, key=lambda t: (t.how != 'ok', t.how != 'unknown', not t[0].text.startswith('call '), t.end))
    if s.changed == {'w'}:
        text = f"create or replace view {{w}} as {body(s.tables['w'])}" if s.tables['w'] else 'drop view {w}'
        by = next((t for t in sorted(could, key=lambda t: t.how != 'ok') if t[0].text == text), None)
    # A compaction would do for a commit that changes nothing as well, but only this one lacks its commit then.
    elif twice := next((t for t in order if again(t, before, s) or too_late(t, before, s)), None): by = twice
    else: by = next((t for t in order if any(not x.text.startswith('select') for x in t) and makes(t, before, s)), None)
    if by: by.made.append(s)
    elif any(once_more(t, before, s) for t in turns): pass
    else:
        def lines(t): return '\n        '.join(f'{x.text}  [{x.how} {x.error}]' for x in t)
        diff = {t: (contents.get(before.tables[t], ([], []))[0], contents.get(s.tables[t], ([], []))[0], [str(k) + (' +' if d > 0 else ' -') for c in [collections.Counter(contents.get(s.tables[t], ([], []))[1])] for e in [collections.Counter(contents.get(before.tables[t], ([], []))[1])] for k in c | e for d in [c[k] - e[k]] if d][:12]) for t in s.changed}
        beside = {t: [whole(x.tables[t])[1:] for x in (before, s) if x.tables[t]] for t in TABLES if s.tables[t] != before.tables[t]}
        wrong(f'no statement explains the commit at {s.first - states[0].first:.3f}: {diff} {s.what}, defaults and triggers {beside}\n      ' + '\n      '.join(f'{t.how} {t.start - states[0].first:.3f} to {t.end - states[0].first:.3f} {lines(t)}' for t in order[:4]))
    before = s


def without(t):
    """Whether a change had a moment at which it does nothing, or for `fail` can't be made."""
    x = t[0]
    if '{w}' in x.text: return t.how.startswith('42') and (None in moments('w', t.start, t.end) if x.text.startswith('drop') else any(answer(body(x.text), p) is None for p in pairs('select' + body(x.text)[6:], t.start, t.end)))
    marks = pairs(x.text, t.start, t.end)
    for m in marks:
        for read in pairs(x.text, t.start, t.end, '_any'):
            work = copies(m)
            done = run(x.text, work | read)
            if t.how == 'ok' and same(x, done) and all(m[k] and whole(work[k]) == whole(m[k]) for k in m) and ('l' in m or not look(work['l'])[1]): return True
            if t.how != 'ok' and done is None and refusal[0] == t.how[:2] and ('uplicate key' in refusal[1]) == ('uplicate key' in x.error): return True
    return False


def untriggered(text, tables, start, end):
    """A MERGE in a transaction goes by the triggers that its table has by now, too: DuckDB refuses it with any, so without them if another client dropped them."""
    t = re.match(r'merge into \{(\w)\}', text)
    if not t or not any(n and not fires[n] for n in moments(t[1], start, end)): return None
    fires[tables[t[1]]] = {}
    return run(text, tables)


misfit = {}


def views(turn):
    """Whether the answers within a transaction come from one moment of each table, with its own changes."""
    misfit.clear()
    read = ' '.join(x.text for x in turn)
    touched = {t: next((x.end for x in turn if '{' + t + '}' in x.text), turn.end) for t in TABLES}
    for ms in itertools.product(*[moments(t, turn.start, touched[t]) if '{' + t + '}' in read or '{w}' in read and t in 'abc' else [None] for t in TABLES]):
        work = copies({t: m for t, m in zip(TABLES, ms) if t != 'l' or m})
        for x in turn:
            misfit[ms] = x.text
            if expired(x): continue
            if x.text.startswith('select'):
                # A transaction doesn't keep the text of a view.
                texts = [x.text.replace('{w}', f'({body(m)})' if m else 'missing') for m in moments('w', turn.start, x.end)] if '{w}' in x.text else [x.text]
                texts = [re.sub(r'\{(\w)\}', r'now_\1', y) for y in texts]
                for y in texts: answers.pop(y, None)
                if (x.how == 'ok' or x.how.startswith('42')) and not any(fits(x, answer(y, {})) for y in texts): break
            # A change goes to the columns that the table has by now, so one that another client added meanwhile is there for it.
            elif x.how == 'ok' and not same(x, next((r for y in spellings(x)[:3] if '_any' not in y for how in (run, lambda y, w: untriggered(y, w, turn.start, x.end)) for r in [how(y, work)] if r is not None), None)): break
            # A table that the transaction has read may be gone or have other columns by now, and then it can't change it any more.
            elif x.how.startswith('42') and run(x.text, work) is not None and all(run(x.text, copies(m)) is not None for m in pairs(x.text, turn.start, x.end)): break
        else: return True
    return False


def around(said):
    """The states before and after a statement, to tell a wrong answer from a wrong clock."""
    return ', '.join(f"{s.first - states[0].first:.3f} {({t: (n, len(contents[n][1])) for t, n in s.tables.items() if n in contents})}" for s in states if said.start - .1 < s.first < said.end + .1)


for t in turns:
    changes = [x for x in t if not x.text.startswith('select')]
    what = '\n        '.join(shown(x) for x in t) + f'\n      ended {t.how} {t.error}'
    if len(t.made) > 1 and not t[0].text.startswith('call '): wrong(f'made twice: {what}')
    # A cancelled call keeps what it had committed.
    if t.made and t.how not in ('ok', 'unknown') and not (t.how == '57014' and t[0].text.startswith('call ')): wrong(f'failed, but its commit is there: {what} {t.made[0].what}')
    single = len(t) == 1 and '; ' not in t[0].text and t.how != 'rolled back'
    if t.how == 'ok' and not t.made and changes and not t[0].text.startswith('call ') and single and not without(t): wrong(f'succeeded, but there is no commit: {what}')
    if single and t.how[:2] in ('42', '0A') and not t[0].text.startswith('call ') and not without(t): wrong(f'refused without a reason: {what}')
    if told(t.how) == 'failed' and not any(map(expired, t)): wrong(f'failed: {what}')
    if len(t) > 1 and not views(t): wrong(f'answers in a transaction from no moment: {what}\n      first misfits {misfit}\n      states {around(t)}')
for r in reads:
    tally['queries ' + told(r.how)] += 1
    if r.how in ('unknown', '57014') or expired(r): continue
    if not r.how.startswith('42') and r.how != 'ok': wrong(f'{shown(r)}')
    elif not any(fits(r, answer(r.text, p)) for p in pairs(r.text, r.start, r.end)):
        wrong(f"{shown(r)}\n      right {[(p, x if x is None or len(x[1]) < 12 else f'{len(x[1])} rows') for p in pairs(r.text, r.start, r.end) for x in [answer(r.text, p)]]}\n      states {around(r)}")
print(f'seed {SEED}: {len(states)} commits, ' + ', '.join(f'{k} {n}' for k, n in sorted(tally.items())) + f', {len(bad)} wrong')
if store: store.terminate()
sys.exit(bool(bad))
