# equal_columns.py BIN SEED N: three to five tables joined by keys that several of them share, with repeated and null keys, outer and semi joins,
# and select lists and conditions that read any of the equal columns, against DuckDB.
import os, random, subprocess, sys, tempfile, duckdb

BIN, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
db = duckdb.connect()
home = tempfile.mkdtemp()
SIZES = [(20000, 900), (3000, 800), (900, 900), (300, 1000), (40, 1000)]
for t, (n, keys) in enumerate(SIZES):
    holes = f'case when hash(i * 3 + {t}) % 50 = 0 then null else' if t % 2 == 0 else 'case when false then null else'
    db.execute(f"""copy (select i, {holes} (hash(i + {t}) % {keys})::int end a, {holes} (hash(i * 7 + {t}) % 30)::int end b, (hash(i * 5 + {t}) % 12)::int c,
        't' || hash(i * 11 + {t}) % 40 s, (hash(i * 13 + {t}) % 1000)::decimal(9, 2) / 4 v from range({n}) r(i)) to '{home}/t{t}.parquet'""")


def query():
    used = R.sample(range(len(SIZES)), R.randint(3, 5))
    names = [f'q{k}' for k in range(len(used))]
    text, every = f"'{home}/t{used[0]}.parquet' q0", []
    seen = [names[0]]
    for k in range(1, len(used)):
        q, p = names[k], R.choice(seen)
        on = [f'{p}.a = {q}.a']
        if R.random() < .4: on.append(f'{R.choice(seen)}.b = {q}.b')
        if R.random() < .15: on.append(f'{q}.a = {q}.c')
        if R.random() < .15: on.append(f'{R.choice(seen)}.s = {q}.s')
        kind = R.choice(['join'] * 6 + ['left join', 'semi join', 'anti join'])
        if R.random() < .2: on.append(f'{p}.v {R.choice(["<", ">", "<>"])} {q}.v')
        text += f" {kind} '{home}/t{used[k]}.parquet' {q} on {' and '.join(on)}"
        if kind in ('join', 'left join'): seen.append(q)
    where = [R.choice([f'{q}.a < {R.randint(5, 900)}', f'{q}.b <> {R.randint(0, 29)}', f'{q}.i % 3 = 0', f'{q}.a + {R.choice(seen)}.b > 40', f'{q}.c < 9']) for q in R.sample(seen, R.randint(0, min(2, len(seen))))]
    if where: text += ' where ' + ' and '.join(where)
    cols = [f'{R.choice(seen)}.{R.choice("aaabbcs")}' for _ in range(R.randint(1, 3))]
    calls = [R.choice([f'sum({R.choice(seen)}.v)', f'sum({R.choice(seen)}.v * {R.choice(seen)}.c)', f'sum({R.choice(seen)}.a)', f'count({R.choice(seen)}.a)', f'max({R.choice(seen)}.s)']) for _ in range(R.randint(1, 3))]
    keys = ', '.join(str(k + 1) for k in range(len(cols)))
    return f"select {', '.join(cols)}, count(*), {', '.join(calls)} from {text} group by {keys} order by {keys} limit 3000", f"select count(*) from {text}"


ok = bad = skipped = 0
while ok + bad < N:
    q, size = query()
    if db.execute(size).fetchone()[0] > 3_000_000:
        skipped += 1
        continue
    want = ['NULL' if v is None else str(v) for row in db.execute(q).fetchall() for v in row]
    more = R.choice([['--workers', '1'], ['--workers', '3'], [], ['--memory', '64']])
    p = subprocess.run([BIN, '--no-init', *more, q], capture_output=True, text=True)
    got = [v for l in p.stdout.split('\n')[1:-1] for v in l.split(',')] if p.returncode == 0 else []
    if got != want:
        bad += 1
        print('BAD', more, q.replace(home + '/', ''), [(g, w) for g, w in zip(got, want) if g != w][:3], len(got), len(want), p.stderr[-300:], flush=True)
    else: ok += 1
print(seed, 'ok', ok, 'bad', bad, 'too large', skipped)
sys.exit(bad > 0)
