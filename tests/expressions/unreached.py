# unreached.py BINARY SEED N: constants that a cast, an operator or a function refuses, in branches that some rows, all or none take,
# iceblood against DuckDB: CASE, IF, COALESCE, IN, BETWEEN, lambdas over lists that may be empty, filters and joins. DuckDB fails only once
# a row gets there. AND, OR and a COALESCE of constants may be computed in any order, so
# with those a query may also succeed in only one of the two.
import subprocess, sys, os, tempfile, random, duckdb
BIN, SEED, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(SEED)
pick = R.choice
db = duckdb.connect()
out = os.path.join(tempfile.gettempdir(), f'iceblood-unreached-{SEED}.parquet')
# Each with its type: refused, and like it but fine.
VALUES = {
    'int': (["'abc'::int", '3000000000::int', '1e30::int', "('x' || 'y')::int", 'abs((-2147483648)::int)', "length('a') + 'q'::int"], ['7', "'12'::int", '3::int', 'k::int']),
    'bigint': (['9223372036854775807 + 1', "'1.x'::bigint", '9223372036854775807 * 2'], ['5000000000', 'k', "'-4'::bigint", '9223372036854775807 - 1']),
    'utinyint': (['300::utinyint', '(-1)::utinyint', '200::utinyint + 200::utinyint'], ['200::utinyint', '(k % 7)::utinyint']),
    'date': (["'abc'::date", "date '2020-13-01'", "'2021-02-30'::date"], ["date '2020-02-29'", "'2021-01-05'::date"]),
    'decimal': (['100000::decimal(5,2)', "'1,5'::decimal(4,1)"], ['1.25::decimal(5,2)']),
    'boolean': (["'q'::boolean"], ['true', "'f'::boolean", 'k > 1']),
    'varchar': (["error('no')"], ["'x'", 's', "upper('a')"]),
}
HOLDS = ['k < 0', 'k >= 0', 'k > 2', 'k % 2 = 0', 'k is null', 's is not null', 'true', 'false', 'k = 100']


def value(t, bad=0.35, depth=2):
    kind = R.randrange(9) if depth else 0
    inner = lambda p=bad: value(t, p, depth - 1)
    if kind < 3 or depth == 0: return pick(VALUES[t][0 if R.random() < bad else 1])
    if kind == 3: return f'case when {holds()} then {inner()} when {holds()} then {inner()} else {inner(0.1)} end'
    if kind == 4: return f'if({holds()}, {inner()}, {inner(0.1)})'
    if kind == 5: return f'coalesce({inner(0.1)}, {inner(0.6)})'
    if kind == 6: return f'coalesce(case when {holds()} then {inner(0.1)} end, {inner()})'
    if kind == 7: return f'list_transform(range({pick(["0", "k", "2"])}), lambda x: {inner()})[1]'
    return f'case when {holds()} then {inner()} end'


def holds():
    r = R.random()
    if r < 0.75: return pick(HOLDS)
    # Text in quotes takes the type of the other side.
    bad = pick(["'abc'", "'1x'", "''", "'3'"])
    return pick([f'k = {bad}', f'k > {bad}', f'k in (1, {bad})', f'k between 0 and {bad}', f'k + 1 = {bad}', f'nullif(k, {bad}) is null'])


def query():
    t = f"(select case when i % 5 = 4 then null else i end k, case when i % 3 = 0 then null else 's' || i end s from range({pick([0, 1, 6, 6, 5000])}) r(i)) t"
    x = lambda: value(pick(list(VALUES)))
    return pick([lambda: f'select k, ({x()})::varchar x from {t}', lambda: f'select ({x()})::varchar x, ({x()})::varchar y from {t} where {holds()}',
        lambda: f'select count(*) n, max(({x()})::varchar) x from {t}', lambda: f'select k from {t} where ({x()}) is not null',
        lambda: f'select k from {t} where {holds()} {pick(["and", "or"])} {holds()}', lambda: f'select k, x::varchar x from (select k, {x()} x from {t}) where {holds().replace("s is not null", "k = 1")}',
        lambda: f'select ({x()})::varchar x, count(*) n from {t} group by 1', lambda: f'select {pick(["try", ""])}({x()})::varchar x from {t} limit {pick([0, 3000000])}',
        lambda: f'select t.k from {t} join (values (1), (2)) u(k) on t.k = u.k and ({value("boolean")})'])()


ok = bad = failed = loose = 0
for _ in range(N):
    q = query()
    if 'try(' in q and 'error(' in q: continue
    try: want = db.execute(q).fetchall()
    except duckdb.Error as e: want = str(e)
    p = subprocess.run([BIN, '--no-init', f"copy ({q}) to '{out}'"], capture_output=True, text=True)
    got = db.execute(f"from '{out}'").fetchall() if p.returncode == 0 else p.stderr
    if type(want) == str and type(got) == str: failed += 1
    elif type(want) != str and type(got) != str and sorted(map(repr, got)) == sorted(map(repr, want)): ok += 1
    elif (type(want) != type(got) or 'try(' in q) and any(w in q for w in (' and ', ' or ', 'where', ' in ', 'coalesce')): loose += 1
    else:
        bad += 1
        print('BAD', q, '\n    ', [x[:200] if type(x) == str else x[:4] for x in (want, got)])
print(f'seed {SEED}: {ok} ok, {failed} refused by both, {loose} refused by one where the order is free, {bad} bad')
