"""bench.py OUT LABEL=BIN ...: times iceblood builds and DuckDB on one machine, with CPU time and page faults of each process."""
import ctypes, os, platform, re, subprocess, sys, tempfile, time
import duckdb
WIN = os.name == 'nt'
ROWS = int(os.environ.get('ROWS', 1_000_000)); ONLY = os.environ.get('ONLY', ''); RUNS = int(os.environ.get('RUNS', 7))
WORKERS = [int(x) for x in os.environ.get('WORKERS', '4,1').split(',')]
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
out = open(sys.argv[1], 'w', encoding='utf8')
bins = [b.split('=', 1) for b in sys.argv[2:]]
src = open(root + '/tests/shapes/shapes.py', encoding='utf8').read().split('db = duckdb.connect()')[0]
sys.argv = ['shapes.py', 'x', '--rows', str(ROWS)]; space = {'__file__': root + '/tests/shapes/shapes.py'}; exec(src, space)
D = os.path.join(tempfile.gettempdir(), 'wt', str(ROWS)).replace('\\', '/'); os.makedirs(D + '/none', exist_ok=True)
db = duckdb.connect(); db.execute("set threads = 4; set TimeZone = 'UTC'")
for t, q in space['TABLES'].items():
    if not os.path.exists(f'{D}/{t}.parquet'): db.execute(f"copy ({q}) to '{D}/{t}.parquet' (format parquet)")
queries = [('aoc ' + n, q) for n, q in (
    ('count up 20000 turns', "with recursive r(n) as (select 1 union all select n + 1 from r where n < 20000) select sum(n) from r"),
    ('bfs 20 grids', "with recursive w as materialized (select k, (hash(k * 10007 + i) % 71)::int x, (hash(k * 20011 + i * 3) % 71)::int y from range(20) a(k), range(1200) b(i)), b(k, x, y, d) as (select k, 0, 0, 0 from range(20) a(k) union select b.k, b.x + dx, b.y + dy, d + 1 from b, (values (0, 1), (1, 0), (0, -1), (-1, 0)) m(dx, dy) where b.x + dx between 0 and 70 and b.y + dy between 0 and 70 and d < 160 and not exists (from w where w.k = b.k and w.x = b.x + dx and w.y = b.y + dy)) select count(*), sum(d) from b"),
    ('walk 300000 texts', "with recursive r(i, s, n) as (select i, md5(i::varchar), 0 from range(3000) t(i) union all select i, s[2:] || s[1], n + 1 from r where n < 100) select count(distinct s), max(n) from r"),
    ('split and cast', "select sum(x::int), count(*) from (select unnest(string_split(s, ' ')) x from (select string_agg(i::varchar, ' ') s from range(1000000) t(i) group by i // 20))"))]
for f in ('shapes', 'shop', 'reports'):
    for line in open(f'{root}/tests/shapes/{f}.sql', encoding='utf8'):
        if line.startswith('--') or ': ' not in line: continue
        n, q = line.strip().split(': ', 1)
        queries.append((f'{f} {n}', re.sub(r'\{([a-z])\}', lambda m: f"'{D}/{m[1]}.parquet'", q)))

if os.environ.get("SQL"): queries = [x for x in queries if re.search(os.environ["SQL"], x[1], re.I)]

class PMC(ctypes.Structure):
    _fields_ = [('cb', ctypes.c_uint32), ('faults', ctypes.c_uint32)] + [(n, ctypes.c_size_t) for n in ('peak', 'ws', 'a', 'b', 'c', 'd', 'commit', 'most')]
def spend(args):
    """Output, wall, user, system seconds, page faults, peak MB."""
    begin = time.perf_counter(); p = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if WIN:
        text = p.stdout.read(); p.wait(); wall = time.perf_counter() - begin
        k = ctypes.WinDLL('kernel32'); h = ctypes.c_void_p(int(p._handle)); ts = [ctypes.c_uint64() for _ in range(4)]
        k.GetProcessTimes(h, *[ctypes.byref(t) for t in ts])
        m = PMC(); m.cb = ctypes.sizeof(m); k.K32GetProcessMemoryInfo(h, ctypes.byref(m), m.cb)
        return p.returncode, text.decode(errors='replace'), wall, ts[3].value / 1e7, ts[2].value / 1e7, m.faults, m.peak / 1e6
    text = p.stdout.read(); _, status, u = os.wait4(p.pid, 0); wall = time.perf_counter() - begin; p.returncode = status
    return status, text.decode(errors='replace'), wall, u.ru_utime, u.ru_stime, u.ru_minflt, u.ru_maxrss / 1e3
def say(*a):
    line = '\t'.join(str(x) for x in a); print(line, flush=True); out.write(line + '\n'); out.flush()
for name, q in queries:
    if not re.search(ONLY, name): continue
    for w in WORKERS:
        took = []
        try:
            db.execute(f'set threads = {w}')
            for _ in range(RUNS):
                begin = time.perf_counter(); db.execute(q).fetchall(); took.append((time.perf_counter() - begin) * 1000)
                if sum(took) > 3000: break
            say('R', name, w, 'duckdb', f'{min(took):.2f}', f'{sorted(took)[len(took) // 2]:.2f}')
        except Exception as e: say('X', name, w, 'duckdb', str(e)[:100].replace('\n', ' '))
        for label, b in bins:
            rc, text, wall, user, system, faults, peak = spend([b, '--no-init', '--folder', D + '/none', '--workers', str(w), '--repeat', str(RUNS), q])
            ms = [int(x) / 1000 for x in re.findall(r'time_us=(\d+)', text)]
            if rc or not ms: say('X', name, w, label, text[-200:].replace('\n', ' ')); continue
            say('R', name, w, label, f'{min(ms):.2f}', f'{sorted(ms)[len(ms) // 2]:.2f}', f'{wall * 1000:.0f}', f'{user * 1000:.0f}', f'{system * 1000:.0f}', faults, f'{peak:.0f}')
