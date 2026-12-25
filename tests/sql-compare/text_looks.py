"""Random conditions over several text columns against DuckDB: most of them drop nearly all rows by one column, so that the pages of
the others are read late or not at all. Also equality, prefixes and ranges with texts of the table, `length`, `strlen`, `=` and `<>` of texts without a dictionary, in ASCII and beyond, with nulls:
python3 tests/sql-compare/text_looks.py BIN SEED N"""
import csv, io, os, random, subprocess, sys, tempfile
import duckdb

BIN, SEED, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
rnd = random.Random(SEED)
place = os.path.join(tempfile.mkdtemp(), 't.parquet')
con = duckdb.connect()
con.execute(f"select setseed({(SEED % 100) / 100})")
con.execute(f"""copy (select i, i % 7 g,
  case when random() < .1 then '' when random() < .05 then null when i % 20000 < 9000 and random() < .02 then 'über ' || md5(i::varchar) || 'ß日' else 'http://' || md5(i::varchar) || '/' || repeat('x', (random() * 40)::int) end a,
  case when random() < .0005 then 'needle ' || i when random() < .3 then '' else 'title ' || md5((i * 3)::varchar) || case when random() < .001 then 'é' else '' end end b,
  case when random() < .8 then '' else 'word ' || (random() * 50)::int end c,
  case when random() < .5 then md5((i // 3)::varchar) end d
  from range(120000) t(i)) to '{place}' (format parquet, compression snappy, dictionary_size_limit 2000, row_group_size {rnd.choice([30000, 120000])}, parquet_version {rnd.choice(['v1', 'v2'])})""")
some = {x: [v for v, in con.execute(f"select {x} from '{place}' where {x} <> '' using sample 200 rows (reservoir, {SEED})").fetchall()] for x in 'abcd'}

def ours(q, *more):
    p = subprocess.run([BIN, '--no-init', *more, q], capture_output=True, text=True)
    return list(csv.reader(io.StringIO(p.stdout)))[1:] if p.returncode == 0 else p.stderr[:300]

def known(x):
    text = lambda: rnd.choice(some[x]).replace("'", "''")
    part = lambda: text()[:rnd.choice([1, 5, 8, 9, 12])]
    lo, hi = sorted([part(), text()])
    return rnd.choice([f"{x} = '{text()}'", f"{x} in ('{text()}', '{text()}', '{part()}')", f"{x} in ({', '.join(chr(39) + text() + chr(39) for _ in range(12))})", f"{x} like '{part()}%'", f"starts_with({x}, '{part()}')",
        f"{x} between '{lo}' and '{hi}'", f"({x} < '{lo}' or {x} >= '{hi}')", f"({x} = '{text()}' or {x} is null)", f"({x} like '{part()}%' or {x} = '')", f"{x} >= '{part()}'"])

def cond():
    x = rnd.choice('abcd')
    if rnd.random() < .4: return known(x)
    rare = f"b like '%{rnd.choice(['needle', 'needle 1', 'le 77', 'é', 'abc', 'title%99'])}%'"
    return rnd.choice([rare, rare, rare, f"{x} <> ''", f"{x} = ''", f"{x} not like '%{rnd.choice(['a1', 'x', 'needle', 'ß', '日'])}%'", f"{x} is not null", f"{x} is null", f"{x} in ('', 'word 7', 'word 8')", f"{x} between 'word 2' and 'word 4'", f"{x} > ''", f"{x} < 'word 2'",
        f"length({x}) > {rnd.choice([0, 6, 40, 60])}", f"{x} <> 'word 3'", f"{x} = 'word 3'", f"a like 'ü%'", f"{x} >= 'http://f'", f"i % 3 = 1", f"i > {rnd.randint(0, 120000)}", "a <> b", f"({x} = '' or g = 3)", f"{x} not in ('word 1', '')", f"lower({x}) <> 'word 5'"])

wrong = 0
for _ in range(N):
    where = ' and '.join(cond() for _ in range(rnd.randint(1, 4)))
    x, y = rnd.choice('abcd'), rnd.choice('abcd')
    q = rnd.choice([
        f"select g, count(*), min({x}), max({y}), sum(length({x})) from t where {where} group by g order by g",
        f"select count(*), count({x}), sum(length({x})), avg(length({y})), sum(strlen({y})) from t where {where}",
        f"select i, {x}, length({y}) from t where {where} order by i limit 20",
        f"select {x}, count(*) n, count(distinct i) from t where {where} group by {x} order by n desc, {x} nulls last limit 5",
        f"select {x}, 1 one from t where {where} order by {x} {rnd.choice(['', 'desc'])} nulls {rnd.choice(['first', 'last'])} limit {rnd.choice([1, 10, 3000])}",
        f"select {x}, i from t where {where} order by i % 1000, {x} nulls last, i limit 10",
        f"select count({x}), count({y}), count(distinct g) from t where {where}",
        f"select g, count({x}), count({y}) from t where i % 5 < 3 group by g order by g",
        f"select sum(length({x})), count(*) filter ({x} = ''), count(*) filter ({y} <> '') from t where {where}",
        f"select g, sum(strlen({x})), max(strlen({x})), count(*) filter ({x} <> '') from t where {where} group by g order by g",
        f"select avg(strlen({x})), min(strlen({x})), max({rnd.choice(['length', 'strlen', 'upper'])}({y})) from t where {where}",
    ]).replace('from t', f"from '{place}'")
    want = [['NULL' if v is None else str(v) for v in r] for r in con.execute(q).fetchall()]
    for more in ([], ['--without', 'screen']):
        got = ours(q, *more)
        if isinstance(got, str) or [[v or '' for v in r] for r in got] != want:
            wrong += 1
            print('WRONG', more, q, '\n  ours', str(got)[:400], '\n  duck', str(want)[:400])
print(f'seed {SEED}: {N} queries, {wrong} wrong')
sys.exit(wrong > 0)
