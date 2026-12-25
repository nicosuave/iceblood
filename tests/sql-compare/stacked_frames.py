"""stacked_frames.py BIN SEED N: windows over the results of windows whose frames are ranges of numbers, dates, times and decimals, groups of ties
or rows, with EXCLUDE, DISTINCT and FILTER inside the calls, NULLs at either end, descending keys, ties and NaN, against DuckDB. Half of the queries run with little memory. windows.py has one level and few range frames, stacked_windows.py none."""
import csv, io, os, random, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
from threading import Timer
import duckdb

BIN, SEED, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
csv.field_size_limit(1 << 30)
R = random.Random(SEED); C = R.choice
db = duckdb.connect(config={'memory_limit': '3GB', 'threads': 2})
T = tempfile.TemporaryDirectory(prefix='iceblood-frames-')
tables = []
for k, n in enumerate([1, 900, 12000, 90000]):
    path, per = f'{T.name}/t{k}.parquet', C([3, 40, 700])
    null = lambda j, e, share=9: f'CASE WHEN hash(i, {SEED + j}) % {share} > 0 THEN {e} END'
    h = lambda j, m: f'(hash(i, {SEED * 7 + j}) % {m})::INT'
    db.execute(f"""COPY (SELECT i, {h(1, n // per + 1)} g, {null(2, "'s' || " + h(3, 12), 6)} s, {null(4, h(5, 200) + ' - 100')} a, {null(6, h(7, 4000) + ' / 4.0')} x,
        CASE {h(8, 60)} WHEN 0 THEN 'nan'::DOUBLE WHEN 1 THEN 'inf'::DOUBLE WHEN 2 THEN NULL ELSE {h(9, 90)} / 2.0 END y, {null(10, f"DATE '2024-01-28' + {h(11, 90)}")} d,
        {null(12, f"TIMESTAMP '2024-02-27' + INTERVAL 1 HOUR * {h(13, 900)}")} ts, {null(14, f'({h(15, 9000)} / 100)::DECIMAL(9, 2)')} m, {h(16, 9)} o, {null(17, h(18, 2000) + '::BIGINT * 3000000000000000')} big,
        md5(i::VARCHAR) wide FROM range({n}) r(i)) TO '{path}' (ROW_GROUP_SIZE {C([2048, 20000])})""")
    tables.append(path)

OFFSETS = {'a': ['0', '1', '7', '50'], 'x': ['0', '0.25', '10', '300'], 'y': ['1', '0.5', '20'], 'd': ['INTERVAL 1 DAY', 'INTERVAL 1 MONTH', 'INTERVAL 10 DAYS'],
           'ts': ['INTERVAL 1 HOUR', 'INTERVAL 1 DAY', 'INTERVAL 1 MONTH', 'INTERVAL 90 MINUTES'], 'm': ['0.01', '1', '12.5'], 'big': ['0', '3000000000000000', '100000000000000000'], 'i': ['0', '5', '200']}

def bounds(least):
    """The two ends of a frame, the first before the second. `least` makes an offset."""
    ends = ['UNBOUNDED PRECEDING', f'{least()} PRECEDING', f'{least()} PRECEDING', 'CURRENT ROW', f'{least()} FOLLOWING', f'{least()} FOLLOWING', 'UNBOUNDED FOLLOWING']
    i, j = sorted(R.sample(range(7), 2))
    if (i, j) in ((1, 2), (4, 5)) and R.random() < .7: j = 3 if i == 1 else 6
    return f'BETWEEN {ends[i]} AND {ends[j]}'

def window(ints):
    """A window, and whether its order leaves no ties."""
    part = C(['', 'PARTITION BY g ', 'PARTITION BY g ', 'PARTITION BY g ', 'PARTITION BY s ', 'PARTITION BY g, s ', 'PARTITION BY o '] + [f'PARTITION BY {n} % 5 ' for n in ints])
    way = lambda: C(['', '', ' DESC']) + C(['', ' NULLS FIRST', ' NULLS LAST'])
    kind = C(['range', 'range', 'range', 'range', 'rows', 'rows', 'groups', 'plain', 'plain'])
    key = C([*OFFSETS, *ints])
    if kind == 'range':
        w, alone = f'ORDER BY {key}{way()} RANGE {bounds(lambda: C(OFFSETS.get(key, ["0", "2", "1000"])))}', key == 'i'
    elif kind == 'groups': w, alone = f'ORDER BY {key}{way()}{C(["", ", s" + way()])} GROUPS {bounds(lambda: C(["0", "1", "3"]))}', key == 'i'
    elif kind == 'rows': w, alone = f'ORDER BY {key}{way()}, i{C(["", " DESC"])} ROWS {bounds(lambda: C(["0", "1", "3", "100"]))}', True
    else: return f'({part}ORDER BY {key}{way()}{C(["", ", i"])})', False, 'plain'
    return f'({part}{w}{C(["", "", "", " EXCLUDE CURRENT ROW", " EXCLUDE GROUP", " EXCLUDE TIES"])})', alone, kind

def call(ints):
    w, alone, kind = window(ints)
    n = C(['a', 'big', 'm', 'x', 'i'] + ints * 2)
    aggs = [f'sum({n})', f'sum({n})', f'count({n})', 'count(*)', f'min({n})', f'max({n})', 'min(s)', 'max(d)', 'min(y)', 'max(ts)', f'avg({C(["a", "x"])})',
            f'count(DISTINCT {n})', 'count(DISTINCT s)', 'sum(DISTINCT a)', 'max(DISTINCT m)', 'bool_or(a > 90)', 'list_sort(list(DISTINCT s))', 'median(a)', 'quantile_disc(a, 0.3)', 'mode(1)']
    if alone: aggs += ['first_value(s)', 'last_value(a)', 'nth_value(m, 2)', 'first_value(a IGNORE NULLS)', 'last_value(s IGNORE NULLS)', 'last_value(ts)']
    if kind == 'plain':
        aggs += ['rank()', 'dense_rank()', 'percent_rank()', 'cume_dist()']
        if w.endswith(', i)'): aggs += ['row_number()', 'ntile(4)', 'lag(a, 2)', 'lead(s)', 'lag(big, 1, 0)']
    f = C(aggs)
    if f.startswith('list_sort('): return f'list_sort(list(DISTINCT s) OVER {w})', False
    if '_value' not in f and not f.startswith(('mode', 'rank', 'dense', 'percent', 'cume', 'row_', 'ntile', 'lag', 'lead')) and R.random() < .2: f += f' FILTER (WHERE {C(["a > 0", "s IS NOT NULL", "o < 5", "false"])})'
    return f'{f} OVER {w}', f.startswith(('sum(a', 'count', 'min(a', 'rank', 'dense', 'row_', 'min(i', 'max(i', 'ntile'))

def query():
    q, ints, made = f"'{C(tables + tables[1:] * 3)}'", [], []
    for level in range(C([1, 2, 2, 3])):
        items = [(f'c{level}{j}', *call(ints)) for j in range(C([1, 1, 2, 3]))]
        q = f'(SELECT *, {", ".join(f"{e} {n}" for n, e, _ in items)} FROM {q})'
        made += [n for n, _, _ in items]; ints = ints + [n for n, _, whole in items if whole]
    if R.random() < .15: q = f'(SELECT * FROM {q} WHERE {C(["a > 0", "o < 3", "c00 IS NOT NULL"])})'
    return f'SELECT i, {", ".join(made)}{C(["", "", ", wide", ", s, d"])} FROM {q}'

def norm(v):
    if v is None: return 'NULL'
    if v in ('True', 'False'): return v.lower()
    try: return v if v.lstrip('-').isdigit() else '%.12g' % float(v)
    except ValueError: return v

def ask(job):
    q, how, want = job
    try: r = subprocess.run([BIN, '--no-init', *how, q], capture_output=True, text=True, timeout=150)
    except subprocess.TimeoutExpired: return 'took too long'
    if r.returncode: return r.stderr[-300:]
    got = sorted([norm(v) for v in x] for x in list(csv.reader(io.StringIO(r.stdout)))[1:])
    return '' if got == want else f'{sum(x != y for x, y in zip(got, want))} of {len(want)} rows, {len(got)} came: {[(x, y) for x, y in zip(got, want) if x != y][:1]}'

bad = refused = late = 0
with ThreadPoolExecutor(2) as pool:
    jobs = []
    for _ in range(N):
        q = f'SELECT COLUMNS(*)::VARCHAR FROM ({query()}) z'
        # Every frame of these is gone through, by us only.
        if 'list(' in q or 'mode(' in q or 'EXCLUDE' in q and ('median' in q or 'quantile' in q): q = q.replace(tables[3], tables[1]).replace(tables[2], tables[1])
        # DuckDB takes minutes for some frames, such as a DISTINCT count over a range with EXCLUDE.
        slow = Timer(20, db.interrupt); slow.start()
        try: want = sorted([norm(v) for v in x] for x in db.execute(q).fetchall())
        except duckdb.InterruptException: late += 1; continue
        except duckdb.Error as e: refused += 1; print('refused', str(e)[:160]) if refused < 4 else 0; continue
        finally: slow.cancel()
        how = C([[], [], ['--workers', '1'], ['--memory', '2'], ['--memory', '6'], ['--memory', '15'], ['--memory', '40'], ['--memory', '3', '--workers', '1']])
        jobs.append((q, how, pool.submit(ask, (q, how, want))))
        if len(jobs) >= 8 or _ == N - 1:
            for q, how, f in jobs:
                if f.result(): bad += 1; print('BAD', how, q, f.result()[:700], flush=True)
            jobs = []
    for q, how, f in jobs:
        if f.result(): bad += 1; print('BAD', how, q, f.result()[:700], flush=True)
print(f'{SEED}: {N} queries, {bad} bad, {refused} refused by DuckDB, {late} slow there'); sys.exit(bad > 0)
