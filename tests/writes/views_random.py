"""views_random.py ICEBLOOD SEED STEPS: views and schemas in the REST catalog of ICEBERG_CATALOG_URI, changed at random, against DuckDB."""
import csv, io, random, subprocess, sys, duckdb
B, S, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]); R = random.Random(S); d = duckdb.connect(); bad = 0; NS = [f'v{S}a', f'v{S}b']; refused = [0, 0]
def ice(q):
    r = subprocess.run([B, '--no-init', q], capture_output=True, text=True, timeout=60)
    return (sorted(csv.reader(io.StringIO(r.stdout)), key=str), '') if r.returncode == 0 else (None, r.stderr.strip()[:300])
def duck(q):
    try: c = d.execute(q); return ([[('NULL' if v is None else str(v)) for v in r] for r in c.fetchall()], '')
    except duckdb.Error as e: return None, str(e)[:200]
def both(q):
    global bad
    (a, x), (b, y) = ice(q), duck(q)
    if (a is None) != (b is None): bad += 1; print('BAD', q, '\n  ours', x or 'done', '\n  duck', y or 'done', flush=True)
    refused[a is None] += 1
    return a, b
def look():
    global bad
    for n in NS:
        for v in 'xyz':
            q = f'select * from {n}.{v} order by all'
            (a, x), (b, y) = ice(q), duck(q)
            b2 = None if b is None else sorted(b, key=str)
            a2 = None if a is None else sorted(a[:0] + [r for r in a if r != [c[0] for c in d.description]], key=str)
            if a2 != b2: bad += 1; print('BAD', q, '\n  ours', a2, x, '\n  duck', b2, y, flush=True)
for n in NS: both(f'create schema {n}')
for n in NS: both(f'create table {n}.t (a int, b varchar, c double)'); both(f"insert into {n}.t values (1, 'x', 1.5), (2, null, null), (3, 'z', 0.5)")
D = ['select a, b from {t}', 'select a, b, c from {t}', 'select b, a from {t}', 'select a::bigint a, b from {t}', 'select a + 1 as k from {t} where a > 1', "select b, count(*) n from {t} group by b", 'select a, b from {t} where a < 3', 'select * from {t}', 'select c as a, b from {t}']
for i in range(N):
    n, v = R.choice(NS), R.choice('xyz'); t = R.choice([f'{n}.t', f'{n}.t', f'{R.choice(NS)}.{R.choice("txyz")}'])
    k = R.random()
    if t == f'{n}.{v}': t = f'{n}.t'
    if k < .55: q = f'create or replace view {n}.{v}{R.choice(["", "", " (p, q)"])} as {R.choice(D).format(t=t)}'
    elif k < .6: q = f'create view {n}.{v} as {R.choice(D).format(t=t)}'
    elif k < .7: q = f"comment on column {n}.{v}.{R.choice('abcpk')} is {R.choice(['null', repr('c' + str(i))])}"
    elif k < .75: q = f"comment on view {n}.{v} is 'v{i}'"
    elif k < .85: q = f'drop view {R.choice(["", "if exists "])}{n}.{v}'
    elif k < .9: q = f"create or replace table {n}.t as select r::int a, 's' || r b, r / 2.0::double c from range({R.randrange(1, 6)}) x(r)"
    elif k < .95: q = f'drop schema {n} cascade'
    else: q = f"insert into {n}.t values ({i}, 'i{i}', {i}.5)"
    both(q)
    if q.startswith('drop schema'): both(f'create schema {n}'); both(f'create table {n}.t (a int, b varchar, c double)')
    if i % 3 == 0: look()
look()
print(f'{S}: {N} statements, {refused[1]} refused, {bad} bad'); sys.exit(bad > 0)
