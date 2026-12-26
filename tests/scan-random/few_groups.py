"""few_groups.py BIN [SEED [N]]: queries that leave few large row groups of many files, whose schemas differ, and footers of several MB, against DuckDB.

Files of one glob have columns in other orders, other widths or none of some, other codecs, page sizes and encodings, with row groups of 70,000 to 260,000 rows, which
workers cut by pages if few are left. A second set has files with thousands of small row groups, whose footers are decoded in parts. N times,
one to four statements run in one process, which keeps footers from one to the next, with other columns and filters each. Needs pyarrow and numpy."""
import csv, io, random, re, subprocess, sys, tempfile
import duckdb, numpy as np, pyarrow as pa, pyarrow.parquet as pq

binary = sys.argv[1]
seed = int(sys.argv[2]) if len(sys.argv) > 2 else 1
rounds = int(sys.argv[3]) if len(sys.argv) > 3 else 80
rng, g = random.Random(seed), np.random.default_rng(seed)
con = duckdb.connect()
folder = tempfile.TemporaryDirectory(prefix='iceblood-few-')
D = folder.name
NAMES = [f'c{i}' for i in range(12)]


def columns(n, start, wild):
    """n rows whose id follows the last file's. Which columns there are, and how wide, is random if `wild`."""
    ids = np.arange(start, start + n)
    def nulls(a): return pa.array(a, mask=g.random(n) < rng.choice([0, 0, .1, .9]))
    has = {'id': pa.array(ids), 'k': nulls((ids // rng.choice([1, 50, 7000])).astype('int32' if not wild or rng.random() < .5 else 'int64')), 't': nulls(np.char.add('t', (g.integers(0, rng.choice([5, 3000]), n)).astype(str)).astype(object)),
           'd': nulls(np.round(g.normal(0, 50, n), 2)), 's': nulls((1_700_000_000_000_000 + ids * 1_000_000).astype('datetime64[us]')), 'l': pa.array([[int(x), 1] if x % 3 else None for x in g.integers(0, 90, n)])}
    for c in NAMES:
        has[c] = pa.array(g.integers(0, 1 << rng.choice([3, 12, 30]), n), pa.int64()) if rng.random() < .5 else pa.nulls(n, pa.int64())
    order = list(has)
    if wild:
        rng.shuffle(order)
        order = [c for c in order if c in ('id', 't') or rng.random() < .85]
    return pa.table({c: has[c] for c in order})


def write(path, table, group):
    enc = {}
    if rng.random() < .4:
        enc = dict(use_dictionary=False, column_encoding={c: rng.choice(['DELTA_BINARY_PACKED', 'PLAIN']) for c in ('id', *NAMES) if c in table.column_names})
    pq.write_table(table, path, row_group_size=group, compression=rng.choice(['snappy', 'zstd', 'none', 'lz4']), data_page_size=rng.choice([20_000, 1 << 20]), data_page_version=rng.choice(['1.0', '2.0']), write_page_index=rng.random() < .5, **enc)


start = 0
files = rng.choice([3, 9, 20])
for f in range(files):
    n = rng.choice([70_000, 140_000, 260_000]) if f % 3 == 0 else rng.choice([10, 5_000, 40_000])
    write(f'{D}/w{f:02}.parquet', columns(n, start, f > 0), rng.choice([70_000, 130_000, 1 << 20]))
    start += n
wide = rng.choice([90_000, 200_000])
for f in range(2):
    write(f'{D}/m{f}.parquet', columns(wide, f * wide, False), rng.choice([40, 90]))
WILD, MANY = (f"read_parquet('{D}/{p}*.parquet', union_by_name = true)" for p in 'wm')
con.execute(f"create table w as select * from {WILD}; create table m as select * from {MANY}")
HAVE = {t: [c[0] for c in con.execute(f'select * from {t} limit 0').description] for t in 'wm'}


def query():
    t = rng.choice('wwm')
    top = start if t == 'w' else 2 * wide
    lo = rng.randrange(top)
    keep = rng.choice([f'id between {lo} and {lo + rng.choice([0, 500, 60_000, 200_000])}', f'id >= {top - rng.choice([1, 90_000])}', f'id in ({lo}, {rng.randrange(top)})', f'id < {rng.choice([1, 80_000])}'])
    if rng.random() < .5:
        keep += ' and ' + rng.choice([f"t = 't{rng.randrange(6)}'", 'd > 40', 'k is null', f'k = {rng.randrange(60)}', 'c1 is not null', 'c2 < 4', "s > timestamp '2023-11-16'", 'l[1] < 20'])
    c, e = rng.sample([x for x in HAVE[t] if x not in ('l', 'id')], 2)
    return rng.choice([
        lambda: f'select count(*), count({c}), min({e}), max({e}), sum(id) from {t} where {keep}',
        lambda: f'select {c}, count(*), sum(c3), max(id) from {t} where {keep} group by 1',
        lambda: f'select id, {c}, {e}, l from {t} where {keep} and id % 97 = 3',
        lambda: f'select id, {c} from {t} where {keep} order by id desc limit 20',
        lambda: f'select max(n), sum(n * (id % 7)), count({c}) from (select *, row_number() over () n from {t} where {keep})',
        lambda: f'select count(*), sum(a.c1), count(b.{e}) from {t} a join w b on a.id = b.id where {keep.replace("id", "a.id", 1) if " and " not in keep else "a.id < 90000"}',
        lambda: f'select count(distinct {c}), sum(len(l)), sum(l[1]) from {t} where {keep}'])()


def plain(v):
    if v is None or v in ('', 'NULL'):
        return ''
    if isinstance(v, list) or str(v).startswith('['):
        return re.sub(r'\s', '', str(v))
    try:
        return f'{float(v):.7g}'
    except (TypeError, ValueError):
        return str(v)


def run(texts, *more):
    out = []
    ran = subprocess.run([binary, '--no-init', '--mode', 'csv', *more, '; '.join(f"select '@@' mark; {re.sub(r'(from|join) ([wm])(?= |$)', lambda m: m[1] + ' ' + (WILD if m[2] == 'w' else MANY), q)}" for q in texts)], capture_output=True, text=True)
    for part in ran.stdout.split('mark\n@@\n')[1:]:
        out.append(sorted([plain(v) for v in row] for row in list(csv.reader(io.StringIO(part)))[1:] if row and not row[0].startswith('time_us')))
    return out, ran


bad = many = 0
for _ in range(rounds):
    texts = [query() for _ in range(rng.choice([1, 2, 4]))]
    want = [sorted([plain(v) for v in row] for row in con.execute(q).fetchall()) for q in texts]
    more = ['--workers', str(rng.choice([1, 3, 4, 8]))] + rng.choice([[], [], ['--cache-memory', '0'], ['--memory', '200']])
    got, ran = run(texts, *more)
    many += len(texts)
    if got != want:
        bad += 1
        for q, x, y in zip(texts, got + [None] * len(want), want):
            if x != y:
                print('BAD', more, q, '\n ', x and (len(x), [r for r in x if r not in y][:2]), '\n ', len(y), [r for r in y if x and r not in x][:2], ran.stderr[-300:] if x is None else '', flush=True)
print(f'{seed}: {files} files, {many} statements in {rounds} runs, {bad} bad')
sys.exit(bad > 0)
