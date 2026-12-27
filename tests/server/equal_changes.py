"""Equal queries that run once, beside changes of every kind that they could miss: each reader asks for a number that a writer raises by UPDATE, MERGE, DELETE
and INSERT in a transaction, CREATE OR REPLACE of a table or view, a view below a view, DROP and CREATE, renamed columns, or a new Parquet file.
No answer may be older than its question, or have a number that nobody has begun to write. [SEED [SECONDS]]. Starts its own server."""
import http.client, json, os, random, socket, subprocess, sys, tempfile, threading, time
import pyarrow as pa

B, PORT, seed, seconds = os.environ['ICEBLOOD'], 8127, int((sys.argv + ['1'])[1]), float(sys.argv[2] if len(sys.argv) > 2 else 15)
R = random.Random(seed); folder = tempfile.mkdtemp(prefix='iceblood-equal-')


def post(path, body='', headers={}):
    c = http.client.HTTPConnection('127.0.0.1', PORT, timeout=120)
    c.request('POST', path, body, headers)
    r = c.getresponse(); got = r.read(); c.close()
    if r.status != 200: raise RuntimeError(f'{r.status} {got[:300]}')
    return got


def ask(sql, headers={}):
    got = post('/v1/query', sql, headers)
    return pa.ipc.open_stream(got).read_all().to_pylist() if got else []


def session(*sqls):
    """The statements in one transaction."""
    h = {'Iceblood-Transaction': json.loads(post('/v1/transaction'))['id']}
    for s in sqls: ask(s, h)
    post('/v1/transaction/commit', headers=h)


def apart(*sqls):
    for s in sqls: ask(s)


P = f'{folder}/plain.parquet'
# What makes it, what raises it to {n}, and what reads it.
KINDS = {
    'update': (['create table a1 as select 0 x'], lambda n: ask(f'update a1 set x = {n}'), '(select max(x) from a1)'),
    'merge': (['create table a2 as select 1 k, 0 x'], lambda n: ask(f'merge into a2 using (select 1 k, {n} x) s on a2.k = s.k when matched then update set x = s.x'), '(select max(x) from a2)'),
    'both': (['create table a3 as select 0 x'], lambda n: session('delete from a3', f'insert into a3 values ({n})'), '(select max(x) from a3)'),
    'table': (['create table a4 as select 0 x'], lambda n: ask(f'create or replace table a4 as select {n} x'), '(select max(x) from a4)'),
    'view': (['create view a5 as select 0 x'], lambda n: ask(f'create or replace view a5 as select {n} x'), '(select max(x) from a5)'),
    'below': (['create view a6 as select 0 x', 'create view b6 as select x from a6'], lambda n: ask(f'create or replace view a6 as select {n} x'), '(select max(x) from b6)'),
    'over': (['create table a7 as select 0 x', 'create view b7 as select x from a7'], lambda n: ask(f'update a7 set x = {n}'), '(select max(x) from b7)'),
    'column': (['create table a8 as select 0 x, 0 y'], lambda n: apart(f'update a8 set y = {n}', 'alter table a8 drop column x', 'alter table a8 rename column y to x', 'alter table a8 add column y int'), '(select max(x) from a8)'),
    'file': ([f"copy (select 0 x) to '{P}'"], lambda n: ask(f"copy (select {n} x) to '{P}'"), f"(select max(x) from '{P}')"),
}
os.mkdir(f'{folder}/lake')
server = subprocess.Popen([B, 'serve', '--no-init', '--folder', f'{folder}/lake', '--allow-writes', '--allow-paths', '--listen', f'127.0.0.1:{PORT}', '--queries', str(R.choice([2, 3]))], stderr=subprocess.DEVNULL)
try:
    for _ in range(100):
        try: socket.create_connection(('127.0.0.1', PORT), 1).close(); break
        except OSError: time.sleep(.1)
    ask('create table big as select range a, hash(range) c from range(3000000)')
    for make, _, _ in KINDS.values():
        for s in make: ask(s)
    done = {k: 0 for k in KINDS}; begun = dict(done); bad, errors, reads, stop = [], {}, [0], [False]
    # Heavy enough to be waited for, more or less long.
    HEAVY = [f'(select sum(hash(c + a) % {m}) from big{w})' for m, w in ((7, ''), (9, ' where a < 1500000'))]
    def write(k):
        r = random.Random(f'{seed} {k}')
        while not stop[0]:
            begun[k] += 1
            try: KINDS[k][1](begun[k])
            except RuntimeError as e: errors[f'write {k}: {e}'] = 1; continue
            done[k] = begun[k]
            time.sleep(r.choice([0, .02, .1, .4]))
    def read(i):
        r = random.Random(f'{seed} {i}')
        while not stop[0]:
            ks = r.choice([[k] for k in KINDS] + [['update', 'view'], ['below', 'table']]); least = [done[k] for k in ks]
            try: got = ask(f'select {", ".join(f"{KINDS[k][2]} {k}_x" for k in ks)}, {HEAVY[len(ks[0]) % 2]} s')[0]
            except RuntimeError as e: errors[f'read {ks}: {e}'] = 1; continue
            reads[0] += 1
            for k, l in zip(ks, least):
                if got[f'{k}_x'] is None or not l <= got[f'{k}_x'] <= begun[k]: bad.append((k, l, got, begun[k]))
            time.sleep(r.random() * .02)
    ts = [threading.Thread(target=write, args=(k,), daemon=True) for k in KINDS] + [threading.Thread(target=read, args=(i,), daemon=True) for i in range(20)]
    for t in ts: t.start()
    time.sleep(seconds); stop[0] = True
    for t in ts: t.join()
    print(f'{seed}: {reads[0]} reads, writes {done}, {len(errors)} kinds of error, {len(bad)} bad')
    for e in list(errors)[:6]: print('  ', e[:300])
    for b in bad[:6]: print('BAD', b)
finally:
    server.kill(); server.wait(); subprocess.run(['rm', '-r', folder])
sys.exit(bool(bad))
