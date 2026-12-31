# unnest_filters.py BIN SEED N: predicates that can fail above UNNEST of constant series and lists,
# empty/null lists, multi-list padding, WITH ORDINALITY and LEFT JOIN, against DuckDB.
import csv, io, os, random, subprocess, sys, tempfile, duckdb

BIN, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
db = duckdb.connect()
home = tempfile.mkdtemp()

clean = os.path.join(home, 'clean.parquet')
dirty = os.path.join(home, 'dirty.parquet')
db.execute(f"""copy (select i::bigint id, (i % 7)::bigint x, (1 + i % 5)::bigint y,
    (10 * (i % 6))::varchar s,
    case i % 5 when 0 then null::int[] when 1 then []::int[] when 2 then [i::int]
        when 3 then [i::int, (i + 1)::int] else [i::int, (i + 1)::int, (i + 2)::int, (i + 3)::int] end arr
    from range(40) r(i)) to '{clean}'""")
db.execute(f"""copy (select i::bigint id,
    case when i = 5 then 9223372036854775807::bigint else (i % 7)::bigint end x,
    case when i = 7 then 0::bigint else (1 + i % 5)::bigint end y,
    case when i = 3 then 'bad' else (10 * (i % 6))::varchar end s,
    case i % 4 when 0 then null::int[] when 1 then []::int[] when 2 then [i::int] else [i::int, (i + 1)::int, (i + 2)::int] end arr
    from range(12) r(i)) to '{dirty}'""")

NON_EMPTY_SERIES = [
    'generate_series(1, 3)',
    'generate_series(3, 1, -1)',
    'generate_series(1, 1)',
    'range(1, 4)',
    'range(4, 1, -1)',
    "generate_series(timestamp '2024-01-01', timestamp '2024-01-03', interval 1 day)",
    "generate_series(timestamp '2024-01-03', timestamp '2024-01-01', interval '-1' day)",
    "generate_series(timestamp '2024-01-01', timestamp '2024-01-01', interval 1 month)",
]
EMPTY_SERIES = [
    'generate_series(3, 1)',
    'generate_series(1, 3, -1)',
    'range(1, 1)',
    'range(1, 3, 0)',
    "generate_series(timestamp '2024-01-03', timestamp '2024-01-01', interval 1 day)",
    "range(timestamp '2024-01-01', timestamp '2024-01-01', interval 1 day)",
    "generate_series(timestamp '2024-01-01', timestamp '2024-01-03', interval 0 day)",
]
NON_EMPTY_LISTS = [
    '[1, 2]',
    '[10, 20, 30]',
    '[null::int]',
    '[1, null::int, 3]',
    "['a', 'bb']",
]
EMPTY_LISTS = [
    '[]::int[]',
    'null::int[]',
]
ALL_LISTS = NON_EMPTY_SERIES + EMPTY_SERIES + NON_EMPTY_LISTS + EMPTY_LISTS


def failing_pred(alias=''):
    p = f'{alias}.' if alias else ''
    return R.choice([
        f'{p}s::int = {R.choice([0, 10, 20, 30])}',
        f'{p}s::int + 1 = {R.choice([11, 21, 31])}',
        f'1 // {p}y = 1',
        f'{p}x + {p}y = {R.choice([2, 3, 5])}',
        f'{p}x + 1 = {R.choice([2, 4, 6])}',
    ])


def query():
    is_dirty = R.random() < 0.45
    src = f"'{dirty}'" if is_dirty else f"'{clean}'"
    shape = R.randrange(5)
    guard = R.choice(['', 'id > 8 and ', 'id = 1 and ']) if is_dirty and R.random() < 0.35 else ''
    if shape == 0:
        # Single-list UNNEST in subquery with failing predicate above.
        lst = R.choice(ALL_LISTS)
        pred = guard + failing_pred()
        return f'select id, k from (select id, x, y, s, unnest({lst}) k from {src}) where {pred}'
    if shape == 1:
        # Multi-list UNNEST of differing lengths (const + const or const + column).
        l1 = R.choice(NON_EMPTY_LISTS + NON_EMPTY_SERIES[:4] + EMPTY_LISTS)
        l2 = R.choice(NON_EMPTY_LISTS[:4] + EMPTY_LISTS + ['arr', 'arr'])
        pred = guard + failing_pred()
        return f'select id, a, b from (select id, x, y, s, unnest({l1}) a, unnest({l2}) b from {src}) where {pred}'
    if shape == 2:
        # FROM UNNEST with WITH ORDINALITY (place=true) and optional LEFT JOIN (keep=true).
        lst = R.choice(NON_EMPTY_LISTS + EMPTY_LISTS + NON_EMPTY_SERIES[:4] + EMPTY_SERIES[:3])
        join = R.choice([', unnest', ' left join unnest'])
        on = ' on true' if 'left join' in join else ''
        ord_sql = R.choice([' with ordinality u(k, ord)', ' u(k)'])
        cols = 'id, k, ord' if 'ord' in ord_sql else 'id, k'
        pred = guard + failing_pred()
        return f'select {cols} from (select id, x, y, s, {cols[4:]} from {src} t{join}({lst}){ord_sql}{on}) where {pred}'
    if shape == 3:
        # Join below UNNEST of a constant series/list (d07 shape).
        if is_dirty:
            pred = R.choice(['a.s::int = b.s::int', '1 // a.y = b.y'])
            if R.random() < 0.5:
                # Non-empty constant series/list: both engines evaluate the join predicate and fail.
                lst = R.choice(NON_EMPTY_SERIES[:4] + NON_EMPTY_LISTS[:3])
                return f'select a.id, b.id, k from {src} a, {src} b, unnest({lst}) u(k) where {pred}'
            # Empty list in SELECT unnest subquery: both engines drop all rows before the outer filter.
            lst = R.choice(EMPTY_SERIES[:3] + EMPTY_LISTS)
            return f'select aid, bid, k from (select a.id aid, b.id bid, a.s a_s, b.s b_s, a.y a_y, b.y b_y, unnest({lst}) k from {src} a, {src} b) where {pred.replace("a.", "a_").replace("b.", "b_")}'
        lst = R.choice(NON_EMPTY_SERIES[:4] + EMPTY_SERIES[:3] + NON_EMPTY_LISTS[:3] + EMPTY_LISTS)
        pred = R.choice([
            'a.x + 1 = b.x',
            'a.s::int = b.s::int and a.id < 6 and b.id < 6',
            'a.x + b.x = 4 and a.id < 8 and b.id < 8',
        ])
        return f'select a.id, b.id, k from {src} a, {src} b, unnest({lst}) u(k) where {pred}'
    # Constant struct list (Pack) + failing predicate.
    lst = R.choice(["[{'a': 1}, {'a': 2}]", "[{'a': null::int}]", '[]::struct(a int)[]'])
    pred = guard + failing_pred()
    return f'select id, k.a from (select id, x, y, s, unnest({lst}) k from {src}) where {pred}'


def shown(v):
    if v is None or v in ('', 'NULL'): return 'NULL'
    return str(v)


ok = errs = bad = 0
for _ in range(N):
    q = query()
    dd_err = None
    try:
        want = sorted([shown(v) for v in r] for r in db.execute(q).fetchall())
    except duckdb.Error as e:
        dd_err = str(e)
        want = None
    p = subprocess.run([BIN, '--no-init', q], capture_output=True, text=True)
    if dd_err is not None:
        if p.returncode != 0:
            errs += 1
        else:
            bad += 1
            print('BAD (expected error)', q.replace(home, ''), 'dd:', dd_err.splitlines()[0], 'ib:', p.stdout[:200], flush=True)
        continue
    got = sorted([shown(v) for v in r] for r in list(csv.reader(io.StringIO(p.stdout)))[1:] if r)
    if p.returncode or got != want:
        bad += 1
        print('BAD', q.replace(home, ''), p.stderr[:400], len(got), len(want), next(((a, b) for a, b in zip(got, want) if a != b), ''), flush=True)
    else:
        ok += 1
print(seed, 'ok', ok, 'errs', errs, 'bad', bad)
sys.exit(bad > 0)
