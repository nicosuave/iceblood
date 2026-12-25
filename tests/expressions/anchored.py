"""Compares regexp_replace, regexp_extract and regexp_matches with DuckDB for random patterns, most of which start at the text's
start and are matched without an automaton (pkg/regex/direct.blood): python3 tests/expressions/anchored.py BINARY SEED N"""
import csv, io, os, random, subprocess, sys, tempfile
import duckdb

BIN, SEED, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
rnd = random.Random(SEED)
PARTS = ['https?://', r'(?:www\.)?', '([^/]+)', '/', '.*', '(.*)', '$', '[^/]*', '(www|m)', r'\.', '[a-z]+', '([a-z0-9-]*)', '(:[0-9]{2,4})?', r'(\?.*)?', '[^?]*', '(?:a|b|é)', '([é-ü]+)?', '.+?', r'\d{2}', '(x)?', r'\w+', r'\s*', '(?i:HTTP)', '((a)|b)+', '(a|xb?)*?', '(www|/)', 'a.*1', 'x+']
PIECES = ['http://', 'https://', 'www.', 'm.', 'example.com', 'é.ru', '/', '/a/b', '?q=1', ':80', '\n', 'x', 'ab', 'ü', 'HTTP', '', '12', ' ', '日本', 'x' * 40, 'a' * 20 + 'é' + 'b' * 20]
con = duckdb.connect()
place = os.path.join(tempfile.mkdtemp(), 't.parquet')
texts = sorted({''.join(rnd.choice(PIECES) for _ in range(rnd.randint(0, 7))) for _ in range(3000)})
con.execute('create table t(i int, s varchar)')
con.executemany('insert into t values (?, ?)', list(enumerate(texts)))
con.execute(f"copy t to '{place}' (format parquet)")
wrong = refused = matched = 0
for _ in range(N):
    p = rnd.choice(['^', '^', '']) + ''.join(rnd.choice(PARTS) for _ in range(rnd.randint(1, 6)))
    p += rnd.choice(['', '', '.*$', '.*$', '.*', '(?s).*', '(?s).*$'])
    p = p.replace("'", "''")
    q = f"select i, regexp_replace(s, '{p}', '<\\0>'), regexp_matches(s, '{p}'), COLUMNS from '{place}' order by i"
    groups = p.count('(') - p.count('(?')
    q = q.replace('COLUMNS', ', '.join(f"regexp_extract(s, '{p}', {g})" for g in range(min(groups, 4) + 1)))
    r = subprocess.run([BIN, '--no-init', q], capture_output=True, text=True)
    try: want = [[str(x).lower() if isinstance(x, bool) else str(x) for x in row] for row in con.execute(q).fetchall()]
    except duckdb.Error: want = None
    got = list(csv.reader(io.StringIO(r.stdout, newline='')))[1:] if r.returncode == 0 else None
    if want is None and got is None:
        refused += 1
        continue
    if want: matched += sum(x[2] == 'true' for x in want)
    if got != want:
        wrong += 1
        print('WRONG', p, r.stderr[:200], next(((a, b) for a, b in zip(got or [], want or []) if a != b), ''))
print(f'seed {SEED}: {N} patterns, {matched} matches, {wrong} wrong, {refused} refused by both')
sys.exit(wrong > 0)
