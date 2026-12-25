# matches_first.py BIN SEED N: a grouping of 400,000 rows left joined to groupings of two other large tables, of which a filter needs a
# match in one or in either, as in TPC-DS Q78, against DuckDB. Keys are sparse, dense, texts or null, with returns taken out by anti
# joins, HAVING, or a date dimension. For pkg/engine/matched.blood. Ends by saying how many looked matches up among the ungrouped rows.
import csv, io, os, random, re, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
T = tempfile.mkdtemp(prefix='iceblood-matches-')
C = duckdb.connect()
C.execute(f'select setseed({R.random()})')
gap = lambda e: f'case when random() < .03 then null else {e} end'
for name, n in ('s', 400000), ('w', 150000), ('c', 220000):
    C.execute(f"""create table {name} as select i id, a, b, 'n' || b t, d, (random() * 20)::int q, (random() * 99)::decimal(7, 2) p from
        (select i, {gap('(random() * 9000)::bigint')} a, {gap('(random() * 30000)::bigint')} b, (random() * 900)::int d from range({n}) r(i))""")
    C.execute(f'create table r{name} as select id, a from {name} where random() < .15')
C.execute("create table days as select range::int d, 2000 + (range // 300)::int y from range(900)")
for name in 's', 'w', 'c', 'rs', 'rw', 'rc', 'days': C.execute(f"copy {name} to '{T}/{name}.parquet' (row_group_size 60000)")


def grouping(x, keys, year):
    f = [] if not year else [f'{x}.d = days.d', 'y = 2001'] if R.random() < .7 else [f'{x}.d = days.d']
    frm = f'{x}'
    how = R.choice(['', '', 'left', 'anti'])
    if how == 'left': frm += f' left join r{x} on r{x}.id = {x}.id and r{x}.a = {x}.a'; f.append(f'r{x}.id is null')
    if how == 'anti': f.append(f'not exists (select 1 from r{x} where r{x}.id = {x}.id)')
    if year: frm += ' join days on true'
    if R.random() < .3: f.append(R.choice([f'{x}.q > 3', f'{x}.p < 80', f'{x}.a % 5 <> 1']))
    k = [f'{x}.{k}' for k in keys] + (['y'] if year else [])
    names = keys + (['y'] if year else [])
    having = R.choice(['', '', '', ' having count(*) > 1', f' having sum({x}.q) > 6'])
    return f"(select {', '.join(f'{e} k{i}' for i, e in enumerate(k))}, sum({x}.q) q, count(*) n, min({x}.p) p from {frm}{' where ' + ' and '.join(f) if f else ''} group by {', '.join(k)}{having})", len(k)


def query():
    keys, year = R.choice([['a', 'b']] * 5 + [['b', 'a'], ['a', 't'], ['t', 'a'], ['id'], ['b']]), R.random() < .5
    (s, k), (w, _), (c, _) = grouping('s', keys, year), grouping('w', keys, year), grouping('c', keys, year)
    on = lambda z: ' and '.join(f'{z}.k{i} = s.k{i}' for i in range(k))
    need = R.choice(['coalesce(w.q, 0) > 0 or coalesce(c.q, 0) > 0', 'w.n is not null or c.n is not null', 'coalesce(w.q, 0) + coalesce(c.q, 0) > 4', 'w.q > 2', 'coalesce(w.n, 0) > 0 and s.q > 2', 'w.n > 0 or c.n > 1 or s.q > 45'])
    many = ', '.join(f's.k{i}' for i in range(k))
    q = f'from {s} s left join {w} w on {on("w")} left join {c} c on {on("c")} where {need}'
    if R.random() < .3: return f'select {many}, s.q, w.q, c.p {q} order by all limit {R.choice([5, 200])}'
    return f'select count(*), sum(s.q), sum(w.q), sum(c.q), min(s.p), max(c.p), count(w.n), max(s.k0) {q}'


def plain(v):
    if v is None or v in ('', 'NULL'): return 'NULL'
    v = str(v)
    return '%.9g' % float(v) if re.fullmatch(r'-?\d+(\.\d+)?(e[-+]?\d+)?', v) else v


files = lambda q: re.sub(r'\b(from|join) (r?[swc]|days)\b(?!\.)', lambda m: f"{m[1]} '{T}/{m[2]}.parquet' {m[2]}", q)
os.mkdir(T + '/none')
bad = refused = early = 0
for i in range(N):
    q = query()
    try: want = sorted([plain(v) for v in x] for x in C.execute(q).fetchall())
    except duckdb.Error as e: refused += 1; continue
    r = subprocess.run([BIN, '--folder', T + '/none', '--stats', files(q)], capture_output=True, text=True, timeout=120)
    early += 'among the rows below' in r.stdout + r.stderr
    got = 'failed: ' + r.stderr[:300] if r.returncode else sorted([plain(v) for v in x] for x in list(csv.reader(io.StringIO(r.stdout.split('time_us')[0])))[1:] if x)
    if got != want: bad += 1; print('BAD', files(q), '\n  got ', str(got)[:300], '\n  want', str(want)[:300], flush=True)
print(f'{N} queries, {refused} refused by DuckDB, {early} looked matches up in ungrouped rows, {bad} bad')
sys.exit(bad > 0)
