"""struct_pages.py BIN SEED N: random filters, UNNESTs and joins over lists of structs in files with small pages and a page index, against
DuckDB. The fields of such a list are columns of their own whose pages end at different rows, and a filter skips pages of each. Prints
how many pages were skipped, as a check that skips nothing shows nothing."""
import csv, io, os, random, subprocess, sys, tempfile
import duckdb, pyarrow as pa, pyarrow.parquet as pq

BIN, SEED, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(SEED); C = R.choice

def element():
    if R.random() < 0.1: return None
    return {'n': None if R.random() < 0.1 else R.randrange(50), 't': None if R.random() < 0.1 else C(['a', 'bb', 'long text ' * 3]) + str(R.randrange(20)),
            'h': None if R.random() < 0.1 else {'v': None if R.random() < 0.2 else R.randrange(2**40), 'l': C([None, [], [1], [2, None, 3]])}}

def lists(i): return None if R.random() < 0.05 else [element() for _ in range(C([0, 0, 1, 2, 3, 9]))]

def write(path, rows):
    inner = pa.struct([('v', pa.int64()), ('l', pa.list_(pa.int32()))])
    t = pa.table({'id': pa.array(range(rows), pa.int64()), 'k': pa.array([R.randrange(20) for _ in range(rows)], pa.int32()),
                  'day': pa.array([i * 40 // rows for i in range(rows)], pa.int32()),
                  's': pa.array([lists(i) for i in range(rows)], pa.list_(pa.struct([('n', pa.int32()), ('t', pa.string()), ('h', inner)])))})
    pq.write_table(t, path, write_page_index=True, row_group_size=C([rows, rows // 3]), data_page_size=C([500, 3000, 20000]), write_batch_size=C([64, 300]),
                   data_page_version=C(['1.0', '2.0']), use_dictionary=C([True, False, ['s.list.element.t']]))

def where():
    a = R.randrange(40)
    return C([f'day = {a}', f'day between {a} and {a + 2}', f'day in ({a}, {(a + 17) % 40})', f'id % 977 = {a}', f'k = {a % 20}', f'day = {a} and k < 5', f'id >= {a * 200} and id < {a * 200 + 7}', 'true'])

def query(f):
    x = C(["x.n", "x.h.v", "len(x.t)", "len(x.h.l)", "x.n + coalesce(x.h.v, 1) % 7"])
    w = where()
    return C([
        lambda: f"select count(*), count(x), sum({x}), min(x.t), max(x.h.v) from (select unnest(s) x from '{f}' where {w})",
        lambda: f"select x.n g, count(*), sum(x.h.v), max(x.t) from (select id, unnest(s) x from '{f}' where {w}) group by 1 order by 1 nulls last",
        lambda: f"select b.k, count(*), sum(x.n), min(x.t) from (select id, k, unnest(s) x from '{f}' where {w}) a join (select k, count(*) c from '{f}' group by 1) b on a.x.n = b.k group by 1 order by 1",
        lambda: f"select count(*), sum(a.id), sum(b.id), max(a.x.t) from (select id, unnest(s) x from '{f}' where {w}) a join '{f}' b on a.x.n = b.id and a.id >= b.day",
        lambda: f"select count(*), sum(len(s)), sum(s[1].n), max(s[2].t) from '{f}' where {w}",
        lambda: f"select id, s from '{f}' where {w} order by id limit 5",
    ])()

def norm(v): return 'NULL' if v is None else str(v)
c = duckdb.connect(); bad = skipped = 0
with tempfile.TemporaryDirectory() as d:
    files = []
    for i in range(6):
        files.append(f'{d}/f{i}.parquet'); write(files[-1], C([3000, 9000]))
    for i in range(N):
        q = query(C(files)); run = lambda s: subprocess.run([BIN, '--no-init', *C([[], ['--workers', '1']]), '--mode', 'csv', s], capture_output=True, text=True)
        want = [[norm(v) for v in r] for r in c.execute(q.replace(', s from', ', s::text from')).fetchall()]
        r = run(q.replace(', s from', ', s::text from')); got = list(csv.reader(io.StringIO(r.stdout)))[1:]
        if r.returncode or got != want: bad += 1; print('BAD', q, r.stderr[-300:], got[:2], want[:2], flush=True)
        r = subprocess.run([BIN, '--no-init', '--profile', q], capture_output=True, text=True); skipped += ' pages skipped' in r.stdout + r.stderr
print(f'seed {SEED}: {N} queries, {bad} wrong, {skipped} that skipped pages')
sys.exit(bool(bad))
