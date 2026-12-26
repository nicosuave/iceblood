# printf.py BIN SEED N: printf() and format() with random patterns over 3,000 rows of doubles, integers, texts and booleans, with nulls,
# infinities, NaN and both zeros, against DuckDB: flags, widths, precisions, separators, every letter for each type.
import csv, io, os, random, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice; T = tempfile.mkdtemp(prefix='iceblood-printf-'); db = duckdb.connect()
db.execute(f"""COPY (SELECT n i, CASE WHEN n % 11 <> 3 THEN (hash(n) % 2000000)::BIGINT - 1000000 END b, ((hash(n, 1) % 200)::INTEGER - 100)::TINYINT small, 't' || n % 90 || CASE WHEN n % 5 = 0 THEN 'é' ELSE '' END t, n % 2 = 0 f,
    CASE n % 40 WHEN 1 THEN 'nan'::DOUBLE WHEN 2 THEN 'inf'::DOUBLE WHEN 3 THEN '-inf'::DOUBLE WHEN 4 THEN -0.0 WHEN 5 THEN 0.0 WHEN 6 THEN 1e-7 WHEN 7 THEN 2.5 WHEN 8 THEN 1e17 / 3 WHEN 9 THEN 1e22 WHEN 10 THEN 0.005
        ELSE ((hash(n, 2) % 2000000000)::BIGINT - 1000000000) / [8, 100, 1000, 7, 1e9][1 + n % 5] END x, ((hash(n, 3) % 100000) / 100)::DECIMAL(9, 2) m FROM range(3000) r(n)) TO '{T}/t.parquet'""")
ARGS = {'x': 'fffffeEgG', 'm': 'fff', 'b': 'dddxXo', 'small': 'dddx', 'i': 'd', 't': 's', 'f': 'sd'}
def pattern():
    c = C([False, True, True]); out, args = [], []
    for _ in range(C([1, 1, 2, 3])):
        a = C(['x', 'x', 'x', 'm', *ARGS]); args.append(a); letter = C(ARGS[a]); real = a in 'xm'; text = a in 'tf'
        width = C(['', '', '', '1', '8', '12', '20']); places = f'.{C([0, 1, 2, 2, 3, 6, 9, 17, 20])}' if real and R.random() < .8 else ''
        out.append(C(['', '', 'a', ' - ', ': ', '%%' if c else '{{']))
        if c: out.append('%' + ('' if text else C(['', '', '', '', '0' if width else '', '+', ' ', '-'])) + width + places + letter)
        else:
            said = C(['', '', '<', '>', '^', '*^']) + ('' if text else C(['', '', '+', ' '])) + width + (places if real else '') + ('' if text or R.random() < .3 else letter)
            out.append('{:' + said + '}' if said and a != 'f' else '{}')
    return f"{'printf' if c else 'format'}('{''.join(out)}', {', '.join(args)})"
bad = refused = 0
for _ in range(N):
    q = f"SELECT i, {pattern()} FROM '{T}/t.parquet' ORDER BY i"
    try: want = [[str(i), 'NULL' if v is None else v] for i, v in db.execute(q).fetchall()]
    except duckdb.Error: want = None
    p = subprocess.run([BIN, '--mode', 'csv', q], capture_output=True, text=True, timeout=60)
    if want is None or p.returncode:
        refused += want is None
        if (want is None) != (p.returncode != 0): bad += 1; print('BAD', q, 'refused by', 'DuckDB' if want is None else 'iceblood', p.stderr[:200])
        continue
    got = [r for r in csv.reader(io.StringIO(p.stdout)) if len(r) == 2][1:]
    if got != want: bad += 1; print('BAD', q, [(g, w) for g, w in zip(got, want) if g != w][:2], len(got), len(want))
print(f'{seed}: {N} queries, {bad} bad, {refused} refused by DuckDB')
sys.exit(bad > 0)
