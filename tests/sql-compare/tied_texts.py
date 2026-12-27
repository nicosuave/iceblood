# tied_texts.py BIN SEED N: GROUP BY with ORDER BY an aggregate, then the texts of the keys, under LIMIT, with so little memory that groups are written
# to files: which of many equal counts come first is up to the texts, wherever they are kept by then. Texts share their starts, are NULL or empty, are compared
# by a collation, in both directions. The order is complete, so there is one answer. Against DuckDB.
import csv, io, os, random, subprocess, sys, tempfile, time
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice; T = tempfile.mkdtemp(prefix='iceblood-tied-'); db = duckdb.connect(config={'temp_directory': T + '/spill', 'memory_limit': '4GB'})
for f in range(3):
    n = [300_000, 1_000_000, 2_000_000][f]; many = C([n, n // 2, n // 5])
    t = lambda s: C(["'http://site/a/long/start/of/all/' || {k}", "md5({k}::varchar)", "case when {k} % 5000 = 0 then null when {k} % 7000 = 1 then '' else 'é' || {k} end", "case when {k} % 2 = 0 then 'Ab' else 'aB' end || {k} // 2", "repeat('x', ({k} % 30)::int) || {k}"]).format(k=f'(hash(i, {s}) % {many})')
    db.execute(f"""copy (select i, {t(1)} t, {t(1)} s, 'g' || hash(i, 2) % 4 g, (hash(i, 3) % 100)::int x, (hash(i, 1) % {many})::bigint k, (hash(i, 4) % 30 / 10)::double d from range({n}) r(i)) to '{T}/{f}.parquet' (row_group_size {C([20000, 122880])})""")
S = f'{T}/tmp'; os.mkdir(S)
bad = spilled = refused = 0
for _ in range(N):
    keys = C([['t'], ['t'], ['t', 's'], ['t', 'g'], ['s', 'x % 3'], ['t', 'k'], ['g', 't', 's']]); a = C(['count(*)', 'count(*)', 'max(x)', 'sum(x) % 7', 'min(d)', 'avg(x)::int', 'count(distinct x % 5)'])
    way = lambda e: f"{e}{C(['', '', ' desc'])} nulls {C(['first', 'last'])}"
    order = [way('n')] + [way(f'k{i}{C(["", "", "", " collate nocase"]) if k in "ts" else ""}') for i, k in enumerate(keys)] + [f'k{i}' for i in range(len(keys))]
    if R.random() < .2: order = order[1:]
    rows = f"'{T}/{C([0, 1, 1, 2])}.parquet' q{C(['', '', ' where x < 70', chr(32) + 'where t <> ' + repr('')])}"; also = C(['', '', ', sum(i) z', ', min(s) z, max(t) y'])
    q = f"select {', '.join(f'{k} k{i}' for i, k in enumerate(keys))}, {a} n{also} from {rows} group by {', '.join(str(i + 1) for i in range(len(keys)))}{C(['', '', ' having count(*) < 9'])} order by {', '.join(order)} limit {C([1, 10, 100, 1000, 5000])}{C(['', '', ' offset 50'])}"
    how = ['--workers', C(['1', '2', '4', '4']), '--memory', C(['60', '80', '100', '150', '250', '8000'])]
    want = [['NULL' if v is None else str(v) for v in r] for r in db.execute(q).fetchall()]
    wrote = False
    with open(f'{T}/out', 'w+') as out, open(f'{T}/err', 'w+') as err:
        p = subprocess.Popen([BIN, '--no-init', '--mode', 'csv', *how, q], stdout=out, stderr=err, text=True, env={**os.environ, 'TMPDIR': S})
        while p.poll() is None:
            wrote = wrote or any(files for _, _, files in os.walk(S)); time.sleep(.002)
        p.stdout, p.stderr = open(f'{T}/out').read(), open(f'{T}/err').read()
    spilled += wrote
    if p.returncode and 'out of memory' in p.stderr: refused += 1; continue
    got = [g or [''] for g in list(csv.reader(io.StringIO(p.stdout)))[1:]]
    # An empty text alone in a line is one, not a line without cells.
    if p.returncode or got != want: bad += 1; print('BAD', how, q.replace(T, 'T'), p.stderr[:300] if p.returncode else '', len(got), len(want), [(a, b) for a, b in zip(got, want) if a != b][:2])
print(f'{seed}: {N} queries, {bad} bad, {spilled} wrote files, {refused} without enough memory')
subprocess.run(['rm', '-r', T]); sys.exit(bad > 0)
