# split_items.py BINARY SEED N: random queries that take elements of STRING_SPLIT, iceblood against DuckDB. The planner turns
# such an element into a search for one part (Word.PartAt), so this mixes positions from both ends and past them, separators that are
# empty, null or computed, and lists that are also read whole.
import subprocess, sys, os, tempfile, random, duckdb
BIN, SEED, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(SEED)
home = os.path.join(tempfile.gettempdir(), 'iceblood-split-items')
os.makedirs(home, exist_ok=True)
db = duckdb.connect()
for f in range(3):
    # The texts of the second file are all different.
    own = 'i::varchar' if f == 1 else "''"
    db.execute(f"""copy (select i, case when i % 7 = 0 then null else ['a,b,c', '', 'a', ',', 'a,,b', 'é,ü,x', 'ab||c,d||', 'x,y,z,w,'][1 + (hash(i) % 8)::int] || {own} end s,
        (hash(i + 5) % 9)::bigint - 4 k from range(3000) t(i)) to '{home}/{f}.parquet'""")


def query():
    t = f"'{home}/{R.randrange(3)}.parquet'"
    sep = R.choice(["','", "','", "''", "'||'", "'é'", 'null', 'substring(s, 2, 1)'])
    at = lambda: R.choice(['1', '2', '3', '-1', '-2', '0', '9', '-9', 'k', 'k', 'null'])
    split = f"{R.choice(['string_split', 'split', 'str_split'])}(s, {sep})"
    item = lambda: f'{split}[{at()}]'
    below = f'(select i, k, {split} x from {t})'
    return R.choice([f'select i, {item()} a, {item()} b from {t}', f'select {item()} a, count(*) from {t} group by 1', f'select count({item()}), count(*) from {t} where {item()} is null',
        f'select i, x[{at()}] a, x[{at()}] b from {below}', f'select i, x[1], len(x) from {below}', f"select count(*) from {t} where {item()} = 'b' or {item()} like 'a%'",
        f"select max({item()}), min(coalesce({item()}, '?')) from {t}"])


ok = bad = skipped = 0
out = f'{home}/out.parquet'
for _ in range(N):
    q = query()
    try: want = db.execute(q).fetchall()
    except duckdb.Error:
        skipped += 1
        continue
    p = subprocess.run([BIN, '--no-init', f"copy ({q}) to '{out}'"], capture_output=True, text=True)
    got = db.execute(f"from '{out}'").fetchall() if p.returncode == 0 else p.stderr
    if p.returncode == 0 and sorted(map(repr, got)) == sorted(map(repr, want)): ok += 1
    else:
        bad += 1
        print('BAD', q, '' if p.returncode == 0 else p.stderr)
print(f'seed {SEED}: {ok} ok, {bad} bad, {skipped} skipped')
