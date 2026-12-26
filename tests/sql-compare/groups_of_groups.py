"""Groupings that read the many groups of another one, which stay in the partitions they were merged in, against DuckDB. With 1 and all
workers, little memory and `--without pieces`. Makes its own file: python3 tests/sql-compare/groups_of_groups.py BIN SEED [N]"""
import csv, io, random, subprocess, sys, tempfile
import duckdb

BIN, SEED, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]) if len(sys.argv) > 3 else 12
R = random.Random(SEED)
KEYS = ['id', 'k', 'n', 't', 'd', 'h', 'f']
INNER = {'c': 'count(*)', 's': 'sum(v)', 'lo': 'min(t)', 'hi': 'max(h)', 'm': 'avg(v)', 'u': 'count(distinct v)', 'w': 'sum(h)', 'o': "bool_or(t like '%7%')", 'z': 'min(n)'}
OUTER = ['count(*)', 'sum({n})', 'max({n})', 'min({x})', 'count({x})', 'count(distinct {x})', 'avg({n})', 'count(*) filter ({n} > 3)']
NUMBERS = {'id', 'k', 'n', 'c', 's', 'u', 'z', 'w', 'h'}


def run(sql, *flags):
    p = subprocess.run([BIN, '--no-init', *flags, sql], capture_output=True, text=True)
    if p.returncode: raise SystemExit(f'{p.stderr}\n{sql}')
    return [['' if v == 'NULL' else v for v in r] for r in csv.reader(io.StringIO(p.stdout)) if r and not r[0].startswith('time_us')][1:]


def same(a, b):
    if a == b: return True
    try: return abs(float(a) - float(b)) <= 1e-9 * max(abs(float(a)), abs(float(b)))
    except ValueError: return False


def read_on():
    """Both group by the same keys, so the second passes its rows on, to something that is no grouping."""
    keys = ', '.join(R.sample(['id', 'k', 'n', 'd'], R.randint(0, 3)) + ['h', 'id']).replace('id, h, id', 'h, id')
    made = R.choice(['sum(v)', 'count(*)', 'max(k)', 'min(n)'])
    twice = f"select {keys}, {R.choice(['max', 'min', 'sum'])}(m)::bigint v from (select {keys}, {made} m from x group by {keys}{R.choice(['', ' having count(*) < 3'])}) group by {keys}"
    return R.choice([
        f'select count(*), sum(s), max(r) from (select sum(v) over (partition by id % 9 order by {keys}) s, row_number() over (order by {keys}) r from ({twice}))',
        f'select count(*), count(a.i), count(z.v), sum(z.v) from range(1000) a(i) {R.choice(["full", "right", "left", "inner"])} join ({twice}) z on z.id = a.i',
        f'select count(*), sum(z.v), sum(x.v) from x {R.choice(["left", "full", "inner"])} join ({twice}) z on z.id = x.id and z.h = x.h',
        f'with z as ({twice}) select count(*), sum(a.v), sum(b.v) from z a join z b on a.id = b.id + 1',
        f'select count(*), sum(v) from ({twice} union all {twice})',
        f'select {keys}, v from ({twice}) order by v desc nulls last, {keys} limit 5'])


def query():
    if R.random() < .3: return read_on()
    keys = R.sample(KEYS, R.randint(1, 4))
    if not {'id', 'h', 'f'} & set(keys): keys.append('id')
    made = R.sample(list(INNER), R.randint(1, 4))
    if 't' in keys and R.random() < .5: made = [m for m in made if m != 'lo'] or ['c']
    sets = R.choice(['{}'] * 5 + ['rollup({})']).format(', '.join(keys))
    having = R.choice(['', '', ' having count(*) < 3', ' having sum(v) % 2 = 0'])
    inner = f"select {', '.join(keys)}, {', '.join(f'{INNER[m]} as {m}' for m in made)} from x group by {sets}{having}"
    cols = keys + made
    number = lambda: R.choice([c for c in cols if c in NUMBERS] or ['1'])
    aggs = [R.choice(OUTER).format(n=number(), x=R.choice(cols)) for _ in range(R.randint(1, 5))]
    by = R.choice([[], [], [f'{number()} % 5'], [R.choice(cols)], R.sample(cols, min(2, len(cols))), ['length(t)'] if 't' in cols else [f'{number()} * 3']])
    where = R.choice(['', '', f' where {number()} % 3 = 1', f' where {R.choice(cols)} is not null'])
    if R.random() < .2: inner = f"select {', '.join(f'{c} as {c}' for c in cols)}, {number()} + 1 as more from ({inner})"
    if not by: return f"select {', '.join(aggs)} from ({inner}){where}"
    outer = ', '.join([f'{b} as b{i}' for i, b in enumerate(by)] + [f'{a} as a{i}' for i, a in enumerate(aggs)])
    order = ', '.join(f'{i + 1} nulls last' for i in range(len(by) + len(aggs)))
    return f"select {outer} from ({inner}){where} group by {', '.join(map(str, range(1, len(by) + 1)))} order by {order} limit 200"


checked, bad = 0, 0
with tempfile.TemporaryDirectory() as d:
    c = duckdb.connect()
    rows = R.choice([400_000, 700_000])
    c.execute(f"""create table x as select hash(i, 1)::ubigint % {rows * 2} as id, (hash(i, 2) % 100)::int as k, case when hash(i, 3) % 9 > 0 then (hash(i, 3) % 50)::int end as n,
        case when hash(i, 4) % 11 > 0 then 't' || hash(i, 4) % {R.choice([300, 200_000])} end as t, date '2020-01-01' + (hash(i, 5) % 900)::int as d,
        (hash(i, 6) % {rows})::hugeint * {R.choice([1, 100_000_000_000_000])} as h, (hash(i, 7) % {rows}) / 8 as f, (hash(i, 8) % 20)::int as v from range({rows}) r(i)""")
    c.execute(f"copy (select * replace (id::bigint as id, h::decimal(38, 0) as h) from x) to '{d}/x.parquet'")
    c.execute(f"create or replace table x as from '{d}/x.parquet'")
    for _ in range(N):
        q = query()
        want = [['' if v is None else str(v).lower() if isinstance(v, bool) else str(v) for v in r] for r in c.execute(q).fetchall()]
        mine = f"with x as (select * from '{d}/x.parquet')" + (', ' + q[5:] if q.startswith('with ') else ' ' + q)
        for flags in ([], ['--workers', '1'], ['--memory', '200'], ['--without', 'pieces']):
            got = run(mine, *flags)
            checked += 1
            if len(got) != len(want) or not all(len(a) == len(b) and all(map(same, a, b)) for a, b in zip(got, want)):
                bad += 1
                print('DIFFERENT', flags, q, [(a, b) for a, b in zip(got, want) if a != b][:2], len(got), len(want))
print(f'{checked} answers, {bad} different')
sys.exit(bad > 0)
