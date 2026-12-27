# held_texts.py BIN SEED N: the first groups by long texts, against DuckDB, over files whose pages are in the page cache by the third repeat.
# Then the groups own those pages, and their keys are places in them. Each repeat has to answer alike, whoever took which page before.
import csv, io, os, random, subprocess, sys, tempfile, time, duckdb, pyarrow.parquet as pq

BIN, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
db = duckdb.connect()
home = tempfile.mkdtemp()
REPEATS = 5
FILES = []
for f in range(5):
    path = os.path.join(home, f't{f}.parquet')
    rows = R.choice([60_000, 250_000, 400_000])
    # Few rows repeat a text, most do, or a few texts have many of the rows.
    key = R.choice([f'hash(i) % {rows}', f'hash(i) % {rows * 4}', f'hash(i) % {rows // 9}', f'case when hash(i) % 5 = 0 then hash(i + 1) % 40 else i end', 'i'])
    pad = R.choice([0, 20, 90, 700 if rows < 100_000 else 200])
    # Long texts that come again after many others: a worker looks for them among all from some point on.
    if f == 4: rows, key, pad = 400_000, 'hash(i) % 100000', 900
    text = f"""case when hash(i * 7) % 100 < {R.choice([0, 0, 3])} then null when hash(i * 11) % 100 < {R.choice([0, 2, 50])} then ''
        else '{R.choice(['http://', 'é', ''])}' || ({key}) || repeat('x', (hash({key} + 1) % {pad + 1})::int) end"""
    pq.write_table(db.sql(f"select i::bigint i, {text} s, (hash(i) % 1000)::int v, (hash(i) % 7)::int k, md5(i::varchar) u from range({rows}) r(i)").to_arrow_table(), path,
        compression=R.choice(['zstd', 'snappy', 'lz4']), use_dictionary=R.choice([False, False, ['k', 's']]), data_page_version='1.0', data_page_size=R.choice([70_000, 300_000, 1 << 20]), row_group_size=R.choice([50_000, 100_000, rows]))
    FILES.append(f"'{path}'")
# A file that changed less than two seconds ago isn't cached.
time.sleep(2.2)

ok = bad = 0
for _ in range(N):
    file, by = R.choice(FILES), R.choice(['c', 'c', 't'])
    where = R.choice(['', '', '', " where s <> ''", ' where k < 3', ' where v < 20', ' where i % 1000 < 700', f' where i > {R.randrange(60_000)}'])
    key = R.choice(['s', 's', 's', 'u'])
    groups = f"select {R.choice(['', '1 one, '])}{key} s, count(*) c, sum(v) t{R.choice(['', ', max(i) m', ', min(u) m'])} from {file}{where} group by {key}"
    q = groups + R.choice([f' having count(*) > {R.choice([1, 3])}', '', '', '']) + f' order by {by} desc nulls last{R.choice(["", "", ", s nulls last"])} limit {R.choice([1, 10, 10, 500])}'
    more = [*R.choice([[], [], ['--workers', '1'], ['--workers', '7'], ['--memory', '40'], ['--memory', '150'], ['--memory', '600']]), '--cache-memory', R.choice(['0', '20', '400', '400', '400'])]
    clean = lambda rows: [tuple('' if v in (None, 'NULL') else str(v) for v in r) for r in rows]
    want = clean(db.execute(q).fetchall())
    p = subprocess.run([BIN, '--no-init', '--mode', 'csv', *more, ';\n'.join([q] * REPEATS)], capture_output=True, text=True)
    lines = [r for r in csv.reader(io.StringIO(p.stdout)) if r]
    each = len(want) + 1
    said = [clean(lines[k * each + 1:(k + 1) * each]) for k in range(REPEATS)]
    at = 1 if groups.startswith('select 1') else 0
    col = at + (1 if by == 'c' else 2)
    ties = ', s nulls last' not in q
    # Any of the groups that tie for the last places will do.
    def right(got):
        if got == want or not ties: return got == want
        if [r[col] for r in got] != [r[col] for r in want] or len(set(r[at] for r in got)) < len(got) - 1: return False
        db.execute('create or replace temp table got (s varchar)')
        db.executemany('insert into got values (?)', [(r[at],) for r in got])
        full = set(clean(db.execute(f"select * from ({groups}) where coalesce(s, '') in (select s from got)").fetchall()))
        return all(r in full for r in got)
    wrong = [k for k in range(REPEATS) if not right(said[k])]
    if p.returncode or len(lines) != REPEATS * each or wrong:
        bad += 1
        print('BAD', more, q.replace(home, ''), '' if p.returncode == 0 else p.stderr[-300:], len(lines), REPEATS * each, wrong, next(((a, b) for a, b in zip(said[wrong[0]], want) if a != b), '') if wrong else '', flush=True)
    else: ok += 1
print(seed, 'ok', ok, 'bad', bad)
sys.exit(bad > 0)
