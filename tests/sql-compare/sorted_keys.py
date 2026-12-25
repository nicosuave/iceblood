# sorted_keys.py BIN [SEED [N]]: tables in the order of a key, or out of it, against DuckDB: joins with few and many keys far apart, which rule out
# batches and are looked up by place before they are hashed, and sums, extremes and filtered counts by the key, some of whose values are null
# only from the middle of the table on. Results are read as Parquet.
import os, random, subprocess, sys, tempfile
import duckdb

BIN, SEED, N = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 1, int(sys.argv[3]) if len(sys.argv) > 3 else 4
AGGREGATES = ['sum(v)', 'min(v)', 'max(v)', 'min(w)', 'max(w)', 'sum(w)', 'count(*)', 'count(w)', 'avg(w)', 'min(t)', 'max(t)', 'count(*) filter (v > 50)', 'count(w) filter (v < 30)',
              'min(w) filter (v < 30)', 'max(v) filter (w > 40)', 'sum(v) filter (w > 90)', 'sum(d)', 'count(distinct v)']
checked = bad = 0
with tempfile.TemporaryDirectory() as d:
    for seed in range(SEED, SEED + N):
        r = random.Random(seed)
        rows, gap, repeats = r.choice([300_000, 900_000]), r.choice([400, 5_000, 10**9]), r.choice([1, 2, 5])
        low, late = r.choice([0, -10**8, 10**15]), r.choice([0, rows // 2, rows - 5000])
        order = r.choice(['', '', ' order by hash(i)'])
        size = r.choice([20_000, 65_536])
        duckdb.execute(f"""copy (select {low} + ((i // {repeats}) * {gap} + hash(i // {repeats}, 1) % {gap})::bigint k, (hash(i, 2) % 100)::int v, case when i < {late} or i % 3 = 0 then (hash(i, 3) % 100)::int end w,
            case when i % 11 > 0 then 'text ' || hash(i, 4) % 1000 end t, (hash(i, 5) % 1000)::double / 8 d from range({rows}) r(i){order}) to '{d}/b.parquet' (row_group_size {size})""")
        for few in [1, 40, 3_000, 60_000]:
            duckdb.execute(f"""copy (select k + case when i % 7 = 0 then 1 else 0 end k, (i % 10)::int x from (select k, row_number() over () i from (select distinct k from '{d}/b.parquet' order by hash(k, {seed}) limit {few}))
                {r.choice(['', ' order by k'])}) to '{d}/a.parquet'""")
            some = ', '.join(f'{a} x{i}' for i, a in enumerate(r.sample(AGGREGATES, r.randint(1, 4))))
            a, b = f"'{d}/a.parquet' a", f"'{d}/b.parquet' b"
            for q in [f'select count(*), sum(v), sum(x), min(b.k), max(b.k) from {a} join {b} on a.k = b.k',
                      f'select x, count(*), sum(w) from {b} join {a} on a.k = b.k where x < 7 and v % 2 = 0 group by x',
                      f'select b.k, {some} from {b} where k in (select k from {a}) group by b.k',
                      f'select k, {some} from {b} group by k having {r.choice(["sum(v) > 290", "min(v) = max(v)", "max(w) is null", "sum(w) > 180", "count(*) = 1"])}',
                      f'select {some} from {b} where v = {r.choice([5, 1000])}']:
                keys = 'k' if q.startswith('select k') or q.startswith('select b.k') else 'x' if q.startswith('select x') else 'all'
                q += f' order by {keys}'
                want = duckdb.sql(q).fetchall()
                for workers in '14':
                    p = subprocess.run([BIN, '--no-init', '--workers', workers, f"copy ({q}) to '{d}/o.parquet' (format parquet)"], capture_output=True, text=True)
                    checked += 1
                    got = [] if p.returncode else duckdb.sql(f"from '{d}/o.parquet'").fetchall()
                    if p.returncode or got != want:
                        bad += 1
                        print(f'seed {seed}, {workers} workers: {q}\n  {got[:3]}, not {want[:3]} {p.stderr[:300]}')
                    if os.path.exists(f'{d}/o.parquet'): os.remove(f'{d}/o.parquet')
print(f'{checked} checked, {bad} different')
sys.exit(bad > 0)
