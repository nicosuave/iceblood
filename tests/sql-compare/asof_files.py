"""asof_files.py BIN SEED N: ASOF joins of Parquet files of up to 60,000 rows with filters on their result, against DuckDB. Such filters go below
the join where they may, and the keys of the smaller side filter the scan of the other. No key has a time twice on the right. DuckDB 2.0.1 loses unmatched rows of RIGHT and FULL joins, even
where the left side is empty, so it is asked for those as an inner join and the rows that aren't in it."""
import csv
import io
import random
import subprocess
import sys
import tempfile
import threading

import duckdb

BIN, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
db = duckdb.connect()
folder = tempfile.TemporaryDirectory()
TIMES = ["n", "(n / 4)::double", "(n / 4)::decimal(9, 2)", "date '2020-01-01' + n::int", "timestamp '2020-01-01 10:00:00' + interval (n) minute", "'t' || lpad(n::text, 6, '0')"]


def ask(q):
    """2.0.1 now and then waits for itself in an ASOF join, so it gets ten seconds."""
    stop = threading.Timer(10, db.interrupt)
    stop.start()
    try: return db.execute(q).fetchall()
    finally: stop.cancel()


def table(name, time, keys):
    rows = R.choice([0, 300, 5000, 60000] if name == 'a' else [0, 5000, 60000, 60000])
    # Each row of a key has a time of its own.
    db.execute(f"""copy (select case when i % 97 = 0 then null else i % {keys} end k, 'user ' || (i % {keys}) s, case when i % 89 = 0 then null else {time} end t, i id, i % 13 g, hash(i) % 1000 r
        from (select i, (i // {keys}) * {R.choice([1, 3, 7])} + hash(i % {keys}, {R.randrange(99)}) % 50 n from range({rows}) x(i)) order by {R.choice(['i', 'hash(i)', 'i % 1009, i'])})
        to '{folder.name}/{name}.parquet' (row_group_size {R.choice([2048, 20000])})""")


def query(keys):
    kind = R.choice(['', '', 'left ', 'left ', 'right ', 'full '])
    equal = R.choice(['a.k = b.k', 'a.k = b.k', 'a.s = b.s', 'a.k = b.k and a.s = b.s', 'a.k + 1 = b.k'])
    on = f"{equal} and a.t {R.choice(['>=', '>', '<', '<='])} b.t"
    if kind.strip() in ('', 'left') and R.random() < 0.2: on += R.choice([' and b.g < 5', ' and a.g < 5', ' and a.g + b.g < 12'])
    k = R.randrange(keys)
    filters = [f'a.k = {k}', f'b.k = {k}', f'a.k < {k}', f"a.s = 'user {k}'", f"b.s like '%{k % 10}'", 'a.id < 200', 'a.r < 20', 'b.r < 500', 'b.r is null', 'a.g = b.g', 'a.k + b.k > 5', f'(a.k = {k} or a.r < 10)',
        f'(b.k = {k} or b.r < 10)', 'a.k is null', 'b.k is not null', 'random() >= 0', 'a.r + b.r < 900']
    where = R.sample(filters, R.choice([0, 1, 1, 2, 2, 3]))
    a, b = f"'{folder.name}/a.parquet' a", f"'{folder.name}/b.parquet' b"
    pairs = f'{a} asof {kind}join {b} on {on}'
    same = pairs
    if kind in ('right ', 'full '):
        inner = f'select a, b from {a} asof join {b} on {on}'
        same = f'({inner} union all select null, b from {b} where b.id not in (select b.id from ({inner}))' + (f' union all select a, null from {a} where a.id not in (select a.id from ({inner}))' if kind == 'full ' else '') + ')'
    columns = R.choice(['count(*), count(b.id), sum(a.id), sum(b.id)', 'a.id, b.id, b.s, a.t'])
    rest = ' where ' + ' and '.join(where) if where else ''
    return f'select {columns} from {pairs}{rest}', f'select {columns} from {same}{rest}'


def plain(v):
    if v is None or v == '': return 'NULL'
    try: return repr(round(float(v), 6))
    except (TypeError, ValueError): return str(v)


bad = skipped = some = 0
for i in range(N):
    if i % 10 == 0:
        time, keys = R.choice(TIMES), R.choice([1, 20, 700, 9000])
        for name in 'ab': table(name, time, keys)
    q, same = query(keys)
    try: want = sorted([plain(v) for v in row] for row in ask(same))
    except duckdb.Error:
        skipped += 1
        continue
    r = subprocess.run([BIN, '--no-init', '--mode', 'csv', q], capture_output=True, text=True, timeout=120)
    got = sorted([plain(v) for v in row] for row in list(csv.reader(io.StringIO(r.stdout)))[1:])
    some += want != [] and want[0][0] != '0.0'
    if r.returncode or got != want:
        bad += 1
        print('DIFFERENT', q, r.stderr[:300], got[:3], want[:3], len(got), len(want), flush=True)
print(f'{N} ASOF joins, seed {seed}, {some} with rows, {skipped} skipped, {bad} different')
sys.exit(bad > 0)
