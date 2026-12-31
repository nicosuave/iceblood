# stored_rows.py BIN SEED N: left joins on an OR of equalities whose larger side is an in-memory table, against DuckDB. Such an OR
# becomes an unnest above that table, and a batch with many matches is shared among the workers, who must still read the table by its own
# row numbers. Up to 0.4.2 they read others.
import random, subprocess, sys, duckdb

BIN, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
db = duckdb.connect()
bad = 0
for _ in range(N):
    few, many, keys = R.choice([200, 600, 1000]), R.choice([3000, 4000, 6000]), R.choice([5, 11, 20])
    a = ','.join(f"({i},{'null' if i % 6 == 0 else i % keys})" for i in range(few))
    b = ','.join(f'({i},{i * R.choice([1, 1, 3]) % (keys + 2)},{i % keys},{i * 7919 % many})' for i in range(many))
    on = R.choice(['a.k = b.k or a.k = b.k2', 'a.k = b.k or a.k = b.k2 or b.k2 = a.k and a.id < b.id', 'a.k = b.k and b.x % 3 > 0 or a.k = b.k2 and a.id <> b.id'])
    rows = f"with a as (select * from (values {a}) v(id, k) where id > 2), b as (select * from (values {b}) v(id, k, k2, x) where true) select a.id, b.id, b.x from a {R.choice(['left join', 'left join', 'join'])} b on {on}"
    # Compared row by row: with an aggregate above it, the join is planned differently.
    want = sorted(tuple('' if v is None else str(v) for v in r) for r in db.execute(rows).fetchall())
    for workers in ('1', '4'):
        p = subprocess.run([BIN, '--no-init', '--mode', 'csv', '--workers', workers], input=rows + ';', capture_output=True, text=True)
        got = sorted(tuple('' if v == 'NULL' else v for v in l.split(',')) for l in p.stdout.splitlines() if l[:1].isdigit())
        if p.returncode or got != want:
            bad += 1
            print('BAD', few, many, keys, on, workers, 'workers', len(got), 'rows instead of', len(want), p.stderr[-200:], flush=True)
print(f'{seed}: {N} queries, {bad} bad')
sys.exit(bad > 0)
