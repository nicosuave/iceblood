# set_groups.py BIN [SEED [N [OPTION...]]]: GROUPING SETS over 1.2 million rows whose keys together are nearly unique, so that sets which don't contain one another are
# groupings of their own, against DuckDB. With NULL keys, filters, computed keys, GROUPING(), repeated and empty sets, and no rows at all.
# And groupings of the same rows under a UNION ALL or a join, which share a scan.
import random, subprocess, sys, tempfile
import duckdb

BIN, SEED, N = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 1, int(sys.argv[3]) if len(sys.argv) > 3 else 40
KEYS = ['a', 'b', 'c', 't', 'd', 'a % 100', "date_trunc('month', d)"]
AGGS = ['count(*)', 'sum(v)', 'min(t)', 'max(d)', 'avg(v)', 'count(a)', 'sum(m)', 'count(distinct c)', 'count(*) filter (v < 5)', 'sum(x)', 'max(b + v)']
WHERE = ['', '', ' where v > 1', ' where c is not null', ' where v < 0']
ENDS = ['', '', ' having count(*) > 20']

def same(d, q):
    """The rows that only one of the two has."""
    names = [c[0] for c in duckdb.execute(f'describe {q}').fetchall()]
    kinds = [c[1] for c in duckdb.execute(f'describe {q}').fetchall()]
    some = ', '.join(f'round({n}::double, 6) {n}' if k in ('DOUBLE', 'HUGEINT') or 'DECIMAL' in k else f'{n}::{k} {n}' for n, k in zip(names, kinds))
    duckdb.execute(f"create or replace temp table w as select {some} from ({q}); create or replace temp table g as select {some} from '{d}/o.parquet'")
    return duckdb.execute('(from g except all from w) limit 2').fetchall(), duckdb.execute('(from w except all from g) limit 2').fetchall()

r, bad = random.Random(SEED), 0
with tempfile.TemporaryDirectory() as d:
    duckdb.execute(f"""copy (select case when hash(i, 9) % 100 > 0 then (hash(i, 1) % 50000)::int end a, (hash(i, 2) % 3000)::int b, case when hash(i, 8) % 50 > 0 then (hash(i, 3) % 7)::int end c,
        'text ' || hash(i, 4) % 9000 t, date '2024-01-01' + (hash(i, 5) % 700)::int d, (hash(i, 6) % 10)::int v, (hash(i, 7) % 10000 / 100.0)::decimal(9, 2) m, (hash(i, 7) % 64)::double x
        from range(1200000) r(i)) to '{d}/t.parquet' (row_group_size 100000)""")
    for k in range(N):
        keys = r.sample(KEYS, r.choice([2, 3, 3, 4]))
        sets = [r.sample(keys, r.choice([0, 1, 1, 1, 2, 2])) for _ in range(r.choice([2, 2, 3, 4, 5]))]
        used = [x for x in keys if any(x in s for s in sets)]
        if not used: continue
        out = used + r.sample(AGGS, r.choice([1, 2, 3])) + [f'grouping({x})' for x in used if r.random() < 0.4]
        q = f"select {', '.join(f'{x} c{i}' for i, x in enumerate(out))} from '{d}/t.parquet'{r.choice(WHERE)} group by grouping sets ({', '.join('(' + ', '.join(s) + ')' for s in sets)}){r.choice(ENDS)}"
        if k % 2:
            # The same rows for most, in some another filter.
            where, some = r.choice(WHERE), []
            for _ in range(r.choice([2, 3, 4])):
                keys, aggs = r.sample(KEYS, r.choice([0, 1, 1, 2])), r.sample(AGGS, 2)
                shown = [f'{x} k{i}' for i, x in enumerate(aggs if k % 4 == 1 else keys + aggs)]
                some.append(f"select {', '.join(shown)} from '{d}/t.parquet'{where if r.random() < 0.8 else r.choice(WHERE)}{' group by ' * bool(keys)}{', '.join(keys)}")
            if k % 4 == 1: q = ' union all '.join(f'select count(*) c0, max(k0::varchar) c1, min(k1::varchar) c2, count(distinct k0) c3 from ({x})' for x in some)
            else: q = 'select * from ' + ', '.join(f'(select count(*) n{i}, max(k0) m{i} from ({x}))' for i, x in enumerate(some))
        p = subprocess.run([BIN, '--no-init', *sys.argv[4:], f"copy ({q}) to '{d}/o.parquet'"], capture_output=True, text=True)
        got, want = same(d, q) if p.returncode == 0 else (p.stderr[:300], '')
        if got or want:
            bad += 1
            print(f'{q}\n  {got}, not {want}')
print(f'{N} checked, {bad} different')
sys.exit(bad > 0)
