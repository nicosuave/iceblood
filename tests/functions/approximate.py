"""approximate.py BIN SEED N: approx_count_distinct, approx_quantile, approx_top_k and reservoir_quantile over a million rows against exact answers of
DuckDB. N queries over random columns and shares, over all rows, by few and by very many groups, with filters, beside other aggregates, after joins, and
with so little memory that groups spill. The bounds are those of docs/functions.md: counts are exact up to 512 values and then within 5 standard errors of
1.6%, quantiles lie within 0.2% of the rows around theirs, and are exact by groups or between the values beside it, and the most frequent values are exact but for ties."""
import csv, io, random, subprocess, sys, tempfile, duckdb
B, SEED, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]); R = random.Random(SEED); C = R.choice; T = tempfile.mkdtemp().replace('\\', '/') + '/t.parquet'
db = duckdb.connect(); db.sql(f'select setseed({R.random()})'); csv.field_size_limit(10**9)
db.sql(f"""copy (select i, i % 7 as few, hash(i) % 5000 as mid, (i * 7919) % 300000 as many, (random() * {C([400, 3000, 10**6])})::int as a, (pow(random(), 4) * 100000)::bigint as skew,
    'v' || (pow(random(), 3) * {C([300, 50000])})::int as s, case when random() < .8 then round(random() * 1000, {C([0, 1, 6])}) end as x, date '2020-01-01' + (random() * 2000)::int as d,
    (random() * 90000)::decimal(12, 2) as m, uuid() as u, case when random() < .001 then i end as rare from range(1000000) r(i)) to '{T}' (row_group_size 100000)""")
COLUMNS = ['a', 'skew', 's', 'x', 'd', 'm', 'u', 'rare', "a % 600", "s || few", "d::varchar", "skew::double", "(few, a % 100)::varchar"]
NUMBERS = ['a', 'skew', 'x', 'm', 'rare', 'few', 'd', 'x::float']
def ours(q, *more):
    p = subprocess.run([B, '--no-init', *more, q], capture_output=True, text=True, timeout=120)
    return p.stderr[:300] if p.returncode else [['' if v == 'NULL' else v for v in r] for r in csv.reader(io.StringIO(p.stdout))][1:]
def exact(q): return [['' if v is None else v for v in r] for r in db.sql(f'select columns(*)::varchar from ({q})').fetchall()]
bad = 0; seen = {}
def wrong(q, why):
    global bad; bad += 1; print('BAD', q, '\n  ', str(why)[:400])
for n in range(N):
    kind = C(['count', 'count', 'quantile', 'top', 'top', 'reservoir']); g = C(['', '', 'few', 'mid', 'many']); w = C(['', '', 'where a % 3 = 0', 'where i < 5000', 'where few <> 2', 'where i < 0'])
    f = C(['', '', '', ' filter (where i % 2 = 0)']); more = C([[], [], ['--memory', '150'], ['--memory', '400', '--workers', '2']]); src = f"'{T}'"
    if R.random() < .2: src = f"(select t.* from {src} t join (select distinct mid as j from {src} where mid % 2 = 0) on mid = j)"
    by, head, order = (f'group by {g}', f'{g}, ', f'order by {g}') if g else ('', '', '')
    seen[kind] = seen.get(kind, 0) + 1
    if kind == 'count':
        c = C(COLUMNS); beside = C(['', ', count(*)', ', sum(a), max(s)', ', count(distinct few)', f', approx_count_distinct({(o := C(COLUMNS))}){f}'])
        q = f'select {head}approx_count_distinct({c}){f}{beside} from {src} {w} {by} {order}'
        got, want = ours(q, *more), exact(q.replace('approx_count_distinct(', 'count(distinct '))
        if isinstance(got, str) or len(got) != len(want): wrong(q, got if isinstance(got, str) else (len(got), len(want))); continue
        for a, b in zip(got, want):
            both = 2 if 'approx' in beside else 1; k = len(head) > 0
            off = [j for j in range(len(b)) if a[j] != b[j] and not (k <= j < k + both and int(b[j]) > 512 and abs(int(a[j]) - int(b[j])) <= .08 * int(b[j]))]
            if off: wrong(q, ('ours', a, 'exact', b, *more)); break
    elif kind in ('quantile', 'reservoir'):
        c, p = C(NUMBERS), C([0, .01, .25, .5, .9, .999, 1]); fn = 'approx_quantile' if kind == 'quantile' else 'reservoir_quantile'
        q = f'select {head}{fn}({c}, {p}){f} as q from {src} {w} {by} {order}'; got = ours(q, *more)
        if isinstance(got, str): wrong(q, got); continue
        cond = ' and '.join(x for x in (w[6:], f[15:-1] if f else '') if x)
        slack = 0 if kind == 'reservoir' or g else .002
        # A reservoir's place is rounded down. The others may lie between the values beside theirs.
        ends = [f'floor((count({c}) - 1) * {p})'] * 2 if kind == 'reservoir' else [f'greatest(floor((count({c}) - 1) * {p - slack}) - 1, 0)', f'least(ceil((count({c}) - 1) * {p + slack}) + 1, count({c}) - 1)']
        ends = [f'list({c} order by {c}) filter (where {c} is not null)[1 + {e}::bigint]' for e in ends]
        rows = exact(f"select {head or '0, '}count({c}), {', '.join(ends)} from {src} {'where ' + cond if cond else ''} {by} {order}")
        have = {r[0]: r[1:] for r in rows} if g else {None: rows[0][1:]}
        for r in got:
            v = r[-1]; e = have.get(r[0] if g else None, ['0', '', ''])
            if e[1] == '' or v == '': ok = v == e[1]
            elif c == 'd': ok = e[1] <= v[:10] <= e[2]
            else: ok = float(e[1]) - .5 - abs(float(e[1])) * 1e-6 <= float(v) <= float(e[2]) + .5 + abs(float(e[2])) * 1e-6
            if not ok: wrong(q, ('ours', r, 'exact', e, *more)); break
    else:
        c, k = C(['a % 600', 'skew', 's', 'few', 'd', 'rare', 'x', 'm::int']), C([1, 3, 10, 40])
        q = f'select {head}unnest(approx_top_k({c}, {k}){f})::varchar as v from {src} {w} {by}'; got = ours(q, *more)
        if isinstance(got, str): wrong(q, got); continue
        cond = ' and '.join(x for x in (w[6:], f[15:-1] if f else '', f'({c}) is not null') if x)
        if g == 'many': cond += ' and many < 2000'
        often = {}; lists = {}
        for r in exact(f"select {g or '0'}, ({c})::varchar, count(*) from {src} where {cond} group by all"): often.setdefault(r[0], {})[r[1]] = int(r[2])
        for r in got: lists.setdefault(r[0] if g else '0', []).append(r[-1])
        for key, counts in often.items():
            mine, best = lists.get(key, []), sorted(counts.values(), reverse=True)[:k]
            if [counts.get(v) for v in mine] != best or len(set(mine)) != len(mine): wrong(q, (key, 'ours', mine[:8], [counts.get(v) for v in mine][:8], 'exact', best[:8], *more)); break
        else:
            if g != 'many' and set(lists) - set(often) - {'0'}: wrong(q, ('groups without values', list(set(lists) - set(often))[:5]))
print(f'{SEED}: {N} queries, {bad} bad', seen); sys.exit(bad > 0)
