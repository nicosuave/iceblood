# Differential test of groupings that spill: random keys (nullable, text, wide) and every kind of aggregate state under
# --memory 1, against DuckDB. BIN SEED N.
from place import TESTS
import sys, random, subprocess, duckdb, csv, io
B, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice; c = duckdb.connect()
for t in ['t1', 't3', 't4']: c.execute(f"create view {t} as from '{TESTS}/fuzz/lake/{t}.parquet'")
KEYS = ['id', 'id//3', 'id%700', 'k', 'g', 's', "s||id%50", 'd', 'b', 'case when id%5=0 then null else id end', "case when id%7>2 then s||id end", 'cast(id as decimal(38,0))*100000000000000000000', 'm']
VALUES = ['m', 'id', 'k', 'case when id%3=0 then null else id end', 'cast(id as decimal(38,0))*10000000000000000000000', 'id*0.5e0']
AGGS = ['count(*)', 'count({v})', 'sum({v})', 'min({v})', 'max({v})', 'avg({v})', 'min(s)', 'max(s)', 'min(d)', 'max(b)', 'arg_min(id, id)', 'arg_max(s, id)', 'arg_min(m, id)', 'first(s order by id)',
        'count(distinct {v})', 'count(distinct s)', 'sum({v}) filter (where id%4=1)', 'min(s) filter (where g=1)', 'bool_and(b)', 'stddev(id)']
def gen():
    keys = R.sample(KEYS, C([1, 1, 2, 2, 3])); aggs = [C(AGGS).replace('{v}', C(VALUES)) for _ in range(C([0, 1, 2, 4, 9]))]
    cols = ', '.join(f'{e} c{i}' for i, e in enumerate(keys + aggs)); by = ', '.join(map(str, range(1, len(keys) + 1)))
    by = C([by] * 5 + [f'rollup ({by})'])
    return f"select {cols} from {C(['t3'] * 8 + ['t1', 't4'])} {C(['', '', 'where id%2=0', 'where false'])} group by {by} {C(['', '', 'having count(*)>1'])}"
def norm(v):
    if v is None or v == 'NULL': return 'NULL'
    if isinstance(v, bool): return str(v).lower()
    try: return '%.9g' % float(v)
    except (ValueError, TypeError): return str(v)
ok = bad = refused = spilled = 0
for i in range(N):
    q = gen()
    try: want = sorted([norm(v) for v in x] for x in c.execute(q).fetchall())
    except duckdb.Error as e:
        refused += 1
        if refused < 3: print(str(e)[:200])
        continue
    r = subprocess.run([B, '--memory', '1', '--folder', f'{TESTS}/fuzz/lake', q], capture_output=True, text=True)
    got = sorted([norm(v) for v in (x or [''])] for x in list(csv.reader(io.StringIO(r.stdout)))[1:])
    if r.returncode or got != want:
        bad += 1; print('BAD', q, r.stderr[-500:], [x for x in got if x not in want][:2], [x for x in want if x not in got][:2], len(got), len(want), flush=True)
    else: ok += 1
    said = subprocess.run([B, '--memory', '1', '--folder', f'{TESTS}/fuzz/lake', 'explain analyze ' + q], capture_output=True, text=True).stdout
    spilled += 'written to temporary files' in said
print(seed, 'ok', ok, 'bad', bad, 'DuckDB refused', refused, 'spilled', spilled)
sys.exit(bool(bad))
