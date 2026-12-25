"""`regexp_replace` and MIN and MAX over texts that often repeat one of the rows before them, or its host, against DuckDB. The texts share
prefixes of many lengths, and some are long, empty, null, end in a newline or go past ASCII. Makes its own file:
python3 tests/sql-compare/twin_texts.py BIN SEED N"""
import csv, io, os, random, subprocess, sys, tempfile
import duckdb, pyarrow, pyarrow.parquet

BIN, SEED, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
rnd = random.Random(SEED)
HOSTS = [rnd.choice(['', 'www.', 'a.', 'm.shop.']) + ''.join(rnd.choices('abcdeü日', weights=[9, 9, 9, 9, 9, 1, 1], k=rnd.choice([1, 3, 7, 8, 9, 15, 16, 17, 31, 32, 33, 60]))) + '.org' for _ in range(rnd.choice([5, 60, 4000]))]

def text(host):
    if rnd.random() < .03: return rnd.choice(['', 'x', 'about:blank', 'http://', 'http:///a', 'https://' + host, None])
    path = ''.join(rnd.choices(['a', 'b', '/', '%20', 'é', '日', '0'], weights=[9, 9, 2, 2, 1, 1, 9], k=rnd.choice([0, 1, 2, 20, 40, 80])))
    if rnd.random() < .002: path += 'z' * rnd.choice([65500, 65536, 70000])
    if rnd.random() < .01: path += rnd.choice(['\n', '\nmore', ' '])
    return rnd.choice(['http://', 'http://', 'https://', 'ftp://']) + host + '/' + path

rows, host = [], HOSTS[0]
for i in range(30000):
    p = rnd.random()
    if p < .5 and i > 3: rows.append(rows[-rnd.choice([1, 1, 2, 2, 3])]); continue
    if p > .7: host = rnd.choice(HOSTS)
    rows.append(text(host))
place = os.path.join(tempfile.mkdtemp(), 't.parquet')
pyarrow.parquet.write_table(pyarrow.table({'i': range(len(rows)), 'g': [rnd.randrange(300) for _ in rows], 't': rows}), place, row_group_size=rnd.choice([7000, 30000]),
    use_dictionary=rnd.choice([True, False, False]), dictionary_pagesize_limit=rnd.choice([2000, 100000]), data_page_size=rnd.choice([5000, 1 << 20]), compression='zstd')
con = duckdb.connect()

PATTERNS = [r'^https?://(?:www\.)?([^/]+)/.*$', r'^https?://(?:www\.)?([^/]+)/.*$', r'^([a-z]+)://.*$', r'^http://([^/]*)/(.*)$', r'^(.{9}).*$', r'/([^/]*)$', r'[0-9]+', r'(a+)(b*)', r'^https?://[^/]+/(.*)$', r'^(?:http|ftp)://([a-z.]+)/.*$']

def made():
    return f"regexp_replace(t, '{rnd.choice(PATTERNS)}', '{rnd.choice([chr(92) + '1', chr(92) + '1', chr(92) + '0', '', 'x' + chr(92) + '1'])}'{rnd.choice(['', '', '', ', ' + chr(39) + 'g' + chr(39)])})"

wrong, refused = 0, 0
for _ in range(N):
    k = made()
    if f'{chr(92)}1' in k and '(' not in k.split("'")[1].replace('(?:', ''): k = k.replace(f'{chr(92)}1', f'{chr(92)}0')
    where = rnd.choice(["t <> ''", "t <> ''", 'true', f'g < {rnd.randint(1, 300)}', "t like '%a%'", 'i % 3 > 0'])
    q = rnd.choice([
        f"select {k} k, avg(strlen(t)) l, count(*) c, min(t) from t where {where} group by k having count(*) > {rnd.choice([0, 1, 50])} order by l desc, k nulls last limit 200",
        f"select {k} k, min(t), max(t), count(distinct t) from t where {where} group by k order by k nulls last limit 500",
        f"select g, min({k}), max({k}), min(t), max(t) from t where {where} group by g order by g",
        f"select count(*), min({k}), max({k}), count({k}), sum(strlen({k})), min(t), max(t) from t where {where}",
        f"select i, {k}, strlen({k}) from t where {where} order by i limit 5000",
        f"select count(*), sum(i) from t where {k} = '{rnd.choice(HOSTS)}' and {where}",
        f"select {k} k, {made()} l, count(*), max(t) from t where {where} group by k, l order by count(*) desc, k nulls last, l nulls last limit 100",
    ]).replace('from t ', f"from '{place}' ")
    try: want = con.execute(q).fetchall()
    except duckdb.Error:
        refused += 1
        continue
    want = [['NULL' if v is None else str(v) for v in r] for r in want]
    p = subprocess.run([BIN, '--no-init', *rnd.choice([[], ['--workers', '1']]), q], capture_output=True, text=True)
    csv.field_size_limit(1 << 30)
    got = list(csv.reader(io.StringIO(p.stdout, newline='')))[1:] if p.returncode == 0 else p.stderr[:300]
    if isinstance(got, str) or [[v or '' for v in r] for r in got] != want:
        wrong += 1
        bad = got if isinstance(got, str) else [(a, b) for a, b in zip(got, want) if a != b][:2]
        print('WRONG', q, '\n  ', str(bad)[:600], len(got), len(want))
print(f'seed {SEED}: {N} queries, {wrong} wrong, {refused} refused by DuckDB')
sys.exit(wrong > 0)
