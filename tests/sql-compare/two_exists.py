# Pairs of EXISTS and NOT EXISTS over one table that differ in their filters (TPC-H Q21), with nulls and repeated keys on both
# sides, against DuckDB and `--without fuse`. Prints how many queries it saved a scan. BIN SEED N
from place import TESTS
import sys, random, subprocess, duckdb, csv, io, os, re
B, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice; c = duckdb.connect()
D = f'{TESTS}/two-exists'
if not os.path.exists(D):
    os.makedirs(D)
    c.execute(f"""copy (select nullif(i * 7 % 90, 3) k, i % 2 j, nullif(hash(i) % 4, 1)::bigint s, (hash(i + 1) % 5)::bigint a, nullif(hash(i + 2) % 6, 5)::bigint b,
        date '2020-01-01' + (hash(i + 3) % 3)::int d, ((hash(i + 4) % 3) / 2)::double x, 'n' || hash(i + 5) % 3 t from range(260) t(i)) to '{D}/l.parquet'""")
    c.execute(f"""copy (select i id, nullif(i % 100, 7) k, i % 2 j, nullif(hash(i + 9) % 4, 2)::bigint s, date '2020-01-01' + (hash(i + 8) % 3)::int d,
        ((hash(i + 7) % 3) / 2)::double x, 'n' || hash(i + 6) % 3 t from range(400) t(i)) to '{D}/o.parquet'""")
L, O = f"'{D}/l.parquet'", f"'{D}/o.parquet'"


def query():
    on = C([['k'], ['k'], ['k'], ['k', 'j']])
    links = [f'l.{k} = o.{k}' for k in on]
    links += C([['l.s <> o.s']] * 5 + [[], [], ['o.d <> l.d'], ['l.x <> o.x'], ['l.t <> o.t'], ['l.s <> o.s', 'l.d <> o.d'], ['l.s < o.s'], ['l.s <> o.s + 1']])
    base = C([[], [], [], ['l.a > 0'], ['l.b < 4', 'l.a < l.b + 3']])
    more = C([['l.a < l.b']] * 4 + [['l.a <> l.b', 'l.a + l.b > 3'], ['l.a = 2'], ['l.a <= l.b or l.b is null'], []])
    def side(filters):
        all = links + filters
        R.shuffle(all)
        return f"exists (select {C(['*', '1', 'l.k'])} from {L} l where {' and '.join(all)})"
    wide, narrow = side(base), side(base + more)
    if R.random() < .1: narrow = side(more)
    where = [C(['', '', '', 'not ']) + wide, C(['not ', 'not ', 'not ', '']) + narrow]
    if R.random() < .15: where.append(f"exists (select 1 from {L} l where l.k = o.k and l.a = 1)")
    if R.random() < .4: where.append(C(['o.id < 200', 'o.d > date \'2020-01-01\'', 'o.s = 0']))
    tables = f'{O} o'
    if R.random() < .3: tables, _ = f"{O} o, {O} p", where.append('p.id = o.k')
    R.shuffle(where)
    out = C(['o.id', 'o.id, o.s', 'count(*), sum(o.id)', 'o.k, count(*)'])
    return f"select {out} from {tables} where {' and '.join(where)}{' group by o.k' if out.startswith('o.k,') else ''}"


def ours(q, *flags):
    r = subprocess.run([B, '--no-init', '--stats', *flags, q], capture_output=True, text=True)
    if r.returncode: return r.stderr[-300:], 0
    return sorted(list(csv.reader(io.StringIO(r.stdout)))[1:]), len(re.findall(r'^scan .*rows read', r.stderr, re.M))


ok = bad = saved = 0
for _ in range(N):
    q = query()
    want = sorted(['NULL' if v is None else str(v) for v in x] for x in c.execute(q).fetchall())
    (got, scans), (other, more) = ours(q), ours(q, '--without', 'fuse')
    saved += scans < more
    if got == want == other: ok += 1
    else: bad += 1; print('BAD', q, '\n  ', str(got)[:300], '\n  ', str(want)[:300], '\n  ', str(other)[:300], flush=True)
print(seed, 'ok', ok, 'bad', bad, 'with a scan less', saved)
sys.exit(bool(bad))
