"""uuid_keys.py BIN [SEED [N]]: N random GROUP BYs on UUIDs, stored as text and as 16 bytes, against DuckDB.

The tables are Parquet in a temporary directory: every text a UUID, one other text among 300,000 rows, and many of them (upper case, no
hyphens, braces, empty, too long, digits that aren't hexadecimal), with twins that differ in case only. Random keys beside the UUID, aggregates, filters, joins above, workers, memory limits and `--without id-keys`."""
import random
import subprocess
import sys
import tempfile

import duckdb

binary = sys.argv[1]
seed = int(sys.argv[2]) if len(sys.argv) > 2 else 1
count = int(sys.argv[3]) if len(sys.argv) > 3 else 100
rng = random.Random(seed)
ID = "md5((hash(i, {s}) % {n})::varchar)::uuid::varchar"
ODD = {'clean': 'false', 'one': 'i = 211111', 'many': 'i % 50 = 7'}
AGGS = ['count(*)', 'count(v)', 'sum(v)', 'min(v)', 'max(id)', 'min(u)', 'count(distinct t)', 'count(distinct id)', 'count(distinct u)',
        "arg_max(t, i)", 'max(t)', 'avg(v)', 'bool_or(v > 40)', "count(*) filter (where v < 9)", 'sum(v) filter (where i % 3 = 0)']
KEYS = ['', '', '', ', k', ', t', ', v % 7', ', u', ', id']

with tempfile.TemporaryDirectory() as d:
    con = duckdb.connect()
    for name, odd in ODD.items():
        for part in range(2):
            con.execute(f"""copy (select i, (hash(i, 3) % 100)::int v, (hash(i, 4) % 5)::int k, 't' || hash(i, 5) % 1000 t, {ID.format(s=6, n=90000)}::uuid u,
                case when i % 11 = 0 then null when {odd} then ['', upper({ID.format(s=1, n=9)}), '0f' || repeat('x', 34), '1a-' || i % {rng.choice([500, 10**9])}, replace({ID.format(s=1, n=9)}, '-', ''), '{{' || {ID.format(s=1, n=9)} || '}}',
                    upper({ID.format(s=1, n=40000)}), 'f0ddf0dd-f0dd-f0dd-f0dd-f0ddf0ddf0' || lpad((i % 20)::varchar, 2, '0'), 'ddf0ddf0-' || substr({ID.format(s=1, n=9)}, 10, 10) || 'ddf0-ddf0ddf0ddf0'][1 + (hash(i, 8) % 9)::int]
                else {ID.format(s=1, n=rng.choice([40000, 250000]))} end id
                from range({part * 150000}, {(part + 1) * 150000}) r(i)) to '{d}/{name}{part}.parquet' (format parquet, row_group_size 60000)""")
    wrong = 0
    for n in range(count):
        t = f"'{d}/{rng.choice(list(ODD))}*.parquet'"
        key = rng.choice(['id', 'id', 'id', 'u'])
        aggs = [f'{a} a{i}' for i, a in enumerate(rng.sample(AGGS, rng.randint(0, 3)))]
        where = rng.choice(['', '', ' where v < 60', ' where id is not null', " where t like '%1%'", ' where i <> 211111'])
        having = rng.choice(['', '', ' having count(*) > 1'])
        inner = f"select {', '.join([f'{key} g'] + aggs)} from {t}{where} group by {key}{rng.choice(KEYS)}{having}"
        q = rng.choice([
            f'select * from ({inner}) order by all limit 500',
            f'select count(*), min(g), max(g), count(distinct g) from ({inner})',
            f"select k, count(*), min(g) from ({inner}) x join (select distinct k, {key} from {t}) y on x.g = y.{key} group by k order by k",
            f'select g, count(*) c from ({inner}) group by g order by c desc, g limit 20',
        ])
        want = [','.join('NULL' if v is None else str(v).lower() if isinstance(v, bool) else str(v) for v in r) for r in con.execute(q).fetchall()]
        options = rng.choice([[], [], ['--memory', '40'], ['--memory', '8']]) + ['--workers', rng.choice('1249')] + rng.choice([[], [], [], ['--without', 'id-keys']])
        r = subprocess.run([binary, '--no-init', *options, q], capture_output=True, text=True)
        got = [x for x in r.stdout.splitlines()[1:] if not x.startswith('time_us')]

        def same(a, b):
            if a == b: return True
            x, y = a.split(','), b.split(',')
            try: return len(x) == len(y) and all(p == q or p and q and abs(float(p) - float(q)) <= 1e-9 * abs(float(q)) for p, q in zip(x, y))
            except ValueError: return (p := [v or 'NULL' for v in x]) == y

        if r.returncode or len(got) != len(want) or not all(map(same, got, want)):
            wrong += 1
            print(f'{options} {q}\n  ours   {got[:3]} {r.stderr[:300]}\n  DuckDB {want[:3]}')
    print(f'{count} queries, seed {seed}, {wrong} different')
    sys.exit(wrong > 0)
