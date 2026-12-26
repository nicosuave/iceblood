"""filtered_joins.py BIN [SEED [N]]: WHERE, HAVING and ON above ASOF, LATERAL and FULL joins against DuckDB, as conditions go below these joins.

Three random Parquet tables with null and repeated keys, keys of different widths, NaN and infinite order columns, and N queries: ASOF joins by each
comparison, inner and left, with and without a key; LATERAL subqueries, inner and left; chains of FULL joins by USING and by coalesce. Conditions ask
the left side, the keys, the united key, the right side, both sides, for nulls, and with OR. Some queries join or group what comes out, some run with
little memory. Prints how many answers had rows."""
import math, random, subprocess, sys, tempfile
import duckdb

binary = sys.argv[1]
seed = int(sys.argv[2]) if len(sys.argv) > 2 else 1
rounds = int(sys.argv[3]) if len(sys.argv) > 3 else 200
rng = random.Random(seed)
con = duckdb.connect()
con.execute('set threads = 2')
folder = tempfile.TemporaryDirectory(prefix='iceblood-filtered-')


def table(name, rows, keys, wide):
    """k is a key with nulls, t a text key, o a whole order column, d one of doubles, s of timestamps, v is unique."""
    path = f'{folder.name}/{name}.parquet'
    con.execute(f"""copy (select case when h1 % 17 = 0 then null else (h1 % {keys})::{wide} end k, case when h2 % 19 = 0 then null else 'k' || h2 % 7 end t,
        case when h3 % 23 = 0 then null else (h3 % {rows * 2})::{rng.choice(['int', 'bigint'])} end o,
        case h4 % 29 when 0 then null when 1 then 'nan'::double when 2 then 'inf'::double when 3 then '-inf'::double else (h4 % 1000) / 8.0 end d,
        timestamp '2024-01-01' + to_minutes((h5 % 5000)::int) s, i v
        from (select i, hash(i + {seed * 7})::hugeint h1, hash(i + {seed * 11 + rows})::hugeint h2, hash(i * 3 + {seed})::hugeint h3, hash(i * 5 + {seed})::hugeint h4,
        hash(i * 7 + {seed})::hugeint h5 from range({rows}) r(i)) order by {rng.choice(['v', 'k, v', 'o'])}) to '{path}' (row_group_size {rng.choice([500, 2048, 100000])})""")
    return f"'{path}'"


sizes = rng.sample([60, 900, 4000, 12000], 3)
A, B, C = (table(n, r, rng.choice([5, 40, 400]), w) for n, r, w in zip('abc', sizes, ('int', 'bigint', 'int')))
ORDER = {'o': lambda: str(rng.randrange(0, max(sizes) * 2)), 'd': lambda: rng.choice(['10.5', '60', "'nan'::double", "'inf'::double", "'-inf'::double"]),
         's': lambda: f"timestamp '2024-01-0{rng.randrange(1, 5)} 07:00:00'"}


def one(x):
    """A condition on columns of the table `x`."""
    o = rng.choice('ods')
    return rng.choice([lambda: f'{x}.{o} {rng.choice(["<", "<=", ">", ">=", "="])} {ORDER[o]()}', lambda: f'{x}.k = {rng.randrange(6)}',
                       lambda: f'{x}.k in ({rng.randrange(5)}, {rng.randrange(40)}, 3)', lambda: f"{x}.t = 'k{rng.randrange(8)}'", lambda: f'{x}.k is null',
                       lambda: f'{x}.t is not null', lambda: f'{x}.v % 5 = {rng.randrange(5)}', lambda: f'{x}.k between 1 and {rng.randrange(1, 30)}',
                       lambda: f'coalesce({x}.k, 3) = 3', lambda: f'{x}.k is distinct from 2', lambda: f'not ({x}.k = 1)', lambda: f'{x}.{o} is null'])()


def where(sides, more=()):
    """One to three conditions on the sides, `more` are others that fit."""
    all = []
    for _ in range(rng.choice([1, 1, 2, 3])):
        c = rng.choice(more)() if more and rng.random() < .5 else one(rng.choice(sides))
        if rng.random() < .15:
            c = f'({c} or {one(rng.choice(sides))})'
        all.append(c)
    return ' where ' + ' and '.join(all)


def asof():
    o, op, kind = rng.choice('ods'), rng.choice(['>=', '>', '<=', '<']), rng.choice(['asof join', 'asof left join'])
    on = rng.choice([['a.k = b.k'], ['a.k = b.k', 'a.t = b.t'], ['a.t = b.t'], []])
    # Of several rows of b with one order value any may be taken, so b has one of each.
    keys = ', '.join([c.split(' = ')[0][2:] for c in on] + [o])
    right = f'(select {keys}, min(v) v from {B} group by all)'
    shown = 'a.v, a.k, b.v bv, b.' + o + ' bo'
    has = [c for c in ('k', 't') if any(f'a.{c} = b.{c}' == x for x in on)]
    more = [lambda: f'b.{o} {rng.choice(["<", ">="])} {ORDER[o]()}', lambda: 'b.v is null', lambda: 'b.v % 3 = 1', lambda: 'a.v > b.v']
    if has:
        c = rng.choice(has)
        more += [lambda: f'b.{c} is not null', (lambda: 'b.k = 3') if c == 'k' else (lambda: "b.t = 'k3'"), lambda: f'coalesce(b.{c}, a.{c}) = ' + ('2' if c == 'k' else "'k2'")]
    return shown, f'{A} a {kind} {right} b on {" and ".join(on + [f"a.{o} {op} b.{o}"])}', ['a'], more


def lateral():
    o, op = rng.choice('os'), rng.choice(['<', '<=', '='])
    inner = rng.choice([f'select max(b.v) m, count(*) n from {B} b where b.k = a.k and b.{o} {op} a.{o}', f'select b.v m, b.k n from {B} b where b.k = a.k and b.{o} {op} a.{o} order by b.v desc limit 2',
                        f'select sum(b.v) m, min(b.o) n from {B} b where b.{o} {op} a.{o} and b.v < 200', f'select a.k + 1 m, a.v n', f'select b.v m, a.o n from {B} b where b.t = a.t and b.v < 50'])
    left = rng.random() < .5
    return 'a.v, a.k, x.m, x.n', f'{A} a {"left join" if left else "cross join"} lateral ({inner}) x{" on true" if left else ""}', ['a'], [lambda: 'x.m is null', lambda: 'x.n > 2', lambda: 'x.m > a.v', lambda: 'x.m = 7']


def full():
    c = rng.choice('kt')
    t = [f'(select {c}, max(v) v, min(o) o, max(d) d, max(s) s, any_value({"t" if c == "k" else "k"} order by v) {"t" if c == "k" else "k"} from {x} group by {c})' if rng.random() < .8 or i else f'(select * from {x} where v < 300)' for i, x in enumerate((A, B, C))]
    value = (lambda: str(rng.randrange(6))) if c == 'k' else (lambda: f"'k{rng.randrange(8)}'")
    if rng.random() < .55:
        three = rng.random() < .5
        text = f'{t[0]} a full join {t[1]} b using ({c})' + (f' {rng.choice(["full", "full", "left", "inner"])} join {t[2]} c using ({c})' if three else '')
        key = c
    else:
        three = rng.random() < .5
        text = f'{t[0]} a full join {t[1]} b on a.{c} = b.{c}' + (f' full join {t[2]} c on coalesce(a.{c}, b.{c}) = c.{c}' if three else '')
        key = f'coalesce(a.{c}, b.{c}' + (f', c.{c})' if three else ')')
    more = [lambda: f'{key} = {value()}', lambda: f'{key} in ({value()}, {value()})', lambda: f'{key} is null', lambda: f'{key} > {value()}', lambda: f'{key} is not null', lambda: 'a.v is null', lambda: 'b.v is null',
            lambda: f'({key} = {value()} or b.v is null)']
    more += more[:5]
    return f'{key} key, a.v av, b.v bv' + (', c.v cv' if three else ''), text, ['a', 'b'] + (['c'] if three else []), more


def query():
    shown, text, sides, more = rng.choice([asof, asof, lateral, full, full])()
    q = f'select {shown} from {text}{where(sides, more)}'
    form = rng.randrange(6)
    if form == 0:
        return f'select count(*), {", ".join(f"count({n})" for n in names(q))} from ({q}) x'
    if form == 1:
        first = names(q)[0]
        return f'select x.{first}, count(*), max(c.v) from ({q}) x left join {C} c on c.v = x.{names(q)[-1]} group by 1' if names(q)[-1] in ('bv', 'cv') else q
    if form == 2:
        n = rng.choice(names(q))
        return f'select * from ({q}) x where {n} is not null'
    return q


def names(q):
    return [c[0] for c in con.execute(f'select * from ({q}) limit 0').description]


def plain(v):
    if v is None or v in ('', 'NULL'):
        return ''
    try:
        f = float(v)
        return 'nan' if math.isnan(f) else f'{f:.9g}'
    except (TypeError, ValueError):
        return str(v)


bad = filled = refused = 0
for _ in range(rounds):
    try:
        text = query()
        want = sorted([plain(v) for v in row] for row in con.execute(text).fetchall())
    except duckdb.Error as e:
        refused += 1
        continue
    more = ['--workers', str(rng.choice([1, 2, 4]))] + rng.choice([[], [], ['--memory', '60']])
    ran = subprocess.run([binary, '--no-init', '--mode', 'tabs', *more, text], capture_output=True, text=True)
    got = sorted([plain(v) for v in line.split('\t')] for line in ran.stdout.split('\n')[1:-1])
    filled += len(want) > 0
    if ran.returncode or got != want:
        bad += 1
        print('BAD', more, text, '\n ', len(got), [r for r in got if r not in want][:3], '\n ', len(want), [r for r in want if r not in got][:3], ran.stderr[:300], flush=True)
print(f'{seed}: {rounds} queries, {filled} with rows, {refused} refused by DuckDB, {bad} bad')
sys.exit(bad > 0 or filled * 4 < rounds)
