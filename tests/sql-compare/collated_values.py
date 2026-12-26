"""Random comparisons, lookups, orders and groups of texts with a collation, alone and inside lists, structs and maps, against DuckDB:
python3 tests/sql-compare/collated_values.py BIN SEED N [stored | default]
With `stored` the collations are those of the columns of tables that CREATE TABLE AS made, with `default` that of SET default_collation."""
import csv, io, os, random, re, subprocess, sys, tempfile
import duckdb

BIN, SEED, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
rnd = random.Random(SEED)
WORDS = ['a', 'A', 'á', 'Á', 'ab', 'AB', 'Áb', 'b', 'B', 'z', 'Z', 'É', 'é', 'e', 'Straße', 'strasse', '', 'ä', 'å', 'aa', 'ch', 'coté', 'côte', 'a b', 'ab-']
quoted = lambda: 'null' if rnd.random() < .1 else "'" + rnd.choice(WORDS) + "'"
place = os.path.join(tempfile.mkdtemp(), 't.parquet')
con = duckdb.connect()
con.execute("create table t(i int, s varchar, t varchar, l varchar[], r struct(x varchar, n int))")
for i in range(300):
    con.execute(f"insert into t values ({i}, {quoted()}, {quoted()}, [{', '.join(quoted() for _ in range(rnd.randint(0, 4)))}]::varchar[], {{'x': {quoted()}, 'n': {rnd.randint(0, 2)}}})")
con.execute(f"copy t to '{place}' (format parquet)")
STORED, DEFAULT = 'stored' in sys.argv, 'default' in sys.argv
COLLATIONS = ['nocase', 'noaccent', 'nocase.noaccent', 'de', 'sv', 'icu_noaccent', 'fr_ca', 'da', 'nocase.cs']
folder = tempfile.mkdtemp()
for k, c in enumerate(COLLATIONS if STORED else []):
    make = f"create table t{k} as select i, s collate {c} as s, t, l, {{'x': r.x collate {c}, 'n': r.n}} as r from '{place}'"
    con.execute(make)
    subprocess.run([BIN, '--no-init', '--folder', folder, make], check=True, capture_output=True)

COLLATION = ''
def text(coll=False):
    x = rnd.choice(['s', 't', 's', 't', 'r.x', "'" + rnd.choice(WORDS) + "'", "(s || 'a')"])
    return f"({x} collate {COLLATION})" if coll and not DEFAULT else x

def pair(wrap):
    """Two values of the same shape, of which one or both have the collation."""
    a, b = rnd.choice([(True, False), (False, True), (True, True)])
    return wrap(text(a)), wrap(text(b))

SHAPES = [lambda x: x, lambda x: f"{{'x': {x}, 'n': i % 2}}", lambda x: f"[{x}]", lambda x: f"[{x}, 'b', null]", lambda x: f"row({x}, 1)", lambda x: f"{{'x': [{x}, 'B']}}", lambda x: f"[{{'x': {x}}}]", lambda x: f"{{'x': {{'y': {x}}}, 'z': 'A'}}"]

def cond():
    x, y = pair(rnd.choice(SHAPES))
    a, b = rnd.choice([(True, False), (False, True)])
    item, some = text(a), rnd.choice([f"[{text(b)}, 'B', 'é']", f"[{text(b)}]", 'l' if a else f"[{text(True)}]"])
    return rnd.choice([
        f"{x} {rnd.choice(['=', '<>', '<', '<=', '>', '>=', 'is distinct from', 'is not distinct from'])} {y}",
        f"{x} between {y} and {y}", f"{x} in ({y}, {pair(SHAPES[0])[0] if x[0] not in '{[r' else y})",
        f"list_contains({some}, {item})", f"coalesce(list_position({some}, {item}), 0) = 1", f"list_has_any({some}, [{item}])", f"list_has_all({some}, [{item}])",
        f"{text(True)} like '{rnd.choice(['a%', 'A_', '%B', 'É%'])}'", f"{text(True)} glob '{rnd.choice(['a*', 'A?', '*B', '[A-C]*'])}'",
    ])

wrong = refused = 0
for _ in range(N):
    COLLATION = rnd.choice(COLLATIONS)
    shape = rnd.choice(SHAPES)
    x = shape(text(True))
    # Which of the equal values a group shows is up to the engine.
    bare = lambda e: f"lower(strip_accents(({e})::varchar))"
    down = rnd.choice(['', ' desc']) + rnd.choice(['', ' nulls first', ' nulls last'])
    q = rnd.choice([
        f"select i from t where {cond()} order by i", f"select i, {cond()} c from t order by i", f"select count(*) from t where {cond()} and {cond()}",
        f"select count(*) n from t group by {x} order by n", f"select count(distinct {x}) from t", f"select count(*) from (select distinct {x} from t)",
        f"select i from t order by {x}{down}, i", f"select {bare(f'min({x})')}, {bare(f'max({x})')} from t", f"select r.n, {bare(f'max({x})')} from t group by 1 order by 1",
        f"select i, row_number() over (partition by {x} order by i) k from t order by i", f"select i, rank() over (order by {x}{down}) k from t order by i",
        f"select count(*) from t a join (select {x} k from t) b on b.k = {shape('a.s')}",
        f"select {bare(f'list(distinct {x} order by {x})')} from t",
        f"select i, list_sort([{text(True)}, {text()}, 'B'])::varchar from t order by i", f"select i, list_max([{text(True)}, {text()}, 'B']), greatest({text(True)}, 'B') from t order by i",
    ])
    # DuckDB looks for a text in a list by its bytes there, although `=` takes the two as equal.
    if COLLATION == 'icu_noaccent' and re.search(r'list_(contains|position|has)', q): continue
    if DEFAULT: con.execute(f"set default_collation = '{COLLATION}'")
    if STORED: q = re.sub(r'from t\b', f'from t{COLLATIONS.index(COLLATION)}', re.sub(r'\((s|r\.x) collate [a-z.]+\)', r'\1', q))
    try: want = [['NULL' if v is None else str(v).lower() if isinstance(v, bool) else str(v) for v in r] for r in con.execute(q).fetchall()]
    except duckdb.Error: refused += 1; continue
    ours = q if STORED else re.sub(r'(?<!distinct )from t( a)?\b(?! )', lambda m: f"from '{place}'" + (m[1] or ' t'), re.sub(r'(?<!distinct )from t (?!a\b)', f"from '{place}' t ", q).replace('from t a ', f"from '{place}' a "))
    if DEFAULT: ours = f"set default_collation = '{COLLATION}'; {ours}"
    p = subprocess.run([BIN, '--no-init', '--folder', folder, ours], capture_output=True, text=True)
    got = list(csv.reader(io.StringIO(p.stdout)))[1:] if p.returncode == 0 else p.stderr[:300]
    if isinstance(got, str) or [r or [''] for r in got] != want:
        wrong += 1
        print('WRONG', q, '\n  ours', str(got)[:300], '\n  duck', str(want)[:300])
print(f'seed {SEED}: {N} queries, {wrong} wrong, {refused} refused by DuckDB')
sys.exit(wrong > 0)
