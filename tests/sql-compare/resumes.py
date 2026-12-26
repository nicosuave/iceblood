#!/usr/bin/env python3
"""resumes.py BIN SEED N: random chains of two to five operators that give more rows than they got, or ask for a match, over tables of a few rows, against DuckDB.

For builds that hand on, share and put aside pairs after 1 to 3 of them (`resumes.sh` makes those), where such tables stop and resume every operator within a batch:
joins of every kind by keys, NULLs that are equal, inequalities, BETWEEN and OR, ASOF, cross joins, unnest of ranges and lists, EXISTS, IN and their negations as
filters and as values, in any order. Sources are Parquet files, tables in memory and groupings. All rows are compared, with 1 to 8 workers and little memory.
Needs duckdb."""
import csv, io, os, random, subprocess, sys, tempfile
import duckdb

BIN, SEED, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(SEED); C = R.choice
T = tempfile.TemporaryDirectory(prefix='iceblood-resumes-')
db = duckdb.connect(config={'threads': 2})
SESSIONS = [['--workers', '1'], ['--workers', '2'], ['--workers', '4'], ['--workers', '8', '--memory', '1'], ['--workers', '3', '--without', 'range-joins'], ['--workers', '4', '--without', 'share,semi'], ['--payload', 'late', '--workers', '4']]
FILES = []
for k, n in enumerate([0, 1, 2, 5, 9, 14, 23, 40]):
    null = lambda j, e: f'CASE WHEN hash(i, {j}, {SEED}) % 6 > 0 THEN {e} END'
    h = lambda j, m: f'(hash(i, {j}, {SEED}) % {m})::INT'
    FILES.append(f'{T.name}/f{k}.parquet')
    db.execute(f"""COPY (SELECT i::INT i, {null(1, h(2, C([2, 3, 6])))} k, {null(3, h(4, 12))} x, {null(5, "'s' || " + h(6, 4))} s, {null(7, h(8, 40) + ' / 4.0')} y,
        CASE {h(9, 5)} WHEN 0 THEN NULL WHEN 1 THEN []::INT[] ELSE range({h(10, 4)} + 1)::INT[] END l FROM range({n}) r(i)) TO '{FILES[-1]}' (ROW_GROUP_SIZE 2048)""")


def made(rows):
    return f"(SELECT i::INT i, CASE WHEN i % 7 > 0 THEN (i % {C([2, 3])})::INT END k, (i * 5 % 11)::INT x, 's' || (i % 3) s, i / 2.0 y, [i::INT, NULL] l FROM range({rows}) r(i))"


def source(most=7):
    """A table with the columns i, k, x, s, y, l."""
    f = f"'{FILES[R.randint(0, most)]}'"
    kind = R.random()
    if kind < .6: return f
    if kind < .75: return made(R.randint(1, 25))
    if kind < .85: return f"(SELECT max(i) i, k, max(x) x, max(s) s, min(y) y, any_value([k]) l FROM {f} GROUP BY k)"
    if kind < .95: return f"(SELECT * FROM {f} WHERE {C(['x > 3', 'k IS NOT NULL', 'i % 2 = 0', 'true'])} UNION ALL SELECT * FROM {f} WHERE i < 3)"
    return f"(SELECT DISTINCT * FROM {f})"


def condition(a, b):
    c = C('xykis') if R.random() < .5 else 'k'
    equal = f'{a}.{c} {C(["=", "=", "=", "IS NOT DISTINCT FROM"])} {b}.{c}'
    less = C([f'{a}.x {C(["<", "<=", ">", ">="])} {b}.x', f'{a}.y {C(["<", ">="])} {b}.y', f'{a}.x BETWEEN {b}.x - 2 AND {b}.x + {R.randint(0, 3)}', f'{a}.s <= {b}.s', f'{a}.x > {b}.k'])
    more = C([f'{a}.i <> {b}.i', f'{a}.x + {b}.x < 14', f'{a}.y <> {b}.y', f'coalesce({b}.x, 3) > 2'])
    return C([equal, equal, less, less, f'{equal} AND {less}', f'{equal} AND {more}', f'{less} AND {more}', f'({equal} OR {less})', f'({a}.k = {b}.k OR {a}.x = {b}.x)', f'{equal} AND {less} AND {more}', 'true'])


def query():
    # Pairs are shared from a table in memory, and put aside from a file: half of the chains begin with the largest table and one that repeats keys.
    begin = source() if R.random() < .5 else made(R.randint(20, 40))
    names, text, tests, values = ['t0'], f'FROM {begin} t0', [], []
    for j in range(1, C([3, 4, 4, 5, 6])):
        a, me = C(names), f't{j}'
        kind = C(['join', 'join', 'join', 'left', 'left', 'right', 'full', 'semi', 'anti', 'asof', 'unnest', 'list', 'exists', 'exists', 'in', 'mark', 'mark', 'scalar'])
        most = 7 if len(names) < 2 else 4 if len(names) < 4 else 3
        if kind in ('join', 'left', 'right', 'full', 'semi', 'anti'):
            text += f'\n  {"" if kind == "join" else kind.upper() + " "}JOIN {source(most)} {me} ON {condition(a, me)}'
            if kind not in ('semi', 'anti'): names.append(me)
        elif kind == 'asof':
            # Rows of one i each, so that no two are as near.
            text += f"\n  ASOF {C(['', 'LEFT '])}JOIN (SELECT * FROM '{FILES[R.randint(1, 6)]}') {me} ON {a}.x {C(['>=', '>', '<=', '<'])} {me}.i{C(['', f' AND {a}.k = {me}.k', f' AND {a}.l IS NOT DISTINCT FROM {me}.l', f' AND {a}.k IS NOT DISTINCT FROM {me}.k'])}"
            names.append(me)
        elif kind == 'unnest': text += f'\n  CROSS JOIN LATERAL (SELECT u::INT i, (u % 3)::INT k, u::INT x, NULL::VARCHAR s, u / 2.0 y, [u::INT] l FROM unnest(range(coalesce({a}.k, {C([0, 2])}) + {R.randint(0, 2)})) v(u)) {me}'; names.append(me)
        elif kind == 'list': text += f'\n  CROSS JOIN LATERAL (SELECT u i, u k, u x, NULL::VARCHAR s, u / 2.0 y, NULL::INT[] l FROM unnest({a}.l) v(u)) {me}'; names.append(me)
        elif kind == 'exists': tests.append(f"{C(['', 'NOT '])}EXISTS (SELECT 1 FROM {source()} {me} WHERE {condition(a, me)})")
        elif kind == 'in': tests.append(f"{a}.{C('xk')} {C(['', 'NOT '])}IN (SELECT {me}.x FROM {source()} {me}{C(['', f' WHERE {condition(a, me)}'])})")
        elif kind == 'mark':
            ask = C([f'EXISTS (SELECT 1 FROM {source()} {me} WHERE {condition(a, me)})', f'{a}.x {C(["", "NOT "])}IN (SELECT {me}.x FROM {source()} {me})', f'{a}.x {C(["<", ">="])} ANY (SELECT {me}.x FROM {source()} {me})'])
            if R.random() < .5: values.append(ask)
            else: tests.append(f'({ask} OR {a}.i % 3 = 1)')
        else: values.append(f'(SELECT {C(["count(*)", "sum(m.x)", "max(m.s)", "min(m.i)"])} FROM {source()} m WHERE {condition(a, "m")})')
    where = '\nWHERE ' + ' AND '.join(tests) if tests else ''
    out = [f'{t}.{c}' for t in names for c in ('i', C('kxsy'))] + values
    if R.random() < .3:
        sums = ', '.join(f'count({x}), min({x}), max({x})' if '.' in x and len(x) < 6 else f'count({x})' for x in out)
        return f'SELECT {names[-1]}.k g, count(*), {sums} {text}{where} GROUP BY 1' if R.random() < .5 else f'SELECT count(*), {sums} {text}{where}'
    return f"SELECT {C(['', '', '', 'DISTINCT '])}{', '.join(out)} {text}{where}"


def plain(rows):
    def one(v):
        v = '' if v is None or v == 'NULL' else {'True': 'true', 'False': 'false'}.get(str(v), str(v))
        try: return repr(float(v))
        except ValueError: return v
    return sorted([one(v) for v in r] for r in rows)


def told(options, queries):
    try: p = subprocess.run([BIN, '--no-init', *options, ';\n'.join(f"SELECT 'mark' mark; {q}" for q in queries)], capture_output=True, text=True, timeout=60 + 5 * len(queries))
    except subprocess.TimeoutExpired: return ['hung'] if len(queries) == 1 else [told(options, [q])[0] for q in queries]
    if p.returncode and len(queries) > 1: return [told(options, [q])[0] for q in queries]
    if p.returncode: return [p.stderr.strip()[:300]]
    parts = p.stdout.split('mark\nmark\n')[1:]
    if len(parts) != len(queries): return [f'{len(parts)} answers came'] * len(queries)
    return [plain(list(csv.reader(io.StringIO('\n'.join(l for l in x.split('\n') if l and not l.startswith('time_us')))))[1:]) for x in parts]


queries, refused, large, bad, rows = [], 0, 0, 0, 0
while len(queries) < N:
    q = query()
    try:
        n = db.execute(f'SELECT count(*) FROM ({q}) q').fetchone()[0]
        # Each pair is a round of its own in such a build.
        if n > 5000: large += 1; continue
        queries.append((q, plain(db.execute(q).fetchall()))); rows += n
    except duckdb.Error as e:
        refused += 1
        if refused < 3: print('DuckDB refuses:', str(e)[:200].replace('\n', ' '))
for at in range(0, N, 40):
    some = queries[at:at + 40]
    for options in SESSIONS:
        for (q, want), got in zip(some, told(options, [q for q, _ in some])):
            if got == want: continue
            bad += 1
            less, more = ([], got) if isinstance(got, str) else ([r for r in want if r not in got][:2], [r for r in got if r not in want][:2])
            print(f"WRONG {' '.join(options)}\n{q}\n  {len(want)} rows, {got if isinstance(got, str) else len(got)} came; missing {less}, too many {more}\n")
print(f'{SEED}: {len(queries)} queries of {rows} rows, {len(SESSIONS)} sessions, {bad} wrong, {refused} refused by DuckDB, {large} too large'); sys.exit(bad > 0)
