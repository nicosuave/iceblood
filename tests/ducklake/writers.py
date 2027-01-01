"""Changes the tables of one DuckLake catalog from several processes at once, and counts what has to be there.

    python3 tests/ducklake/writers.py ICEBLOOD SEED SECONDS [--duckdb] [--postgres 'host=.. port=.. user=.. dbname=..' | --mysql 'host=.. port=.. user=.. password=..']

Six clients create the catalog, a table and a schema each at the same moment. Then they add 1 to rows, move 1 from one row to another, insert and delete rows of their own, upsert and alter, and add a batch with its count
in another table in one transaction, which may lose to another writer. Each change that is reported
as done must be there once, and none that failed. A reader looks on: the total never falls, and the
counts are those of the batches. With --duckdb two more clients are DuckDB's.
The catalog is a file of SQLite unless a server is given.
"""
import collections, csv, io, os, random, shutil, subprocess, sys, tempfile, threading, time
import duckdb

BIN, SEED, SECONDS = os.path.abspath(sys.argv[1]), int(sys.argv[2]), float(sys.argv[3])
T = tempfile.mkdtemp(prefix='iceblood-lake-writers-')
SPACE = f'lake_writers_{SEED}_{os.getpid()}'
ROWS = 12


def given(name): return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else ''


def server(kind, at, q):
    c = duckdb.connect(); c.execute(f"load {kind}; attach '{at}' as s (type {kind})"); c.execute(f"call {kind}_execute('s', '{q}')"); c.close()


OPT = f"DATA_PATH '{T}/data/'"
if given('--postgres'):
    KIND = 'postgres:' + given('--postgres'); OPT += f", META_SCHEMA '{SPACE}'"; server('postgres', given('--postgres'), f'create schema {SPACE}')
elif given('--mysql'):
    KIND = f'mysql:{given("--mysql")} db={SPACE}'; OPT += f", META_SCHEMA '{SPACE}'"; server('mysql', given('--mysql'), f'create database {SPACE}')
else: KIND = f'sqlite:{T}/c.sqlite'


def ice(q):
    p = subprocess.run([BIN, '--no-init', '--mode', 'csv', f"attach 'ducklake:{KIND}' as lake ({OPT}); use lake; {q}"], capture_output=True, text=True, timeout=120)
    return [r for r in csv.reader(io.StringIO(p.stdout))] if p.returncode == 0 else p.stderr.strip()[:300]


def duck(q):
    try:
        c = duckdb.connect(); c.execute(f"load ducklake; attach 'ducklake:{KIND}' as lake ({OPT}); use lake"); return [['x']] + [[str(x) for x in r] for r in c.execute(q).fetchall()]
    except duckdb.Error as e: return str(e)[:300]


lock = threading.Lock()
added, mine, upserts, batches, errors, done = collections.Counter(), set(), collections.Counter(), set(), collections.Counter(), collections.Counter()
problems = []
end = 0.0


def client(k, run):
    r, seq = random.Random(SEED * 100 + k), 0
    own = []
    while time.time() < end:
        what = r.choices(['add', 'move', 'insert', 'delete', 'upsert', 'alter', 'both'], [5, 4, 4, 2, 2, 1, 6])[0]
        if what == 'add': i = r.randrange(ROWS); q = f'update acc set v = v + 1 where id = {i}'
        elif what == 'move': i, j = r.sample(range(ROWS), 2); q = f'update acc set v = v + case when id = {i} then 1 else -1 end where id in ({i}, {j})'
        elif what == 'insert': seq += 1; q = f'insert into log (client, seq) values ({k}, {seq}), ({k}, -{seq})'
        elif what == 'delete':
            if not own: continue
            s = r.choice(own); q = f'delete from log where client = {k} and seq = {s}'
        elif what == 'upsert': q = f'merge into ups using (select {k} as c) s on ups.c = s.c when matched then update set n = n + 1 when not matched then insert values (s.c, 1)'
        elif what == 'both': seq += 1; q = f'begin; insert into batches values ({k}, {seq}); merge into counts using (select {k} as c) s on counts.c = s.c when matched then update set n = n + 1 when not matched then insert values (s.c, 1); insert into batches values ({k}, -{seq}); commit'
        else: q = r.choice([f'alter table acc add column x{k} int default {k}', f'alter table acc drop column x{k}', f'create or replace table own{k} as select {k} as k', f'alter table log alter seq set default {k}'])
        got = run(q)
        with lock:
            done[what if isinstance(got, list) else what + ' failed'] += 1
            if not isinstance(got, list):
                errors[got[:150]] += what != 'alter'
                # A change of the schema fails for what it asks, never because another writer was first.
                if run is ice and what != 'both' and ('conflict' in got or 'uplicate' in got): problems.append(f'{q}: {got}')
                continue
            if what == 'add': added[i] += 1
            elif what == 'move': added[i] += 1; added[j] -= 1
            elif what == 'insert': mine.update({(k, seq), (k, -seq)}); own += [seq, -seq]
            elif what == 'delete': mine.discard((k, s)); own.remove(s)
            elif what == 'upsert': upserts[k] += 1
            elif what == 'both': batches.update({(k, seq), (k, -seq)})


def reader():
    last = 0
    while time.time() < end:
        got = ice('select sum(v), count(*) from acc')
        if not isinstance(got, list): problems.append(f'reader: {got}'); continue
        if int(got[1][1]) != ROWS or int(got[1][0]) < last: problems.append(f'reader: {got[1]} after {last}')
        last = int(got[1][0])
        got = ice('select (select count(*) from batches), (select coalesce(sum(n), 0) * 2 from counts)')
        if not isinstance(got, list) or got[1][0] != got[1][1]: problems.append(f'reader: batches and counts: {got}')


def first(k):
    for q in (f'create table first{k} (a int)', f'create schema space{k}', f'alter table first{k} add column b int', f'create view look{k} as select {k} as k'):
        got = ice(q)
        if not isinstance(got, list): problems.append(f'{q}: {got}')


together = [threading.Thread(target=first, args=(k,)) for k in range(6)]
for t in together: t.start()
for t in together: t.join()
for k in range(6):
    got = ice(f'select a, b, k from look{k} left join first{k} on true')
    if got != [['a', 'b', 'k'], ['NULL', 'NULL', str(k)]] and got != [['a', 'b', 'k'], ['', '', str(k)]]: problems.append(f'first{k}: {got}')

for q in (f'create table acc (id int, v bigint)', f'insert into acc select r, 0 from range({ROWS}) x(r)', 'create table log (client int, seq int)', 'create table ups (c int, n int)', 'create table batches (c int, seq int)', 'create table counts (c int, n int)'):
    got = ice(q); assert isinstance(got, list), got
end = time.time() + SECONDS
all_ = [threading.Thread(target=client, args=(k, ice)) for k in range(6)] + [threading.Thread(target=reader)]
if '--duckdb' in sys.argv: all_ += [threading.Thread(target=client, args=(k, duck)) for k in (6, 7)]
for t in all_: t.start()
for t in all_: t.join()

wants = {'select id, v from acc order by 1': sorted((i, added[i]) for i in range(ROWS)), 'select client, seq from log order by 1, 2': sorted(mine), 'select c, n from ups order by 1': sorted(upserts.items()),
         'select c, seq from batches order by 1, 2': sorted(batches), 'select c, n from counts order by 1': sorted(collections.Counter(c for c, s in batches if s > 0).items())}
if not batches: problems.append('no transaction got through')
for who, run in [('iceblood', ice)] + ([] if given('--mysql') else [('DuckDB', duck)]):
    for q, want in wants.items():
        got = run(q)
        got = [tuple(map(int, r)) for r in got[1:]] if isinstance(got, list) else got
        if got != want: problems.append(f'{who}: {q}: {str([x for x in got if x not in want] if isinstance(got, list) else got)[:300]} WANT {str([x for x in want if x not in got])[:300]}')
for p in problems[:8]: print('BAD', SEED, p)
print(f'seed {SEED}: {dict(done)}, {len(problems)} wrong')
for e, k in errors.most_common(4): print('  ', k, e)
if problems: print('kept', T, SPACE)
else:
    shutil.rmtree(T)
    if given('--postgres'): server('postgres', given('--postgres'), f'drop schema {SPACE} cascade')
    if given('--mysql'): server('mysql', given('--mysql'), f'drop database {SPACE}')
sys.exit(bool(problems))
