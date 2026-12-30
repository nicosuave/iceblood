# UNNEST of few rows with lists long enough to be shared out over idle workers, against DuckDB: lists of every element type, several
# side by side, WITH ORDINALITY, split texts, LEFT JOINs, spreads over spreads, joins above, and results that go by the order of rows.
# Usage: shared_unnests.py BIN SEED N [ROWS IN ALL]
import csv, io, time, random, subprocess, sys, tempfile, duckdb
B, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]); ALL = int(sys.argv[4]) if len(sys.argv) > 4 else 500_000
csv.field_size_limit(10**9); R = random.Random(seed); C = R.choice; bad = ref = skipped = 0; sys.stdout.reconfigure(line_buffering=True)
EL = {'n': 'x * 7919 % 1000', 'b': 'x + i * 1000000007', 's': "'t' || (x * 31 % 5000)", 'h': 'x::hugeint * 100000000000000000000', 'd': '(x % 977) / 8.0', 'c': '(x % 10007)::decimal(18, 3) / 8', 'c38': '(x * 13)::decimal(38, 5)', 'dt': "date '2000-01-01' + (x % 9999)::int", 'st': "{'a': x % 300, 'b': 'b' || x % 40}", 'l': '[x % 5, x % 3, null]', 'o': 'x % 3 = 0', 'nul': 'case when x % 7 = 0 then null else x % 400 end', 'uu': 'md5((x % 6000)::varchar)::uuid', 'bl': "('q' || x % 90)::blob", 'i': "to_days((x % 900)::int)"}
NUM = {'n', 'b', 'c', 'c38', 'd', 'nul', 'h'}
with tempfile.TemporaryDirectory(prefix='shared-unnests-') as d:
    c = duckdb.connect(config={'threads': 1, 'memory_limit': '3GB', 'temp_directory': d, 'max_temp_directory_size': '4GB'})
    for n in range(N):
        if n % 5 == 0:
            m = C([1, 1, 2, 3, 20, 300, 2100]); L = max(1, ALL // m); a, b = R.sample(sorted(EL), 2); shape = C(['{L}', '{L}', 'case when i % 3 = 0 then {L} else 3 end', '(hash(i) % ({L} * 2))::bigint', 'case when i = {m} - 1 then {L} * {m} else i % 4 end']).format(L=L, m=m); sep = C([' ', ', ', '--'])
            nul = C(['false', 'false', 'i % 5 = 1']); lst = lambda e, off='': f"case when {nul} then null else [{EL[e]} for x in range({shape}{off})] end"
            c.execute(f"copy (select i id, i % 4 g, 'n' || i nm, {lst(a)} a, {lst(b, C(['', '', ' - 2', ' + 5', ' / 2']).replace(' / 2', ' // 2'))} b, case when i % 6 = 5 then null else array_to_string(['w' || (x * 17 % 3000) for x in range(({shape}) // 2)], '{sep}') end tx, {shape} ln from range({m}) r(i)) to '{d}/t.parquet' (row_group_size {C([2048, 100000])})")
            c.execute(f"copy (select j k, 't' || j s, j % 9 z from range(700) r(j)) to '{d}/j.parquet'")
        T = f"'{d}/t.parquet'"; ka = a in NUM; w = C(['', '', '', ' where id % 3 <> 1', ' where g < 2'])
        frm, v, o = C([(f"(select id, g, nm, unnest(a) v from {T}{w})", 'v', None), (f"(select id, g, nm, v, o from {T}, unnest(a) with ordinality u(v, o){w})", 'v', 'o'), (f"(select id, g, nm, v from {T} left join unnest(a) u(v) on true{w})", 'v', None),
            (f"(select id, g, nm, unnest(a) v, unnest(b) v2 from {T}{w})", 'v', 'v2'), (f"(select id, g, nm, unnest(a) v, unnest(b) v2, unnest(range(ln)) o from {T}{w})", 'v', 'o'), (f"(select id, g, nm, unnest(string_split(tx, '{sep}')) v from {T}{w})", 'v', None), (f"(select id, g, nm, v, o from {T}, unnest(string_split(tx, '{sep}')) with ordinality u(v, o){w})", 'v', 'o'),
            (f"(select id, g, nm, unnest(range(ln)) v from {T}{w})", 'v', None), (f"(select id, g, nm, v, o from {T}, range(ln) u(v), unnest([1, id]) q(o){w})", 'v', 'o'), (f"(select id, g, nm, v, w o from {T}, unnest(a) u(v), unnest(b[1:3]) q(w){w})", 'v', 'o'), (f"(select id, g, nm, unnest(list_filter(a, lambda x: x is not null)) v, len(b) v2 from {T}{w})", 'v', 'v2'), (f"(select id, g, nm, generate_subscripts(a, 1) v from {T}{w})", 'v', None)])
        e = o or 'id'; pl = C(['', '', f' where v is not null', ' where id % 2 = 0', f' where hash({v}::varchar) % 3 = 0', f" where {v}::varchar like '%1%'"])
        A = lambda: C([f'count({v})', 'count(*)', f'count(distinct {v})', f'min({v}::varchar)', f'max({e}::varchar)', f'sum(hash({v}::varchar) % 1000)::bigint', f'sum(hash(id, {e}::varchar) % 1000)::bigint', 'sum(id)', 'max(nm)', f'count(distinct {e})', f'arg_max({e}::varchar, {v}::varchar || {e}::varchar)'])
        kind = R.random(); order = False
        if kind >= .86 and any(x in frm for x in (', unnest(', ', range(', 'join unnest(')): kind -= .5  # DuckDB joins those back to their rows, in no order
        if kind < .4: q = f"select {C([v, 'id', f'{v}, g', f'{e}, id', 'g', 'nm', f'hash({v}::varchar) % 50'])} k, " ; key = q[7:-4]; q = f"select {key}, {A()}, {A()} from {frm} t{pl} group by {key}"
        elif kind < .55: q = f"select {A()}, {A()}, {A()} from {frm} t{pl}"
        elif kind < .65: q = f"select count(*), sum(j.z), sum(id) from {frm} t {C(['', 'left ', 'right ', 'full '])}join '{d}/j.parquet' j on hash({v}::varchar) % 900 = j.k{pl.replace('where', 'and')}"
        elif kind < .72: q = f"select distinct {v}, {C(['g', e])} from {frm} t{pl}"
        elif kind < .8: q = f"select id, {v}, {e}::varchar from {frm} t{pl} order by {v}::varchar {C(['', 'desc'])}, id, {e}::varchar limit {C([5, 300])}"; order = True
        elif kind < .86: q = f"select id, count(*), sum(r)::bigint, sum(hash(p) % 100)::bigint from (select id, row_number() over (partition by {C(['g', 'id'])} order by {v}::varchar, id, {e}::varchar) r, lag({v}::varchar) over (partition by id order by {v}::varchar, {e}::varchar) p from {frm} t{pl}) group by id"
        elif kind < .93: q = f"select {C(['id', 'g'])} k, md5(list({v}{C(['', '', ' order by ' + v + '::varchar'])})::varchar), md5(string_agg({v}::varchar, ',')), first({v}), last({e}) from {frm} t{pl} group by 1"
        else: q = f"select {C([v, 'id, ' + v, v + ', ' + e])} from {frm} t{pl}{C(['', ' limit 1000', ' limit 70000', ' limit 10 offset 66000'])}"; order = True
        q = 'select ' + ', '.join(f'z{i}::varchar' for i in range(len(c.execute('describe ' + q).fetchall()))) + f' from ({q}) z(' + ', '.join(f'z{i}' for i in range(len(c.execute('describe ' + q).fetchall()))) + ')'
        t0 = time.time()
        try: want = [['NULL' if x is None else x for x in r] for r in c.execute(q).fetchall()]
        except (duckdb.OutOfMemoryException, duckdb.IOException): skipped += 1; continue
        t1 = time.time() - t0; wk = C([1, 2, 4, 16]); mem = C([[], [], [], ['--memory', '400']])
        p = subprocess.run([B, '--no-init', '--workers', str(wk), *mem, q], capture_output=True, text=True, timeout=100); t2 = time.time() - t1 - t0
        if t2 > 2 and t2 > 4 * t1: print(f'SLOW {t2:.1f} against {t1:.1f} s', wk, mem, q.replace(d, 'D'), '|', m, a, b, shape)
        if p.returncode: ref += 1; print('REFUSED', wk, mem, p.stderr[:160].strip(), '|', q[:600].replace(d, 'D')); continue
        got = list(csv.reader(io.StringIO(p.stdout)))[1:]
        got = [r or [''] for r in got]
        if not order: got.sort(); want.sort()
        if got != want:
            bad += 1; at = next((i for i, (x, y) in enumerate(zip(got, want)) if x != y), -1)
            print('BAD', wk, mem, len(got), len(want), at, str(got[at:at + 2])[:200], str(want[at:at + 2])[:200], 'only order' if order and sorted(got) == sorted(want) else '', q.replace(d, 'D'), '|', m, a, b, shape)
    print(f'{seed}: {N} queries, {bad} bad, {ref} refused, {skipped} too large for DuckDB')
sys.exit(bool(bad or ref))
