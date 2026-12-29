# top_texts.py BIN SEED N [ROWS]: GROUP BY one to four keys, texts among them, ORDER BY count(*) DESC LIMIT n [OFFSET m] on Parquet files, with 2, 4 and 16 workers.
# Some keys rise with the rows, repeat after a while, are NULL or empty. Of groups that tie any will do, so the counts must be DuckDB's in order, and each
# row one of its groups, none twice. For pkg/exec/top_merge.blood: run it on a build of tiny.sh too, with ROWS near 3000.
import csv, io, os, random, subprocess, sys, tempfile
import duckdb

BIN, SEED, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
ROWS = int(sys.argv[4]) if len(sys.argv) > 4 else 400_000
db = duckdb.connect(); bad = 0

def key(R, j, n):
    C = R.choice; m = C([3, 40, n // 200 + 1, n // 20 + 1, n // 3 + 1, n])
    skew = f"least(hash(i, {j}) % {m}, hash(i, {j + 50}) % {m}, hash(i, {j + 90}) % {m})::bigint"
    k = C([f"(hash(i, {j}) % {m})::bigint", skew, skew, f"i // {C([1, 2, 7, 100])}", f"i % {m}", f"case when i % 4 = 0 then i else i % {C([1, 5, 50])} end", f"-i // 3"])
    if R.random() < .3: k = f"case when hash(i, {j + 7}) % {C([2, 30, 5000])} = 0 then null else {k} end"
    text = R.random() < .65 or j == 0
    if text: k = C([f"'k' || ({k})", f"'http://site.example/a/long/start/of/all/of/them/' || ({k})", f"repeat('é', (({k}) % 9)::int) || ({k})", f"case when ({k}) % 11 = 0 then '' else md5(({k})::varchar) end"])
    else: k = C([k, k, f"(({k}) % 100000)::int", f"date '2020-01-01' + (({k}) % 3000)::int", f"({k}) % 2 = 0", f"(({k}) % 1000)::decimal(12, 2)"])
    return f"{k} as k{j}"

def norm(row): return tuple('NULL' if v is None else str(v).lower() if isinstance(v, bool) else str(v) for v in row)

with tempfile.TemporaryDirectory(prefix='iceblood-top-') as d:
    for s in range(SEED, SEED + N):
        R = random.Random(s); C = R.choice
        n = R.randint(ROWS // 4, ROWS * 2); nk = C([1, 2, 2, 3, 4]); files = C([1, 3])
        for f in range(files):
            db.execute(f"copy (select {', '.join(key(random.Random(s * 9 + j), j, n) for j in range(nk))} from range({n * f // files}, {n * (f + 1) // files}) t(i)) to '{d}/{f}.parquet' (row_group_size {C([2048, 20000, 122880])}, compression {C(['zstd', 'snappy'])})")
        src = '[' + ', '.join(f"'{d}/{f}.parquet'" for f in range(files)) + ']'
        keys = [f'k{j}' for j in range(nk)]; R.shuffle(keys)
        where = C(['', '', '', "where k0 <> ''", 'where k0 is not null'])
        shown = [k for k in keys if R.random() < .9] if R.random() < .2 else keys
        lim, off = C([1, 3, 10, 10, 100, 1000, 3000]), C([0, 0, 0, 5, 1000])
        body = f"from read_parquet({src}) {where} group by {', '.join(keys)}"
        rows = db.execute(f"select {', '.join(shown + ['count(*)'])} {body}").fetchall()
        groups = {}
        for r in map(norm, rows): groups[r] = groups.get(r, 0) + 1
        want = sorted((r[-1] for r in rows), reverse=True)[off:off + lim]
        q = f"select {', '.join(shown + ['count(*) c'])} {body} order by c desc limit {lim} offset {off}"
        for w in (2, 4, 16):
            p = subprocess.run([BIN, '--no-init', '--mode', 'csv', '--workers', str(w), '--cache-memory', C(['0', '500']), q], capture_output=True, text=True, timeout=120)
            got = [tuple(r) for r in csv.reader(io.StringIO(p.stdout))][1:]
            seen = {}
            for r in got: seen[r] = seen.get(r, 0) + 1
            wrong = [int(r[-1]) for r in got] != want if p.returncode == 0 else True
            if wrong or any(groups.get(r, 0) < c for r, c in seen.items()):
                bad += 1
                if bad < 4: print('seed', s, 'workers', w, 'rows', n, q, 'got', len(got), got[:3], 'want', want[:3], [r for r, c in seen.items() if groups.get(r, 0) < c][:3], p.stderr[:300], sep='\n  ')
        for f in range(files): os.unlink(f'{d}/{f}.parquet')
print('bad', bad, 'of', N * 3)
sys.exit(bool(bad))
