# Aggregates over a table joined to a grouping of itself (TPC-H Q18), with keys that repeat and are null on both sides, against
# DuckDB and against iceblood without `early-groups`. Prints how many queries it saved a scan. BIN SEED N
from place import TESTS
import sys, random, subprocess, duckdb, csv, io, os, re
B, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice; c = duckdb.connect()
D = f'{TESTS}/regrouped'
if not os.path.exists(D):
    os.makedirs(D)
    c.execute(f"copy (select nullif(i * 7 % 40, 3) k, i % 3 j, nullif(i % 11, 4) v, (i % 17)::decimal(9,2) / 4 p, 'n' || i % 5 s from range(400) t(i)) to '{D}/l.parquet'")
    c.execute(f"copy (select nullif(i % 50, 5) k, i % 4 j, i % 13 w, i % 7 c from range(120) t(i)) to '{D}/o.parquet'")
    c.execute(f"copy (select nullif(i % 6, 2) c, i % 3 g from range(9) t(i)) to '{D}/c.parquet'")
L, O, K = (f"'{D}/{n}.parquet'" for n in 'loc')


def agg(t):
    return C([f'sum({t}v)', f'sum({t}v)', f'sum({t}p)', 'count(*)', f'count({t}v)', f'min({t}v)', f'max({t}p)', f'max({t}s)', f'sum({t}v + {t}k)', f'count({t}k)', f'min({t}v - {t}p)'])


def query():
    keys = C([['k'], ['k'], ['k'], ['k', 'j']])
    where = C(['', '', '', 'v > 3', "s <> 'n2'", 'k < 25'])
    having = C(['', f" having {agg('')} {C(['is not null', 'is null'])}", ' having sum(v) > 40', ' having count(*) > 9 and min(p) < 1', ' having sum(p) > 18', ' having max(v) > 9'])
    grouping = f"from {L}{' where ' + where if where else ''} group by {', '.join(keys)}{having}"
    tables, on = [f'{O} o', f'{L} l'], [f'o.{k} = l.{k}' for k in keys]
    if R.random() < .2: on.pop()
    if R.random() < .1: on.append('l.v < o.w')
    if where and R.random() < .8: on.append(re.sub(r'\b([vsk])\b(?= [<>])', r'l.\1', where))
    if R.random() < .4: tables.append(f'{K} c'); on.append('c.c = o.c')
    side, extra = C('ol'), ''
    if R.random() < .6:
        on.append(f"{side}.k in (select k {grouping})" if len(keys) == 1 else f"({side}.k, {side}.j) in (select k, j {grouping})")
    else:
        tables.append(f"(select {', '.join(keys)}, {agg('')} a, count(*) n {grouping}) x")
        on += [f'x.{k} = {C([side, "o", "l"])}.{k}' for k in keys]
        extra = C(['', ', max(x.a)', ', min(x.n)', ', sum(x.n)'])
    left = f" left join {K} d on d.c = {C(['o.c', 'l.k', 'l.j', 'l.v'])}" if R.random() < .25 else ''
    by = C(['o.k', 'o.k, o.j', 'l.k', 'o.c', 'l.k, o.w', 'l.k + 1', 'l.v', 'o.j, l.j'] + (['d.g', 'd.g, o.k'] if left else []))
    aggs = ', '.join([agg('l.') for _ in range(C([1, 1, 2, 3]))] + C([[], [], ['max(o.w)'], ['min(o.c)'], ['sum(o.w)'], ['count(distinct l.v)'], ['avg(l.v)']]))
    R.shuffle(tables)
    # A left join would only see the last table of a list.
    q = f"from {' cross join '.join(tables)}{left} where {' and '.join(on)}"
    return f"select {by}, {aggs}{extra} {q} group by {by}" if R.random() < .95 else f'select {aggs}{extra} {q}'


def ours(q, *flags):
    r = subprocess.run([B, '--no-init', '--stats', *flags, q], capture_output=True, text=True)
    if r.returncode: return r.stderr[-300:], 0
    rows = [plain(x) for x in list(csv.reader(io.StringIO(r.stdout)))[1:]]
    return sorted(rows), len(re.findall(r'^scan .*rows read', r.stderr, re.M))


def plain(row):
    return [re.sub(r'(\.\d*?)0+$', r'\1', x).rstrip('.') if re.fullmatch(r'-?\d+\.\d+', x) else x for x in row]


ok = bad = saved = 0
for _ in range(N):
    q = query()
    try: want = sorted(plain(['NULL' if v is None else str(v) for v in x]) for x in c.execute(q).fetchall())
    except duckdb.Error as e: print('BAD query', q, e); bad += 1; continue
    (got, scans), (other, more) = ours(q), ours(q, '--without', 'early-groups')
    saved += scans < more
    if got == want == other: ok += 1
    else: bad += 1; print('BAD', q, '\n  ', str(got)[:300], '\n  ', str(want)[:300], '\n  ', str(other)[:300], flush=True)
print(seed, 'ok', ok, 'bad', bad, 'with a scan less', saved)
sys.exit(bool(bad))
