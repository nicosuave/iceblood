# Windows joined to a few keys of their partitions, against DuckDB and `--without keys`. BIN SEED N
# Joins, IN and EXISTS above ranks, totals and offsets with one or two different partitions, over plain and computed keys with nulls.
from place import TESTS
import sys, random, subprocess, duckdb, csv, io
B, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice; c = duckdb.connect()
for t in ('t1', 't2', 't3', 't4', 't5'): c.execute(f"create view {t} as from '{TESTS}/fuzz/lake/{t}.parquet'")
KEYS = ['g', 's', 'k', 'd', 'b', 'k3', 'far']
ROWS = "(select *, k%3 k3, k%20*400000000000000000 far from {})"


def window():
    """A window over a table or over another window, and the columns that it partitions by."""
    by = R.sample(KEYS, C([1, 1, 2, 3])); other = C([by, by, by[:1], R.sample(KEYS, 1), []])
    order = C(['id', 'm, id', 'ts desc, id', 'm desc nulls last, id', 'x nulls first, id'])
    p = lambda part: f"partition by {', '.join(part)} " if part else ''
    calls = [C(['row_number()', 'row_number()', 'rank()', 'dense_rank()']) + f" over ({p(by)}order by {order}) r"]
    for i in range(C([0, 0, 1, 2])):
        calls.append(C(['sum(m)', 'count(*)', 'max(d)', 'min(s)', 'lag(id)', 'lead(id, 2)', 'first_value(id)']) + f" over ({p(C([by, other]))}order by id) z{i}")
    n = len(calls) - 1
    src = ROWS.format(C(['t1', 't3', 't4', 't5']))
    if R.random() < .25: src = f"(select *, count(*) over ({p(R.sample(KEYS, 1))}) c0 from {src})"
    return f"(select id, {', '.join(KEYS)}, m, {', '.join(calls)} from {src} q)", by, n


def query():
    w, by, n = window()
    on = C(by) if R.random() < .75 else C(KEYS)
    few = f"(select distinct {on} from {ROWS.format(C(['t1', 't2', 't3']))} where {C(['id < 4', 'g = 1', 'k between 3 and 5', 'id < 0', 'm > 90', 'true'])} {C(['', 'order by all limit 2'])})"
    cols = ', '.join(['w.id', 'w.r', 'w.' + on] + [f'w.z{i}' for i in range(n)])
    keep = C(['', '', 'w.r = 1', 'w.r <= 2', 'w.r = 1 and w.m > 10', 'w.r > 1', 'w.g is not null'])
    if (how := R.random()) < .5: q = f"select {cols} from {w} w join {few} f on f.{on} = w.{on}"
    elif how < .75: q = f"select {cols} from {w} w"; keep = ' and '.join(x for x in (keep, f"w.{on} in {few}") if x)
    elif how < .85: q = f"select {cols} from {few} f left join {w} w on f.{on} = w.{on}" + (f' and {keep}' if keep else ''); keep = ''
    elif how < .93: q = f"select f.{on}, (select count(*) from t2) n, sum(w.r) t from {w} w join {few} f on f.{on} = w.{on}"
    else: q = f"select {cols} from {w} w join {few} f on f.{on} is not distinct from w.{on}"
    return q + (f" where {keep}" if keep else '') + (' group by all' if 'sum(w.r)' in q else '')


def norm(v):
    if v is None or v == 'NULL': return 'NULL'
    if isinstance(v, bool): return str(v).lower()
    try: return '%.9g' % float(v)
    except (ValueError, TypeError): return str(v)


def ours(q, *more):
    r = subprocess.run([B, '--no-init', *more, '--folder', f'{TESTS}/fuzz/lake', q], capture_output=True, text=True)
    return r.stderr[-400:] if r.returncode else sorted([norm(v) for v in x] for x in list(csv.reader(io.StringIO(r.stdout)))[1:])


ok = bad = refused = 0
for i in range(N):
    q = query()
    try: want = sorted([norm(v) for v in x] for x in c.execute(q).fetchall())
    except duckdb.Error as e: refused += 1; print(str(e)[:200], q); continue
    got = ours(q)
    if got == want and (i % 4 or ours(q, '--without', 'keys') == want): ok += 1
    else: bad += 1; print('BAD', q, got if isinstance(got, str) else ([x for x in got if x not in want][:2], [x for x in want if x not in got][:2], len(got), len(want)), flush=True)
print(seed, 'ok', ok, 'bad', bad, 'duckdb refused', refused)
sys.exit(bool(bad))
