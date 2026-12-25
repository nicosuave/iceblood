# text_joins.py BIN [SEED [N]]: joins on text keys against DuckDB: decimal numbers, texts of up to 7 and 15 bytes, UUIDs and longer texts, some with
# keys of another kind on either side, NULLs, empty texts, repeats and a second key. The smaller side has 70,000 rows and more, from where on
# such keys are looked up as numbers.
import random, subprocess, sys, tempfile
import duckdb

BIN, SEED, N = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 1, int(sys.argv[3]) if len(sys.argv) > 3 else 6
KINDS = {'digits': '({k} * 7)::varchar', 'long digits': "'98765' || ({k} + 1000000000000)::varchar", 'brief': "'k' || {k} % 900000", 'short': "'user-' || {k}",
         'uuid': "md5({k}::varchar)::uuid::varchar", 'long': "'a longer name of a customer ' || {k}"}
ODD = ["''", "'0' || {k}", "'-' || {k}", "'ü' || {k}", "upper(md5({k}::varchar)::uuid::varchar)", "'1' || repeat('0', (15 + {k} % 6)::int)", "chr(0) || {k}"]
QUERIES = ['select count(*), sum(a.i), sum(b.i) from a join b on a.t = b.t',
           'select count(*), sum(a.i), sum(b.i), count(b.i) from a left join b on a.t = b.t',
           'select count(*), sum(a.i), sum(b.i), count(a.i) from a right join b on a.t = b.t',
           'select count(*), sum(a.i), sum(b.i), count(a.i), count(b.i) from a full join b on a.t = b.t',
           'select count(*), sum(i) from a where t in (select t from b)',
           'select count(*), sum(i) from a where not exists (select 1 from b where b.t = a.t)',
           'select count(*), sum(i) from a where t not in (select t from b)',
           'select count(*), sum(i) from a where t not in (select t from b where t is not null)',
           'select count(*), sum(i) from a where t in (select t from b) or i % 5 = 0',
           'select count(*), sum(a.i), sum(b.i) from a join b on a.t is not distinct from b.t and a.g = b.g',
           'select count(*), sum(a.i), sum(b.i) from a join b on a.t = b.t and a.g = b.g',
           'select count(*), sum(a.i), sum(b.i) from a join b on a.t = b.t and a.i < b.i',
           'select count(*), sum(a.i), sum(b.i) from a join b on a.t = b.t and a.t2 = b.t2',
           'select count(*), sum(a.i), sum(b.i) from a asof join b on a.t = b.t and a.i >= b.i',
           'select b.t, count(*) c, sum(a.i) from a join b on a.t = b.t group by b.t order by c desc, 1 limit 20',
           'select a.t, b.t, a.i, b.i from a left join b on a.t = b.t order by a.i desc, b.i limit 30']
checked = bad = 0
with tempfile.TemporaryDirectory() as d:
    for seed in range(SEED, SEED + N):
        r = random.Random(seed)
        kind, second, keys = r.choice(list(KINDS)), r.choice(list(KINDS)), r.choice([60_000, 150_000, 2_000_000])
        for name, rows in (('a', r.choice([90_000, 300_000])), ('b', r.choice([70_000, 85_000]))):
            k = f"(hash(i, {ord(name)}) % {keys})"
            text = KINDS[kind].format(k=k)
            if (odd := r.choice([0, 0, 3, 40_000])):
                text = f'case when hash(i, 5) % {odd} = 0 then {r.choice(ODD).format(k=k)} else {text} end'
            if r.random() < 0.5:
                text = f'case when hash(i, 6) % 50 > 0 then {text} end'
            duckdb.execute(f"""copy (select i::bigint i, {text} t, {KINDS[second].format(k='(hash(i, 8) % 40)')} t2, (hash(i, 7) % 3)::int g from range({rows}) r(i))
                to '{d}/{name}.parquet' (row_group_size 40000, dictionary_size_limit {r.choice([1, 1_000_000])})""")
        for q in QUERIES:
            q = f"with a as (select * from '{d}/a.parquet'), b as (select * from '{d}/b.parquet') {q}"
            want = [tuple('NULL' if v is None else str(v) for v in x) for x in duckdb.execute(q).fetchall()]
            p = subprocess.run([BIN, '--no-init', '--workers', r.choice('124'), q], capture_output=True, text=True)
            got = [tuple(x.split(',')) for x in p.stdout.splitlines()[1:] if x and not x.startswith('time_us')]
            checked += 1
            if got != want:
                bad += 1
                print(f'seed {seed}, {kind}: {q}\n  {got[:3]}, not {want[:3]} {p.stderr[:300]}')
print(f'{checked} checked, {bad} different')
sys.exit(bad > 0)
