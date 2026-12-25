# unordered_keys.py BIN [SEED [N]]: INTERSECT, EXCEPT, semi, anti, mark and inner joins on two integer keys in random order, and sorts by keys of more than 64
# bits with ties, against DuckDB, with 1 and 4 workers. Build sides of over 65,536 rows are indexed by rank, from codes split by range. With
# repeats, NULLs on either side, and one table joined both by key alone and for its rows.
import random, subprocess, sys, tempfile
import duckdb

BIN, SEED, N = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 1, int(sys.argv[3]) if len(sys.argv) > 3 else 6
QUERIES = ['select count(*), sum(k), sum(g) from (select k, g from a intersect select k, g from b)',
           'select count(*), sum(k), sum(g) from (select k, g from a except select k, g from b)',
           'select count(*), sum(k), sum(g) from (select k, g from a where v < 30 intersect select k, g from b where v > 20 except select k, g from b where v = 50)',
           'select count(*), sum(k) from (select k from a intersect select k from b)',
           'select count(*), sum(v) from a where exists (select 1 from b where a.k = b.k and a.g = b.g)',
           'select count(*), sum(v) from a where not exists (select 1 from b where a.k = b.k and a.g = b.g)',
           'select count(*), sum(v) from a where (k, g) in (select k, g from b where k is not null and g is not null) or v = 1',
           'select count(*), sum(a.v), sum(b.v), sum(b.k + b.g) from a join b on a.k = b.k and a.g = b.g',
           'select count(*), sum(x) from (select a.v + b.v x from a join b on a.k = b.k and a.g = b.g where exists (select 1 from b c where a.k = c.k and a.g = c.g))',
           'select sum(n * i % 1009), sum(n * v) from (select i, v, row_number() over (order by x desc, k nulls first, i) n from a)',
           'select sum(n * i % 1009) from (select i, row_number() over (order by y, x, g, i desc) n from a)',
           'select sum(n * k % 1009), max(n) from (select k, rank() over (order by x, y, k) n from a)',
           'select i, x from a order by x, y desc, k, i limit 5 offset 60000']
checked = bad = 0
with tempfile.TemporaryDirectory() as d:
    for seed in range(SEED, SEED + N):
        r = random.Random(seed)
        rows = r.choice([70_000, 150_000, 400_000])
        keys, groups, nulls = r.choice([rows // 10, rows // 2, rows * 2]), r.choice([1, 7, 60]), r.choice([0, 9])
        order = r.choice(['', ' order by k, g', ' order by g'])
        key = lambda x: f'case when {nulls} = 0 or hash(i, 9) % 500 <> {nulls} then {x} end'
        for t, salt in ('a', 1), ('b', 2):
            duckdb.execute(f"""copy (select i, {key(f'(hash(i, {salt}) % {keys})::int + {r.choice([0, 0, keys // 2])}')} k, {key(f'(hash(i, {salt + 2}) % {groups})::smallint')} g, (hash(i, {salt + 4}) % 100)::int v,
                (hash(i, 7) % {r.choice([3, 1000, rows])}) / 100.0::double x, ((hash(i, 8) % {r.choice([2, 5000])})::int - 100) * 0.7::double y from range({rows}) r(i){order}) to '{d}/{t}.parquet' (row_group_size 50000)""")
        for q in QUERIES:
            q = f"with a as (select * from '{d}/a.parquet'), b as (select * from '{d}/b.parquet') {q}"
            want = [tuple(None if v is None else round(float(v), 6) for v in x) for x in duckdb.execute(q).fetchall()]
            for workers in '14':
                p = subprocess.run([BIN, '--no-init', '--workers', workers, q], capture_output=True, text=True)
                got = [tuple(None if v == 'NULL' else round(float(v), 6) for v in x.split(',')) for x in p.stdout.splitlines()[1:] if x and not x.startswith('time_us')]
                checked += 1
                if got != want:
                    bad += 1
                    print(f'seed {seed}, {workers} workers: {q}\n  {got[:3]}, not {want[:3]} {p.stderr[:300]}')
print(f'{checked} checked, {bad} different')
sys.exit(bad > 0)
