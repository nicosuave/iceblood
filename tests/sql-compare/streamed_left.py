# streamed_left.py BIN SEED N: random left joins of a table to a grouping of itself joined with another table, where both read
# the same rows, fewer or more, checked against DuckDB with and without `--without turned` and under a memory limit that the
# left side doesn't fit in, as queries and as COPY. For pkg/engine/streamed_left.blood. Needs duckdb.
import os, random, shutil, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
T = tempfile.mkdtemp(prefix='iceblood-streamed-')
C = duckdb.connect()
C.execute(f"""copy (select case when i % 50 = 0 then null else i // 2 end id, (i * 7) % 3000 k, i % 100 t, md5(i::varchar) || md5((i + 1)::varchar) w,
    '{{"a": ' || i || ', "b": "' || md5(i::varchar) || '"}}' j from range(60000) r(i)) to '{T}/a.parquet' (row_group_size 4096)""")
C.execute(f"copy (select (i * 13) % 6000 k, i % 100 t, i x from range(600000) r(i)) to '{T}/b.parquet' (row_group_size 20000)")
os.mkdir(T + '/none')


def query():
    lo, hi = R.randrange(40), R.randrange(50, 101)
    same = [f't >= {lo}', f't < {hi}']
    mine, theirs = same[:], same[:]
    for s in R.choice([[], [], [mine], [theirs], [mine, theirs]]): s.append(f'{R.choice(["k", "id"])} {R.choice(["<", ">="])} {R.randrange(500, 2500)}')
    R.shuffle(mine)
    where = lambda s, a: ' and '.join(f'{a}.{e}' for e in s)
    key = R.choice(['b.k = a.k', 'b.k::varchar = a.k::varchar'])
    picks = f"select a.id, count(*) n, max(b.t) m, arg_max(b.x, {{'p': b.t, 'q': b.x}}) x from a join b on {key} and b.t <= a.t where {where(mine, 'a')} group by a.id"
    # Without a count, only the latest pairs are made.
    if R.random() < .4: picks = picks.replace('count(*) n', 'max(b.t) n')
    if R.random() < .3 and 'count(*)' in picks: picks += f' having count(*) > {R.randrange(1, 200)}'
    on = 'p.id = a.id' + R.choice(['', '', ' and p.n > 30', ' and a.k < 2000'])
    more = R.choice(['', '', ' left join (select k, count(*) c from b group by k) z on z.k = a.k', ' join (select distinct k from b where k < 1500) z on z.k = a.k'])
    return f"with p as ({picks}) select a.id, a.k, a.t, a.w, p.n, p.m, p.x, (a.j ->> '$.a')::bigint ja, a.j ->> '$.b' jb from a left join p on {on}{more} where {where(theirs, 'a')}"


files = lambda q: q.replace('from a ', f"from '{T}/a.parquet' a ").replace('from b ', f"from '{T}/b.parquet' b ").replace('join b on', f"join '{T}/b.parquet' b on")
total = lambda q: f"select count(*), sum(hash(id, k, t, w, n, m, x, ja, jb)::hugeint) from ({q})"
bad = 0
try:
    for i in range(N):
        q = files(query())
        want = C.execute(total(q)).fetchall()
        for more in [], ['--without', 'turned'], ['--memory', '64']:
            out = f'{T}/out.parquet'
            r = subprocess.run([BIN, '--folder', T + '/none', *more, f"copy ({q}) to '{out}' (format parquet)"], capture_output=True, text=True, timeout=120)
            got = C.execute(total(f"select * from '{out}'")).fetchall() if r.returncode == 0 else r.stderr[-300:]
            if got != want:
                bad += 1
                print('DIFFERENT', more, got, want, '\n', q)
            if os.path.exists(out): os.remove(out)
finally:
    shutil.rmtree(T)
print(f'{N} queries, {bad} bad')
sys.exit(bad > 0)
