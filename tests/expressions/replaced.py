"""Compares regexp_replace with a constant pattern and replacement, which runs for a whole batch at once (Worker.replace_rows
in pkg/exec/made_texts.blood), with DuckDB: python3 tests/expressions/replaced.py BINARY SEED N
The texts come from pages with and without a dictionary, some null, some longer than 64 KB, and the results are printed,
grouped, filtered, compared and passed to other functions."""
import csv, io, json, os, random, re, subprocess, sys, tempfile
import duckdb

BIN, SEED, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
rnd = random.Random(SEED)
PATTERNS = [r'^https?://(?:www\.)?([^/]+)/.*$', r'^(https?)://([^/]+)', '([a-z]+)', r'(\d)(\d)?', '^(.*)$', '', '^$', '(é|ü)', r'([^?]*)\?(.*)', '(a)|(b)', r'\s+', '(?s)^(.*)x(.*)$', '日', '^()', '(.)(.)$']
INTO = [r'\1', r'\1', r'\0', r'\2', '', r'\\', r'\\1', r'<\1>', r'\2-\1', 'é', r'\3', '\\', r'\x']
PIECES = ['http://', 'https://', 'www.', 'example.com', 'é.ru', '/', '/a/b', '?q=1', '\n', 'x', 'ab', 'ü', '', '12', ' ', '日本', 'HTTP']
con = duckdb.connect()
place = tempfile.mkdtemp()
some = [''.join(rnd.choice(PIECES) for _ in range(rnd.randint(0, 7))) for _ in range(400)]
rows = []
for i in range(30000):
    s = rnd.choice(some) if rnd.random() < .5 else ''.join(rnd.choice(PIECES) for _ in range(rnd.randint(0, 7))) + str(rnd.randint(0, 20000))
    if rnd.random() < .001: s += 'ab/' * rnd.choice([20000, 30000])
    rows.append((i, None if rnd.random() < .05 else s, None if rnd.random() < .1 else rnd.choice(some), i % 7))
with open(os.path.join(place, 't.json'), 'w') as f:
    for r in rows: f.write(json.dumps(dict(zip('isdk', r))) + '\n')
con.execute(f"create table t as select * from read_json('{place}/t.json', format='newline_delimited', columns={{'i': 'int', 's': 'varchar', 'd': 'varchar', 'k': 'int'}})")
con.execute(f"copy t to '{place}/t.parquet' (format parquet, row_group_size 10000)")
wrong = refused = 0

def call():
    pattern, into = rnd.choice(PATTERNS), rnd.choice(INTO)
    # Few of the queries are wrong.
    while rnd.random() < .97 and (into in ('\\', r'\x') or max([int(c) for c in into if c.isdigit()] + [0]) > re.compile(pattern).groups): into = rnd.choice(INTO)
    flags = rnd.choice(['', '', '', ", 'g'", ", 'i'", ", 'gi'", ", 's'", ", 'l'"])
    return f"regexp_replace({rnd.choice(['s', 's', 'd', 'lower(s)', 's || d'])}, '{pattern}', '{into}'{flags})"

for _ in range(N):
    a, b, m = call(), call(), rnd.randint(2, 9)
    q = rnd.choice([
        f"select i, md5({a}) x, length({b}) y from T where i % {m} = 0 order by i",
        f"select md5(x) h, count(*) n, min(i) i, md5(min(s)) f, avg(length(s))::decimal(18,3) l from (select {a} x, * from T) group by x order by h nulls first, n",
        f"select k, md5(max({a})) x, md5(min({b})) y, count(distinct {a}) z from T group by k order by k",
        f"select count(*) n, sum(i) s from T where {a} = {b} or {a} like '%a%'",
        f"select i, case when k < 3 then md5({a}) when k = 4 then md5(upper({b})) end x from T where i % {m} = 1 order by i",
        f"select count(*) n, sum(length({a})) l from T where length({b}) > {m} and s <> ''",
        f"select md5(regexp_replace({a}, '(a)', '\\1\\1', 'g')) x, i from T where i % {m} = 0 order by i",
    ]).replace('T', f"'{place}/t.parquet'")
    r = subprocess.run([BIN, '--no-init', '--workers', rnd.choice(['1', '4']), q], capture_output=True, text=True)
    try: want = [['' if x is None else str(x) for x in row] for row in con.execute(q).fetchall()]
    except duckdb.Error: want = None
    got = [[x.replace('NULL', '') for x in row] for row in csv.reader(io.StringIO(r.stdout, newline=''))][1:] if r.returncode == 0 else None
    if want is None and got is None: refused += 1
    elif got != want:
        wrong += 1
        print('WRONG', q, r.stderr[:200], next(((x, y) for x, y in zip(got or [], want or []) if x != y), (len(got or []), len(want or []))))
print(f'seed {SEED}: {N} queries, {wrong} wrong, {refused} refused by both')
sys.exit(wrong > 0)
