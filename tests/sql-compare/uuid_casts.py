"""uuid_casts.py BIN [SEED [N]]: N texts cast to UUIDs and back against DuckDB: in the usual spelling, in capitals, in braces, with hyphens
missing or misplaced, and some that are no UUIDs."""
import json
import random
import subprocess
import sys
import tempfile
import uuid

import duckdb

binary = sys.argv[1]
rng = random.Random(int(sys.argv[2]) if len(sys.argv) > 2 else 1)
n = int(sys.argv[3]) if len(sys.argv) > 3 else 50000


def text():
    u = str(uuid.UUID(int=rng.getrandbits(128)))
    k = rng.randrange(36)
    ways = [u.upper(), u[:20] + u[20:].upper(), '{' + u + '}', '{' + u, u.replace('-', ''), ' ' + u, u + ' ', u[:-1], u[:k] + 'g' + u[k + 1:],
            u[:8] + u[9:] + '-', u[:8] + u[9:] + '0', u.replace('-', '_'), u[:k] + 'é' + u[k + 2:], u[:k] + '-' + u[k:], '', None]
    return u if rng.random() < 0.4 else rng.choice(ways)


with tempfile.TemporaryDirectory() as folder:
    con = duckdb.connect()
    con.execute('create table t (i bigint, s varchar)')
    con.executemany('insert into t values (?, ?)', [(i, text()) for i in range(min(n, 5000))])
    con.execute(f"copy (select row_number() over () i, s from t, range({max(n // 5000, 1)})) to '{folder}/t.parquet'")
    bad = 0
    for q in ['select s, try_cast(s as uuid) u, try_cast(s as uuid)::varchar = s same from (select distinct s from t) order by s nulls first',
              'select count(*), count(distinct try_cast(s as uuid)), count(try_cast(s as uuid)::varchar), sum(length(try_cast(s as uuid)::varchar)) from t',
              'select count(*) from t a join t b on try_cast(a.s as uuid) = try_cast(b.s as uuid) where a.i % 10 = 0']:
        q = q.replace('from t', f"from '{folder}/t.parquet'").replace('join t', f"join '{folder}/t.parquet'")
        r = subprocess.run([binary, '--no-init', '--mode', 'json', q], capture_output=True, text=True)
        have = [tuple(None if v is None else str(v) for v in x.values()) for x in json.loads(r.stdout or '[]')]
        need = [tuple(None if v is None else str(v) for v in x) for x in con.execute(q).fetchall()]
        for a, b in zip(need, have + [None] * len(need)):
            if a != b:
                bad += 1
                if bad < 6:
                    print('DIFFERENT', a, b, r.stderr[:200])
    print(f'{n} texts, {bad} different')
sys.exit(bad > 0)
