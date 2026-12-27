# joined_texts.py BIN SEED N: texts joined by `||`, concat and concat_ws from texts, numbers, dates and times, as results, group and ORDER BY
# keys with and without LIMIT, below functions and extremes, against DuckDB. Rows are in different orders, so that the bar of a top N moves.
import csv, io, random, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
import duckdb

BIN, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); db = duckdb.connect(); D = tempfile.TemporaryDirectory()
for name, rows in [('big', 90000), ('small', 700)]:
    db.execute(f"""copy (select i id, if(hash(i, {seed}) % 9 = 0, null, (hash(i, 1) % 90000)::int - 500) a, (hash(i, 2) % 7)::tinyint q, if(hash(i, 3) % 50 = 0, null, hash(i, 3)::hugeint::bigint_) b,
        (hash(i, 4) % 100000 / 100 - 200)::decimal(9, 2) p, (hash(i, 5) % 1000 / 1000)::decimal(3, 3) z, (hash(i, 6)::hugeint * 1000)::decimal(30, 4) w, (hash(i, 7) % 1000 / 8)::double - 9 d, (hash(i, 8) % 100 / 4)::real f,
        if(hash(i, 9) % 30 = 0, 'infinity', date '1999-12-20' + (hash(i, 9) % 900)::int) as day, timestamp '2024-01-01' + to_microseconds((hash(i, 10) % 9000000000000)::bigint) ts, hash(i, 11) % 2 = 0 o,
        case hash(i, 12) % 6 when 0 then null when 1 then '' when 2 then 'é' else 'word' || hash(i, 12) % 40 end s, if(hash(i, 13) % 400 = 0, repeat('long', 90), 'u' || hash(i, 13)) t
        from range({rows}) x(i)) to '{D.name}/{name}.parquet' (row_group_size 20000)""".replace('hash(i, 3)::hugeint::bigint_', '(hash(i, 3) >> 2)::bigint - 2305843009213693952'))
COLUMNS = ['id', 'a', 'a', 'q', 'b', 'p', 'z', 'w', 'd', 'f', 'day', 'ts', 'o', 's', 's', 't', "'k'", "'-'", 'upper(s)', 'a + 1', 'p * 2', 'null', '7', "(a::varchar || 'x')", 'ts::date']


def joined():
    parts = [R.choice(COLUMNS) for _ in range(R.choice([1, 2, 2, 3, 3, 4, 6]))]
    match R.randrange(4):
        case 0: return f"concat({', '.join(parts)})"
        case 1: return f"concat_ws({R.choice(QUOTED * 2 + ['s', 'a::varchar', 'q::varchar', 'p::varchar', 'day::varchar'])}, {', '.join(parts)})"
        case _: return '(' + ' || '.join(["''" if R.random() < .3 else R.choice(QUOTED)] + [f'{p} || {R.choice(QUOTED)}' if R.random() < .4 else p for p in parts]) + ')'


QUOTED = ["'-'", "', '", "''", "'|'", "'é'"]


def query():
    t = f"'{D.name}/{R.choice(['big', 'big', 'small'])}.parquet'"; k = joined()
    f = R.choice(['', '', ' where a > 40000', ' where q = 3', f' where {k} > \'5\''])
    down = R.choice(['', ' desc']) + R.choice(['', ' nulls first', ' nulls last'])
    match R.randrange(8):
        case 0: return f"select id, {k} k from {t}{f}{' and' if f else ' where'} id < 3000 order by id"
        case 1: return f"select max({k}), min({k}), count({k}), sum(length({k})) from {t}{f}"
        case 2: return f"select {k} k from {t}{f} order by 1{down} limit {R.choice([1, 10, 300, 3000])}"
        case 3: return f"select {k} k, id from {t}{f} order by 1{down}, 2 limit {R.choice([1, 10, 300])} offset {R.choice([0, 0, 5])}"
        case 4: return f"select q, max({k}), count(distinct {k}) from {t}{f} group by 1 order by 1"
        case 5: return f"select {k} k, count(*) n from {t}{f} group by 1 order by 1{down} limit {R.choice([1, 20, 500])}"
        case 6: return f"select {R.choice(['md5', 'upper', 'length', 'reverse'])}({k}) k, id from {t}{f} order by 1{down}, 2 limit 20"
        case _: return f"select count(*), sum(id) from (select id, {k} k from {t}{f} order by k{down}, id limit {R.choice([10, 1000])}) where k is not null and length(k) > {R.choice([0, 3])}"


def run(q):
    p = subprocess.run([BIN, '--no-init', '--mode', 'csv', q], capture_output=True, text=True)
    # An empty text alone in its row is an empty line.
    return None if p.returncode else [r or [""] for r in list(csv.reader(io.StringIO(p.stdout)))[1:]], p.stderr


queries = [query() for _ in range(N)]; bad = refused = 0
with ThreadPoolExecutor(4) as pool:
    for q, (got, why) in zip(queries, pool.map(run, queries)):
        try: want = [['NULL' if v is None else str(v) for v in r] for r in db.execute(q).fetchall()]
        except duckdb.Error: want = None
        if want is None and got is None: refused += 1
        elif want is None or got is None: bad += 1; print('REFUSED BY', 'DuckDB' if want is None else 'iceblood', q, why[-200:])
        elif got != want: bad += 1; print('DIFFERS', q, *[(x, y) for x, y in zip(got, want) if x != y][:2], len(got), len(want))
print(f'{N} queries, {bad} differ, {refused} that both refuse')
sys.exit(bad > 0)
