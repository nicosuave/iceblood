# made.py BIN SEED N: random expressions that make texts, lists and structs of the columns of a table of several batches, given to
# whatever goes by their numbers (groups, joins, DISTINCT, set operations, comparisons) or only reads them, against DuckDB.
import collections, csv, io, os, random, subprocess, sys, tempfile, duckdb

BIN, SEED, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(SEED)
con = duckdb.connect()
DIR = tempfile.mkdtemp()
T, U, OUT = (os.path.join(DIR, f'{n}.parquet') for n in 'tuo')
con.execute(f"""copy (select i, case when i % 7 = 0 then null else (hash(i) % 1000)::bigint - 500 end n, case when i % 11 = 0 then null else 'k' || (hash(i + 1) % 40) end few,
    case when i % 13 = 0 then null else md5(i::varchar) end many, i * 922337203685477 big from range(9000) r(i)) to '{T}' (row_group_size 4000)""")
con.execute(f"copy (select * from '{T}' where i % 3 = 0) to '{U}'")


def number():
    return R.choice(['n', 'i', 'big', '-n', 'i % 5', '0', 'n * 3', '(-9223372036854775807 - 1)'])


def cond():
    return R.choice([f'i % {R.randrange(2, 6)} = {R.randrange(2)}', 'n > 0', 'few is null', "few < 'k3'", f'{text(0)} = {text(0)}', 'n is null'])


def text(d):
    r = R.random()
    if d <= 0 or r < .3: return R.choice(['few', 'many', "'x'", "''", f'({number()})::varchar', 'few', 'null::varchar'])
    if r < .55: return f'({text(d - 1)} || {text(d - 1)})'
    if r < .7: return f'(case when {cond()} then {text(d - 1)} else {text(d - 1)} end)'
    if r < .78: return f'(case when {cond()} then {text(d - 1)} when {cond()} then {text(d - 1)} end)'
    if r < .86: return f'coalesce({text(d - 1)}, {text(d - 1)})'
    if r < .92: return f'{R.choice(["upper", "md5"])}({text(d - 1)})'
    if r < .96: return f'nullif({text(d - 1)}, {text(d - 1)})'
    return f'(({nested("L", d - 1)})[1])'


def nested(kind, d):
    r = R.random()
    if d <= 0 or r < .55:
        if kind == 'L': return '[' + ', '.join(text(d) for _ in range(R.randrange(1, 4))) + ']'
        return "{'t': " + text(d) + f", 'n': ({number()})::bigint, 'l': {nested('L', d - 1)}" + '}'
    if r < .8: return f'(case when {cond()} then {nested(kind, d - 1)} else {nested(kind, d - 1)} end)'
    if r < .9: return f'(case when {cond()} then {nested(kind, d - 1)} end)'
    return f'coalesce(case when {cond()} then {nested(kind, d - 1)} end, {nested(kind, d - 1)})'


def parts():
    """A list or a struct, and what reads only parts of it."""
    if R.random() < .4: return nested('L', 2), [f'x[{R.choice([1, 2, 3, -1, -2, 0, 9])}]' for _ in range(3)]
    return nested('S', 3), R.sample(['x.t', 'x.n', 'x.l::varchar', 'x.l[1]', 'x.l[-1]', 'len(x.l)', "x.t || 'z'", 'x.l[2]'], 3)


def value():
    return R.choice([lambda: text(3), lambda: nested('L', 2), lambda: nested('S', 2)])()


def query():
    v, w = value(), value()
    t = text(2)
    made, (a, b, c) = parts()
    return R.choice([
        lambda: f"select i, {a}, {b} from (select i, {made} x from '{T}')",
        lambda: f"select i, {a}, {b}, {c} from (select i, {made} x from '{T}') where {c} is not null",
        lambda: f"with a as (select i, {made} x from '{T}'), b as (select x, i + 1 k from a where i % 2 = 0) select k, {a} p, {b} q from b order by k",
        lambda: f"select {a} g, count(*), max({b}) from (select i, {made} x from '{T}') group by g",
        lambda: f"select count(*), max({a}) from (select {made} x from '{T}') where {b} is distinct from {c}",
        lambda: f"select x::varchar, count(*) from (select {v} x from '{T}') group by x",
        lambda: f"select count(x), count(distinct x), max(x)::varchar, min(x)::varchar from (select {v} x from '{T}')",
        lambda: f"select distinct x::varchar, y from (select {v} x, {t} y from '{T}')",
        lambda: f"select i, x::varchar from (select i, {v} x from '{T}')",
        lambda: f"select count(*), sum(a.i), sum(b.i) from (select i, {t} x from '{T}' where i < 900) a join (select i, {t} x from '{U}' where i < 900) b on a.x = b.x",
        lambda: f"select i, (select count(*) from '{U}' u where u.few = a.x) from (select i, {t} x from '{T}') a",
        lambda: f"select x::varchar from (select {v} x from '{T}' where i % 2 = 0 union select {v} from '{U}')",
        lambda: f"select i, x = y, x is distinct from y from (select i, {t} x, {text(2)} y from '{T}')",
        lambda: f"select g, max(x)::varchar, count(distinct y) from (select i % 10 g, {v} x, {w} y from '{T}') group by g",
        lambda: f"select i, x::varchar from (select i, {v} x from '{T}') order by i desc limit 300",
        lambda: f"select i, row_number() over (partition by x order by i), first_value(y::varchar) over (partition by x order by i) from (select i, {t} x, {w} y from '{T}')",
        lambda: f"copy (select i, {v} x, {t} y from '{T}') to '{OUT}'",
        lambda: f"copy (select {t} y, i, {v} x from '{T}' order by i) to '{OUT}'",
    ])()


def rows(q):
    return sorted(['NULL' if v is None else str(v).lower() if isinstance(v, bool) else str(v) for v in r] for r in con.execute(q).fetchall())


count = collections.Counter()
for k in range(N):
    q = query()
    copies = q.startswith('copy')
    p = subprocess.run([BIN, '--no-init', '--workers', R.choice('124'), q], capture_output=True)
    try:
        if copies:
            d = rows(q[6:q.rindex(') to ')])
            o = p.stderr.decode() if p.returncode else rows(f"from '{OUT}'")
        else:
            d = rows(q)
            o = p.stderr.decode() if p.returncode else sorted(r or [''] for r in list(csv.reader(io.StringIO(p.stdout.decode(), newline='')))[1:])
    except duckdb.Error as e:
        if p.returncode: count['both refuse'] += 1
        else: count['only DuckDB refuses'] += 1; print('DUCK', e, '\n ', q)
        continue
    if o == d: count['same'] += 1
    else:
        count['different'] += 1
        print('DIFFERENT', q)
        if isinstance(o, str): print('  ', o[:300])
        else: print('  ', len(o), len(d), *[(a, b) for a, b in zip(o, d) if a != b][:2])
print(dict(count))
