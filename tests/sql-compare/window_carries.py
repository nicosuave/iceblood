# window_carries.py BIN SEED N [MEMORY_MB]: windows over partitions that don't fit in memory, for calls that need rows of the ranges before: frames of ROWS
# with constant offsets, LAG and LEAD of texts, and MIN, MAX, FIRST_VALUE and LAST_VALUE from the start of the partition. Against DuckDB.
import os, random, subprocess, sys, tempfile
import duckdb

BIN, SEED, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
MB = sys.argv[4] if len(sys.argv) > 4 else '20'
R = random.Random(SEED); C = R.choice
T = tempfile.TemporaryDirectory(prefix='iceblood-carries-')
ROWS = 400_000
db = duckdb.connect()
db.execute(f"set threads = 4; set temp_directory = '{T.name}/duckdb'")
# `i` is unique, so an order that ends with it leaves no ties. Half of the rows are in one partition of `p`, and `few` has few values.
db.execute(f"""copy (select i, case when hash(i, 1) % 2 = 0 then 0 else hash(i, 2) % 5 end::int p, case when hash(i, 3) % 9 = 0 then null else (hash(i, 4) % 1000)::int end few,
    case when hash(i, 5) % 7 = 0 then null else (hash(i, 6) % 1000000)::int - 500000 end v, case when hash(i, 7) % 6 = 0 then null else md5((hash(i, 8) % 50000)::varchar) end s,
    case when hash(i, 9) % 8 = 0 then null when hash(i, 9) % 97 = 1 then 'nan'::double else (hash(i, 10) % 4096) / 8.0 end d, 'tag ' || hash(i, 11) % 12 t,
    case when hash(i, 12) % 11 = 0 then null else date '2019-01-01' + (hash(i, 13) % 3000)::int end dt, timestamp '2019-01-01' + to_microseconds((hash(i, 14) % 90000000000000)::bigint) ts, ((hash(i, 15) % 900000)::int / 100)::decimal(9, 2) m
    from range({ROWS}) r(i) order by hash(i, {SEED})) to '{T.name}/t.parquet'""")


def frame():
    a, b = sorted(R.sample([-3000, -900, -100, -7, -1, 0, 1, 5, 60, 800, 2000], 2)) if R.random() < .9 else (0, 0)
    edge = lambda n: 'current row' if n == 0 else f'{abs(n)} {"preceding" if n < 0 else "following"}'
    return f'rows between {edge(a)} and {edge(b)}' + C(['', '', '', ' exclude current row', ' exclude ties', ' exclude group'])


# Rows with equal keys come in any order, so only calls that don't mind it.
def reach():
    key = C(['i', 'few', 'dt', 'ts', 'm'])
    spans = {'i': [1, 40, 3000, 20000], 'few': [1, 5, 60], 'm': ['0.01', '2.5', '300'], 'dt': [f"interval '{x}'" for x in ('1 day', '9 days', '1 month', '3 months')], 'ts': [f"interval '{x}'" for x in ('1 hour', '3 days', '1 month', '2 months')]}[key]
    edge = lambda: C([f'{x} {way}' for x in spans for way in ('preceding', 'following')] + ['current row'] * 3)
    f = C(['sum(v)', 'count(*)', 'count(s)', 'min(v)', 'max(s)', 'min(d)', 'count(distinct few)', 'sum(v) filter (few > 300)'])
    a, b = edge(), edge()
    hole = '' if 'distinct' in f else C(['', '', '', 'exclude current row', 'exclude ties', 'exclude group'])
    if 'preceding' in b or a == b == 'current row': a = f'{spans[-1]} preceding'
    if 'following' in a: b = f'{spans[-1]} following'
    return f"{f} over ({C(['', '', 'partition by p '])}order by {key} {C(['', 'desc'])} {C(['', 'nulls first', 'nulls last'])} range between {a} and {b} {hole})"


def call():
    by, order = C(['', '', '', 'partition by p ']), 'order by ' + C(['i', 'few, i', 'few desc nulls last, i desc', 'v nulls first, i', 's, i', 'd desc, i', 'few, s, i', 'few desc, v desc, i', 't, d desc nulls last, s, i'])
    x, how = C(['v', 's', 'd', 't', 'few']), R.randrange(7)
    if how > 4: return reach()
    if how == 0: return f'{C(["lag", "lead"])}({x}, {C([1, 2, 50, 1000, 5000])}{C(["", ", " + x])}) over ({by}{order})'
    if how == 1: return f'{C(["min", "max", "first_value", "last_value"])}({x}) over ({by}{order} {C(["", "rows unbounded preceding"])})'
    if how == 2: return f'{C(["first_value", "last_value"])}({x} ignore nulls) over ({by}{order} rows between unbounded preceding and current row)'
    if how == 3: return C(['row_number()', 'rank()', 'sum(v)', 'count(*)', 'count(s)']) + f' over ({by}{order})'
    f = C(['sum(v)', 'count(*)', 'count(s)', f'min({x})', f'max({x})', f'count(distinct few)', f'first_value({x})', f'last_value({x})', f'last_value({x} ignore nulls)', f'nth_value({x}, 3)', 'sum(v) filter (few > 300)', "string_agg(t, ',')"])
    if f.startswith('string'): return f'{f} over ({by}{order} rows between 2 preceding and 1 following)'
    # DuckDB takes minutes for DISTINCT over long frames with an EXCLUDE.
    return f'{f} over ({by}{order} {frame().split(" exclude")[0] if "distinct" in f else frame()})'


bad = short = refused = carried = 0
for k in range(N):
    calls = [call() for _ in range(C([1, 1, 2, 3]))]
    more = ', '.join(R.sample(['p', 'few', 'v', 's', 'd', 't'], R.randrange(4)) + [f'{c} x{i}' for i, c in enumerate(calls)])
    query, out = f"select i, {more} from '{T.name}/t.parquet'", f'{T.name}/out.parquet'
    try: db.execute(f'create or replace temp table want as {query}')
    except duckdb.Error: refused += 1; continue
    p = subprocess.run([BIN, '--no-init', '--memory', MB, '--cache-memory', '4', '--temp', T.name, '--workers', C(['2', '4']), '--profile', f"copy ({query}) to '{out}' (format parquet)"], capture_output=True, text=True)
    if p.returncode and 'out of memory' in p.stderr: short += 1; print('SHORT', calls, p.stderr[-200:]); continue
    carried += 'carry rows to the next range' in p.stdout + p.stderr
    wrong = p.stderr[-300:] if p.returncode else ''
    if not wrong:
        names = [c[0] for c in db.execute('describe want').fetchall()]
        differ = ' or '.join(f'a.{n} is distinct from b.{n}' for n in names)
        rows = db.execute(f"select count(*) filter (a.i is null or b.i is null or {differ}), any_value((a, b)) filter ({differ}) from want a full join '{out}' b using (i)").fetchall()[0]
        if rows[0]: wrong = str(rows)[:500]
    if wrong: bad += 1; print('BAD', k, query, wrong, flush=True)
print(f'{SEED}: {N} queries, {bad} bad, {short} with too little memory, {refused} refused by DuckDB, {carried} carried rows between ranges')
sys.exit(bad > 0 or short > 0)
