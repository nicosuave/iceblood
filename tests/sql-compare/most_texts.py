# most_texts.py BIN SEED N: the groups with the most rows of many, by texts and numbers, with a LIMIT of 1 to 3,000 and an OFFSET: groups that stay
# below what so many surely have are dropped before their texts are read. Where groups tie any will do, so the counts must be DuckDB's and each group
# must have its own. Counts are skewed, level, or have one frequent group that only one row group knows.
import csv, io, os, random, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice; T = tempfile.mkdtemp(prefix='iceblood-most-'); db = duckdb.connect()
for f in range(3):
    n = [200_000, 700_000, 1_500_000][f]; many = C([n // 2, n // 4, n // 20])
    k = C([f'(pow((hash(i, 1) % 1000003) / 1000003.0, {C([2, 4, 9])}) * {many})::bigint', f'(hash(i, 1) % {many})::bigint', f'case when i between {n // 3} and {n // 3 + 9000} then 7 + i % 3 else hash(i, 1) % {many} end::bigint', f'i // {C([2, 5, 40])}'])
    t = C(["'http://site/' || {k} || '/page'", "{k}::varchar", "md5({k}::varchar)", "case when {k} % 50 = 0 then null when {k} % 7 = 0 then '' else 'é' || {k} end"]).format(k='k')
    db.execute(f"""copy (select i, k, {t} t, 'g' || hash(i, 2) % 5 g, (hash(i, 3) % 100)::int x, case when hash(i, 4) % 10 = 0 then null else 'u' || hash(i, 4) % {C([30, 90000])} end u
        from (select i, {k} k from range({n}) r(i))) to '{T}/{f}.parquet' (row_group_size {C([20000, 122880])})""")
bad = 0
for _ in range(N):
    keys = C([['t'], ['t'], ['t'], ['t', 'g'], ['t', 'u'], ['g', 't', 'x % 3'], ['k', 'g'], ['u', 'k']]); by = C(['count(*)'] * 5 + ['count(u)', 'sum(x)', 'count(*) filter (x < 50)'])
    rows = f"'{T}/{R.randrange(3)}.parquet' q{C(['', '', ' where x < 60', chr(32) + 'where t <> ' + repr(''), ' where u is not null', ' where i % 3 > 0'])}"
    limit, off = C([1, 10, 100, 257, 300, 513, 1000, 1010, 1024, 1025, 2000, 3000]), C([0, 0, 0, 10, 1000]); way = C(['desc', 'desc', 'desc', 'desc nulls last', 'asc'])
    also = C(['', '', ', max(i) m', ', min(u) m, avg(x) a']); having = C([''] * 5 + [' having count(*) > 2'])
    groups = f"select {', '.join(f'{k} k{i}' for i, k in enumerate(keys))}, {by} n{also} from {rows} group by {', '.join(str(i + 1) for i in range(len(keys)))}{having}"
    q = f'{groups} order by n {way} limit {limit} offset {off}'; workers = C(['1', '2', '4', '4', '8'])
    p = subprocess.run([BIN, '--no-init', '--workers', workers, f"copy ({q}) to '{T}/out.parquet'"], capture_output=True, text=True, timeout=300)
    if p.returncode: bad += 1; print('BAD', q, p.stderr[:300]); continue
    db.execute(f'create or replace temp table truth as {groups}')
    want = db.execute(f'select n from truth order by n {way} limit {limit} offset {off}').fetchall(); got = db.execute(f"select n from '{T}/out.parquet'").fetchall()
    cols = ', '.join(f'k{i}' for i in range(len(keys))) + ', n' + (', m' if also else '')
    wrong = db.execute(f"select * from (select {cols} from '{T}/out.parquet' except all select {cols} from truth) limit 3").fetchall()
    if [r[0] for r in got] != [r[0] for r in want] or wrong: bad += 1; print('BAD', workers, q.replace(T, 'T'), len(got), len(want), wrong, [(a, b) for a, b in zip(got, want) if a != b][:3])
print(f'{seed}: {N} queries, {bad} bad')
subprocess.run(['rm', '-r', T]); sys.exit(bad > 0)
