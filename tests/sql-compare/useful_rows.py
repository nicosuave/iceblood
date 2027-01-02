# Filters on aggregates that only some of the rows can meet (HAVING max(x) >= c, count(*) FILTER (WHERE p) > 0), against DuckDB and against
# iceblood without `useful-rows`. Prints how many plans the rule changed, and fails if it changed none. BIN SEED N
from place import TESTS
import sys, random, subprocess, duckdb, csv, io, os, re
B, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice; c = duckdb.connect()
D = f'{TESTS}/useful_rows'
if not os.path.exists(D):
    os.makedirs(D)
    c.execute(f"""copy (select nullif(i * 7 % 60, 3) k, 't' || i * 5 % 31 s, i % 3 j, nullif(i * 13 % 23 - 11, 4) v, nullif(i % 17 - 8, 2)::decimal(9,2) / 4 p,
        case when i % 41 = 0 then 'nan'::double when i % 7 = 0 then null else i % 19 - 9 end::double f, nullif(i % 5, 1) > 2 b, nullif('n' || i % 9, 'n4') w,
        date '2026-01-01' + (i * 11 % 90)::int d, timestamp '2026-01-01' + interval 1 hour * (i * 17 % 500) ts from range(900) t(i)) to '{D}/e.parquet' (row_group_size 200)""")
    c.execute(f"copy (select i k, i % 4 g from range(70) t(i)) to '{D}/u.parquet'")
E, U = f"'{D}/e.parquet'", f"'{D}/u.parquet'"
CONST = {'v': ['5', '9', '0', '-3', '11', '40'], 'p': ['1.5', '0', '2.00', '-1.25'], 'f': ['7.0', '0.0', '-8.0', "'nan'::double"], 'w': ["'n7'", "'n1'", "''"],
         'd': ["date '2026-03-20'", "date '2026-01-04'"], 'ts': ["timestamp '2026-01-20 03:00:00'", "timestamp '2026-01-01 05:00:00'"]}


def cond():
    x = C(list(CONST))
    return C([f'{x} {C(["=", "<", ">", ">=", "<>"])} {C(CONST[x])}', 'b', 'not b', f'{x} is null', "v > 3 and w = 'n2'", 'v % 4 = 1'])


def agg():
    x, p = C(list(CONST)), cond()
    flt = f' filter (where {p})' if R.random() < .3 else ''
    return C([(f'max({x}){flt}', CONST[x]), (f'min({x}){flt}', CONST[x]), (f'max({x})', CONST[x]), (f'min({x})', CONST[x]),
              (f'count(*) filter (where {p})', '0123'), (f'count(case when {p} then 1 end)', '012'), (f'sum(case when {p} then 1 else 0 end)', '0123'),
              (f'sum(case when {p} then {C("vp")} else 0 end)', ['0', '2', '-1']), (f'count({x}) filter (where {p})', '012'), (f'bool_or({p})', None), (f'bool_and({p})', None),
              (f'max(case when {p} then 1 else 0 end)', '01'), (f'count(distinct {x}) filter (where {p})', '012'), (f'sum(v) filter (where {p})', ['0', '3']),
              *([('count(*)', '0137')] if R.random() < .3 else []), *([(f'sum({C("vp")})', ['0', '3'])] if R.random() < .3 else [])])


def asks(name, consts):
    if consts is None: return C([name, f'not {name}', f'{name} = true', f'{name} is null'])
    k = C(list(consts))
    return C([f'{name} {C([">", ">=", "=", ">", ">=", "<", "<=", "<>"])} {k}', f'{k} {C(["<", "<=", "=", ">"])} {name}', f'{name} between {k} and {C(list(consts))}'])


def query():
    keys = C([['k'], ['k'], ['s'], ['j', 'k'], ['b']])
    aggs = [agg() for _ in range(C([1, 1, 2, 2, 3]))]
    shown = [a for a in aggs if R.random() < .7] or aggs[:1]
    having = C([' and ', ' and ', ' and ', ' or ']).join(asks(*a) for a in aggs if R.random() < .75) or asks(*aggs[0])
    src = C([E, E, E, f"(select * from {E} where v > -6)", f"(select e.* from {E} e join {U} u using (k) where g < 3)"])
    keyed = f"{', '.join(keys)}, {', '.join(f'{a} a{i}' for i, (a, _) in enumerate(shown))} from {src} group by {C([', '.join(keys)] * 5 + [f'rollup({chr(44).join(keys)})'])}"
    form = R.random()
    if form < .7: return f'select {keyed} having {having}'
    outer = C([' and ']).join(asks(f'a{i}', k) for i, (_, k) in enumerate(shown))
    if form < .85: return f'select * from (select {keyed}) where {outer}'
    return f'with x as (select {keyed}) select count(*), max(a0) from x where {outer}'


def plain(row): return [re.sub(r'(\.\d*?)0+$', r'\1', x).rstrip('.').replace('-0', '0') if re.fullmatch(r'-?\d+\.\d+', x) else x for x in row]


def ours(q, *flags):
    r = subprocess.run([B, '--no-init', *flags, q], capture_output=True, text=True)
    return sorted(plain(x) for x in list(csv.reader(io.StringIO(r.stdout)))[1:]) if r.returncode == 0 else r.stderr[-300:]


def show(v): return 'NULL' if v is None else str(v).lower() if isinstance(v, (bool, float)) else str(v)


ok = bad = fired = 0
for _ in range(N):
    q = query()
    try: want = sorted(plain([show(v) for v in x]) for x in c.execute(q).fetchall())
    except duckdb.Error as e: print('BAD query', q, e); bad += 1; continue
    got, other = ours(q), ours(q, '--without', 'useful-rows')
    plans = [subprocess.run([B, '--no-init', '--explain', *o, q], capture_output=True, text=True).stdout for o in ([], ['--without', 'useful-rows'])]
    fired += plans[0] != plans[1]
    if got == want == other: ok += 1
    else: bad += 1; print('BAD', q, '\n  ', str(got)[:300], '\n  ', str(want)[:300], '\n  ', str(other)[:300], flush=True)
print(seed, 'ok', ok, 'bad', bad, 'plans changed', fired)
sys.exit(bool(bad) or not fired)
