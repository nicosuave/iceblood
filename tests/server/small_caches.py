"""Many clients read the same files on a server whose cache of decompressed pages holds a part of them, some queries again and again: every answer has to be
DuckDB's, whichever pages come and go. [SEED [SECONDS [CACHE_MB]]]. Makes its own files and server."""
import http.client, os, random, socket, subprocess, sys, tempfile, threading, time
import duckdb, pyarrow as pa

A = sys.argv[1:] + [None] * 3
B, seed, seconds = os.environ['ICEBLOOD'], int(A[0] or 1), float(A[1] or 10)
R = random.Random(seed); C = R.choice; cache = A[2] or C(['1', '4', '12', '40'])
folder = tempfile.TemporaryDirectory(prefix='iceblood-caches-'); T = folder.name; db = duckdb.connect()
for f in range(6):
    db.execute(f"""copy (select i, (hash(i, {f}) % {C([50, 5000, 900000])})::bigint k, 'text-' || (hash(i, 9) % {C([20, 40000])}) t, case when i % 7 > 0 then (hash(i, 3) % 1000) / 4.0 end x,
        date '2020-01-01' + (i % 900)::int y from range({C([50000, 400000])}) r(i)) to '{T}/{f}.parquet' (row_group_size {C([20000, 122880])}, compression {C(['snappy', 'zstd', 'uncompressed'])})""")


def made():
    rows = f"'{T}/{C('012345*')}.parquet'" + C(['', f' where k < {R.randrange(9000)}', f" where t like '%{R.randrange(99)}'", f" where y between date '2020-03-01' and date '2020-0{R.randrange(4, 9)}-01'",
                                                f' where i % {C([3, 1000])} = 1', f" where t = 'text-{R.randrange(20)}'"])
    return C([f'select count(*), sum(k), min(t), max(y), sum(x) from {rows}', f'select t, count(*) n, sum(i) s from {rows} group by t order by n desc, t limit 7',
              f'select i, k, t, x from {rows} order by k, t, i, x limit 5', f'select count(distinct k), count(distinct t), max(x) from {rows}'])


def shown(rows): return [['NULL' if v is None else str(v) for v in r] for r in rows]


asked = [(q, shown(db.execute(q).fetchall())) for q in (made() for _ in range(120))]
with socket.create_server(('127.0.0.1', 0)) as s: PORT = s.getsockname()[1]
server = subprocess.Popen([B, 'serve', '--no-init', '--folder', T, '--allow-paths', '--cache-memory', cache, '--listen', f'127.0.0.1:{PORT}'], stderr=subprocess.DEVNULL)
for _ in range(100):
    try: socket.create_connection(('127.0.0.1', PORT), 1).close(); break
    except OSError: time.sleep(.1)
answers, bad, end = [0] * 8, [], time.time() + seconds


def client(k):
    r = random.Random(seed * 100 + k); c = http.client.HTTPConnection('127.0.0.1', PORT, timeout=100); often = r.sample(asked, 8)
    while time.time() < end:
        q, want = r.choice(often if r.random() < .6 else asked)
        try:
            c.request('POST', '/v1/query', q); a = c.getresponse(); body = a.read()
            got = shown(r.values() for r in pa.ipc.open_stream(body).read_all().to_pylist()) if a.status == 200 else body[-300:]
        except Exception as e:
            c.close(); got = repr(e)
        answers[k] += 1
        if got != want: bad.append((q, got[-300:], want[:3]))


try:
    crew = [threading.Thread(target=client, args=(k,)) for k in range(8)]
    for t in crew: t.start()
    for t in crew: t.join()
finally:
    server.terminate(); server.wait()
for b in bad[:5]: print('BAD', *b)
print(f'{seed}: {sum(answers)} answers with {cache} MB of cache, {len(bad)} bad')
sys.exit(bool(bad) or min(answers) == 0)
