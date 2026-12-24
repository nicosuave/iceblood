# text_lists.py BIN SEED N: random queries with `=` and IN on text columns of Parquet files, checked against DuckDB. The files differ in
# dictionary size, nulls, page size and whether the dictionary gives way to plain pages; the columns are also read, grouped by and sorted
# by, next to filters that leave few or many rows. For text_passes in pkg/scan/dictionary.blood and cursor_keep_texts in
# pkg/parquet/keep.blood. Needs duckdb and pyarrow.
import csv, io, os, random, shutil, subprocess, sys, tempfile
import duckdb, pyarrow as pa, pyarrow.parquet as pq

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
T = tempfile.mkdtemp(prefix='iceblood-text-lists-')
C = duckdb.connect()
FILES = []
for f in range(8):
    n, words = R.choice([3000, 20000, 60000]), [R.choice([2, 7, 32, 33, 64, 65, 500]) for _ in 'st']
    nulls = [R.choice([0, 0, 0.1, 0.9]) for _ in 'st']
    text = lambda k: [None if R.random() < nulls[k] else f'w{R.randrange(words[k])}' + 'x' * (words[k] % 9) for _ in range(n)]
    table = pa.table({'i': pa.array(range(n), pa.int64()), 'k': pa.array([R.randrange(100) for _ in range(n)], pa.int32()), 's': pa.array(text(0), pa.string()), 't': pa.array(text(1), pa.string())})
    path = f'{T}/{f}.parquet'
    pq.write_table(table, path, row_group_size=R.choice([2500, 10000, 50000]), data_page_size=R.choice([300, 5000, 1 << 20]), write_batch_size=R.choice([100, 1024]),
                   dictionary_pagesize_limit=R.choice([200, 1 << 20]), data_page_version=R.choice(['1.0', '2.0']), compression=R.choice(['zstd', 'none', 'snappy']))
    FILES.append((path, words))


def query():
    path, words = R.choice(FILES)

    def among(c):
        k = 's t'.split().index(c)
        some = [f'w{R.randrange(words[k] + 2)}' + 'x' * (words[k] % 9) for _ in range(R.choice([1, 1, 2, 3, 20]))]
        return f"{c} = '{some[0]}'" if len(some) == 1 else f'{c} in ({", ".join(repr(x) for x in some)})'
    where = [among(R.choice('st'))]
    if R.random() < 0.4: where.append(among(R.choice('st')))
    if R.random() < 0.5: where.append(R.choice([f'k < {R.choice([1, 5, 20, 60, 95])}', f'k = {R.randrange(100)}', f'i % 7 = {R.randrange(7)}', f'i between {R.randrange(3000)} and {R.randrange(60000)}']))
    R.shuffle(where)
    c, tail = R.choice('st'), f"from '{path}' where {' and '.join(where)}"
    return R.choice([f'select count(*) {tail}', f'select count(*), count({c}), sum(i), min({c}), max({c}) {tail}', f'select {c}, count(*), sum(i) {tail} group by {c}',
                     f'select i, s, t {tail}', f'select {c}, i {tail} order by {c}, i limit {R.choice([1, 10, 500])}', f'select sum(k) {tail}'])


bad = 0
for _ in range(N):
    q = query()
    want = sorted(['' if v is None else str(v) for v in r] for r in C.execute(q).fetchall())
    r = subprocess.run([BIN, '--no-init', q], capture_output=True, text=True, timeout=60)
    got = sorted(['' if v == 'NULL' else v for v in x] for x in list(csv.reader(io.StringIO(r.stdout)))[1:]) if r.returncode == 0 else r.stderr[:300]
    if got != want: bad += 1; print('BAD', q, '\n  got ', str(got)[:300], '\n  want', str(want)[:300], flush=True)
print(f'{seed}: {N} queries, {bad} bad')
shutil.rmtree(T)
sys.exit(bad > 0)
