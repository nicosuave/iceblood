# A folder of Parquet files that are replaced between the queries of one server, whose column bounds iceblood keeps by path,
# size, times and inode: filters, MIN/MAX, top-N, joins against DuckDB.   replaced_files.py BIN SEED ROUNDS
import sys, os, random, subprocess, tempfile, duckdb, math, http.client, socket, time, pyarrow as pa
B, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]); R = random.Random(seed); C = R.choice
def port():
    with socket.socket() as s: s.bind(('127.0.0.1', 0)); return s.getsockname()[1]
with tempfile.TemporaryDirectory(prefix='fbounds-') as d:
    c = duckdb.connect(config={'threads': 2}); p = port(); os.mkdir(d + '/lake'); os.mkdir(d + '/f')
    sv = subprocess.Popen([B, 'serve', '--no-init', '--allow-writes', '--allow-paths', '--folder', d + '/lake', '--listen', f'127.0.0.1:{p}', *C([[], ['--memory', '200']])], stdout=open(d + '/log', 'w'), stderr=subprocess.STDOUT)
    for _ in range(100):
        try: socket.create_connection(('127.0.0.1', p), 1).close(); break
        except OSError: time.sleep(.05)
    def ask(q):
        h = http.client.HTTPConnection('127.0.0.1', p, timeout=60); h.request('POST', '/v1/query', q.encode(), {'Accept': 'text/csv'}); r = h.getresponse(); b = r.read(); h.close(); return r.status, b
    def rows(b):
        if b[:1] == b'{': return b.decode()[:300]
        t = pa.ipc.open_stream(b).read_all(); return sorted([str(v) for v in r] for r in zip(*[x.to_pylist() for x in t.columns]))
    def write(k, how):
        n = C([1, 50, 3000]); lo = R.randrange(-500, 5000); st = C([1, 3, 1000])
        q = f"""select {lo} + i * {st} a, case when {R.randrange(4)} = 0 then null else 't' || ({lo} + i) end t, ({lo} + i)::double / {C([3, 7])} f, date '2020-01-01' + ({lo} + i % 300)::int dt,
          case when i % {C([2, 5, 10**9])} = 1 then null else i % 10 end z, {C(["'nan'::double", 'i::double', 'null::double'])} nn, ({lo} + i)::decimal(12,2) / 4 dc, 'É' || ({lo}+i) as "Ét", {k} fk, i % 2 = 0 b from range({n}) r(i)"""
        o = f'{d}/f/p{k}.parquet'; to = o if how == 'over' else f'{d}/tmp.parquet'
        old = os.stat(o) if os.path.exists(o) else None
        if how == 'over' and old: os.remove(o)
        c.execute(f"copy ({q}) to '{to}' (row_group_size {C([2048, 100000])}, compression {C(['uncompressed', 'snappy'])})")
        if how != 'over': os.replace(to, o)
        if how == 'time' and old: os.utime(o, ns=(old.st_atime_ns, old.st_mtime_ns))
    F = C([3, 12, 80])
    for k in range(F): write(k, 'over')
    def cond():
        v = R.randrange(-600, 6000); o = C(['<', '>', '=', '<=', '>=', '<>'])
        return C([f'a {o} {v}', f"t {o} 't{v}'", f'f {o} {v}/3.0', f"dt {o} date '2020-01-01' + {v}", f'z {o} {v % 12}', 'z is null', 'z is not null', 'nn is null', f'nn {o} {v}', "nn = 'nan'::double", f'dc {o} {v} / 4.0', f'a between {v} and {v + 900}', f'a in ({v}, {v + 1}, {v + 700})', f"t like 't{v // 100}%'", f'a % 7 = {v % 7}', f"\"Ét\" {o} 'É{v}'", f'fk {o} {v % F}', 'b', f'a + 1 {o} {v}', f'a::varchar = \'{v}\'', f"t in ('t{v}', 't{v+3}')"])
    bad = 0; S = f"read_parquet('{d}/f/*.parquet')"
    for i in range(N):
        for _ in range(C([0, 1, 1, 3])): write(R.randrange(F), C(['over', 'replace', 'time']))
        if R.random() < .1 and len(os.listdir(d + '/f')) > 2: os.remove(d + '/f/' + C(sorted(os.listdir(d + '/f'))))
        w = C([cond(), f'{cond()} and {cond()}', f'({cond()} or {cond()}) and {cond()}', f'not ({cond()})', 'true']); k = R.randrange(7); x = C(['a', 't', 'f', 'dt', 'z', 'nn', 'dc', 'fk', '"Ét"', 'b'])
        q = [f'select count(*), min({x}), max({x}), count({x}), sum(a) from {S} where {w}', f'select min({x}), max({x}), min(a), max(t) from {S}', f"select {x}, a, fk from {S} where {w} order by {x} {C(['', 'desc', 'nulls first', 'desc nulls last'])}, a, fk, f, t limit {C([1, 10, 100])}",
             f'select fk, count(*), max({x}) from {S} where {w} group by fk', f'select count(*), sum(l.a) from {S} l join (select a, min(fk) fk from {S} where {w} group by a) r on l.a = r.a and l.fk = r.fk', f'select count(*) from {S} where {w}', f'select distinct {x} from {S} where {w}'][k]
        try: want = sorted([str(v) for v in r] for r in c.execute(q).fetchall())
        except Exception as e: print('DUCKDB', str(e)[:100]); continue
        for turn in range(2):
            s, b = ask(q); got = rows(b)
            if got != want:
                try: near = len(got) == len(want) and all(a == b or math.isclose(float(a), float(b), rel_tol=1e-9) for g, e in zip(got, want) for a, b in zip(g, e))
                except ValueError: near = False
                if near: continue
                bad += 1; print('BAD', seed, i, turn, s, str(got)[:200], str(want)[:200], '|', q.replace(d, ''), flush=True); break
    sv.terminate(); print(f'{seed}: {N} queries, {F} files, {bad} bad')
sys.exit(bool(bad))
