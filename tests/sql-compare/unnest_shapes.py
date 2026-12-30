# Random queries over UNNEST of lists of very uneven lengths, small memory limits, against DuckDB. Every sink: groups, DISTINCT, distinct
# aggregates, grouping sets, windows, sorts, top-N, joins on either side, set operations, lists, plain rows.
# Usage: unnest_shapes.py BIN SEED COUNT [TINY]; with TINY the memory limits are for the build of tests/sql-compare/tiny.sh.
import sys, random, subprocess, tempfile, duckdb, os
B, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]); TINY = len(sys.argv) > 4
R = random.Random(seed); C = R.choice
with tempfile.TemporaryDirectory(prefix='unnest-shapes-') as d:
    c = duckdb.connect(config={'memory_limit': '3GB', 'threads': 2, 'temp_directory': d}); c.execute(f"select setseed({(seed % 1000) / 1000})")
    rows, big = C([(6, 160000), (300, 60000), (4000, 40000), (9000, 12000)]); every = max(2, rows // C([2, 4, 9]))
    if TINY: big //= 6
    ln = f"(case when i % {every} = 1 then {big} + i % 7 when i % 11 = 0 then 0 when i % 13 = 0 then 1 else i % {C([3, 9, 40])} end)"
    dom = C([50, 5000, 10**9])
    for name, n in (('t', rows), ('t2', max(4, rows // 3))):
        c.execute(f"""copy (select i::bigint id, (i % 7)::int g, case when i % 5 = 0 then null else 'o' || (i % {C([3, 100, 10**6])}) || repeat('y', (i % 23)::int) end s,
          case when i % 17 = 0 then null else list_transform(range({ln}), lambda x: case when x % 19 = 3 then null else (x * 7919 + i) % {dom} end) end xs,
          case when i % 23 = 0 then null else list_transform(range({ln}), lambda x: case when x % 29 = 5 then null when x % 31 = 0 then '' else 'v' || ((x * 104729 + i * 31) % {dom}) end) end ss,
          list_transform(range({ln}), lambda x: {{'a': x % 1000, 'b': 'st' || (x % {C([5, 3000])}), 'l': range(x % 3)}}) st,
          (i * 37 % 101)::decimal(9,2) d from range({n}) r(i)) to '{d}/{name}.parquet' (row_group_size {C([2048, 5000, 100000])})""")
    c.execute(f"copy (select (i * 3) % {min(dom, 4000)} k, 'j' || i jt, i % 4 m from range(3000) r(i)) to '{d}/j.parquet'")
    def src():
        t = f"'{d}/{C(['t', 't', 't2'])}.parquet'";
        # Texts that are computed before the UNNEST, for all of its rows.
        if R.random() < .6: t = f"(select id, g, {C(["'pfx_' || id || coalesce(s, '')", "upper(s) || g", "case when g > 3 then s || id end"])} s, xs, ss, st, d from {t} where length('pfx_' || id || coalesce(s, '')) > {C([3, 6])})"
        how = C([', ', ', ', ' left join ']); on = ' on true' if 'left' in how else ''
        k = R.randrange(10)
        if k == 7: return f"select id, g, s, unnest(xs)::bigint v, unnest(ss[:{C([3, 700])}]) w, d from {t} t"
        if k == 8: return f"select id, g, s, unnest(range(id % 5)) v, unnest(ss) w, d from {t} t"
        if k == 9: return f"select t.id, t.g, t.s || q.s s, u.v::bigint v, q.w, t.d from {t} t join (select id, s, upper(s) || id w from '{d}/t2.parquet') q on t.id = q.id, unnest(t.xs) u(v)"
        if k == 0: return f"select id, g, s, u.v::bigint v, 'x' || u.v w, d from {t} t{how}unnest(t.xs) u(v){on}"
        if k == 1: return f"select id, g, s, length(u.v)::bigint v, u.v w, d from {t} t{how}unnest(t.ss) u(v){on}"
        if k == 2: return f"select id, g, s, u.v.a v, u.v.b w, d from {t} t{how}unnest(t.st) u(v){on}"
        if k == 3: return f"select id, g, s, unnest(xs)::bigint v, unnest(ss) w, d from {t} t"
        if k == 4: return f"select id, g, s, u.p::bigint v, u.v w, d from {t} t{how}unnest(t.ss) with ordinality u(v, p){on}"
        if k == 5: return f"select t.id, t.g, t.s, z::bigint v, u.v.b w, t.d from {t} t, unnest(t.st) u(v), unnest(u.v.l) y(z)"
        return f"select id, g, s, u.v::bigint v, s || ':' || u.v w, d from {t} t, unnest(range(length(coalesce(s, 'abc')) * {C([20, 900 if rows < 1000 else 30])})) u(v)"
    def query():
        a = src(); f = C(['', '', '', ' where v % 3 <> 1', " where w > 'v3'", ' where v is null or v < 1000', ' where g < 3'])
        a = f"(select * from ({a}){f})"
        if R.random() < .3:
            kind = C(['join', 'left join', 'semi join', 'anti join', 'right join']); jt = f"'{d}/j.parquet' j"
            if kind == 'right join' : a = f"(select a.id, coalesce(a.g, 9) g, j.jt s, a.v, a.w, a.d from {a} a right join {jt} on a.v = j.k)"
            elif kind in ('semi join', 'anti join'): a = f"(select a.* from {a} a {kind} {jt} on a.v = j.k)"
            else: a = f"(select a.id, a.g, {C(['j.jt', 'a.s', chr(97) + '.s || j.jt'])} s, a.v, {C(['a.w', 'j.jt'])} w, a.d from {a} a {kind} {jt} on a.v = j.k)"
        elif R.random() < .15: a = f"(select * from {a} union all select id, g, s, id, s, d from '{d}/t.parquet')"
        elif R.random() < .1: a = f"(select p.id, p.g, q.s, p.v, q.w, p.d from '{d}/t.parquet' q0, {a} p join (select id, s, s w from '{d}/t2.parquet') q on p.id = q.id where q0.id = 1)"
        key = R.sample(['s', 's', 'w', 'v', 'id', 'g', "s || w", 'v % 100', 'length(w)', 'upper(w)'], C([1, 1, 2, 2, 3]))
        agg = R.sample(['count(*)', 'count(w)', 'count(distinct w)', 'count(distinct v)', 'count(distinct s)', 'sum(v)', 'min(w)', 'max(w)', 'min(s)', 'max(s)', 'sum(d)', 'sum(distinct v)', 'min(v)', "max(s || w)", "count(*) filter (where v > 5)", "list_sort(list(distinct g))", "string_agg(distinct g::varchar, ',' order by g::varchar)", 'median(v)', 'arg_max(s, (v, w, s, id))', "arg_min(w, (w, v, id))", "arg_max(w, w || ':' || coalesce(s, ''))", 'arg_min(id, (id, v))', "max({'a': s, 'b': v})", "min(s || id)", 'count(distinct s || w)', 'max(upper(s))', "max((s, w))", 'min(w) filter (where g > 2)', 'max(id)', "bool_or(w is null)"], C([1, 2, 3, 4]))
        k = R.randrange(10); ks = ', '.join(key)
        if k < 4: q = f"select {ks}, {', '.join(agg)} from {a} group by {ks}" + C(['', '', ' having count(*) > 1'])
        elif k == 4: q = f"select {ks}, {', '.join(agg)} from {a} group by {C(['rollup', 'cube'])} ({ks})"
        elif k == 5: q = f"select distinct {ks} from {a}"
        elif k == 6: q = f"select id, v, w, s, {C(['sum(v)', 'count(*)', 'max(w)', 'min(s)'])} over (partition by {key[0]}), dense_rank() over (partition by g order by w, v) from {a}"
        elif k == 7: q = f"select {ks}, id, v, w, s from {a} order by {', '.join(x + C(['', ' desc', ' nulls first']) for x in key + ['id', 'v', 'w', 's', 'g', 'd'])} limit {C([10, 3000, 100000])} offset {C([0, 0, 500])}"
        elif k == 8: q = f"select {ks} from {a} {C(['except', 'intersect', 'union'])} select {ks} from ({src()})"
        else: q = f"select {ks}, id, v, w, s from {a}"
        names = [f'c{i}' for i in range(40)]
        return q
    bad = tight = spilled = 0
    for i in range(N):
        q = query()
        m, w = C([1, 2, 4, 9] if TINY else [2, 8, 25, 70]), C([1, 2, 4])
        o = f'{d}/o.parquet'
        try: n = c.execute(f"create or replace table want as select * from ({q})").fetchone()
        except Exception as e: print('DUCKDB', str(e)[:200], q[:200]); continue
        cols = [f'c{k}' for k in range(len(c.execute('describe want').fetchall()))]
        x = subprocess.run([B, '--no-init', '--memory', str(m), '--workers', str(w), f"copy (select * from ({q}) z({', '.join(cols)})) to '{o}'"], capture_output=True, text=True, timeout=300)
        if x.returncode:
            if 'out of memory' in x.stderr: tight += 1; print('TIGHT', m, w, x.stderr.strip()[:130], '|', q.replace(d, '')[:230]); continue
            bad += 1; print('BAD', seed, i, m, w, x.stderr[:300], q); continue
        r = c.execute(f"select (select count(*) from (from want except all from '{o}')), (select count(*) from (from '{o}' except all from want))").fetchone()
        if i % 3 == 0:
            e = subprocess.run([B, '--no-init', '--memory', str(m), '--workers', str(w), 'explain analyze ' + q], capture_output=True, text=True); spilled += 'written to temporary files' in e.stdout
        if r != (0, 0): bad += 1; print('BAD', seed, i, m, w, r, q)
    print(f'{seed}: {N} queries over {rows} rows, lists to {big}, {bad} bad, {spilled} of {(N + 2) // 3} looked at spilled, {tight} with too little memory', flush=True)
sys.exit(bool(bad))
