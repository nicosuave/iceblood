# text_search.py BINARY SEED N: random conditions on text, iceblood against DuckDB: regexes, LIKE and ILIKE over a column, its lower case
# and coalesce of it. The literals of a pattern are searched for in the raw column first (pkg/regex/needles.blood, pkg/exec/raw_text.blood),
# so the texts have near misses, letters outside of ASCII that fold into it, literals at every place, and nulls.
import random, subprocess, sys, os, tempfile, duckdb, csv, io
from concurrent.futures import ThreadPoolExecutor
B, SEED, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(SEED)
WORDS = ['refused', 'Refused', 'reset', 'RESET', 'time out', 'timeout', 'Time Out', 'login', 'failed', 'Fail', 'host-4', 'Host-41', '123', ' ms', 'warn', 'kiss', '\u212aiss', 're\u017fet', 'fa\u0130led', 'É', 'é', '日本', 'x', '_', '%', ' ', '\n', 'a', 'ab', 'K', 's']
NEAR = ['refuse', 'rese', 'imeout', 'ogin', 'faile', 'ost-4', 'war', 'iss', '\u00e9\u00e9']
def text():
    if R.random() < .06: return None
    s = ''.join(R.choice(WORDS + NEAR) if R.random() < .5 else ''.join(R.choice('abcdefkmrst -.') for _ in range(R.randrange(1, 30))) for _ in range(R.choice([0, 1, 1, 2, 3, 5, 9])))
    return s
some = [text() for _ in range(30)]
rows = [(i, text(), R.choice(some)) for i in range(5000)]
import pyarrow as pa, pyarrow.parquet as pq
FILE = os.path.join(tempfile.mkdtemp(prefix='iceblood-search-'), 't.parquet')
pq.write_table(pa.table({n: [r[k] for r in rows] for k, n in enumerate(['id', 's', 'few'])}), FILE, row_group_size=2000, use_dictionary=['few'])
def word(): return R.choice(['refused', 'reset', 'time ?out', 'timeout', 'login', 'fail(ed)?', 'host-4[0-9]', '[0-9]+ ms', 'warn', 'kiss', 'set', 'é', 'É', 'Refused', 'K', 'ss', '日本', 'fail', 'ab', '[rR]eset', '(re){1,2}', 'x+', 'time\\s+out', 'e[ds]', ' '])
def pattern():
    p = R.choice([word, word, lambda: word() + '|' + word(), lambda: f'({word()}|{word()}|{word()})', lambda: word() + '.*' + word(), lambda: word() + word(), lambda: '\\b' + word() + '\\b', lambda: f'({word()})?{word()}', lambda: f'[a-f]{word()}', lambda: '|'.join(word() for _ in range(9))])()
    r = R.random()
    return '^' + p if r < .08 else p + '$' if r < .25 else f'^({p})$' if r < .28 else '(?i)' + p if r < .33 else p
def quoted(s): return "'" + s.replace("'", "''") + "'"
def column():
    x = R.choice(['s', 's', 'few'])
    for _ in range(R.choice([0, 1, 1, 2, 2, 3])): x = R.choice([f'lower({x})', f'lower({x})', f"coalesce({x},{quoted(R.choice(['', 'Refused', 'Refused', 'reset x', 'kiss', 'Kiss', 'É', 'FAILED ms']))})", f'upper({x})' if R.random() < .3 else f'lower({x})'])
    return x
def condition():
    x = column()
    r = R.random()
    if r < .7: return f"regexp_matches({x}, {quoted(pattern())}{R.choice(['', '', chr(44) + quoted('i'), chr(44) + quoted('s'), chr(44) + quoted('l')])})"
    if r < .75: return f'regexp_full_match({x}, {quoted(pattern())})'
    like = R.choice(['like', 'ilike', 'ilike', 'not ilike'])
    w = R.choice(['refused', 'Reset', 'kiss', 'FAILED', 'é', 'time_out', 'log%fail', 'K', 's', 'fail', ' ms'])
    return f'{x} {like} {quoted(R.choice(["%" + w + "%"] * 4 + [w + "%", "%" + w, w]))}'
def query():
    cs = [condition() for _ in range(R.randrange(1, 7))]
    if R.random() < .3: return f'select count(*) c, min(id) a, max(id) b, sum(id) s from T where {R.choice([" and ", " or "]).join(cs[:3])}'
    if R.random() < .2: return "select id, regexp_extract(s, " + quoted(pattern()) + R.choice(['', ", 0, 'i'"]) + ") x, regexp_replace(s, " + quoted(pattern()) + ", '<>', 'g') y from T order by id"
    return 'select id, ' + ', '.join(f'({c})::int x{i}' for i, c in enumerate(cs)) + ' from T order by id'
con = duckdb.connect(config={'threads': 1})
con.execute(f"create view T as from '{FILE}'")
def ours(q):
    p = subprocess.run([B, '--no-init', '--workers', '2', q.replace('from T', f"from '{FILE}'")], capture_output=True, timeout=60)
    return 'ERR ' + p.stderr.decode()[:300] if p.returncode or not p.stdout else list(csv.reader(io.StringIO(p.stdout.decode(), newline='')))[1:]
def duck(q):
    try: return [['NULL' if v is None else str(v) for v in r] for r in con.execute(q).fetchall()]
    except Exception as e: return 'ERR ' + str(e)[:300]
queries, bad, failed = [query() for _ in range(N)], 0, 0
with ThreadPoolExecutor(2) as pool:
    for q, o in zip(queries, pool.map(ours, queries)):
        d = duck(q)
        if isinstance(o, str) and isinstance(d, str): failed += 1; continue
        if o == d: continue
        bad += 1
        if bad > 6: continue
        i = None if isinstance(o, str) or isinstance(d, str) else next((i for i in range(min(len(o), len(d))) if o[i] != d[i]), None)
        print('BAD', q, '\n  ours', o if isinstance(o, str) else i if i is None else o[i], '\n  duck', d if isinstance(d, str) else i if i is None else d[i], '\n ', '' if i is None or 'count(*)' in q else rows[i])
print('seed', SEED, 'queries', N, 'differ', bad, 'errors in both', failed)
sys.exit(1 if bad else 0)
