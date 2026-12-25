"""LIKE, ILIKE, GLOB and `~ ANY(..)` with patterns and escape characters that are constants and with ones from columns, against DuckDB:
python3 tests/sql-compare/patterns_by_row.py BIN SEED N"""
import csv, io, random, subprocess, sys
import duckdb

BIN, SEED, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
rnd = random.Random(SEED)
con = duckdb.connect()
# The texts, the patterns and the tests of each kind.
KINDS = {
    'glob': ('aab-]!\\cé', 'aab-*?[]!\\é', ['s glob {p}', 'not s glob {p}', 's collate nocase glob {p}']),
    'like': ('aAbcé-%#\0', 'aAb%%_#\0éÉ', ['s like {p} escape {e}', 's not ilike {p} escape {e}', 's like {p}', 's ilike {p}', "s ilike {p} escape '#'"]),
    'any': ('aAbc', 'ab.', ['s ~ any([{p}])', 's !~ any([{p}, null])', "s ~* all([{p}, 'A'])", 's !~* all([{p}])', "s ~ any(['b.', {p}])"]),
}

def quoted(s):
    return 'null::varchar' if s is None else '(' + ' || chr(0) || '.join(f"'{p}'" for p in s.split('\0')) + ')'

def text(letters, most):
    return None if rnd.random() < .03 else ''.join(rnd.choice(letters) for _ in range(rnd.randint(0, most)))

def run(q):
    try: want = [['NULL' if v is None else str(v).lower() for v in r] for r in con.execute(q).fetchall()]
    except duckdb.Error as e: want = str(e)
    r = subprocess.run([BIN, '--no-init'], input=q + ';', capture_output=True, text=True)
    return want, list(csv.reader(io.StringIO(r.stdout)))[1:] if r.returncode == 0 else r.stderr

wrong = failed = 0
for _ in range(N):
    texts, patterns, tests = KINDS[rnd.choice(list(KINDS))]
    rows = [(text(texts, 6), text(patterns, 5), rnd.choice(['#', '%', '_', '\0', '', None])) for _ in range(120)]
    # A pattern that ends with its escape character fails in DuckDB where a text gets there. Here one from a column matches nothing.
    rows = [r for r in rows if r[1] is None or r[1][-1:] not in ('#', '%', '_', '\0')]
    source = f"from (values {', '.join(f'({i}, {quoted(s)}, {quoted(p)}, {quoted(e)})' for i, (s, p, e) in enumerate(rows))}) t(i, s, p, e) order by i"
    test = rnd.choice(tests)
    of_row = f"select i, {', '.join(t.format(p='p', e='e') for t in tests)} {source}"
    constant = f"select i, {', '.join(test.format(p=quoted(r[1]), e=quoted(r[2])) for r in rnd.sample(rows, 12))} {source}"
    cut = f"select i, {rnd.choice(tests).format(p=quoted((text(patterns, 3) or '') + '#'), e=quoted('#'))} {source}"
    for q in [of_row, constant, cut]:
        want, got = run(q)
        failed += isinstance(want, str)
        if isinstance(want, str) and isinstance(got, str) or want == got: continue
        wrong += 1
        print('WRONG', q[:700].split(' from (')[0])
        if isinstance(want, str) or isinstance(got, str): print('  ours', str(got)[:200], '\n  duck', str(want)[:200]); continue
        for i in range(len(want)):
            if want[i] != got[i]: print('  row', rows[i], 'ours', got[i], 'duck', want[i]); break
print(f'seed {SEED}: {3 * N} queries, {wrong} wrong, {failed} fail in DuckDB')
sys.exit(wrong > 0)
