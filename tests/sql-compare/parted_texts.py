# parted_texts.py BIN SEED N: texts put together from integers, dates and one text (`a || '-' || b`) as group keys, under count(DISTINCT), in
# PARTITION BY, as join keys and compared with constants, against DuckDB. Values repeat, are negative or null, and texts hold the separators.
import csv, io, random, re, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
import duckdb

BIN, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); db = duckdb.connect(); D = tempfile.TemporaryDirectory()
for name, rows, few in [('big', 60000, 90), ('small', 3000, 12), ('empty', 0, 5)]:
    db.execute(f"""copy (select i id, if(hash(i, {seed}) % 9 = 0, null, (hash(i, 1) % {few})::int - 5) a, if(hash(i, 2) % 7 = 0, null, (hash(i, 3) % 13)::bigint - 4) b,
        date '0001-01-01' - 3 + (hash(i, 4) % 9)::int * (hash(i, 5) % 2)::int * 100000 d, timestamp '2024-01-01' + to_hours((hash(i, 6) % 90)::int) ts,
        case hash(i, 7) % 8 when 0 then null when 1 then '' when 2 then '-' when 3 then '5' when 4 then '1-2' when 5 then '_-3' else 't' || hash(i, 8) % 5 end s,
        (hash(i, 9) % 1000 / 10)::decimal(9, 1) p, (hash(i, 10) % 50)::smallint q, hash(i, 11) % 3 = 0 o from range({rows}) t(i)) to '{D.name}/{name}.parquet' (row_group_size 20000)""")
WORDS = ["'-'", "'_'", "'/'", "' '", "'x'", "'5'", "'-0'", "''", "'a-'", "'é'"]


def text():
    parts = []
    for i in range(R.choice([1, 2, 2, 2, 3, 4])):
        if i or R.random() < .3: parts.append(R.choice(WORDS))
        parts.append(R.choice(['a', 'a', 'b', 'b', 'q', 's', 'd', 'ts::date', '(a % 7)', 'o', 'a::varchar', 'p']))
    if R.random() < .2: parts.append(R.choice(WORDS))
    if len(parts) == 1: return parts[0] + '::varchar'
    # `||` needs a text on one side.
    return "('' || " + ' || '.join(parts) + ')' if not any(x[0] == "'" or x == 's' for x in parts[:2]) else '(' + ' || '.join(parts) + ')'


def said(k):
    v = db.execute(f"select {k} from '{D.name}/small.parquet' using sample 1 rows (reservoir, {R.randrange(999)})").fetchone()[0]
    return "'" + R.choice([v or '5-7', v or '-', '05-7', '1--2', '5_', '-3-0', '3']).replace("'", "''") + "'"


def query():
    t = f"'{D.name}/{R.choice(['big', 'big', 'small', 'small', 'empty'])}.parquet'"; small = f"'{D.name}/small.parquet'"
    k = text(); other = R.choice(['o', 'q', 's', 'a', text()])
    aggs = ', '.join(R.sample(['count(*)', 'sum(p)', 'min(ts)', 'max(s)', 'avg(q)', 'avg(p)', 'count(b)', 'sum(b) filter (where o)', 'median(q)', 'count(distinct b)'], R.randrange(1, 4)))
    f = R.choice(['', '', '', ' where q < 30', ' where a is not null', f' where {k} is not null'])
    match R.randrange(11):
        case 0: return f"select {k} k, {aggs} from {t}{f} group by 1"
        case 1: return f"select {k} k, {other} z, {aggs} from {t}{f} group by all"
        case 2: return f"select {other} z, count(distinct {k}){R.choice(['', '', ' filter (where o)', ' filter (where q > 9 or null)'])}, {aggs} from {t}{f} group by 1"
        case 3: return f"select count(distinct {k}), {aggs} from {t}{f}"
        case 4: return f"select count(*), count(k), min(k), max(k) from (select distinct {k} k, {other} z from {t}{f})"
        case 5: return f"select k, {aggs} from (select *, {k} k from {t}{f}) group by k having {R.choice(['count(*) > 3', 'k > ' + said(k), 'k = ' + said(k), 'k is null'])}"
        case 6: return f"select id, k, row_number() over (partition by k order by id), sum(q) over (partition by {R.choice(['k', 'k, q'])}) from (select *, {k} k from {small}{f})"
        case 7: return f"select count(*), sum(x.q), min(y.id) from (select *, {k} k from {t}{f}) x {R.choice(['', 'left ', 'semi ', 'anti ', 'full '])}join (select *, {R.choice([k, k, text()])} k from {small} where id < 40) y on x.k = y.k".replace('min(y.id)', 'count(x.b)')
        case 8: return f"select count(*), sum(q) from {t} where {k} {R.choice(['=', '=', '=', '<>', 'is not distinct from'])} {said(k)}{R.choice(['', ' and o', ' or b = 3'])}"
        case 9: return f"select {k} k, {aggs} from {t}{f} group by 1 order by 1 nulls first limit {R.choice([1, 5, 40])}"
        case _: return f"select {k} k, count(*) n from {t}{f} group by 1 order by 2 desc, 1 limit {R.choice([1, 5, 40])}"


def plain(v):
    if v is None or v == 'NULL': return 'NULL'
    v = str(v).lower() if isinstance(v, bool) else str(v)
    return re.sub(r'^-?\d+\.\d+(e[-+]?\d+)?$', lambda m: '%.9g' % float(m[0]), v)


def run(q):
    p = subprocess.run([BIN, '--no-init', '--mode', 'csv', q], capture_output=True, text=True)
    return None if p.returncode else sorted(tuple(plain(v) for v in r) for r in list(csv.reader(io.StringIO(p.stdout)))[1:]), p.stderr


todo = []
while len(todo) < N:
    q = query()
    try: todo.append((q, sorted(tuple(plain(v) for v in r) for r in db.execute(q).fetchall())))
    except duckdb.Error as x: todo.append((q, None))
bad = failed = 0
with ThreadPoolExecutor(4) as pool:
    for (q, want), (got, why) in zip(todo, pool.map(lambda x: run(x[0]), todo)):
        failed += want is None
        if got != want: bad += 1; print('DIFFERS', q, why[:200], [r for r in want or [] if r not in (got or [])][:2], [r for r in got or [] if r not in (want or [])][:2])
print(f'{N} queries, {bad} different, {failed} that both refuse')
