"""pressure.py ICEBLOOD SEED SECONDS [CACHE_MB LIMIT_MB]: a server whose block cache has to give memory back while queries run. It
shares a memory cgroup of LIMIT_MB with a process that takes and frees most of what is left, over and over. Three clients ask random
queries over 650 MB of Parquet, whose answers DuckDB gave before. No answer may differ and no query fail. Prints the resident memory of the
server's processes and how many processes the system killed for lack of memory. CACHE_MB 0, the default, leaves --memory and
--cache-memory at their defaults. Otherwise --memory is 1200, and the two can be more than the cgroup has, which kills engines by design.
Linux as root, with cgroup v1 or v2. PRESSURE_DATA=DIR keeps the tables for the next run."""
import http.client, os, random, signal, socket, subprocess, sys, tempfile, threading, time
import duckdb, pyarrow as pa
BIN, SEED, SECONDS = os.path.abspath(sys.argv[1]), int(sys.argv[2]), float(sys.argv[3])
CACHE, LIMIT = [int(x) for x in (sys.argv[4:6] + ['0', '1500'][len(sys.argv[4:6]):])]
R, C1 = random.Random(SEED), '/sys/fs/cgroup/memory'
GROUP = (C1 if os.path.exists(C1) else '/sys/fs/cgroup') + f'/iceblood-{os.getpid()}'
HOG = """
import mmap, random, sys, time
r = random.Random(int(sys.argv[1])); limit = int(sys.argv[2]); group = sys.argv[3]
def left():
    used = int(open(group + '/' + sys.argv[4]).read()); st = dict(x.split() for x in open(group + '/memory.stat'))
    return limit - used + int(st.get('total_inactive_file', st.get('inactive_file', 0)))
while True:
    n = max(left() - r.choice([200, 300, 500]) * 2**20, 0); m = mmap.mmap(-1, max(n, 4096)); step = r.choice([2**21, 2**24, 2**26]); nap = r.choice([0, .001, .01])
    for at in range(0, n - 4096, 4096):
        if at % step == 0:
            time.sleep(nap)
            if left() < 180 * 2**20: break
        m[at] = 1
    time.sleep(r.choice([0, .1, 1])); m.close(); time.sleep(r.choice([0, .3, 3]))
"""
T = os.environ.get('PRESSURE_DATA') or tempfile.mkdtemp(prefix='pressure-')
db = duckdb.connect(config={'memory_limit': '4GB'})
if not os.path.exists(T + '/t7.parquet'):
    os.makedirs(T, exist_ok=True)
    for k in range(8): db.execute(f"copy (select i + {k} * 1500000 i, hash(i, {k}) % 1000 g, hash(i, {k}, 1) h, (hash(i, {k}, 2) % 1000000)::int p, md5((i * 8 + {k})::varchar) s, case when i % 9 = 0 then null else random() end d from range(1500000) r(i)) to '{T}/t{k}.parquet' (row_group_size 150000)")
print('data', sum(os.path.getsize(f'{T}/{f}') for f in os.listdir(T)) >> 20, 'MB', flush=True)


def query():
    t = f"'{T}/t{R.choice(['*', '*', R.randrange(8), '[0-3]'])}.parquet'"; a = R.randrange(12000000); n = R.choice([1000, 300000, 4000000])
    return R.choice([f"select count(*)::bigint, sum(h % 1000003)::bigint, max(s) from {t} where i between {a} and {a + n}", f"select g::bigint, count(*)::bigint, min(s), sum(p)::bigint from {t} where g < {R.choice([5, 1000])} group by 1 order by 1",
                     f"select i::bigint, s from {t} where p = {R.randrange(1000000)} order by 1", f"select s, i::bigint from {t} order by 1 limit {R.choice([5, 500])}", f"select count(distinct p)::bigint, min(h)::varchar, max(h)::varchar, count(d)::bigint from {t}",
                     f"select count(*)::bigint, sum(length(a.s))::bigint from {t} a join {t} b on a.i = b.i + 1 where b.p < {R.choice([500, 50000])}"])


asks = [(q, db.execute(q).fetchall()) for q in (query() for _ in range(60))]
db.close()
os.mkdir(GROUP)
v1 = GROUP.startswith(C1)
open(GROUP + ('/memory.limit_in_bytes' if v1 else '/memory.max'), 'w').write(str(LIMIT << 20))
join = lambda: open(GROUP + '/cgroup.procs', 'w').write(str(os.getpid()))
with socket.socket() as s: s.bind(('127.0.0.1', 0)); PORT = s.getsockname()[1]
server = subprocess.Popen([BIN, 'serve', '--no-init', '--allow-paths', '--listen', f'127.0.0.1:{PORT}', *(['--cache-memory', str(CACHE), '--memory', '1200'] if CACHE else []), '--queries', '2'], stderr=open(T + '/server.log', 'w'), preexec_fn=join)
time.sleep(1)
wrong = done = 0; sizes = []; errors = []; end = time.time() + SECONDS


def tree(p):
    out = [p]
    for t in os.listdir(f'/proc/{p}/task'):
        for x in open(f'/proc/{p}/task/{t}/children').read().split(): out += tree(int(x))
    return out


def client(seed):
    global wrong, done
    r = random.Random(seed)
    while time.time() < end:
        q, want = r.choice(asks)
        try:
            c = http.client.HTTPConnection('127.0.0.1', PORT, timeout=120); c.request('POST', '/v1/query', q); a = c.getresponse(); b = a.read()
            if a.status != 200: errors.append(b[:200]); print('ERROR', q, b[:300], flush=True); continue
            t = pa.ipc.open_stream(b).read_all(); got = list(zip(*(x.to_pylist() for x in t.columns)))
        except Exception as e: errors.append(e); print('LOST', q, repr(e)[:200], flush=True); time.sleep(1); continue
        done += 1
        if got != want: wrong += 1; print('BAD', q, str(got)[:200], str(want)[:200], flush=True)


ts = [threading.Thread(target=client, args=(SEED * 10 + k,)) for k in range(3)]
for t in ts: t.start()
time.sleep(min(8, SECONDS / 4))
hog = subprocess.Popen([sys.executable, '-c', HOG, str(SEED), str(LIMIT << 20), GROUP, 'memory.usage_in_bytes' if v1 else 'memory.current'], preexec_fn=join)
while time.time() < end:
    try: sizes.append(sum(int(open(f'/proc/{p}/statm').read().split()[1]) * 4096 for p in tree(server.pid)) >> 20)
    except OSError: pass
    time.sleep(.1)
for t in ts: t.join()
alive, hogged = server.poll() is None, hog.poll() is None
if hogged: hog.kill()
hog.wait(); server.send_signal(signal.SIGTERM); server.wait()
killed = [x.split()[1] for x in open(GROUP + ('/memory.oom_control' if v1 else '/memory.events')) if x.startswith('oom_kill ')]
time.sleep(.3); os.rmdir(GROUP)
print('MB each 2 s:', sizes[::20])
print(f'seed {SEED}: {done} answers, {wrong} wrong, {len(errors)} errors, server {"alive" if alive else "DEAD"}, other {"alive" if hogged else "killed"}, {min(sizes)} to {max(sizes)} MB, {killed} killed by the system')
sys.exit(wrong > 0 or not alive or bool(errors))
