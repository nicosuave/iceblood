# near_unique.py BIN SEED N: groups by texts of which nearly all are new and a few repeat a row shortly before or far away, against DuckDB.
# Three in ten read the texts of the groups again.
import os, random, subprocess, sys, tempfile, duckdb

BIN, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
db = duckdb.connect()
home = tempfile.mkdtemp()
FILES = []
for f in range(3):
    path = os.path.join(home, f't{f}.parquet')
    n, each, back = [150_000, 600_000, 4_000_000][f], R.choice([20, 50, 97]), R.choice([1, 301, 3001])
    x = f'(case when i % {each} = 0 and i > {back + 100} then i - {back} else i end)'
    # v has values in one stretch of rows only, so that a single table of groups gets them all.
    db.execute(f"""copy (select i, {x} x, {R.choice([f'md5({x}::varchar)', f"{x}::varchar || '/'"])} t, (hash(i) % 5)::int k, case when i % 90000 < 9000 and i < {n // 2} then i % 3 end v
        from range({n}) r(i)) to '{path}' (row_group_size {R.choice([20000, 122880])})""")
    FILES.append(f"'{path}'")


def later():
    """The texts of the groups are read once more: looked for, compared, ordered or grouped again."""
    a, b = R.sample(FILES, 2) if R.random() < 0.7 else [R.choice(FILES)] * 2
    groups = f"(select t, {R.choice(['count(*)', 'sum(i)', 'max(k)'])} c from {a} q{R.choice(['', ' where k < 3'])} group by t)"
    return R.choice([
        f'select count(*), sum(z.c), sum(o.i) from {b} o join {groups} z on o.t = z.t',
        f'select count(*), sum(o.i), max(o.t) from {b} o where o.t in (select t from {groups} z where c > 0)',
        f'select count(*), sum(o.i), min(o.t) from {b} o where not exists (select 1 from {groups} z where z.t = o.t and c > {R.choice([0, 100000])})',
        f'select count(*), sum(c), min(t), max(t) from {groups} z where t > {R.choice(["'5'", "'c0'"])}',
        f'select count(*), sum(n), max(n) from (select t, count(*) n from (select t from {groups} z union all select t from {b} q where k = 1) y group by t) x',
        f'select count(*), min(t), max(t) from (select t from {groups} z {R.choice(["intersect", "except"])} select t from {b} q where k <> 2) y',
        f'select count(*), sum(r), max(t) from (select t, row_number() over (order by t) r from {groups} z) y where r % 7 = 1',
        f'select count(*), sum(c), max(t), min(t) from (select * from {groups} z order by t desc limit {R.choice([5, 200000])}) y',
        f'select count(*), sum(y.c - z.c) from {groups} z join {groups} y on y.t = z.t',
    ])


def query():
    if R.random() < 0.3: return later()
    rows = f"{R.choice(FILES)} q{R.choice(['', '', ' where k < 3', f' where i > {R.randrange(100000)}'])}"
    key = R.choice(['t', 't', "x::varchar || '-'", 'upper(t)', 't, k', 'k, t', 'left(t, 6)'])
    by = ', '.join(str(i + 1) for i in range(key.count(', k') + key.count('k, ') + 1))
    agg = R.choice(['count(*)', 'sum(i)', 'count(distinct v)', 'count(distinct case when i between 100000 and 106000 then k end)', 'sum(distinct v)', 'count(v)', 'count(distinct i)', 'max(x)'])
    if R.random() < 0.3:
        # Only the first groups get names, and how many rows each has is the same whichever of those with as many are taken.
        most = R.choice([1, 10, 300])
        return f'select count(*), sum(c), max(c), min(c) from (select {key}, count(*) c from {rows} group by {by} order by c desc limit {most}) z'
    # Sums over the groups show one that is there twice, or a value that counted twice.
    return f'select count(*), sum(d), max(d), count(d), sum(c), max(c) from (select {key}, {agg} d, count(*) c from {rows} group by {by}) z'


ok = bad = 0
for _ in range(N):
    q = query()
    want = ['NULL' if v is None else str(v) for v in db.execute(q).fetchone()]
    more = R.choice([['--workers', '1'], ['--workers', '2'], [], ['--memory', '64'], ['--memory', '500']])
    p = subprocess.run([BIN, '--no-init', *more, q], capture_output=True, text=True)
    got = p.stdout.split('\n')[1].split(',') if p.returncode == 0 else []
    if ['NULL' if v == '' else v for v in got] != want:
        bad += 1
        print('BAD', more, q.replace(home, ''), got, want, p.stderr[-300:], flush=True)
    else: ok += 1
print(seed, 'ok', ok, 'bad', bad)
sys.exit(bad > 0)
