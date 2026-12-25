"""window_calls.py BIN SEED N [OPTIONS...]: window calls with an ORDER BY, DISTINCT, IGNORE NULLS or FILTER of their own, offsets, counts and defaults from columns, frames over
keys of all types with offsets from constants and columns, and EXCLUDE, over Parquet files of 1 to 9,000 rows, against DuckDB. Orders end in the row's number wherever ties
would leave the result open."""
import csv, io, os, random, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
from threading import Timer
import duckdb
BIN, SEED, N, OPTS = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]), sys.argv[4:]
R = random.Random(SEED); C = R.choice; T = tempfile.TemporaryDirectory(prefix='iceblood-window-calls-'); db = duckdb.connect(); csv.field_size_limit(1 << 30)
db.execute("set timezone='UTC'; set threads=2"); files = []
for k, n in enumerate([1, 13, 200, 9000]):
    h = lambda j, m: f'(hash(i, {SEED * 9 + j}) % {m})::int'; null = lambda j, e, share=7: f'case when hash(i, {SEED + j}) % {share} > 0 then {e} end'
    files.append(f'{T.name}/w{k}.parquet')
    db.execute(f"""copy (select i::int i, {h(1, C([1, 3, 40]))} g, {null(2, h(3, 30) + ' - 9')} a, {null(4, h(5, 5))} n, {null(6, h(7, 4000) + ' / 8.0')} x, {null(8, "'t' || " + h(9, 20))} s, {null(10, f"date '2024-01-20' + {h(11, 80)}")} d,
        {null(12, f"timestamp '2024-02-27' + interval 1 hour * {h(13, 500)}")} t, {null(14, f'({h(15, 9000)} / 100)::decimal(9, 2)')} m, {null(16, f'({h(17, 40)} - 5)::hugeint * 1000000000000000000000')} w, {null(18, f'({h(19, 60)} / 4)::decimal(30, 2)')} y,
        [{h(20, 9)}, null, {h(21, 9)}] l from range({n}) r(i) order by {C(['i', 'hash(i)', 'i % 7'])}) to '{files[-1]}' (row_group_size {C([2048, 4096])})""")
NUMS = ['a', 'n', 'x', 'm', 'i', 'w']; ALL = NUMS + ['s', 'd', 't', 'y', 'l']
way = lambda: C(['', '', ' desc']) + C(['', '', ' nulls first', ' nulls last'])
def inner(): return C([f'order by {C(ALL)}{way()}, i{C(["", " desc"])}', f'order by i{C(["", " desc"])}', f'order by g, {C(ALL)}{way()}, i'])
FAR = {'a': ['1', '3', 'n'], 'x': ['0.5', '20', 'n'], 'd': ['interval 3 days', 'interval 1 month', 'interval (n) days'], 't': ['interval 5 hours', 'interval 2 days', 'interval (n) hours', 'interval 1 month'], 'm': ['0.25', '10', 'n'],
       'w': ['1000000000000000000000::hugeint', '0::hugeint'], 'y': ['0.5', '3'], 'i': ['2', '40', 'n'], 'n': ['1', '0']}
def frame(key, alone):
    kind = C(['rows', 'rows', 'range', 'groups']) if key in FAR and alone != 'pair' else C(['rows', 'groups'])
    if kind == 'rows' and not alone: kind = 'groups'
    far = lambda: C(FAR[key]) if kind == 'range' else C(['0', '1', '2', '7', '100', 'coalesce(n, 1)'])
    if kind == 'range' and R.random() < .8: pass
    ends = ['unbounded preceding', f'{far()} preceding', 'current row', f'{far()} following', 'unbounded following']; i, j = sorted((R.randrange(4), R.randrange(1, 5)))
    if i == j and i in (1, 3): j = i + 1
    return f' {kind} between {ends[i]} and {ends[j]}' + C(['', '', '', ' exclude current row', ' exclude group', ' exclude ties'])
def call():
    key = C(list(ALL)); alone = R.random() < .6; order = f'order by {key}{way()}' + (', i' if alone else ''); part = C(['', 'partition by g ', 'partition by g ', 'partition by s '])
    e, z = C(ALL), C(NUMS); n = C(['1', '2', 'n', 'i % 4', 'coalesce(n, 1)']); own = inner() if R.random() < .55 else ''
    ig = C(['', '', ' ignore nulls', ' respect nulls'])
    if own or alone: kinds = ['lag', 'lead', 'value', 'value', 'nth', 'ntile', 'rank', 'number', 'agg', 'agg', 'list', 'argm']
    else: kinds = ['agg', 'agg', 'rank']
    k = C(kinds); s = (' ' + own) if own else ''
    ranged = key if not alone or key == 'i' else None
    fr = '' if R.random() < .4 else frame(ranged or '', 'i' if key == 'i' else ('pair' if alone else False)); w = f'over ({part}{order}{fr})'
    # Which of the peers a frame ends at is open for calls that go by the order of rows.
    if k in ('lag', 'lead'): return f"{k}({e}{C(['', f', {n}', f', {n}, null' ])}{ig if not own else ''}{s}) {w}"
    if k == 'value': return f"{C(['first_value', 'last_value'])}({e}{s}{ig}) {w}"
    if k == 'nth': return f"nth_value({e}, {C(['1', '2', '3', 'n + 1', 'i % 4 + 1'])}{s}{ig}) {w}"
    if k == 'ntile': return f"ntile({C(['1', '3', '10', 'n + 1', 'i + 1'])}{s}) {w}"
    if k == 'rank': return f"{C(['rank', 'dense_rank', 'percent_rank', 'cume_dist'] if not own else ['rank', 'percent_rank', 'cume_dist'])}({C(['', f'order by {C(ALL)}{way()}']) if own else ''}) {w}"
    if k == 'number': return f'row_number({own}) {w}'
    f = f" filter (where {C(['a > 0', 's is not null', 'i % 3 > 0', 'false'])})" if R.random() < .25 else ''
    if k == 'list': return f"{C(['list', 'array_agg'])}({C(['distinct ', '']) if not own else ''}{C(['a', 's', 'd', 'i'])}{s}){f} {w}" if own else f'len(list({C(["a", "s"])}){f} {w})'
    if k == 'argm': return f"{C(['arg_max', 'arg_min'])}({e}, {{'k': {C(NUMS)}, 'i': i}}){f} {w}"
    return f"{C([f'sum({z})', f'count({e})', 'count(*)', f'min({e})', f'max({e})', f'avg({C(["a", "x", "m"])})', f'count(distinct {C(["a", "s", "d"])})', 'sum(distinct a)', 'median(a)', f'quantile_disc({C(["a", "d", "s"])}, 0.3)', 'bool_or(a > 5)', 'bit_xor(i)', f'max({C(["a", "s"])}, 2)', 'stddev_pop(a)'])}{f} {w}"
def query():
    f = f"'{C(files + files[2:])}'"; cs = ', '.join(f'{call()} c{k}' for k in range(C([1, 1, 2, 3])))
    return C([f'select i, {cs} from {f}', f'select i, {cs} from {f}', f'select i, {cs} from {f} where i % 5 <> 1', f'select i, {cs} from {f} qualify row_number() over (partition by g order by i) < 9', f'select i, {cs} from (select * from {f} order by a, i limit 300)'])
def same(a, b):
    if a == b: return True
    try: return abs(float(a) - float(b)) <= 1e-9 * max(1, abs(float(a)))
    except ValueError: return False
def ours(q):
    try: p = subprocess.run([BIN, '--no-init', *OPTS, q], capture_output=True, text=True, timeout=20)
    except subprocess.TimeoutExpired: return 'HUNG'
    return p.stderr.strip()[:250] if p.returncode else sorted(csv.reader(io.StringIO(p.stdout[p.stdout.index('\n') + 1:])))
asked = []; refused = alone = bad = slow = 0
for _ in range(N):
    q = f'select columns(*)::varchar from ({query()})'
    stop = Timer(4, db.interrupt); stop.start()
    try: asked.append((q, sorted(['NULL' if v is None else v for v in r] for r in db.execute(q).fetchall())))
    except duckdb.InterruptException: slow += 1
    except duckdb.Error: refused += 1
    finally: stop.cancel()
with ThreadPoolExecutor(3) as pool:
    for (q, want), got in zip(asked, pool.map(lambda x: ours(x[0]), asked)):
        if isinstance(got, str): exec("alone += 1" if 'not supported' in got else "bad += 1"); print('ONLY US' if 'not supported' in got else 'FAILS', q, '\n   ', got); continue
        k = next((k for k, (a, b) in enumerate(zip(want, got)) if len(a) != len(b) or not all(map(same, a, b))), None)
        if len(want) != len(got) or k is not None: bad += 1; print('BAD', q.replace(T.name, 'T'), '\n   rows', len(want), len(got), 'differ', sum(a != b for a, b in zip(want, got)), 'DuckDB', want[k or 0], 'ours', got[k or 0])
print(f'{SEED}: {N} queries, {refused} refused by DuckDB, {slow} slow there, {alone} only by us, {bad} bad'); sys.exit(bad > 0)
