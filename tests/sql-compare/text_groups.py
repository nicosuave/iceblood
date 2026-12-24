# text_groups.py BIN SEED N: random GROUP BY and DISTINCT on strings against DuckDB: one or more keys, computed ones, nulls, grouping sets,
# strings that nearly all differ, repeat far apart or start to repeat, with little memory and one worker. The result is ordered, joined or grouped again.
import csv, io, os, random, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice; T = tempfile.mkdtemp(prefix='iceblood-groups-'); db = duckdb.connect()
tables = []
for k in range(5):
    n = C([1, 5000, 60000, 300000])
    code = C(['i', f'(i * 7919) % {n}', 'i - CASE WHEN hash(i) % 50 = 0 THEN least(i, 1 + hash(i + 7) % 300)::BIGINT ELSE 0 END', f'i % {C([40000, 90000])}', f'CASE WHEN i < {n // 2} THEN i ELSE i % 5 END', f'CASE WHEN i < {n // 3} THEN i % 9 ELSE i END', 'i % 3000'])
    text = C([f'({code})::VARCHAR', f"'a longer shared prefix ' || ({code})", f"CASE WHEN i % 11 = 0 THEN '' ELSE 'é' || ({code}) END"])
    if C([0, 1]): text = f'CASE WHEN i % {C([2, 13, 1000])} = 0 THEN NULL ELSE {text} END'
    path = f'{T}/t{k}.parquet'
    db.execute(f"COPY (SELECT i, i % {C([1, 7, 3000])} g, {text} s, reverse({text}) z FROM range({n}) t(i)) TO '{path}' (ROW_GROUP_SIZE {C([2048, 20000, 122880])}{C(['', ', DICTIONARY_SIZE_LIMIT 1'])})")
    tables.append(f"'{path}'")
def query():
    t = C(tables)
    key = lambda: C(['s', 's', 's', 'z', "s || 'x'", 'upper(s)', 'left(z, 5)', 'upper(substring(s, 2, 9))', 'lower(z)', "substring(replace(s, 'e', 'É'), 3)", "coalesce(s, 'none')", 'g', 'i % 50000'])
    keys = [key() for _ in range(C([1, 1, 1, 2, 3]))]
    names = [f'k{j}' for j in range(len(keys))]
    source = C([t, t, t, f'(SELECT * FROM {t} UNION ALL SELECT * FROM {C(tables)})', f'(SELECT a.i, a.g, b.s, a.z FROM {t} a LEFT JOIN {C(tables)} b ON a.i = b.i)', f'(SELECT a.i, a.g, b.s, a.z FROM {t} a {C(["", "LEFT"])} JOIN (SELECT DISTINCT s FROM {C(tables)}) b ON a.s = b.s)'])
    where = C(['', '', '', f'WHERE i % {C([2, 500])} = 1', "WHERE s > '5'"])
    given = ', '.join(f'{k} {n}' for k, n in zip(keys, names))
    if R.random() < .3: one = f'(SELECT DISTINCT {given}, 1 c FROM {source} t {where})'
    else:
        c = C(['count(*)', 'sum(i)', 'count(s)', 'min(s)', 'max(z)', 'count(DISTINCT s)', 'count(DISTINCT upper(left(z, 6)))', 'count(DISTINCT g)', 'count(DISTINCT CASE WHEN i BETWEEN 2000 AND 2300 THEN g END)', 'max(i)'])
        by = ', '.join(names)
        one = f'(SELECT {by}, {c} c FROM (SELECT *, {given} FROM {source} t) t {where} GROUP BY {C([by, by, by, f"ROLLUP ({by})", f"CUBE ({by})"])})'
    order = ', '.join(f'{x} NULLS LAST' for x in names + ['c'])
    return C([f'SELECT * FROM {one} ORDER BY {order} LIMIT 3000', f'SELECT count(*), count(k0), min(k0), max(k0), min(c), max(c) FROM {one}', f'SELECT c, count(*) n FROM {one} GROUP BY c ORDER BY n DESC, c NULLS LAST LIMIT 20',
              f'SELECT count(*), count(DISTINCT k0) FROM {one}', f'SELECT count(*), max(b.i) FROM {one} a JOIN {C(tables)} b ON a.k0::VARCHAR = b.s', f'SELECT k0, count(*) n FROM {one} GROUP BY k0 ORDER BY n DESC, k0 NULLS LAST LIMIT 50'])
bad = 0
for _ in range(N):
    q, opts = query(), C([[], [], ['--workers', '1'], ['--memory', '40'], ['--memory', '100']])
    want = [['NULL' if v is None else str(v) for v in x] for x in db.execute(q).fetchall()]
    r = subprocess.run([BIN, '--no-init', *opts, q], capture_output=True, text=True)
    got = list(csv.reader(io.StringIO(r.stdout)))[1:]
    if r.returncode or [x or [''] for x in got] != want: bad += 1; print('BAD', opts, q, r.stderr[-300:], got[:2], want[:2], flush=True)
print(f'{seed}: {N} queries, {bad} bad')
sys.exit(bad > 0)
