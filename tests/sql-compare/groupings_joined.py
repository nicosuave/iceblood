# groupings_joined.py BIN SEED N [-v]: two to four groupings or totals of one table joined on some of their keys and aggregates, by = and other comparisons, beside
# joins to other tables, EXISTS, IN and scalar subqueries, against DuckDB. groups_fused.py joins such groupings on their keys alone. A wrong
# answer is asked again with `--without fuse`, to tell whether sharing the scan (engine/groups_fused.blood) made it. Needs duckdb.
import collections, os, random, sys, tempfile, threading
import duckdb
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'oracles'))
import engines

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice
D = duckdb.connect()
D.execute("set memory_limit = '2GB'")

KEYS = ['u', 'kind', 's', 'd']
AGGREGATES = ['count(*)', 'count(v)', 'sum(v)', 'min(v)', 'max(v)', 'count(distinct v)', 'min(s)', 'max(d)', 'count(*) filter (where v > 5)', 'arg_min(v, i)', 'bool_or(v = 3)::int', 'sum(v) + count(*)']
TEXT = {'s', 'min(s)'}
DATE = {'d', 'max(d)'}


def tables(folder):
    n = C([300, 5000, 40000])
    users = C([12, 90, n // 6])
    D.execute(f"""create or replace table e as select i, case when hash(i) % 23 = 0 then null else (hash(i, 1) % {users})::int end u, (hash(i, 2) % 5)::int kind,
        case when hash(i, 3) % 19 = 0 then null else 's' || hash(i, 3) % {C([3, 40])} end s, date '2024-01-01' + (hash(i, 4) % {C([4, 30])})::int d,
        case when hash(i, 5) % 11 = 0 then null else (hash(i, 5) % {C([4, 12])})::int end v from range({n}) r(i)""")
    D.execute(f"create or replace table p as select i id, (i % 7)::int g, 's' || i % 9 s, date '2024-01-01' + (i % 6)::int d, (hash(i) % 9)::int v from range({users * 3 // 4}) r(i)")
    for t in 'ep': D.execute(f"copy {t} to '{folder}/{t}.parquet' (row_group_size {C([2000, 20000])})")


def kind(e): return 'text' if e in TEXT else 'date' if e in DATE else 'number'


def filters(k=''):
    return C(['', f'{k}kind = {R.randrange(5)}', f'{k}kind in (1, {R.randrange(5)})', f'{k}v > {R.randrange(4)}', f'{k}kind <> 2 and {k}d > date \'2024-01-02\'', f"{k}s <> 's1'", f'{k}u % 7 = 3', f'{k}u = {R.randrange(12)}'])


def grouping(name, keys, near):
    """The SELECT of a grouping, and its columns with the kind of each. If `near`, with a filter of the kind that lets several share a scan."""
    made = [(k, k) for k in keys] + [(f'{name}{j}', a) for j, a in enumerate(R.sample(AGGREGATES[:6] if near else AGGREGATES, C([1, 2, 3])))]
    w = [C([f'kind = {R.randrange(3)}', f'kind in ({R.randrange(3)}, {R.randrange(3)})'])] if near else [f for f in (filters(), C(['', filters()])) if f]
    h = C(['', '', '', f' having count(*) > {C([1, 3])}', ' having max(v) is not null'])
    items = ', '.join(e if e == n else f'{e} {n}' for n, e in made)
    return f"(select {items} from e{' where ' + ' and '.join(w) if w else ''}{' group by ' + ', '.join(keys) + h if keys else ''}) {name}", [(f'{name}.{n}', kind(e)) for n, e in made]


def condition(left, right, keys):
    """Some keys, and often an aggregate or a comparison that is no equality of keys."""
    on = [f'{left[0][0].split(".")[0]}.{k} = {right[0][0].split(".")[0]}.{k}' for k in keys if R.random() < .85]
    for _ in range(C([0, 1, 1, 2])):
        pairs = [(a, b) for a, x in left for b, y in right if x == y]
        if not pairs: break
        a, b = C(pairs)
        on.append(f'{a} {C(["=", "=", "=", "=", "is not distinct from", "<>", "<="])} {b}')
    if not on:
        pairs = [f'{a} = {b}' for a, x in left for b, y in right if x == y]
        on = [C(pairs) if pairs else 'true']
    R.shuffle(on)
    return ' and '.join(on)


def query():
    keys = R.sample(KEYS, C([0, 1, 1, 1, 2, 2, 3]))
    if keys == ['kind'] or keys == ['d']: keys.append('u')
    names = 'abcd'[:C([2, 2, 2, 3, 4])]
    near = C([True, False])
    if near: keys = C([[], ['u'], ['u', 'kind'], ['kind', 'u'], ['u', 's']])
    parts = [grouping(n, keys, near) for n in names]
    text, seen = parts[0][0], list(parts[0][1])
    for sql, cols in parts[1:]:
        text += f'\n  {C(["join", "join", "join", "join", "left join", "right join", "full join"])} {sql} on {condition(seen, cols, keys)}'
        seen += cols
    where = []
    num = [c for c, k in seen if k == 'number']
    for _ in range(C([0, 1, 1, 2])):
        c, kk = C([(c, k) for c, k in seen if c.split('.')[1] in keys] if keys and C([0, 1, 1]) else seen)
        o = {'text': 's', 'date': 'd', 'number': C(['id', 'g'])}[kk]
        more = C(['', f' and p.v > {R.randrange(6)}', f' and p.v <= {C(num)}' if num else ''])
        what = C(['join', 'join', 'exists', 'not exists', 'in', 'not in', 'scalar'])
        if what == 'join':
            text += f'\n  {C(["join", "left join"])} (select * from p) p{len(where)} on p{len(where)}.{o} = {c}'
            # Another equality with the same column: what it is equal to on both sides has to be equal, too.
            same = [x for x, k in seen if k == kk and x != c]
            if same and C([0, 1]): where.append(f'p{len(where)}.{o} = {C(same)}')
            else: where.append('true')
        elif what in ('exists', 'not exists'): where.append(f'{what} (select 1 from p where p.{o} = {c}{more})')
        elif what == 'scalar': where.append(f'(select count(*) from p where p.{o} = {c}{more}) < {C([1, 3, 20])}')
        else: where.append(f'{c} {what} (select p.{o} from p where p.v < {R.randrange(9)})')
    if num and C([0, 0, 1]): where.append(f'{C(num)} {C([">", "<", "="])} {C([1, 3, 10])}')
    if C([0, 0, 1]) and 'u' in keys: where.append(f'{C(names)}.u % 7 = 3')
    if C([0, 0, 1]) and 'kind' in keys: where.append(f'{C(names)}.kind = {R.randrange(5)}')
    if C([0, 0, 1]):
        (x, a), (y, b) = R.sample(seen, 2)
        if a == b: where.append(f'{x} = {y}')
    w = '\nwhere ' + ' and '.join(where) if where else ''
    some = [c for c, _ in R.sample(seen, min(len(seen), 4))]
    order = ', '.join(str(j + 1) for j in range(len(some)))
    totals = ', '.join(f'count({c})' if k != 'number' else f'sum({c})' for c, k in seen)
    return C([f'select count(*), {totals}\nfrom {text}{w}', f'select {", ".join(some)}\nfrom {text}{w}\norder by {order} limit 60', f'select {some[0]}, count(*), {totals}\nfrom {text}{w}\ngroup by 1 order by 1 limit 60'])


def told(rows): return [tuple(str(v) for v in r) for r in rows]


def ask(session, q):
    try: return told(session.rows(q))
    except (engines.Refused, engines.Broken) as e: return str(e)


with tempfile.TemporaryDirectory(prefix='iceblood-groupings-') as root:
    setup = [f"create temp view {t} as select * from read_parquet('{root}/{{}}/{t}.parquet')" for t in 'ep']
    seen, S = collections.Counter(), []
    for k in range(N):
        if k % 100 == 0:
            for s in S: s.close()
            os.mkdir(f'{root}/{k}'); tables(f'{root}/{k}')
            S = [engines.Session(name, BIN, options, [v.format(k) for v in setup]) for name, options in (('shared', ['--memory', '2000']), ('apart', ['--memory', '2000', '--without', 'fuse']))]
        q = query()
        # Some join billions of rows.
        timer = threading.Timer(3, D.interrupt)
        timer.start()
        try: want = told(D.execute(q).fetchall())
        except (duckdb.InterruptException, duckdb.OutOfMemoryException):
            seen['too large'] += 1
            continue
        except duckdb.Error as e: want = str(e)
        finally: timer.cancel()
        got = ask(S[0], q)
        refused = isinstance(want, str), isinstance(got, str)
        how = 'both refuse' if all(refused) else 'only DuckDB refuses' if refused[0] else 'same' if want == got else 'WRONG'
        seen[how] += 1
        if how == 'WRONG' or refused[0] and '-v' in sys.argv:
            other = [(x, y) for x, y in zip(want, got) if x != y][:2] if not any(refused) else [x[:300] if isinstance(x, str) else x[:2] for x in (want, got)]
            apart = 'right' if ask(S[1], q) == want else 'wrong too'
            many = ['an error' if isinstance(x, str) else f'{len(x)} rows' for x in (want, got)]
            print(f'--- {how}, {apart} without fuse\n{q}\n  {many[0]} and {many[1]}, DuckDB and iceblood: {str(other)[:700]}', flush=True)
    for s in S: s.close()
print(seed, dict(seen))
sys.exit(1 if seen['WRONG'] else 0)
