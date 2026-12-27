"""Sorts, joins, groupings and windows of many clients at once, whose limits rise and fall while they run as others come and go: every answer has to be DuckDB's,
from rows in memory or in files. [SEED [SECONDS [CLIENTS [TOTAL_MB]]]]. Some clients leave, some queries are cancelled by that. Starts its own server."""
import decimal, http.client, os, random, socket, subprocess, sys, tempfile, threading, time
import duckdb, pyarrow as pa

A = sys.argv[1:] + [None] * 4
B, PORT, seed, seconds, clients, total = os.environ['ICEBLOOD'], 8129, int(A[0] or 1), float(A[1] or 20), int(A[2] or 8), A[3] or '1500'
R = random.Random(seed); folder = tempfile.mkdtemp(prefix='iceblood-memory-'); os.mkdir(f'{folder}/lake')
db = duckdb.connect(config={'temp_directory': f'{folder}/spill', 'memory_limit': '4GB'})
for k, n in enumerate([400_000, 1_500_000, 3_000_000]):
    db.execute(f"copy (select i, (hash(i) % {n // 3})::bigint k, 'name-' || (hash(i, 1) % {n // 2}) t, (hash(i, 2) % 1000)::int g, (hash(i, 3) % 1000000)::bigint v, repeat(chr((65 + i % 26)::int), 20) || i pad from range({n}) r(i)) to '{folder}/t{k}.parquet'")
db.execute(f"create macro t(n) as table select * from read_parquet('{folder}/t' || n || '.parquet')")
F = lambda k: f"'{folder}/t{k}.parquet'"
def made():
    a, b, m = R.randrange(3), R.randrange(2), R.randrange(2, 9); w = f'where v % {m} <> {R.randrange(m)}'
    return R.choice([
        f'select count(*) n, sum(hash(t) % 1000 * c) s, max(z) z from (select t, count(*) c, max(pad) z from {F(a)} {w} group by t)',
        f'select count(*) n, sum(c * (k % 97)) s from (select k, pad, count(*) c from {F(a)} {w} group by k, pad)',
        f'select count(*) n, sum(x.v * (y.v % 10)) s, max(x.pad) p, min(y.pad) q from {F(a)} x join {F(b)} y on x.k = y.k where x.v % {m} <> 1',
        f'select count(*) n, sum(x.i) s, count(y.t) c, max(y.pad) q from {F(a)} x left join (select * from {F(b)} {w}) y on x.t = y.t',
        f'select sum(r * (i % 1009)) s, max(pad) p from (select i, pad, row_number() over (order by v, pad) r from {F(a)} {w})',
        f'select sum(r * (i % 1009)) s, sum(length(pad)) p from (select i, pad, sum(v) over (partition by k order by i) r from {F(a)} {w})',
        f'select i, pad, v from {F(a)} {w} order by v desc, pad limit {R.choice([10, 50000])}',
        f'select t, count(*) n, sum(v) s from {F(a)} {w} group by t order by n desc, t limit 500',
        f'select count(distinct pad) d, count(distinct t) e, sum(distinct v) f from {F(a)} {w}',
        f'select k % 100 g, count(*) n, max(pad) p, median(v) m, count(distinct t) d from {F(a)} {w} group by 1 order by 1',
        f'select sum(i) s, count(*) n from {F(a)} x where not exists (select 1 from {F(b)} y where y.t = x.t and y.v < x.v)'])
ASKS = [made() for _ in range(40)]
norm = lambda rows: [tuple(float(v) if isinstance(v, (int, float, decimal.Decimal)) and abs(v) < 2 ** 53 else str(v) for v in r) for r in rows]
WANT = [norm(db.execute(q).fetchall()) for q in ASKS]; db.close()
def ask(q, leave=None):
    c = http.client.HTTPConnection('127.0.0.1', PORT, timeout=200); c.request('POST', '/v1/query', q)
    if leave is not None: time.sleep(leave); c.sock.shutdown(socket.SHUT_RDWR); c.close(); return None
    r = c.getresponse(); body = r.read(); c.close()
    if r.status != 200: raise RuntimeError(f'{r.status} {body[:300]}')
    return norm(tuple(x.values()) for x in pa.ipc.open_stream(body).read_all().to_pylist())
temp = f'{folder}/temp'; os.mkdir(temp)
server = subprocess.Popen([B, 'serve', '--no-init', '--folder', f'{folder}/lake', '--allow-paths', '--listen', f'127.0.0.1:{PORT}', '--temp', temp, '--total-memory', total, '--cache-memory', R.choice(['64', '300']), '--queries', str(R.choice([4, 8, 16]))], stderr=subprocess.DEVNULL)
bad, errors, done, files, stop = [], {}, [0], [0], [False]
try:
    for _ in range(100):
        try: socket.create_connection(('127.0.0.1', PORT), 1).close(); break
        except OSError: time.sleep(.1)
    def client(i):
        r = random.Random(f'{seed} {i}')
        while not stop[0]:
            k = r.randrange(len(ASKS)); leave = r.random() * .5 if r.random() < .1 else None
            try: got = ask(ASKS[k], leave)
            except (RuntimeError, OSError, http.client.HTTPException) as e:
                w = f'{type(e).__name__} {e}'[:200]; errors[w] = errors.get(w, 0) + 1; continue
            if leave is None: done[0] += 1
            if leave is None and got != WANT[k]: bad.append((ASKS[k], str(got)[:300], str(WANT[k])[:300]))
            # Now and then nearly all are gone, and the rest gets more.
            if r.random() < .15: time.sleep(r.random() * 3)
    ts = [threading.Thread(target=client, args=(i,), daemon=True) for i in range(clients)]
    for t in ts: t.start()
    end = time.time() + seconds
    while time.time() < end:
        time.sleep(.2); size = 0
        for at, _, names in os.walk(temp):
            for x in names:
                try: size += os.path.getsize(f'{at}/{x}')
                except OSError: pass
        files[0] = max(files[0], size)
    stop[0] = True
    for t in ts: t.join()
    print(f'{seed}: {done[0]} answers, at most {files[0] // 1000000} MB in files, {sum(errors.values())} failed, {len(bad)} bad')
    for e, n in list(errors.items())[:6]: print('  ', n, e)
    for b in bad[:4]: print('BAD', b)
finally:
    server.kill(); server.wait(); subprocess.run(['rm', '-r', folder])
sys.exit(bool(bad))
