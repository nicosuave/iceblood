"""Random changes and queries of tables with columns of types that Iceberg lacks, against DuckDB:
python3 tests/sql-compare/declared_types.py BIN SEED N"""
import csv, io, random, subprocess, sys, tempfile
import duckdb

BIN, SEED, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
rnd = random.Random(SEED)
folder = tempfile.mkdtemp()
con = duckdb.connect()
text = lambda xs: lambda: "'" + rnd.choice(xs) + "'"
TYPES = {
    'iv': ('interval', text(['1 day', '24 hours', '1 month', '30 days', '-3 days', '00:00:00.5', '1 year 2 months 3 days 04:05:06.789', '0 days'])),
    'uh': ('uhugeint', text(['0', '1', '7', '18446744073709551616', '340282366920938463463374607431768211455'])),
    'hu': ('hugeint', text(['0', '1', '-1', '9223372036854775808', '-99999999999999999999999999999999999999'])),
    'tz': ('timetz', text(['10:00:00+00', '12:00:00+02', '10:00:00.5-05:30', '00:00:00+00', '23:59:59.999999-15'])),
    'tn': ('time_ns', text(['00:00:00', '10:00:00.123456789', '23:59:59.999999999', '10:00:00.1'])),
    'bi': ('bit', text(['0', '1', '01', '0101', '111111111', '000000001'])),
    'js': ('json', text(['1', '"a"', '{"a": 1}', '{"a": [1, 2], "b": null}', '[1, "x", {"a": 2}]', 'null', '{"a": "z"}'])),
    'en': ("enum('x', 'b', 'a', '', 'long name')", text(['x', 'b', 'a', '', 'long name'])),
    'ts': ('timestamp_s', text(['2020-01-01 01:23:45', '2020-01-01 01:23:45.5', '1969-12-31 23:59:59.7', 'infinity'])),
    'tm': ('timestamp(3)', text(['2020-01-01 01:23:45', '2020-01-01 01:23:45.1236', '1969-12-31 23:59:59.9996', '-infinity'])),
    'ti': ('tinyint', text(['-128', '-1', '0', '1', '127'])),
    'sm': ('smallint', text(['-32768', '-1', '0', '1', '32767'])),
    'ut': ('utinyint', text(['0', '1', '7', '255'])),
    'us': ('usmallint', text(['0', '1', '7', '65535'])),
    'ui': ('uinteger', text(['0', '1', '7', '4294967295'])),
    'ub': ('ubigint', text(['0', '1', '7', '9223372036854775807', '9223372036854775808', '18446744073709551615'])),
    'un': ('union(n int, t varchar)', lambda: rnd.choice(['union_value(n := 1)', 'union_value(n := 2)', "union_value(t := 'a')", "union_value(t := '1')"])),
}
def some(c, nulls=.15): return 'null' if rnd.random() < nulls else f'{TYPES[c][1]()}::{TYPES[c][0]}' if c != 'un' else f'{TYPES[c][1]()}::{TYPES[c][0]}'
NESTED = {
    'li': ('interval[]', lambda: f"[{', '.join(some('iv') for _ in range(rnd.randint(0, 3)))}]"),
    'st': ("struct(j json, e enum('x', 'b', 'a', '', 'long name'), h hugeint)", lambda: f"{{'j': {some('js')}, 'e': {some('en')}, 'h': {some('hu')}}}"),
    'ma': ('map(varchar, uhugeint)', lambda: f"map{{'k': {some('uh')}, 'l': {some('uh')}}}"),
    'sn': ('struct(a smallint, b ubigint, c utinyint[])', lambda: f"{{'a': {some('sm')}, 'b': {some('ub')}, 'c': [{some('ut')}, {some('ut')}]}}"),
    'lu': ('union(n int, t varchar)[]', lambda: f"[{some('un')}, {some('un')}]"),
}
ALL = {**TYPES, **NESTED}
def value(c): return some(c) if c in TYPES else 'null' if rnd.random() < .1 else NESTED[c][1]()

def ours(q):
    p = subprocess.run([BIN, '--no-init', '--folder', folder, q], capture_output=True, text=True)
    return list(csv.reader(io.StringIO(p.stdout)))[1:] if p.returncode == 0 else p.stderr[:300]

wrong = refused = 0
def check(q, change=False):
    global wrong, refused
    try: want = [['NULL' if v is None else str(v).lower() if isinstance(v, bool) else str(v) for v in r] for r in con.execute(q).fetchall()]
    except duckdb.Error as e:
        refused += 1
        if change: raise
        return
    got = ours(q)
    if isinstance(got, str) or not change and [r or [''] for r in got] != want:
        wrong += 1
        odd = [(g[0], x, y) for g, w in zip(got, want) for x, y in zip(g, w) if x != y][:2] if isinstance(got, list) and not change and len(got) == len(want) else []
        print('WRONG', q, '\n  ours', str(odd or got)[:400], '\n  duck', '' if odd else str(want)[:400])

def whole(t): check(f"select k, {', '.join(c + '::varchar' for c in ALL)} from {t} order by k")

make = f"create table t (k int, {', '.join(f'{c} {t}' for c, (t, _) in ALL.items())})"
check(make, True)
key = 0
def insert(n):
    global key
    rows = []
    for _ in range(n):
        key += 1
        rows.append(f"({key}, {', '.join(value(c) for c in ALL)})")
    check(f"insert into t values {', '.join(rows)}", True)
insert(60)
whole('t')

one = lambda: rnd.choice(list(TYPES))
def cond():
    c = one()
    return rnd.choice([
        lambda: f"{c} {rnd.choice(['=', '<>', '<', '<=', '>', '>=', 'is distinct from', 'is not distinct from'])} {some(c, .05)}",
        lambda: f"{c} is {rnd.choice(['', 'not '])}null", lambda: f"{c} in ({some(c, 0)}, {some(c, 0)})", lambda: f"{c} between {some(c, 0)} and {some(c, 0)}",
        lambda: f"en {rnd.choice(['=', '<>', 'like', 'ilike', 'not like'])} '{rnd.choice(['x', 'a', 'b', 'long name'])}'", lambda: f"st.e = '{rnd.choice('xba')}'",
        lambda: "js->>'a' = '1'", lambda: "st.h > 0", lambda: "li[1] > interval 1 day", lambda: "ma['k'] > 1", lambda: "union_tag(un) = 'n'", lambda: "un.n = 1", lambda: "st.j->>'a' is not null", lambda: f"{rnd.choice(['ti', 'sm', 'ut', 'us', 'ui', 'ub', 'hu', 'sn.a', 'sn.b', 'sn.c[1]'])} {rnd.choice(['=', '<>', '<', '>='])} {rnd.choice([-129, -1, 0, 1, 7, 127, 256, 65535, 70000, 4294967296, 9223372036854775807, 18446744073709551615, 18446744073709551616, 0.5])}",
        lambda: f"{rnd.choice(['ti', 'sm', 'ut'])} {rnd.choice(['=', '<'])} {rnd.choice(['us', 'ui', 'ub', 'sn.b', 'k'])}",
    ])()

VALUES = ["iv + timestamp '2020-01-31'", 'uh % 7', 'hu + 1', 'abs(hu)', "tz + date '2020-01-01'", 'tn::time', 'bit_count(bi)', '~bi', "js->'a'", "js->>'$.a'", 'json_type(js)', 'upper(en)', "en || '!'", 'length(en)', 'enum_code(en)',
          'union_tag(un)', 'un.n', 'un.t', 'st.e', 'st.h', "st.j->'a'", "li[1]", 'len(li)', "ma['k']", 'map_keys(ma)', 'lu[1]', 'lu[2].t', 'typeof(uh)', 'typeof(lu)', 'hash(en)', "coalesce(en::varchar, 'none')", 'extract(day from iv)', 'greatest(uh, 5::uhugeint)', 'st', 'ti + 0', '-sm', 'ut // 2', 'us % 7', 'ub / 2', 'ub::hugeint + 1', 'ui - 0', 'ti + sm', 'ut & 3::utinyint', 'typeof(ti + sm)', 'typeof(ut + us)', 'typeof(ub + 1)', 'typeof(sn)', 'typeof(coalesce(ti, ui))', 'greatest(ti, us)', 'sn', 'sn.c', 'sn.a', 'list_sum(sn.c)', 'hash(ub)', 'hash(ti)', 'ti::ubigint', 'ub::utinyint']

def query():
    c, d = one(), one()
    down = rnd.choice(['', ' desc']) + rnd.choice([' nulls first', ' nulls last'])
    v = lambda: f"({rnd.choice(VALUES)})::varchar"
    return rnd.choice([
        lambda: f"select k from t where {cond()} order by k", lambda: f"select count(*) from t where {cond()} {rnd.choice(['and', 'or'])} {cond()}",
        lambda: f"select k, {v()}, {v()} from t order by k", lambda: f"select k, {v()} from t where {cond()} order by k",
        lambda: f"select k from t order by {c}{down}, k", lambda: f"select k from t order by {c}{down}, {d}{down}, k limit 7",
        lambda: f"select count(*) n from t group by {rnd.choice([c, f'{c}, {d}', 'st.e', 'li', 'ma'])} order by n", lambda: f"select min({c})::varchar, max({c})::varchar, count({c}), count(distinct {c}) from t where k % 3 = {rnd.randint(0, 2)}" if c not in ('js', 'iv') else f"select count(distinct {c}) from t",
        lambda: f"select k, count(*) over (partition by {c} order by k), lag({c}) over (order by k)::varchar from t order by k",
        lambda: f"select count(*) from t a join t b on a.{c} = b.{c}", lambda: f"select count(*) from t where {c} in (select {c} from t where {cond()})",
        lambda: f"select k from t a where exists (select 1 from t b where b.{c} = a.{c} and b.k < a.k) order by k", lambda: f"select k, x::varchar from (select k, unnest(li) x from t) order by all",
        lambda: "select sum(hu)::varchar, count(uh), sum(k) from t where hu between -5 and 5", lambda: f"select sum({rnd.choice(['ti', 'sm', 'ut', 'us', 'ui', 'ub'])})::varchar, avg({rnd.choice(['ti', 'sm', 'ut', 'us', 'ui', 'ub'])}), bit_or({rnd.choice(['ti', 'ut', 'ub'])})::varchar, typeof(max(ut)), typeof(sum(ub)), typeof(bit_xor(us)) from t where {cond()}", lambda: f"select k from (select k, {c} from t union all select k, {c} from t) where {c} is not null order by k",
    ])()

for i in range(N):
    if rnd.random() < .12:
        kind = rnd.choice(['insert', 'update', 'update', 'delete', 'merge', 'select', 'ctas', 'compact'])
        c = rnd.choice(list(ALL))
        if kind == 'insert': insert(rnd.randint(1, 5))
        # DuckDB leaves an equal interval as it was, '1 day' for '24 hours'.
        elif kind in ('update', 'merge') and c == 'iv': check(f"update t set iv = interval {i} minute where k % 5 = 1", True)
        elif kind == 'update': check(f"update t set {c} = {value(c)} where {cond()} and k % 4 = 1", True)
        elif kind == 'delete': check(f"delete from t where {cond()} and k % 9 = 1", True)
        elif kind == 'merge': check(f"merge into t using (select {rnd.randint(1, key)} k, {value(c)} v) s on t.k = s.k when matched then update set {c} = s.v", True)
        elif kind == 'select': check(f"insert into t select k + {key}, {', '.join(ALL)} from t where k % 11 = 3 and k < 100", True); key *= 2
        elif kind == 'ctas':
            check(f"create or replace table u as select * from t", True)
            whole('u')
        else:
            got = ours("call system.rewrite_data_files(table => 't', options => map('rewrite-all', 'true'))")
            if isinstance(got, str): wrong += 1; print('WRONG', got)
        whole('t')
    else: check(query())
print(f'seed {SEED}: {N} statements, {wrong} wrong, {refused} refused by DuckDB')
sys.exit(wrong > 0)
