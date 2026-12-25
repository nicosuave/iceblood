# one_group.py BIN [SEED [N]]: count(DISTINCT) of integers, HUGEINT, DECIMAL, UUIDs and texts without GROUP BY, with runs of equal values, zeros, negative
# numbers, empty texts and NULLs, in pages with and without a dictionary, against DuckDB, with 1 and 4 workers. Run it with a build of tiny.sh too.
import random, subprocess, sys, tempfile
import duckdb

BIN, SEED, N = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 1, int(sys.argv[3]) if len(sys.argv) > 3 else 6
QUERIES = ('select count(distinct a), count(distinct b), count(distinct u), count(*) from {t}',
           'select count(distinct h::hugeint) from {t}',
           'select count(distinct h::decimal(38, 0)) from {t}',
           'select sum(distinct a), count(distinct a) from {t}',
           'select g, count(distinct a), count(distinct b), count(distinct u) from {t} group by g order by g',
           'select count(distinct a) filter (where g < 3), count(distinct b) from {t} where a <> 0',
           'select count(distinct s) from {t}',
           'select count(distinct s), count(distinct s) from {t} where g < 5',
           "select count(distinct s) from {t} where s < '5' and a <> 0",
           "select count(distinct s), min(s), count(*) from {t} where s like '%1%' or s = ''",
           "select count(distinct s) from {t} where s = '' and g = 1",
           'select count(distinct s) from {t} x join (select 1 g union all select 3) y on x.g = y.g')
checked = bad = 0
with tempfile.TemporaryDirectory() as d:
    for seed in range(SEED, SEED + N):
        random.seed(seed)
        rows, run, values = random.choice([30_000, 200_000]), random.choice([1, 4, 50]), random.choice([100, 20_000, 10**9])
        value = lambda k: f'(hash(i // {run}, {k}) % {values})'
        duckdb.execute(f"""copy (select {value(1)}::bigint - {values // 2} a, case when hash(i, 9) % 5 > 0 then {value(2)}::bigint * (hash(i // {run}, 2) % 2)::bigint end b,
            ({value(3)}::hugeint - {values // 2}) * case when hash(i // {run}, 5) % 3 = 0 then 0 else 18446744073709551616::hugeint end + (hash(i // {run}, 4) % 2)::hugeint h,
            i % 7 g, case when hash(i, 7) % {random.choice([2, 6, 200])} > 0 then '' when hash(i, 8) % 9 > 0 then {value(10)}::varchar end s, md5('u' || {value(6)})::uuid::varchar u from range({rows}) r(i)) to '{d}/t.parquet' (row_group_size 20000, dictionary_size_limit {random.choice([1, 1, 1000000])})""")
        for q in QUERIES:
            q = q.format(t=f"'{d}/t.parquet'")
            want = [','.join(map(str, r)) for r in duckdb.execute(q).fetchall()]
            for workers in ('1', '4'):
                p = subprocess.run([BIN, '--no-init', '--workers', workers, q], capture_output=True, text=True)
                got = [x for x in p.stdout.splitlines()[1:] if x and not x.startswith('time_us')]
                checked += 1
                if got != want:
                    bad += 1
                    print(f'seed {seed}, {workers} workers: {q}\n  {got[:3]}, not {want[:3]} {p.stderr[:300]}')
print(f'{checked} checked, {bad} wrong')
sys.exit(bad > 0)
