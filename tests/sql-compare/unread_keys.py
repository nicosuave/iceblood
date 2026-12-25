"""unread_keys.py BIN SEED N: GROUP BY and DISTINCT over text keys that the query groups by but doesn't show, or shows only in part, against DuckDB: counts of groups, sums of their counts, aggregates of texts beside them,
HAVING, windows and joins above, UNION ALL and spilled memory. Texts are few or nearly unique, equal in their beginnings, empty or NULL, in files with dictionaries and without."""
import os, random, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
import duckdb
BIN, SEED, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]); R = random.Random(SEED); C = R.choice
T = tempfile.TemporaryDirectory(prefix='iceblood-unread-keys-'); db = duckdb.connect(); files = []
for k in range(4):
    n = C([30_000, 150_000]); cols = []
    for j in range(4):
        many, null, form = C([5, 900, n // 3, n * 9]), C([1, 9, 50]), C(["'k' || H", "'a long beginning of every text ' || H", "chr(97 + H % 20) || repeat('x', H % 40)", "case when H % 6 = 0 then '' else H::varchar end", "'é' || H || '/' || H % 7"])
        cols.append(f"case when hash(i + {j}) % {null} = 1 then null else {form.replace('H', f'(hash(i * 7 + {j}) % {many})::int')} end t{j}")
    files.append(f'{T.name}/{k}.parquet'); opt = C(['', ', dictionary_size_limit 1', ', parquet_version v2'])
    db.execute(f"copy (select i, (hash(i + 5) % 40)::int g, (i % 1000)::double / 4 v, {', '.join(cols)} from range({n}) x(i)) to '{files[-1]}' (row_group_size {C([5000, 60000])}{opt})")
def key(a=''): t = f'{a}t{R.randrange(4)}'; return C([t, t, t, t, f'upper({t})', f'left({t}, 3)', f'coalesce({t}, {a}t0)', f'{a}g', f'{t} || {a}g'])
def aggs(a=''): return ', '.join(f'{C(["count(*)", f"count({a}t1)", f"sum({a}i)", f"min({a}t2)", f"max({a}t3)", f"count(distinct {a}t1)", f"count(distinct {a}g)", f"avg({a}v)", f"min({a}t0)", f"max({a}i)", f"sum({a}v) filter (where {a}g > 9)"])} a{x}' for x in range(R.randint(1, 3)))
def n_rows(f): return db.execute(f"select count(*) from '{f}'").fetchone()[0]
def query():
    f = C(files); s = f"from '{f}'" + C(['', '', f' where g > {R.randrange(30)}', " where t0 <> 'k1'", ' where i % 3 = 0'])
    if R.random() < .15: s = f"from (select * from '{f}' union all select * from '{C(files)}')"
    ks = [key() for _ in range(R.randint(1, 3))]; by = ', '.join(ks); k = R.randrange(10); have = C(['', '', ' having count(*) > 1', ' having count(distinct g) > 1', ' having min(t1) is not null'])
    if k == 0: return f"select count(*), sum(a0::varchar::double) from (select count(*) a0, max(t1) m {s} group by {by}{have})"
    if k == 1: return f"select {aggs()} {s} group by {by}{have}"
    if k == 2: return f"select {ks[0]} k, {aggs()} {s} group by {by}{have}"
    if k == 3: return f"select count(*), count(k0), min(k0) from (select distinct {', '.join(f'{x} k{n}' for n, x in enumerate(ks))} {s})"
    if k == 4: return f"select count(distinct {ks[0]}), count(distinct ({by})), count(*) {s}"
    if k == 5: return f"select c, count(*), sum(s) from (select count(*) c, sum(i) s {s} group by {by}{have}) group by c"
    # Texts that are only counted, once for each group they are in.
    if k == 8: return f"select count(*), sum(c), sum(n) from (select {'k1' if len(ks) > 1 else 'c % 3'}, count(k0) c, count(*) n from (select {', '.join(f'{x} k{n}' for n, x in enumerate(ks))}, count(*) c {s} group by {by}{have}) group by 1)"
    if k == 9: return f"select count(*), sum(a), sum(b) from (select i % {C([20, n_rows(f) // 3, n_rows(f)])} u, count(distinct {key()}) a, count({key()}) b {s} group by u)"
    if k == 6: return f"select a.g, count(*), sum(n) from (select g, count(*) n {s} group by g, {by}) a join (select g, count(*) m from '{f}' group by g, t1) b on a.g = b.g and a.n = b.m group by a.g"
    return f"select c, rank() over (order by c, s) r, s from (select count(*) c, sum(i) s {s} group by {by}{have})"
def ours(a):
    k, (q, _) = a; how = C([[], [], ['--memory', '40'], ['--memory', '100', '--workers', '3'], ['--workers', '1']]); out = f'{T.name}/o{k}.parquet'
    try: p = subprocess.run([BIN, '--no-init', *how, f"copy (select columns(*)::varchar from ({q})) to '{out}'"], capture_output=True, text=True, timeout=90)
    except subprocess.TimeoutExpired: return f'{how} no answer in 90 s'
    return f'{how} {p.stderr.strip()[-200:]}' if p.returncode else out
both = theirs = alone = bad = 0; asked = []
for _ in range(N):
    q = query()
    try: db.execute(f'create or replace temp table w{len(asked)} as select columns(*)::varchar from ({q})'); asked.append((q, ''))
    except duckdb.Error as e: asked.append((q, str(e)[:150])); print('THEIRS', q.replace(T.name, 'T')[:300], str(e)[:100])
def same(k, out): return all(not db.execute(f'select * from {a} except all select * from {b} limit 1').fetchall() for a, b in ((f'w{k}', f"'{out}'"), (f"'{out}'", f'w{k}')))
def near(k, out):
    if [len(db.execute(f'select * from {x}').fetchall()) for x in (f'w{k}', f"'{out}'")].count(0) == 1: return False
    r = lambda x: sorted(tuple(f'{float(c):.9g}' if c and c.replace('.', '').replace('-', '').replace('e', '').replace('+', '').isdigit() else str(c) for c in row) for row in db.execute(f'select * from {x}').fetchall())
    return r(f'w{k}') == r(f"'{out}'")
with ThreadPoolExecutor(2) as pool:
    for k, ((q, refused), got) in enumerate(zip(asked, pool.map(ours, enumerate(asked)))):
        fine = got.endswith('.parquet')
        if refused: both += not fine; theirs += fine
        elif not fine: alone += 1; print('ONLY US', q.replace(T.name, 'T'), '\n   ', got, flush=True)
        elif not same(k, got) and not near(k, got): bad += 1; print('BAD', q.replace(T.name, 'T'), flush=True)
        if fine: os.remove(got)
print(f'{SEED}: {N} queries, {both} refused by both, {theirs} only by DuckDB, {alone} only by us, {bad} bad'); sys.exit(bad + alone > 0)
