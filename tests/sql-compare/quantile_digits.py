# quantile_digits.py BIN SEED N: `quantile_cont`, `median` and `mad` of doubles, integers, decimals and dates with many equal values, by
# groups, over all rows, over windows and as lists of shares, which must equal DuckDB's to the last bit. Needs duckdb.
import csv, io, os, random, re, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
T = tempfile.mkdtemp(prefix='iceblood-digits-')
C = duckdb.connect()
C.execute(f'select setseed({R.random()})')
C.execute(f"""copy (select i, (random() * 900)::int g, i * 7919 % 41 s, (random() * 3000)::int::double x, random() * 100 y, (i * 7919 % 41 * 13 + 0.1)::double z, (i // 7 % 3 * 1213 + 419)::double w, (random() * 9)::int k, (random() * 1000)::decimal(9, 2) d,
    case when i % 9 = 0 then null else (random() * 50)::int / 7.0 end n, date '2020-01-01' + (random() * 90)::int t from range(20000) r(i)) to '{T}/t.parquet' (row_group_size 5000)""")
SHARES = ['0.05', '0.1', '0.3', '0.5', '0.9', '0.99', '0', '1']


def share(): return R.choice(SHARES + [str(round(R.random(), 3))] * 4)


def one(over):
    c, only = R.choice('xyzwwkdnt'), R.choice(['', '', ' filter (where k > 4)'])
    if over: return f'{R.choice([f"quantile_cont({c}, {share()})", f"median({c})"])} over ({over})'
    return R.choice([f'quantile_cont({c}, {share()})', f'quantile_cont({c}, {share()})', f'median({c})', f'mad({c})' if c != 't' else 'median(t)', f'quantile_cont({c}, [{share()}, {share()}, {share()}]){only}[2]', f'percentile_cont({share()}) within group (order by {c} desc)'])


def query():
    t = f"from '{T}/t.parquet'"
    key = R.choice(['g', 's', 'g, k', 'i // 30', 'k', ''])
    if R.random() < .3:
        over = R.choice(['partition by g order by i rows between 7 preceding and current row', 'partition by g', 'partition by s order by i rows between 3 preceding and 4 following', 'partition by g order by i'])
        return f'select i, {", ".join(one(over) for _ in range(2))} {t} order by i'
    items = ', '.join(one('') for _ in range(R.choice([1, 2, 3])))
    return f'select {key}, {items} {t} group by {key} order by all' if key else f'select {items} {t}'


def plain(v):
    if v is None or v in ('', 'NULL'): return None
    try: return float(v)
    except (TypeError, ValueError): return re.sub(r'(\.\d*?)0+$', r'\1', str(v))


bad = 0
for i in range(N):
    q = query()
    want = [tuple(plain(v) for v in x) for x in C.execute(q).fetchall()]
    p = subprocess.run([BIN, '--folder', T, '--workers', str(R.choice([1, 4])), q], capture_output=True, text=True, timeout=120)
    got = [tuple(plain(v) for v in x) for x in list(csv.reader(io.StringIO(p.stdout.split('time_us')[0])))[1:] if x]
    if p.returncode or got != want: bad += 1; print('BAD', q, [x for x in zip(got, want) if x[0] != x[1]][:2], len(got), len(want), p.stderr[-300:], flush=True)
print(f'{seed}: {N} queries, {bad} bad')
sys.exit(bad > 0)
