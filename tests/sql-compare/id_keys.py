# id_keys.py BIN SEED N [ROWS] [-v]: random queries on tables keyed by short texts, UUIDs and UUIDs as text, against DuckDB. word_joins.py asks for counts of inner
# joins; this one has every place where a key can be read that a scan may have decoded as a 128-bit number (engine/id_joins.blood): RIGHT, FULL,
# ANTI and MARK joins, functions and casts of keys, windows, set operations, DISTINCT, HAVING, ORDER BY, comparisons with constants.
# ROWS is 80,000 unless given, enough for that way; fewer take it with the limits of tiny.sh. Needs duckdb.
import collections, os, random, sys, tempfile
import duckdb
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'oracles'))
import engines

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
ROWS = int(sys.argv[4]) if sys.argv[4:5] and sys.argv[4].isdigit() else 80_000
R = random.Random(seed); C = R.choice
D = duckdb.connect()

# Each key of a value v. Those of one group are compared with each other.
UUID = 'md5(v::varchar)::uuid'
KEYS = {
    'w': "'session-' || v",
    'x': "case v % 97 when 0 then '' when 1 then 'session-' when 2 then 'Session-' || v when 3 then 'session-' || v || chr(0) when 4 then 'session-' || repeat('é', (v % 9)::int) || v else 'session-' || v end",
    'y': "case when v % 5 = 0 then repeat('z', (v % 40)::int) || v else v::varchar end",
    'u': UUID,
    'a': f'{UUID}::varchar',
    'b': f"case when v % 9 = 0 then upper({UUID}::varchar) when v % 9 = 1 then replace({UUID}::varchar, '-', '') else {UUID}::varchar end",
}
ALIKE = [['w', 'x'], ['w'], ['x'], ['y'], ['u'], ['a', 'b'], ['a'], ['b']]


def files(folder, k):
    """Two tables of one or more files with keys from the same or neighboring values, plain or in dictionaries."""
    made = []
    for t in 'fg':
        parts, values, skip = C([1, 3]), C([ROWS // 50, ROWS, ROWS * 3]), C([0, 0, 500])
        for p in range(parts):
            keys = ', '.join(f'case when i % {R.choice([5, 101])} = {j % 4} then null else {e} end {n}' for j, (n, e) in enumerate(KEYS.items()))
            plain = C(['', ', dictionary_size_limit 1', ', dictionary_size_limit 1', ', parquet_version v2, dictionary_size_limit 1'])
            D.execute(f"""copy (select i, i % 7 g, (hash(i) % 1000)::int n, {keys} from range({ROWS * p // parts}, {ROWS * (p + 1) // parts}) r(i), lateral (select (hash(i + {skip}) % {values})::bigint v))
                to '{folder}/{t}{k}_{p}.parquet' (row_group_size {C([3000, 30000])}{plain})""")
        made.append(f"read_parquet('{folder}/{t}{k}_*.parquet')")
    return made


def read(k, c):
    """An expression that reads key `c` of table or alias `k`."""
    c = f'{k}.{c}'
    return C([c, c, f'{c}::varchar', f'upper({c}::varchar)', f'length({c}::varchar)', f'left({c}::varchar, 10)', f"{c}::varchar || '!'", f"coalesce({c}::varchar, 'none')", f'{c} is null', f"{c}::varchar like '%7%'"])


def constant(c):
    v = R.randrange(ROWS)
    return D.execute(f"select '''' || ({KEYS[c]})::varchar || '''' from (select {v}::bigint v)").fetchone()[0].replace('\0', '')


def where(k, c):
    return C(['', '', f'where {k}.n < {C([20, 400, 900])}', f'where {k}.{c} {C(["<", ">=", "<>"])} {constant(c)}', f'where {k}.{c} in ({constant(c)}, {constant(c)}, {constant(c)})', f'where {k}.{c} is not null and {k}.g <> 3'])


def query(f, g):
    alike = C(ALIKE)
    a, b = C(alike), C(alike)
    p, q = C([(f, g), (g, f), (f, f)])
    l, r = f'(select * from {p} l {where("l", a)}) l', f'(select * from {q} r {where("r", b)}) r'
    on = f'l.{a} = r.{b}' + C(['', '', ' and l.g = r.g', ' and l.w = r.w', ' and l.n < r.n'])
    how = C(['', '', 'left', 'right', 'full'])
    agg = C(['count(*)', 'count(*), sum(l.n), sum(r.n)', f'count(distinct l.{a}), count(distinct r.{b})', f'min(l.{a})::varchar, max(r.{b})::varchar', f'count({read("l", a)}), max({read("r", b)})'])
    return C([
        lambda: f'select {agg} from {l} {how} join {r} on {on}',
        lambda: f'select {read("l", a)} k, {agg} from {l} {how} join {r} on {on} group by 1 order by 1 nulls first limit 50',
        lambda: f'select l.{a} k, r.g, count(*) c, max(r.n) from {l} {how} join {r} on {on} group by all having count(*) > {C([0, 1, 3])} order by c desc, k, r.g limit 40',
        lambda: f'select l.i, r.i, {read("l", a)}, {read("r", b)} from {l} {how} join {r} on {on} order by 1, 2 limit 60',
        lambda: f'select l.{a}, r.{b}, r.n from {l} {how} join {r} on {on} order by l.{a}, r.{b}, r.n limit 60',
        lambda: f'select count(*), sum(l.n), min(l.{a})::varchar from {l} {C(["semi", "anti"])} join {r} on {on}',
        lambda: f'select l.g, count(*), count(distinct l.{a}) from {l} where l.{a} {C(["", "not "])}in (select r.{b} from {r} where r.{b} is not null) group by 1 order by 1',
        lambda: f'select l.g, count(*) filter (where exists (select 1 from {r} where r.{b} = l.{a})), sum(l.n) from {l} group by 1 order by 1',
        lambda: f'select count(*), sum(c), min(k)::varchar from (select l.{a} k, count(*) c from {l} group by 1) x {how} join (select r.{b} j, max(r.n) m from {r} group by 1) y on x.k = y.j',
        lambda: f'select count(*), min(k)::varchar, max(k)::varchar from (select l.{a} k from {l} {C(["union", "intersect", "except", "union all", "except all"])} select r.{b} from {r})',
        lambda: f'select count(*), sum(rn), sum(m) from (select row_number() over (partition by l.{a} order by l.i, r.i) rn, max(r.n) over (partition by l.{a}) m from {l} join {r} on {on})',
        lambda: f'select l.{a}, l.g, count(*) c, sum(l.n) s from {l} group by 1, 2 order by c desc, s desc, 1, 2 limit 30',
        lambda: f'select k, n from (select l.{a} k, max(l.n) n from {l} group by 1) order by n desc, k limit 25',
        lambda: f'select l.g, arg_max(l.{a}, l.i)::varchar, count(distinct l.{a}), count(distinct r.{b}) from {l} {how} join {r} on {on} group by 1 order by 1',
        lambda: f'with c as materialized (select distinct l.{a} k, r.g, r.n from {l} join {r} on {on}) select count(*), count(distinct x.k), sum(y.n) from c x join c y on x.k = y.k and x.g = 1 and y.g = 2',
    ])()


def told(rows): return [tuple(str(v) for v in r) for r in rows]


with tempfile.TemporaryDirectory(prefix='iceblood-ids-') as folder:
    S = engines.Session('ids', BIN, [], [])
    seen = collections.Counter()
    for k in range(N):
        if k % 60 == 0: f, g = files(folder, k)
        q = query(f, g)
        # Keys of few values can make too many pairs.
        D.execute('begin')
        try: want = told(D.execute(q).fetchall())
        except duckdb.Error as e: want = str(e)
        D.execute('rollback')
        try: got = told(S.rows(q))
        except (engines.Refused, engines.Broken) as e: got = str(e)
        refused = isinstance(want, str), isinstance(got, str)
        how = 'both refuse' if all(refused) else 'only DuckDB refuses' if refused[0] else 'same' if want == got else 'WRONG'
        seen[how] += 1
        if how == 'WRONG' or refused[0] and '-v' in sys.argv:
            other = [(x, y) for x, y in zip(want, got) if x != y][:2] if not any(refused) else (want[:300], got[:300])
            print(f'--- {how}\n{q}\n  {len(want)} and {len(got)}, DuckDB and iceblood: {str(other)[:700]}', flush=True)
    S.close()
print(seed, dict(seen))
sys.exit(1 if seen['WRONG'] else 0)
