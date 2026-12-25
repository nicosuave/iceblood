# filter_pairs.py BIN [OPTION...]: every pair of filters on one table side by side, under a UNION ALL and as two subqueries, against DuckDB. A scan that serves
# both, or a result that is used twice, has to tell apart filters with the same range, such as `k between 4 and 10` and `k in (4, 10)`.
import subprocess, sys, tempfile
import duckdb

BIN = sys.argv[1]
MOST, LEAST = '9223372036854775807', '(-9223372036854775807 - 1)'
FILTERS = ['true', 'k between 4 and 10', 'k in (4, 10)', 'k in (4, 7, 10)', 'k >= 4 and k <= 10 and k <> 7', 'k not in (4, 10)', 'k >= 4', f'k in (4, {MOST})', 'k <> 4', 'k = 4', 'k is null', 'k is not null', f'k >= {LEAST}', f'k <= {MOST}',
    f'k in ({LEAST}, {MOST})', 'k between 4 and 10 or k is null', 'k between 4 and 5 or k between 9 and 10', 'k % 2 = 0 and k between 4 and 10', 'k = j', 'k < j', 'k between 4 and 10 and j > 3', 'k between 4 and 10 or j > 3', 'j between 4 and 10', 'j in (4, 10)',
    'k % 100 + j in (4, 10)', "s = 'w1'", "s in ('w1', 'w3')", "s between 'w1' and 'w3'", "s >= 'w1'", "s like 'w1%'", "s like '%1%'", "s not like 'w1%'", 's is null', 's is not null', "s <> 'w1'", "s in ('w1', 'w3') and k between 4 and 10", 'length(s) = 2',
    'd between 1 and 2', 'd in (1, 2)', 'd >= 1', 'd > 1', 'd <> 1.5', "d = 'nan'", 'd is null', "t between '2024-01-02' and '2024-01-04'", "t in ('2024-01-02', '2024-01-04')", "t >= '2024-01-02'", 'b', 'not b', 'b is null', 'b is not null',
    'k in (select x from (values (4), (10)) v(x))', 'k in (select j from {t} where j between 4 and 10)', 'exists (from {t} u where u.j = k and u.k = 5)']

with tempfile.TemporaryDirectory() as d:
    t = f"'{d}/t.parquet'"
    duckdb.execute(f"""create table t as select case when i % 11 > 0 then i % 13 end::bigint k, (i * 7 % 17)::bigint j, case when i % 9 > 0 then 'w' || i % 20 end s,
        case i % 8 when 0 then null when 1 then 'nan' else i % 7 / 2.0 end::double d, date '2024-01-01' + (i % 6)::int t, case i % 3 when 0 then true when 1 then false end b from range(3000) r(i)
        union all select {MOST}, 1, 'most', 1, '2024-01-01', true union all select {LEAST}, 2, 'least', 2, '2024-01-02', false; copy t to {t} (row_group_size 2048)""")
    want = [tuple(str(x) for x in duckdb.execute(f"select count(*), count(s), sum(j) from t where {f.replace('{t}', 't')}").fetchone()) for f in FILTERS]
    want = [tuple('NULL' if x == 'None' else x for x in w) for w in want]
    bad = 0
    for form in range(2):
        for i, a in enumerate(FILTERS):
            one = lambda f: f'select count(*) c, count(s) n, sum(j) s from {t} where ' + f.replace('{t}', t)
            qs = [f'select 0 i, * from ({one(a)}) union all select 1, * from ({one(b)}) order by 1' if form == 0 else f'select 0 z, x.*, 1, y.* from ({one(a)}) x, ({one(b)}) y' for b in FILTERS]
            p = subprocess.run([BIN, '--no-init', *sys.argv[2:], '; '.join(qs)], capture_output=True, text=True)
            rows = [x.split(',') for x in p.stdout.splitlines() if x[:2] in ('0,', '1,')]
            if form: rows = [x for r in rows for x in (r[:4], r[4:])]
            if p.returncode or len(rows) != 2 * len(FILTERS): bad += 1; print(f'{a}: {len(rows)} rows of {2 * len(FILTERS)}. {p.stderr[-300:]}'); continue
            for k, b in enumerate(FILTERS):
                got = [tuple(x[1:]) for x in rows[2 * k:2 * k + 2]]
                if got != [want[i], want[k]]: bad += 1; print(f'{a}  |  {b}  ({("UNION ALL", "subqueries")[form]})\n  {got}, not {[want[i], want[k]]}')
print(f'{2 * len(FILTERS) ** 2} pairs checked, {bad} different')
sys.exit(bad > 0)
