"""switches.py BIN SEED N [BIN2..]: random queries over millions of rows whose columns change what they are like, against DuckDB.
ROWS=2000000 is the size of the larger table, ONLY=17 runs one query, KEEP=1 leaves the files.

Operators watch their input and change how they go on: they stop looking for texts that are mostly new, start tables of groups
over, partition, sort runs. Small tables with columns that are alike throughout never get there. Here each column has a shape:
few values, nearly all different with some that come back, few and then new ones, new ones and then those again, skewed, sorted,
sorted and then not, stretches of each. Each seed makes other tables. Results are written by COPY and compared as a whole."""
import collections, os, random, shutil, subprocess, sys, tempfile, threading
import duckdb

SEED, N = int(sys.argv[2]), int(sys.argv[3])
BINS = [sys.argv[1]] + sys.argv[4:]
ROWS = int(os.environ.get('ROWS', 2_000_000))
W = tempfile.mkdtemp(prefix='switches-')
R = random.Random(SEED)
TEXTS, NUMBERS = ['t1', 't2', 't3'], ['i1', 'i2', 'w', 'x', 'd']


def shape(r, n, at='i'):
    """Numbers for rows 0 to n, the value of row `at`."""
    salt = r.randrange(1 << 30)
    h = lambda m, more=0: f'(hash({at} + {salt + more}) % {max(int(m), 1)})::bigint'
    few, far = r.choice([3, 200, 3000, 40000]), r.choice([2, 8, 20, 100, 1000])
    back = f'case when {h(far)} = 0 then {h(n, 7)} else {at} end'
    cut = int(n * r.choice([.1, .5, .5, .9]))
    stretch = r.choice([5000, 70000, 300000])
    kinds = {
        'few': h(few), 'half as many as rows': h(n / 2), 'nearly unique': back,
        'few, then new': f'case when {at} < {cut} then {h(few)} else {back} end',
        'new, then again': f'case when {at} < {cut} then {at} else {h(cut)} end',
        'skewed': f'(pow({h(1000000)} / 1000000.0, {r.choice([3, 8])}) * {n})::bigint',
        'sorted': f'{at} // {r.choice([1, 2, 10, 5000])}', 'sorted, then not': f'case when {at} < {cut} then {at} // {r.choice([1, 3])} else {h(n)} end',
        'stretches': f'case when ({at} // {stretch}) % 2 = 0 then {h(few)} else {back} end',
        'one, then new': f'case when {at} < {cut} then 5 else {at} end',
    }
    name = r.choice(list(kinds))
    return name, kinds[name]


def tables(duck):
    said, ids = [], {}
    for c in TEXTS + NUMBERS:
        name, e = shape(R, ROWS)
        kind = R.choice(["'{}'", "'k' || {}", "'a-longer-text-' || {}", "{} || '" + 'z' * R.choice([5, 40]) + "'"]) if c in TEXTS else {'i1': '({})::int', 'i2': '{}', 'w': '{} * 4611686018 - 7', 'x': '({}) / 4.0', 'd': "date '1970-01-01' + (({}) % 200000)::int"}[c]
        e = kind.replace("'{}'", '({})::varchar').format(f'({e})')
        gone = R.choice(['', '', f'i % {R.choice([7, 1000])} = 0', f'i between {ROWS // 3} and {ROWS // 2}'])
        ids[c] = f'case when {gone} then null else {e} end' if gone else e
        said.append(f"{c} {name}{' with nulls' if gone else ''}")
    cols = ', '.join(f'{e} {c}' for c, e in ids.items()) + ', (hash(i + 5) % 1000)::int m, (hash(i + 9) % 7)::int g, i id'
    # The smaller table has every so many a row, so that it meets the larger one's keys.
    duck.execute(f'create table a as select {cols} from range({ROWS}) r(i)')
    duck.execute(f'create table b as select {cols} from (select (hash(j * 31) % {ROWS})::bigint i from range({ROWS // R.choice([4, 20, 300])}) r(j))')
    for t in 'ab':
        size, codec = R.choice([20000, 122880, 1000000]), R.choice(['snappy', 'zstd'])
        n = R.choice([1, 3])
        os.mkdir(f'{W}/{t}')
        for f in range(n): duck.execute(f"copy (select * from {t} where rowid % {n} = {f}) to '{W}/{t}/{f}.parquet' (row_group_size {size}, codec {codec}{R.choice(['', ', dictionary_size_limit 1', ', dictionary_size_limit 1000000'])})")
    return ', '.join(said)


def query(duck, r):
    c = lambda *a: r.choice(a)
    text, number, key = lambda: c(*TEXTS), lambda: c(*NUMBERS), lambda: c(*TEXTS, *TEXTS, *NUMBERS, 'g')

    def aggs(a='', n=None):
        return ', '.join(f'{x} v{i}' for i, x in enumerate(r.choice([
            'count(*)', f'sum({a}m)', f'min({a}{text()})', f'max({a}{text()})', f'count(distinct {a}{key()})', f'count(distinct {a}{text()})', f'avg({a}m)::decimal(18, 3)', f'sum({a}i2)', f'max({a}{number()})',
            f'sum({a}m) filter (where {a}g < 3)', f'count({a}{text()})', f'arg_max({a}id, {a}id)', f'sum(distinct {a}m)', f'min({a}{number()})', f'quantile_disc({a}m, 0.5)']) for _ in range(n or c(1, 1, 2, 3))))

    where = c('', '', '', f' where m < {c(30, 500, 900)}', f' where id < {ROWS // c(2, 3, 20)}', f' where g <> 3', f' where id >= {ROWS // 2}')
    k = r.randrange(13)
    if k < 3:
        keys = ', '.join(r.sample([*TEXTS, *NUMBERS, 'g'], c(1, 1, 2)) if k else [text()])
        return f"select {keys}, {aggs()} from {c('a', 'a', 'a', 'b')}{where} group by {keys}{c('', '', f' having count(*) > 1')}"
    if k == 3: return f"select distinct {', '.join(r.sample([*TEXTS, *NUMBERS, 'g'], c(1, 2, 3)))} from a{where}"
    if k == 4: return f'select {aggs(n=4)} from a{where}'
    if k == 5:
        x = key()
        return f"select {x}, count(*) n, sum(m) s from (select {x}, m from a{where} union all select {x}, m from b) q group by {x}"
    on = key()
    # Few values on both sides would give billions of pairs.
    pairs = lambda x: duck.execute(f'select sum(n * m) from (select {x}, count(*) n from a group by 1) join (select {x}, count(*) m from b group by 1) using ({x})').fetchone()[0] or 0
    for _ in range(20):
        if pairs(on) < 4 * ROWS: break
        on = key()
    else: return f'select count(*), count(distinct {on}) from a{where}'
    match = f"a.{on} {c('=', '=', 'is not distinct from')} b.{on}" + c('', '', f' and a.g = b.g')
    if k in (6, 7):
        x, y = c('a.', 'b.') + key(), 'b.' + text()
        return f"select {x} k, {aggs('a.')}, max({y}) y from a {c('join', 'left join', 'right join', 'full join')} b on {match} {where.replace('m <', 'a.m <').replace('id ', 'a.id ').replace('g <', 'a.g <')} group by {x}"
    if k == 8: return f"select {', '.join(r.sample([*TEXTS, *NUMBERS, 'id'], 3))} from a {c('semi', 'anti')} join b on {match}{where}"
    if k == 9:
        x = key()
        return f"select {x}, id, {c('row_number()', 'sum(m)', 'lag(id)', 'count(*)')} over (partition by {x} order by id) r from a{where}{c('', f' qualify r < 3')}"
    if k == 10:
        x = key()
        return f"select {x}, id, {text()} t from a{where} order by {x} {c('', 'desc')} nulls {c('first', 'last')}, id limit {c(10, 5000, 300000)}"
    if k == 11: return f"select {text()} x from a{where} {c('intersect', 'except')} select {text()} from b"
    return f"select x, count(*) n from (select {text()} || {c(repr('-'), 'g', 'm % 3')} x from a{where}) q group by x"


def run(duck, i):
    r = random.Random(SEED * 1_000_003 + i)
    q = query(duck, r)
    how = ['--workers', str(r.choice([1, 2, 3, 4, 4]))] + (['--memory', str(r.choice([32, 128, 512, 2000])), '--temp', f'{W}/temp'] if r.random() < .35 else [])
    file, bin = f'{W}/out.parquet', r.choice(BINS)
    stop = threading.Timer(30, duck.interrupt)
    stop.start()
    try: duck.execute(f'create or replace temp table want as {q}')
    except duckdb.Error as e: return q, bin, how, 'slow in DuckDB' if any(x in str(e) for x in ('INTERRUPT', 'Out of Memory', 'No space')) else 'refused by DuckDB', str(e)[:300]
    finally: stop.cancel()
    mine = q
    for t in 'ab':
        for word in ('from', 'join'): mine = mine.replace(f'{word} {t} ', f"{word} '{W}/{t}/*.parquet' {t} ").replace(f'{word} {t})', f"{word} '{W}/{t}/*.parquet' {t})")
        if mine.endswith(f'from {t}'): mine = mine[:-1] + f"'{W}/{t}/*.parquet' {t}"
    if os.path.exists(file): os.remove(file)
    try: p = subprocess.run([bin, '--no-init', *how, f"copy ({mine}) to '{file}' (format parquet)"], capture_output=True, text=True, timeout=120)
    except subprocess.TimeoutExpired: return q, bin, how, 'HUNG', ''
    if p.returncode: return q, bin, how, 'out of memory' if 'out of memory' in p.stderr and '--memory' in how else 'ERROR', p.stderr[-300:]
    duck.execute(f"create or replace temp table got as from read_parquet('{file}')")
    sizes = [duck.execute(f'select count(*) from {t}').fetchone()[0] for t in ('want', 'got')]
    off = [duck.execute(f'select * from (from {x} except all from {y}) limit 3').fetchall() for x, y in (('want', 'got'), ('got', 'want'))]
    if any(off): return q, bin, how, 'DIFFERS', f'only DuckDB {off[0]} only ours {off[1]} rows {sizes}'
    return q, bin, how, 'same', ''


duck = duckdb.connect()
duck.execute(f"set threads = 4; set memory_limit = '6GB'; set preserve_insertion_order = false; set temp_directory = '{W}/duck'")
os.mkdir(f'{W}/temp')
count = collections.Counter()
try:
    print(f'{SEED}: {tables(duck)}', flush=True)
    for i in [int(os.environ['ONLY'])] if 'ONLY' in os.environ else range(N):
        q, bin, how, state, more = run(duck, i)
        count[state] += 1
        if state in ('HUNG', 'ERROR', 'DIFFERS') or state == 'refused by DuckDB' and count[state] < 4: print(f"#{i} {state} {os.path.basename(bin)} {' '.join(how)}\n{q}\n{more}\n", flush=True)
finally:
    if 'KEEP' in os.environ: print('files in', W)
    else: shutil.rmtree(W)
print(SEED, dict(count))
sys.exit(any(count[s] for s in ('HUNG', 'ERROR', 'DIFFERS')))
