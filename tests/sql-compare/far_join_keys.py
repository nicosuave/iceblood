# far_join_keys.py BIN SEED N: joins, IN, SEMI and ANTI joins with a few BIGINT keys near the ends of the type, past 2^53 and around 0, on Parquet
# files of dense numbers there, against DuckDB. Such keys can be the same double, so that a bound computed in doubles keeps rows between them.
# 3,000 queries take 20 seconds. Needs duckdb.
import collections, os, random, sys, tempfile
import duckdb
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'oracles'))
import engines

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice
MOST = 2**63 - 1
NEAR = [-2**63, 2**63 - 400, 2**53, -2**53 - 150, 4 * 10**17, 0, -200, 2**62, -2**62]
D = duckdb.connect()


def keys():
    out = []
    for b in R.sample(NEAR, C([1, 1, 1, 2, 3])):
        at = b + R.randrange(380)
        out += [min(at + R.randrange(C([3, 12, 120])), MOST) for _ in range(C([1, 2, 3, 5, 40]))]
    if R.random() < .3: out += R.sample(out, min(2, len(out)))
    return out


def query(files):
    ks = keys()
    rows = ', '.join(f'({k})' for k in ks) + C(['', '', '', '', ', (null)'])
    t, u, v = f"'{C(files)}' t", f"'{C(files)}' u", f'(values {rows}) v(b)'
    ways = [f'{t} where k in (select b from {v})', f'{t} where k in ({", ".join(map(str, ks))})', *[f'{t} {how} join {v} on t.k = b' for how in ('', 'semi', 'anti')],
            f'{t} join (select distinct b from {v}) v on t.k = b join {u} on u.k = t.k']
    if MOST not in ks: ways.append(f'{t} join {v} on t.k = b + 1')
    return f'select count(*), min(t.k), max(t.k) from {C(ways)}'


with tempfile.TemporaryDirectory(prefix='iceblood-far-') as d:
    files = []
    for f in range(4):
        rows = [min(b + i, MOST) for b in NEAR for i in range(400) if R.random() < .8]
        R.shuffle(rows)
        D.execute('create or replace table t as select unnest(?::bigint[]) k', [rows])
        files.append(f'{d}/{f}.parquet')
        D.execute(f"copy (from t {'order by k' if f % 2 else ''}) to '{files[f]}' (row_group_size 2048)")
    S = engines.Session('far keys', BIN, [], [])
    seen = collections.Counter()
    for _ in range(N):
        q = query(files)
        want = D.execute(q).fetchall()
        try: got = [tuple(r) for r in S.rows(q)]
        except (engines.Refused, engines.Broken) as e: got = str(e)[:300]
        seen['same' if want == got else 'WRONG'] += 1
        if want != got: print(f'--- WRONG\n{q[:1500]}\n  DuckDB   {want}\n  iceblood {got}')
    S.close()
print(seed, dict(seen))
sys.exit(1 if seen['WRONG'] else 0)
