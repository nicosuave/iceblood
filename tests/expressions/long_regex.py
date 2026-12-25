"""long_regex.py BIN SEED N: regular expressions with anchors, alternations, classes, trailing .* and flags over texts of 0 to 3,000 bytes with line breaks,
letters of several bytes and near misses, iceblood against DuckDB: matches, captures, replacements and lists of all matches."""
import csv, io, os, random, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
import duckdb

BIN, SEED, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(SEED); C = R.choice; csv.field_size_limit(10**9)
WORDS = ['foo', 'bar', 'baz', 'err', 'ERR', 'Error', 'x', 'E', 'Y', 'Z', 'fo', 'ba', 'é', 'É', '日本', '\n', '\r\n', ' ', ' ', '_', '12', '7', 'https://', 'a.b', '\t', 'ß', 'K', 'ſ', '-', 'aaaa', '😀']


def text():
    n = C([0, 1, 2, 3, 6, 6, 12, 30, 200, 800]); few = R.sample(WORDS, R.randint(1, 8)); t = ''.join(R.choices(few, k=n))
    if n > 100 and R.random() < .5: t = C(['x', '', 'foo']) + C(['a', ' ', 'é', '-']) * R.randint(10, 2000) + C(['Y', 'Z', 'E', '', '\n', 'bar']) + C(['', t[:50]])
    return t


def atom():
    w = C(WORDS).replace('.', '\\.')
    return C([w, w, w, '.', '\\d', '\\w', '\\s', '[a-z]', '[^x]', '[YZ]', '[^\\n]', '(foo|bar)', '(?:err|ba|b)', '(a|é)', '\\b', '[A-Zé]', '(.)', '\\W', '\\p{L}', '[^a-zé]'])


def regex():
    p = ''.join(atom() + C(['', '', '', '*', '+', '?', '{1,3}', '*?', '+?']) for _ in range(R.randint(1, 4))).replace('\\b*', '\\b').replace('\\b+', '\\b').replace('\\b?', '\\b').replace('\\b{1,3}', '\\b')
    if R.random() < .25: p += '|' + atom() + atom()
    p = C(['', '', '^', '^', '\\A', '^x.*', '^(foo|bar|baz)', '^foo|^bar|']) + p + C(['', '', '', '.*', '.*', '.*$', '$', '[^z]*', '(.*)', '\\z'])
    return C(['', '', '', '(?i)', '(?s)', '(?m)', '(?is)', '(?ms)']) + p


def q(s): return "'" + s.replace("'", "''") + "'"


db = duckdb.connect(); D = tempfile.TemporaryDirectory(prefix='long-regex-')
db.execute('create table t (id int, s varchar)'); db.executemany('insert into t values (?, ?)', [(i, text() if i % 23 else None) for i in range(400)])
db.execute(f"copy t to '{D.name}/t.parquet' ({C(['', 'dictionary_size_limit 1, '])}row_group_size 200)")


def ask(p):
    p1, flags, to = q(p), C(['', "'g'", "'i'", "'gi'", "'s'", "'m'"]), q(C(['', '<\\0>', '\\1', '-', 'é\\1\\0']))
    g = p.count('(') - p.count('(?')
    calls = [f'regexp_matches(s, {p1})', f'regexp_full_match(s, {p1})', f'md5(regexp_extract(s, {p1}, {min(g, 1)}))', f'md5(regexp_replace(s, {p1}, {to if g else q("<>")}{", " + flags if flags else ""}))',
             f'md5(regexp_extract_all(s, {p1})::varchar)', f"s ~ {p1}", f"not regexp_matches(s, {p1}, 'i')"]
    sql = 'select id, ' + ', '.join(f'({c})::varchar' for c in calls) + ' from t' + C(['', f' where regexp_matches(s, {p1})', f' where not regexp_matches(s, {p1})']) + ' order by id'
    con = db.cursor()
    try: want = [['NULL' if v is None else str(v) for v in r] for r in con.execute(sql).fetchall()]
    except duckdb.Error as e: want = str(e)[:150]
    r = subprocess.run([BIN, '--no-init', sql.replace('from t', f"from '{D.name}/t.parquet'")], capture_output=True, text=True, timeout=100)
    got = r.stderr[-200:] if r.returncode else list(csv.reader(io.StringIO(r.stdout, newline='')))[1:]
    if isinstance(want, str): return 'both' if isinstance(got, str) else f'only DuckDB refuses: {want}'
    if got == want: return ''
    if isinstance(got, str): return 'only iceblood refuses: ' + got
    for a, b in zip(got, want):
        if a != b: return f'id {a[0]} {b[0]}: ' + str([(c, x, y) for c, x, y in zip(['id'] + calls, a, b) if x != y][:2]) + ' of ' + repr(db.cursor().execute(f'select s from t where id = {b[0]}').fetchone()[0])[:300]
    return f'{len(got)} rows for {len(want)}'


bad = both = 0; print('rows that match, of 400, for 30 of the expressions:', [db.execute('select count(*) from t where regexp_matches(s, ?)', [regex()]).fetchone()[0] for _ in range(30)])
with ThreadPoolExecutor(3) as pool:
    ps = [regex() for _ in range(N)]
    for p, r in zip(ps, pool.map(ask, ps)):
        if r == 'both': both += 1
        elif r: bad += 1; print('BAD', repr(p), r, flush=True)
print(f'{SEED}: {N} expressions, {both} refused by both, {bad} bad'); sys.exit(bad > 0)
