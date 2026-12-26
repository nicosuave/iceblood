"""uuid_tables.py BIN [SEED [N]]: N random joins on the UUID columns of two Iceberg tables against DuckDB: partitioned by the UUID or not, with
rows deleted and rows older than the column, whose UUID is its default or NULL. Most only show with the limits of tiny.sh."""
import random
import subprocess
import sys
import tempfile

import duckdb

binary = sys.argv[1]
rng = random.Random(int(sys.argv[2]) if len(sys.argv) > 2 else 1)
rounds = int(sys.argv[3]) if len(sys.argv) > 3 else 40
folder = tempfile.TemporaryDirectory()
con = duckdb.connect()


def run(sql):
    r = subprocess.run([binary, '--no-init', '--folder', folder.name, '--mode', 'csv', sql], capture_output=True, text=True, timeout=120)
    return r.stderr.strip() if r.returncode else [tuple(x.split(',')) for x in r.stdout.split('\n')[1:] if x]


def uuid(v):
    return f"case when {v} % 7 = 0 then '00000000-0000-0000-0000-0000000000' || lpad(({v} % 50)::varchar, 2, '0') else md5(({v})::varchar) end::uuid"


bad = 0
for k in range(rounds):
    if k % 8 == 0:
        for t in 'fg':
            made = [f'create or replace table {t} (i bigint, s varchar)']
            both = [f"insert into {t} select i, 's' || i % 5 from range(100) r(i)"] if rng.random() < 0.5 else []
            default = rng.choice(['', '', f" default '00000000-0000-0000-0000-000000000007'"])
            later = [f'alter table {t} add column u uuid{default}']
            keys = rng.choice([20, 300])
            part = rng.random() < 0.4 and keys == 20
            fill = [f"insert into {t} select i, 's' || i % 5, case when i % 11 = 0 then null else {uuid(f'(i * 7 % {keys})')} end from range({lo}, {lo + 900}) r(i)" for lo in (100, 1000)]
            gone = [f'delete from {t} where i % 13 = {rng.randrange(13)}'] if rng.random() < 0.5 else []
            for sql in made + both + later + ([f'alter table {t} set partitioned by (u)'] if part else []) + fill + gone:
                got = run(sql)
                if isinstance(got, str):
                    sys.exit(f'{sql}\n{got}')
                if 'partitioned' not in sql:
                    con.execute(sql)
    on = f"f.u {rng.choice(['=', '=', '=', 'is not distinct from'])} g.u" + rng.choice(['', '', ' and f.s = g.s', ' and f.i < g.i'])
    f = f"(from f where {rng.choice(['true', 'i % 3 = 0', 'i > 500'])}) f"
    g = f"(from g where {rng.choice(['true', 'i % 40 = 1', 'i < 700'])}) g"
    out = rng.choice(['count(*), sum(f.i)', 'count(*), sum(f.i), max(f.s)', 'count(*), min(f.u), max(f.u)'])
    q = f"select {out} from {f} {rng.choice(['join', 'join', 'left join', 'full join', 'semi join', 'anti join'])} {g} on {on}"
    want = [tuple('NULL' if v is None else str(v) for v in r) for r in con.execute(q).fetchall()]
    got = run(q)
    if got != want:
        bad += 1
        print('DIFFERENT', q, '\n  want', want, '\n  got ', got)
print(f'{rounds} joins on UUIDs of tables, {bad} different')
sys.exit(bad > 0)
