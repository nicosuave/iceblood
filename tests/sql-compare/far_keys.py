# far_keys.py BIN SEED N: quantiles and lists of groups whose keys are few and far apart, or just too many for that, against DuckDB.
# For pkg/exec/few_values.blood. Needs duckdb.
import csv, io, os, random, re, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
T = tempfile.mkdtemp(prefix='iceblood-far-')
os.mkdir(T + '/none')
C = duckdb.connect()
C.execute(f'select setseed({R.random()})')
# `sorted` has long runs of one key, `ends` both ends of its type, `many` one value more than are numbered.
C.execute("""create table b as select timestamp '1969-11-01' + interval (floor(random() * 90 * 86400)) second ts, timestamp '2020-01-01' + interval (i // 100) minute sorted,
    case i % 5 when 0 then null when 1 then 9223372036854775807 when 2 then -9223372036854775808 else i % 7 end ends, (i % 1025) * 1000000007 many, (i % 40) * 1000000007 ids, 'k' || i % 30 t, (i % 12)::decimal(12, 2) * 90000000 d,
    case when random() < .1 then null else floor(random() * 1000) end::int v, (floor(random() * 1000) / 8)::double f, i from range(120000) x(i)""")
C.execute(f"copy b to '{T}/b.parquet' (row_group_size 30000)")
KEYS = ["date_trunc('day', ts)", "date_trunc('month', ts)", "date_trunc('hour', ts)", "date_trunc('day', sorted)", "date_trunc('week', ts)", 'ends', 'many', 'ids', 't', 'd', 'case when i % 3 = 0 then null else ids end', 'ts::date']
AGGS = ['median(v)', 'quantile_cont(f, 0.9)', 'quantile_disc(v, 0.25)', 'quantile_cont(v, [0.1, 0.5])', 'median(f) filter (where v > 300)', 'count(distinct v)', 'sum(i)', 'list_sum(list(v order by i))', 'len(list(distinct v))', 'max(f)', 'list(i order by i desc)[1:3]']


def plain(v):
    if v is None or v in ('', 'NULL'): return 'NULL'
    v = str(v)
    # Interpolated doubles may differ in their last digit, in lists too.
    if v[0] == '[': return re.sub(r'\d+\.\d+', lambda m: '%.9g' % float(m[0]), v)
    return '%.9g' % float(v) if re.fullmatch(r'-?\d+(\.\d+)?(e[-+]?\d+)?', v) else v


bad = 0
for i in range(N):
    keys, aggs = R.sample(KEYS, R.choice([1, 1, 2])), R.sample(AGGS, R.choice([1, 2, 3]))
    where = R.choice(['', '', ' where v < 500', ' where i < 200', " where ts < timestamp '1970-01-02'", ' where ends is null'])
    q = f"select {', '.join(f'({k})::varchar' for k in keys)}, {', '.join(aggs)} from b{where} group by {', '.join(keys)}"
    want = sorted(tuple(plain(v) for v in x) for x in C.execute(q).fetchall())
    p = subprocess.run([BIN, '--folder', T + '/none', q.replace('from b', f"from '{T}/b.parquet' b")], capture_output=True, text=True, timeout=120)
    got = sorted(tuple(plain(v) for v in x) for x in list(csv.reader(io.StringIO(p.stdout.split('time_us')[0])))[1:] if x)
    if p.returncode or got != want: bad += 1; print('BAD', q, [x for x in got if x not in want][:3], [x for x in want if x not in got][:3], p.stderr[-300:], flush=True)
print(f'{seed}: {N} queries, {bad} bad')
sys.exit(bad > 0)
