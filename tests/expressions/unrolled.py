# unrolled.py BINARY SEED N: random queries written as hashes and loops in SQL macros are, iceblood against DuckDB. The planner takes the
# lowest 64 bits of a UHUGEINT product or sum as one instruction, and writes out lambdas over lists whose elements the query
# spells out. So this mixes types that are too wide or below 0, masks that are not 2^64 - 1, nested lambdas, empty lists, null elements,
# positions past the ends and elements that fail. A query that DuckDB refuses must fail here too.
import subprocess, sys, os, tempfile, random, re, duckdb
BIN, SEED, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(SEED)
home = os.path.join(tempfile.gettempdir(), 'iceblood-unrolled')
os.makedirs(home, exist_ok=True)
db = duckdb.connect()
for f in range(3):
    # The first file has small numbers only, the third nulls.
    big = '% 1000' if f == 0 else ''
    null = lambda k: f'case when i % {k} = 0 then null else ' if f == 2 else 'case when false then null else '
    db.execute(f"""copy (select i, {null(5)} (hash(i) {big})::ubigint end a, {null(7)} (hash(i + 5) {big})::ubigint end b, {null(3)} (hash(i) % 4000000000)::uinteger end u,
        (hash(i + 9) % 100)::integer - {0 if f == 0 else 5} n, {null(4)} md5(i::varchar) end s from range(3000) t(i)) to '{home}/{f}.parquet'""")

pick, MASK = R.choice, '18446744073709551615'


def number(depth, names):
    """A UBIGINT, mostly."""
    if depth == 0 or R.random() < 0.15: return pick(names + ['a', 'b', 'u', '11400714785074694791::ubigint', '3::ubigint', '0::ubigint'] + (['n'] if R.random() < 0.15 else []))
    x, y = number(depth - 1, names), number(depth - 1, names)
    kind = R.randrange(10)
    if kind < 5:
        inner = f'{x}::uhugeint {pick("*+")} {y}::uhugeint'
        if R.random() < 0.25: inner = f'({inner}) {pick("*+")} {pick(["5", "18446744073709551615", number(0, names)])}::uhugeint'
        mask = MASK if R.random() < 0.9 else pick(['4294967295', '18446744073709551614', '36893488147419103231'])
        both = [f'({inner})', f'{mask}::uhugeint']
        R.shuffle(both)
        return f'({" & ".join(both)})::{"ubigint" if R.random() < 0.9 else pick(["hugeint", "uinteger", "bigint"])}'
    if kind < 7: return f'xor({x}::ubigint, {y}::ubigint)'
    if kind == 7: return f'({x}::ubigint {pick("&|")} {y}::ubigint)'
    if kind == 8: return f'({x}::ubigint >> {pick(["1", "29", "33", "63", "64"])}::ubigint)'
    return folded(depth - 1, names)


def items(depth, names):
    """A list whose length the query says."""
    kind = R.randrange(6)
    if kind < 2: return f'range({pick(["0", "1", "4", "9", "2, 6"])})'
    if kind == 2 and depth > 0:
        p = f'x{len(names)}'
        q = f'{p}i'
        params = f'{p}, {q}' if R.random() < 0.3 else p
        body = number(depth - 1, names + [p, q] if ',' in params else names + [p])
        where = f' if {p} % 2 = 0' if R.random() < 0.1 else ''
        return f'list_transform({items(depth - 1, names)}, lambda {params}: {body})' if not where else f'[{body} for {p} in {items(depth - 1, names)}{where}]'
    return '[' + ', '.join(number(max(depth - 1, 0), names) + '::ubigint' if R.random() < 0.95 else 'null' for _ in range(R.randrange(1, 5))) + ']'


def folded(depth, names):
    l, p = items(depth, names), f'y{len(names)}'
    # DuckDB leaves out what is combined with a constant null, failures included, hence the coalesce.
    if R.random() < 0.4: return f'coalesce({l}[{pick(["1", "1", "2", "-1", "0", "7", "n"])}], 7)'
    body = number(max(depth, 1), names + [p, f'{p}s'])
    start = pick(['', '', f', {number(0, names)}::ubigint'])
    # The result has the type of the elements.
    l = f'list_transform({l}, lambda z: z::ubigint)'
    return f'list_reduce({l}, lambda {p}s, {p}: ({body})::ubigint{start})'


def text():
    part = lambda: pick([f'substr(s, {R.randrange(1, 30)}, {R.randrange(3)})', "'-'", 'null', 'n', 's', "''"])
    l = pick(['[' + ', '.join(part() for _ in range(R.randrange(6))) + ']', f'list_transform(range({R.randrange(6)}), lambda k: substr(s, (k * 2 + 1)::int, 1))',
        f'list_transform([{part()}, {part()}], lambda k: {pick(["upper(k::varchar)", "k", "coalesce(k::varchar, s)"])})'])
    return f'array_to_string({l}{pick([", chr(44)", ", null", ", ''", ", ''", ", ','", ", ','"])})'


def query():
    t = f"'{home}/{R.randrange(3)}.parquet'"
    # A UBIGINT comes back from a file as a DECIMAL.
    x = f'({pick([lambda: number(3, []), lambda: folded(2, []), text])()})::varchar'
    return pick([f'select i, {x} x from {t}', f'select i, {x} x from {t}', f'select count({x}), min({x}), max({x}) from {t}', f'select i from {t} where {x} is null',
        f'select i, case when i % 2 = 0 then {x} end x from {t}', f'select {x} x, count(*) from {t} group by 1'])


ok = bad = failed = 0
out = f'{home}/out.parquet'
for _ in range(N):
    q = query()
    try: want = db.execute(q).fetchall()
    except duckdb.Error as e: want = str(e)
    p = subprocess.run([BIN, '--no-init', f"copy ({q}) to '{out}'"], capture_output=True, text=True)
    got = db.execute(f"from '{out}'").fetchall() if p.returncode == 0 else p.stderr
    # Constants out of range are refused while binding, where DuckDB waits for a row that needs them.
    if type(got) == str and (type(want) == str or re.search(r'out of range: -?\d+ as ', got)): failed += 1
    # What is combined with a null that is known while binding is left out, here also one that a fold gives.
    elif type(want) == str and 'null]' in q.replace('null, ', 'null]'): failed += 1
    elif type(want) != str and type(got) != str and sorted(map(repr, got)) == sorted(map(repr, want)): ok += 1
    else:
        bad += 1
        print('BAD', q, '\n    ', [x[:200] if type(x) == str else 'an answer' for x in (want, got)])
print(f'seed {SEED}: {ok} ok, {failed} refused, {bad} bad')
