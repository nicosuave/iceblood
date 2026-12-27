# new_texts.py BIN SEED N: text columns whose row groups have the same strings, new ones or some of both, as sessions do, many of them empty at times, against DuckDB.
# One query in eight compares texts with a constant and counts their characters, which runs over a whole dictionary at once.
import csv, io, os, random, subprocess, sys, tempfile, duckdb

BIN, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
db = duckdb.connect()
home = tempfile.mkdtemp()
FILES = []
for f in range(4):
    path = os.path.join(home, f't{f}.parquet')
    # The strings that a row can have move on with it: slowly, not at all, by whole row groups, or from halfway on.
    move = ['i // 5', '0', 'i // 20000 * 6000', 'greatest(i - 60000, 0) // 4'][f]
    width = R.choice([500, 3000, 6000])
    text = lambda s, p: f"case when hash(i * 7 + {s}) % 100 < {p} then null when hash(i * 11 + {s}) % 100 < {R.choice([0, 0, 60])} then '' else '{R.choice(['s_', 'é', 'a-long-prefix-of-a-session-'])}' || ({move} + hash(i + {s}) % {width}) end"
    db.execute(f"""copy (select i::bigint i, (hash(i) % 7)::int k, {text(1, 0)} s, {text(2, 10)} t, case when i % 50000 < 25000 then {text(3, 0)} else uuid_from(i) end u
        from range(120000) r(i)) to '{path}' (row_group_size {R.choice([20000, 40000])}, dictionary_size_limit 30000)""".replace('uuid_from(i)', "md5(i::varchar)"))
    FILES.append(f"'{path}'")


def made():
    x = R.choice('sstu')
    return R.choice([x, x, x, f'upper({x})', f'left({x}, 5)', f'right({x}, 3)', f"replace({x}, '1', '')", f"{x} || '!'", f"coalesce({x}, 'none')"])


def test():
    """A comparison with a text that some rows have, or none."""
    x, file = R.choice('sstu'), R.choice(FILES)
    v = R.choice(['', 'none', *(r[0] for r in db.execute(f'select {x} from {file} where {x} is not null and i >= {R.randrange(110000)} order by i limit 2').fetchall())])
    return f"{x} {R.choice(['=', '<>'])} '{v}'"


def query():
    rows = f"{R.choice(FILES)} q{R.choice(['', '', ' where ' + test(), f" where {R.choice('stu')} <> ''", ' where k < 3', f' where i > {R.randrange(120000)}', ' where s > t', chr(32) + 'where s like ' + repr('%' + str(R.randrange(100)))])}"
    a = made()
    kind = R.randrange(8)
    if kind == 7:
        both = f"{test()} {R.choice(['and', 'or'])} {test()}"
        return f"select k, count(*), sum(length({R.choice('stu')})), count(*) filter (where {test()}), max(length(u)) from {R.choice(FILES)} where {R.choice([test(), both])} group by 1"
    if kind == 0: return f'select {a} a, count(*), sum(i) from {rows} group by 1 order by 2 desc, 1 limit 50'
    if kind == 1: return f'select count(distinct {a}), count({made()}), max(length({made()})), min({made()}), max({made()}) from {rows}'
    if kind == 2: return f'select count(*), sum(c), max(c) from (select {a} a, {made()} b, count(*) c from {rows} group by 1, 2) z'
    if kind == 3: return f'select {a} a, i from {rows} order by 1 nulls last, 2 limit {R.choice([5, 3000])}'
    if kind == 4: return f'select count(*), sum(q.i) from {R.choice(FILES)} q join (select distinct {a} a from {rows}) b on q.{R.choice("st")} = b.a'
    if kind == 5: return f"select sum(length({a})), count(*) filter (where {a} like '%7'), count(*) filter (where {made()} = {made()}) from {rows}"
    return f'select k, count(distinct {a}), max({made()}) from {rows} group by 1'


ok = bad = skipped = 0
for _ in range(N):
    q = query()
    try: want = sorted(['' if v is None else str(v) for v in r] for r in db.execute(q).fetchall())
    except duckdb.Error: skipped += 1; continue
    more = R.choice([[], [], ['--workers', '1'], ['--memory', '4']])
    p = subprocess.run([BIN, '--no-init', *more, q], capture_output=True, text=True)
    got = sorted(['' if v == 'NULL' else v for v in r] for r in list(csv.reader(io.StringIO(p.stdout)))[1:] if r)
    if p.returncode or got != want:
        bad += 1
        print('BAD', more, q.replace(home, ''), p.stderr[-300:], len(got), len(want), next(((a, b) for a, b in zip(got, want) if a != b), ''), flush=True)
    else: ok += 1
print(seed, 'ok', ok, 'bad', bad, 'skipped', skipped)
sys.exit(bad > 0 or skipped > N / 2)
