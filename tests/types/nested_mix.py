# Random queries that mix ENUMs, fixed-length lists, structs, maps and plain columns with joins, groups, windows, sorts, set operations and
# UNNEST, read from Parquet files, against DuckDB: values and types.   nested_mix.py BIN SEED COUNT
import sys, random, subprocess, tempfile, duckdb, csv, io
B, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]); R = random.Random(seed); C = R.choice
E = "enum('zeta','alpha','Mid','','beta')"; F = "enum('beta','alpha','x')"
with tempfile.TemporaryDirectory(prefix='nestmix-') as d:
    c = duckdb.connect(config={'memory_limit': '2GB', 'threads': 2, 'temp_directory': d})
    n = C([40, 700, 6000])
    names = "['zeta','alpha','Mid','','beta']"
    for t, m in (('t', n), ('u', max(9, n // 5))):
        c.execute(f"""copy (select i::bigint id, (i * 7 % 5)::int g, case when i % 6 = 5 then null else {names}[i * 3 % 5 + 1] end e, case when i % 9 = 0 then null else [i % 4, i * 5 % 11, case when i % 8 = 1 then null else i % 3 end]::int[] end l3,
         [ (i % 13)::double / 4, -i % 7] l2, list_transform(range(i % 4), lambda x: {names}[(x + i) % 5 + 1]) le, 'txt' || i % 17 s, (i % 97)::decimal(7,2) dc, date '2020-01-01' + (i % 50)::int dt from range({m}) r(i)) to '{d}/{t}.parquet' (row_group_size 2048)""")
    def T(a, f): return f"(select id, g, s, dc, dt, e::{E} e, l3::int[3] a3, l2::double[2] a2, le::{E}[] le, {{'k': e::{E}, 'a': l3::int[3]}} st, map([e::{E}], [l2::double[2]]) mp from '{d}/{f}.parquet' where e is not null or id % 2 = 0) {a}"
    def val(a='t'):
        p = a + '.'
        return C([f"{p}e", f"{p}a3", f"{p}a2", f"{p}le", f"{p}st", f"{p}st.k", f"{p}st.a", f"[{p}e]", f"[{p}e, null]", f"{p}le[1]", f"{p}a3[2]", f"[{p}a3, {p}a3]", f"{{'q': [{p}e]}}", f"{p}s", f"{p}g", f"{p}dt", f"{p}e::varchar", f"{p}le::varchar", f"{p}a3::varchar", f"{p}st::varchar",
          f"list_sort({p}le)", f"list_sort(list_distinct({p}le))", f"list_reverse({p}a3)", f"list_concat({p}le, [{p}e])", f"{p}a3::bigint[3]", f"array_value({p}g, {p}g)", f"coalesce({p}e, 'beta')", f"case when {p}g > 2 then {p}e end", f"case when {p}g > 2 then {p}a3 else [1,2,3]::int[3] end", f"{p}le::varchar[]", f"list_transform({p}le, lambda q: q)", f"list_filter({p}le, lambda q: q > 'alpha')",
          f"struct_extract({p}st, 'k')", f"map_keys({p}mp)", f"map_values({p}mp)", f"to_json({p}st)", f"to_json({p}a2)", f"typeof({p}st)", f"typeof([{p}a3])", f"array_distance({p}a2, [1,2]::double[2])", f"greatest({p}e, 'Mid')", f"list_position({p}le, 'beta')", f"list_contains({p}le, {p}e)", f"{p}e = 'zeta'", f"{p}a3 < [2,2,2]::int[3]", f"enum_code({p}e)", f"length({p}le)", f"{p}le[1:2]", f"list_max({p}le)", f"{p}dc"])
    def cond(a='t'):
        p = a + '.'
        return C([f"{p}e > 'alpha'", f"{p}e in ('beta', 'Mid')", f"{p}e = 'zeta'", f"{p}e is null", f"{p}a3 = [1,5,1]::int[3]", f"{p}a3[1] = 2", f"{p}le = ['beta']::{E}[]", f"{p}le > ['alpha']::{E}[]", f"{p}st.k <> 'beta'", f"{p}st is distinct from {{'k': 'zeta', 'a': [0,0,0]}}", f"{p}e between 'alpha' and 'beta'", f"{p}g = 1", f"list_contains({p}le, 'Mid')", f"{p}e < {p}le[1]", f"{p}e::varchar like '%a'", f"{p}s < 'txt2'", f"{p}e = any({p}le)", "true"])
    def key(p): return C(['e', 'a3', 'le', 'st', 'st.k', 'g', 'le[1]', 'a2', 's'])
    def agg(): x = val(); return C([f"count({x})", f"count(distinct {x})", f"min({x})", f"max({x})", f"list({x} order by t.id)", f"first({x} order by t.id)", f"arg_min({x}, t.id)", f"arg_max({x}, t.id)", f"last({x} order by t.id)", "min(t.e)", "max(t.le)", "min(t.st)", "max(t.a3)", "count(*)", f"list(distinct t.e order by t.e)", "sum(t.dc)", f"min({x}, 2)", f"max({x}, 2)"])
    def query():
        k = R.randrange(9); v = [val() for _ in range(C([1, 2, 3]))]; vs = ', '.join(v); w = cond()
        if k == 0: return f"select {vs}, t.id from {T('t','t')} where {w} and {cond()}"
        if k == 1: return f"select {vs}, {agg()}, {agg()} from {T('t','t')} where {w} group by {', '.join(str(i + 1) for i in range(len(v)))}"
        if k == 2: x = key('t'); return f"select t.id, u.id, {val()}, {val('u')} from {T('t','t')} {C(['join', 'left join', 'full join'])} {T('u','u')} on t.{x} = u.{x} and t.g = u.g and t.id % 40 = u.id % 40"
        if k == 3: return f"select distinct {vs} from {T('t','t')} where {w}"
        if k == 4: return f"select t.id, {C(['min', 'max', 'first', 'lag', 'lead', 'last'])}({val()}) over (partition by t.{key('t')} order by t.id{C(['', ' desc'])}), rank() over (partition by t.g order by t.{key('t')}{C(['', ' desc', ' nulls first'])}) from {T('t','t')}"
        if k == 5: return f"select t.id, {vs} from {T('t','t')} order by {val()}{C(['', ' desc'])}, {val()}, t.id limit {C([5, 60])}"
        if k == 6: x = val(); return f"select {x} from {T('t','t')} where {w} {C(['union', 'union all', 'except', 'intersect'])} select {x} from {T('t','u')}"
        if k == 7: return f"select t.id, x, {val()} from {T('t','t')}, unnest({C(['t.le', 't.a3', '[t.a3]', '[t.st]', '[t.e, null]', 't.a2'])}) q(x) where {w}"
        return f"select {agg()}, {agg()}, {agg()} from {T('t','t')} where {w} group by {C(['rollup', 'cube'])} (t.{key('t')}, t.{key('t')})"
    def norm(x):
        try: f = float(x); return '%.10g' % f if '.' in x or 'e' in x else x
        except ValueError: return x
    bad = refused = both = 0; why = {}
    for i in range(N):
        q = query(); cols = None
        try: r = c.execute(q); types = [str(x[1]) for x in r.description]; c.execute(f"create or replace temp table w as select * from ({q}) z({', '.join('c%d' % k for k in range(len(types)))})"); err = None
        except Exception as e: err = str(e)
        z = ', '.join(f'c{k}' for k in range(len(types))) if not err else None
        qq = f"select {', '.join(f'c{k}::varchar, typeof(c{k})' for k in range(len(types)))} from ({q}) z({z})" if not err else q
        x = subprocess.run([B, '--no-init', qq], capture_output=True, text=True, timeout=120)
        if err: 
            both += 1
            if not x.returncode and 'Conversion' not in err: why.setdefault('DuckDB only: ' + err[:150], q)
            continue
        if x.returncode: refused += 1; why.setdefault('refused: ' + x.stderr[:170].replace('\n', ' '), q); continue
        f = io.StringIO(); c.execute(f"copy (select {', '.join(f'c{k}::varchar, typeof(c{k})' for k in range(len(types)))} from w) to '{d}/w.csv' (header, nullstr 'NULL')")
        want = sorted([norm(v) for v in r] for r in list(csv.reader(open(d + '/w.csv')))[1:]); got = sorted([norm(v) for v in r] for r in list(csv.reader(io.StringIO(x.stdout)))[1:])
        if want != got:
            bad += 1; df = [(a, b) for a, b in zip(want, got) if a != b][:2]; print('BAD', seed, i, len(want), len(got), str(df)[:500], '\n   ', q, flush=True)
    for k, q in why.items(): print(k, '|', q[:600] if k[0] == 'r' else '')
    print(f'{seed}: {N} over {n} rows, {bad} bad, {refused} refused by iceblood alone, {both} by DuckDB')
sys.exit(bool(bad or refused))
