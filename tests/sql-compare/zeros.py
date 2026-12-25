"""zeros.py BIN ..: zeros of both signs and NaNs inside lists, structs and maps of a file that DuckDB writes, against DuckDB.

Iceblood has one zero and one NaN, and never writes another. Files of other engines have both zeros, which are equal: in comparisons,
joins, groups, sets, windows and list functions, taken out of the nested value or not. What is shown can differ in the sign."""
import os, shutil, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
import duckdb

BINS = [os.path.abspath(b) for b in sys.argv[1:]]
W = tempfile.mkdtemp(prefix='zeros-')
F = f"'{W}/f.parquet'"
C = duckdb.connect()
C.execute(f"""copy (select 0.0::double x, -0.0::double z, 'nan'::double nx, ['nan'::double] n, [-0.0::double] l, [-0.0::float] f, {{'a': -0.0::double, 'b': 1}} s, {{'a': 0.0::double, 'b': 1}} s0,
    [{{'a': -0.0::double}}] ls, [{{'a': 0.0::double}}] ls0, map {{1: -0.0::double}} m, map {{1: 0.0::double}} m0, [[-0.0::double]] ll, [[0.0::double]] ll0 from range(3)) to {F}""")

# Nested values that are equal, and what is asked of two of them.
PAIRS = [('l', '[x]'), ('f', '[x::float]'), ('f', '[x]'), ('s', 's0'), ('s', "{'a': x, 'b': 1}"), ('ls', 'ls0'), ('m', 'm0'), ('ll', 'll0'), ('ll', '[[x]]'), ('l', '[0.0::double]'), ('n', '[nx]'), ('[z]', '[x]')]
ASKED = ['{a} = {b}', '{a} <> {b}', '{a} is not distinct from {b}', '{a} < {b}', '{a} in ({b}, null)', 'list_contains([{a}], {b})', '{b} = any([{a}])', 'list_position([{a}], {b})', 'len(list_distinct([{a}, {b}]))',
         'case {a} when {b} then 1 else 2 end', '{a} in (select {b} from F)', '{a} not in (select {b} from F)', 'list_has_any([{a}], [{b}])']
BOTH = '(select {a} v from F union all select {b} from F)'
OVER = [f'count(*) from (select distinct v from {BOTH})', f'count(*) from (select v from {BOTH} group by v)', f'count(distinct v) from {BOTH}', f'approx_count_distinct(v) from {BOTH}',
        'count(*) from (select {a} v from F) a join (select {b} v from F) b on a.v = b.v', 'count(*) from (select {a} v from F) a anti join (select {b} v from F) b on a.v = b.v',
        *(f'count(*) from (select {{a}} v from F {op} select {{b}} from F)' for op in ('union', 'except', 'intersect')), f'max(c) from (select count(*) over (partition by v) c from {BOTH})',
        f'max(c) from (select dense_rank() over (order by v) c from {BOTH})', f'max(c) from (select count(*) over (order by v) c from {BOTH})', 'count(*) from F where {a} = {b}']
# Zeros taken out of nested values, and what is asked of one and the zero `x`.
TAKEN = ['z', 'l[1]', 'f[1]', 's.a', 'ls[1].a', 'm[1]', 'll[1][1]', 'list_last(l)', 'list_min(l)', 'list_max(l)', 'list_aggregate(l, \'min\')', 'list_reduce(l, lambda a, b: a)', 'list_any_value(l)', 'map_values(m)[1]',
         'list_reverse(l)[1]', 'list_transform(l, lambda y: y)[1]', 'list_filter(l, lambda y: y = 0)[1]', 'unnest(l)', 'list_sort(l)[1]', '(l || l)[2]', 'list_distinct(l)[1]', 'flatten(ll)[1]', 'list_sum(l)', 'list_mode(l)',
         'list_slice(l, 1, 1)[1]', 'map_entries(m)[1].value', 'coalesce(l[1], 1)', 'greatest(l[1], l[1])']
WITH_X = '(select {e} v from F union all select x from F)'
OF_ONE = ['v = x from (select {e} v, x from F)', 'v in (0.0, 5) from (select {e} v from F)', 'v in (select x from F) from (select {e} v from F)', 'v between 0 and 0 from (select {e} v from F)', '[v] = [x] from (select {e} v, x from F)',
          'v is not distinct from x from (select {e} v, x from F)', 'hash(v) = hash(x) from (select {e} v, x from F)', 'count(*) from (select {e} v from F) join (select x from F) on v = x',
          'count(*) from (select {e} v, 1 k from F) a, (select x from F) b where v = x and k = 1', f'count(distinct v) from {WITH_X}', f'count(*) from (select v from {WITH_X} group by v)',
          f'max(n) from (select count(*) over (partition by v) n from {WITH_X})', f'max(n) from (select dense_rank() over (order by v) n from {WITH_X})']

queries = ['select ' + q.format(a=a, b=b) + ' from F' for a, b in PAIRS for q in ASKED] + ['select ' + q.format(a=a, b=b) for a, b in PAIRS for q in OVER] + ['select ' + q.format(e=e) for e in TAKEN for q in OF_ONE]
queries = [q.replace('from F', f'from {F}') for q in queries]


def ask(b, q):
    p = subprocess.run([b, '--no-init', q], capture_output=True, text=True, timeout=60)
    return sorted(p.stdout.lower().split('\n')[1:-1]) if p.returncode == 0 else p.stderr.strip().split('\n')[0]


wrong = 0
known = [sorted('null' if x is None else str(x).lower() for x, in C.sql(q).fetchall()) for q in queries]
for b in BINS:
    with ThreadPoolExecutor(4) as pool: got = list(pool.map(lambda q: ask(b, q), queries))
    for q, a, k in zip(queries, got, known):
        if a != k:
            wrong += 1
            print(f'{b}: {a}, DuckDB {k}\n{q}')
print(len(queries), 'queries,', wrong, 'wrong')
shutil.rmtree(W)
sys.exit(wrong > 0)
