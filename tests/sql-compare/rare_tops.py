# ORDER BY count(*) DESC LIMIT n without a tie-breaker, where nearly every group has one row and fewer than n groups may have more.
# Any of the groups that tie will do, so each returned group is looked up in DuckDB's full answer, and the counts are compared.
# Usage: rare_tops.py BIN SEED N [ROWS]
import csv, io, random, subprocess, sys, tempfile, duckdb
B, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]); ROWS = int(sys.argv[4]) if len(sys.argv) > 4 else 1_200_000
R = random.Random(seed); C = R.choice; bad = 0; c = duckdb.connect()
KEYS = ['i', 'i * 1000003', '-i', '9223372036854775807 - i', '-9223372036854775807 + i * 3', '(hash(i) >> 1)::bigint', '(hash(i) % 4294967296)::bigint', 'i::int', "date '1900-01-01' + (i % 60000)::int", 'i::double / 7', 'case when i % 100000 = 0 then null else i end', "'k' || i", '(i % 251)::utinyint', '7', '(i % 70000)::int', 'i % 3 = 0', '(i / 5000)::int', 'case when i < 900000 then 5 else i * 7777777 end']
VALS = ['i % 200', 'case when i % 3 = 0 then null else i % 7 end', '9000000000000000000 - i', '-i * 1000000', 'i::decimal(18, 2) / 4', '1', 'case when i < 800000 then 1 else i * 100000000000 end', '(hash(i + 1) >> 1)::bigint', 'i % 65536']
AGG = ['sum(v0)', 'min(v0)', 'max(v1)', 'count(v0)', 'count(v1)', 'min(v1)', 'sum(v1)', 'avg(v1)', 'count(*) filter (v0 > 3)', 'sum(v0) filter (i % 2 = 0)', 'max(v0)', 'count(distinct v1)']
with tempfile.TemporaryDirectory(prefix='rare-tops-') as d:
    for n in range(N):
        rows = int(ROWS * R.uniform(.3, 1)); nk = C([1, 1, 2, 2, 3]); ks = R.sample(KEYS, nk)
        if n % 4 == 0:
            ks = R.sample(KEYS, 3); vs = [C(VALS), C(VALS)]; heavy = C([0, 1, 3, 9, 40, 3000]); times = C([1, 2, 5, 300]); order = C(['', ' order by hash(j)', ' order by i'])
            c.execute(f"create or replace table f as select {', '.join(f'({k}) k{x}' for x, k in enumerate(ks))}, {', '.join(f'({v}) v{x}' for x, v in enumerate(vs))}, i from (select case when j < {heavy * times} then j % {max(heavy, 1)} else j end i, j from range({rows}) r(j)){order}")
            c.execute(f"copy f to '{d}/f.parquet' (row_group_size {C([20000, 122880])})"); src = f"'{d}/f.parquet'"
        keys = [f'k{x}' for x in R.sample(range(3), C([1, 2, 2, 3]))]; ags = R.sample(AGG, C([0, 1, 2, 3])); lim = C([1, 2, 5, 10, 11, 100, 1000, 5000]); off = C(['', '', '', ' offset 3'])
        w = C(['', '', ' where i % 5 <> 1', ' where v0 is not null', ' where i > 1000']); hav = C(['', '', '', ' having count(*) < 3', ' having count(*) > 1', ' having max(i) % 2 = 0']); top = C(['count(*)'] * 4 + ['count(v1)', 'sum(v0)'])
        q = f"select {', '.join(keys + [f'{top} o'] + [f'{a} a{x}' for x, a in enumerate(ags)])} from {src}{w} group by {', '.join(keys)}{hav}"
        full = f'{q} order by o desc nulls last limit {lim}{off}'
        c.execute(f'create or replace table w as {q}'); cols = [x[0] for x in c.execute('describe w').fetchall()]; typ = [x[1] for x in c.execute('describe w').fetchall()]
        want = [r[0] for r in c.execute(f"select o::varchar from w order by o desc nulls last limit {lim}{off}").fetchall()]
        for wk in R.sample([1, 2, 4, 16], 2):
            for mem in R.sample([[], [], ['--memory', '300']], 1):
                p = subprocess.run([B, '--no-init', '--workers', str(wk), *mem, f"copy ({full}) to '{d}/o.parquet'"], capture_output=True, text=True, timeout=100)
                if p.returncode: bad += 1; print('FAILED', wk, mem, p.stderr[:200], full); continue
                got = [r[0] for r in c.execute(f"select o::varchar from '{d}/o.parquet'").fetchall()]
                on = ' and '.join(f'w.{x} is not distinct from g.{x}' if 'DOUBLE' not in t or x in keys else f'(w.{x} is not distinct from g.{x} or abs(w.{x} - g.{x}) <= 1e-9 * abs(w.{x}))' for x, t in zip(cols, typ))
                hit, dis = c.execute(f"select (select count(*) from '{d}/o.parquet' g semi join w on {on}), (select count(*) from (select distinct {', '.join(keys)} from '{d}/o.parquet'))").fetchone()
                if got != want or hit != len(got) or dis != len(got): bad += 1; print('BAD', wk, mem, len(got), len(want), hit, dis, got[:4], want[:4], full, '| keys', ks, vs, heavy, times, rows, order)
    print(f'{seed}: {N} queries, {bad} bad')
sys.exit(bad > 0)
