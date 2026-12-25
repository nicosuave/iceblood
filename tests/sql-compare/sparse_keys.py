# sparse_keys.py BIN [SEED [N]]: semi, anti, mark and inner joins on integer keys that fill a hundredth of their range, against DuckDB, with 1 and 4
# workers. They are indexed by rank, and with more than a million of them the scan gets a bitmap of over 16 MiB. With repeats, NULLs, negative
# keys, and probed keys just past either end and far outside the range.
import random, subprocess, sys, tempfile
import duckdb

BIN, SEED, N = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 1, int(sys.argv[3]) if len(sys.argv) > 3 else 6
QUERIES = ['select count(*), sum(v) from b where exists (select 1 from a where a.k = b.k)',
           'select count(*), sum(v) from b where exists (select 1 from a where a.k = b.k and a.v % 3 = 0)',
           'select count(*), sum(v) from b where not exists (select 1 from a where a.k = b.k and a.v < 50)',
           'select count(*), sum(v) from b where k in (select k from a where v > 10) or v % 7 = 0',
           'select count(*), sum(v) from b where k not in (select k from a where k is not null)',
           'select count(*), sum(v) from a where k in (select k from b)',
           'select count(*), sum(a.v), sum(b.v) from a join b using (k)',
           'select v % 5 g, count(*) from b where exists (select 1 from a where a.k = b.k) group by g order by g nulls last']
checked = bad = 0
with tempfile.TemporaryDirectory() as d:
    for seed in range(SEED, SEED + N):
        r = random.Random(seed)
        rows, space = r.choice([(70_000, 60), (200_000, 100), (1_300_000, 110)])
        low, reach = r.choice([0, 1, -5_000_000, 10**15]), rows * space
        nulls, some = r.choice([0, 9]), r.choice([3, 1])
        key = lambda x, n: f'case when {n} = 0 or i % 1000 <> {n} then {x} end'
        duckdb.execute(f"""copy (select {key(f'{low} + (i * {space} + hash(i, 1) % {space})::bigint // {r.choice([1, 1, 2])}', nulls)} k, (hash(i, 2) % 100)::int v
            from range({rows}) r(i){r.choice(['', ' order by hash(i)'])}) to '{d}/b.parquet' (row_group_size 50000)""")
        duckdb.execute(f"""copy (select {key('k', nulls)} k, (hash(i, 3) % 100)::int v from (select i, case i % 50 when 0 then {low} - 1 when 1 then {low} + {reach} when 2 then {low} - 10::bigint ** 17::bigint
            when 3 then {low} + 10::bigint ** 17::bigint when 4 then {low} else {low} + ((i // 4) * {space} + hash(i // 4, 1) % {space})::bigint % {reach} end::bigint k
            from range({rows * some}) r(i)){r.choice(['', ' order by hash(i)'])}) to '{d}/a.parquet' (row_group_size 50000)""")
        for q in QUERIES:
            q = f"with a as (select * from '{d}/a.parquet'), b as (select * from '{d}/b.parquet') {q}"
            want = [','.join('NULL' if v is None else str(v) for v in x) for x in duckdb.execute(q).fetchall()]
            for workers in '14':
                p = subprocess.run([BIN, '--no-init', '--workers', workers, q], capture_output=True, text=True)
                got = [x for x in p.stdout.splitlines()[1:] if x and not x.startswith('time_us')]
                checked += 1
                if got != want:
                    bad += 1
                    print(f'seed {seed}, {workers} workers: {q}\n  {got[:3]}, not {want[:3]} {p.stderr[:300]}')
print(f'{checked} checked, {bad} different')
sys.exit(bad > 0)
