"""Uneven inputs: branches of a UNION ALL, or files, of which some have a few rows and others 65,536 or more, so that one worker has little or
nothing while others share their tables. Grouping, DISTINCT, set operations, joins, windows and top-N over them, against DuckDB.
Usage: uneven.py BIN SEED N [KIND] (group, distinct, sets, join, window, top). Each query runs with two of 2, 4 and 16 workers, a quarter with little memory."""
import concurrent.futures as F, os, random, re, subprocess, sys, tempfile
import duckdb
B, SEED, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]); ONLY = sys.argv[4] if len(sys.argv) > 4 else None
SIZES = [1, 1, 2, 7, 40, 300, 2048, 2049, 30000, 65535, 65536, 65537, 131072, 200000]
LONG = 'a text that is long '
class Input:
    """A table of g (few values), b (few), v (many), n (many or few, with nulls), t (text of a number), e (many texts), x (double), u (unique)."""
    def __init__(s, r, dir, name, least=1, most=6):
        s.cards = {'g': r.choice([1, 2, 7, 40, 1000, 30000]), 'b': r.choice([1, 2, 3, 10, 64, 200]), 'v': r.choice([3000, 20000, 10**6, 10**9]),
                   'n': r.choice([5, 700, 10**5, 10**9]), 't': r.choice([1, 3, 50, 2000, 50000]), 'e': r.choice([20000, 10**6])}
        off = {c: r.choice([0, 0, -5, 10**6]) for c in 'gbvn'}; pre = {c: r.choice(['k', LONG]) for c in 'te'}
        s.pre = pre; parts = []
        for k in range(r.randint(max(2, least), most)):
            n = r.choice(SIZES) if k else r.choice([1, 1, 2, 7]); at = r.choice([0, 0, 1, 3, 99, 10**5])
            if k == 1: n = r.choice(SIZES[-5:])
            def num(c): return f"({at} + i * {r.choice([1, 7, 31, 2654435761 if s.cards[c] > 1000 else 1])}) % {s.cards[c]}"
            hot = r.random() < .2
            # Values that no other branch has are lost if the one worker that saw them is.
            alone = {c: r.choice([0, 0, 0, 500 + k]) if n < 50000 else 0 for c in 'gbvn'}
            cols = [f"({off[c] + alone[c]} + {'0' if hot and c == 'g' else num(c)})::bigint {c}" for c in 'gbv']
            cols.append(f"case when i % {r.choice([2, 5, 1000])} = {r.choice([0, 1])} then null else {off['n'] + alone['n']} + {num('n')} end::bigint n")
            cols += [f"'{pre[c]}' || ({num(c)})::bigint {c}" for c in 'te']
            cols += [f"(({num('v')}) % 100000)::double x", f"({k} * 1000000 + i)::bigint u"]
            parts.append(f"select {', '.join(cols)} from range({n}) r(i)")
        r.shuffle(parts)
        s.sql = '(' + ' union all '.join(parts) + ')'
        if r.random() < .5:
            os.makedirs(f'{dir}/{name}'); con = duckdb.connect(config={'threads': 1}); size = r.choice([2048, 20000, 122880])
            for i, p in enumerate(parts): con.execute(f"copy ({p}) to '{dir}/{name}/{i:02}.parquet' (row_group_size {size}{r.choice(['', ', dictionary_size_limit 1'])})")
            s.sql = f"read_parquet('{dir}/{name}/*.parquet')"
            if r.random() < .3: s.sql = f"(select * from read_parquet('{dir}/{name}/00.parquet') union all select * from read_parquet([{', '.join(repr(f'{dir}/{name}/{i:02}.parquet') for i in range(1, len(parts)))}]))"
    def number(s, c): return f"coalesce(substr({c}, {len(s.pre[re.search('[te]\\b(?!\\()', c)[0]]) + 1})::bigint, -1)"

def total(q, cols):
    """One row that tells apart what differs, whatever the order. Every column is a number."""
    mix = ' + '.join(f'coalesce({c}, -7)::hugeint * {p}' for c, p in zip(cols, (1, 1009, 9176, 65537, 104729, 1299709, 15485863)))
    return f"select count(*), {', '.join(f'count({c}), sum({c}::hugeint)' for c in cols)}, sum(({mix}) % 1000003) from ({q}) q({', '.join(cols)})"
def names(n): return [f'c{i}' for i in range(n)]
def where(r, a=''):
    return r.choice([''] * 5 + [f' where {a}b % 2 = 0', f' where {a}v % 10 < 3', f' where {a}n is not null', f' where {a}u >= 1000000', f' where {a}u % 1000 = 0'])

def group(r, A, C):
    keys = r.sample(['g', 'b', 't', 'n', 'v', 'e', 'v % 100', 'g + b', 'g % 3'], r.choice([0, 1, 1, 1, 2, 2, 3]))
    ags = ['count(*)', 'count(n)', 'sum(v)', 'min(n)', 'max(v)', 'min(u)', 'sum(n) filter (where b % 2 = 0)', *['count(distinct b)', 'count(distinct v)'] * 2, 'count(distinct g)', 'count(distinct n)', 'count(distinct t)', 'count(distinct e)', 'sum(distinct b)',
           'sum(distinct n)', 'sum(x)', 'round(avg(x) * 1000)', 'arg_min(v, u)', 'arg_max(b, u)', A.number('min(t)'), A.number('max(e)'), 'quantile_disc(v, 0.5)', 'median(u)::bigint', 'count(distinct v) filter (where n is not null)',
           'bit_xor(v)', 'len(list(v))', 'list_sum(list(distinct b))', 'length(string_agg(t))', 'count(distinct (b, t))', 'max(b) filter (where u % 7 = 0)', 'round(var_pop(b) * 100)', 'cardinality(histogram(b))']
    ags = r.sample(ags, r.randint(1, 5))
    shown = [A.number(k) if k in 'te' else k for k in keys]
    if keys and r.random() < .25:
        sets = r.choice(['rollup ({})', 'cube ({})', 'grouping sets (({}), ())', 'grouping sets (({}), (' + keys[0] + '), ())']).format(', '.join(keys))
        shown = [f'grouping({", ".join(keys)})'] + shown
    else: sets = ', '.join(keys)
    out = (shown + ags)[:7]
    q = f"select {', '.join(out)} from {A.sql} a{where(r)}" + (f' group by {sets}' if keys else '') + (r.choice(['', '', ' having count(*) > 1', ' having min(b) < 2']) if keys else '')
    return total(q, names(len(out)))
def distinct(r, A, C):
    ks = r.sample(['g', 'b', 'v', 'n', 't', 'e', 'x'], r.randint(1, 4)); out = [A.number(k) if k in 'te' else k + '::bigint' for k in ks]
    some = f"distinct on ({', '.join(ks)}) *" if r.random() < .3 else f"distinct {', '.join(ks)}"
    if '*' in some: out.append('u')
    return total(f"select {', '.join(out)} from (select {some} from {A.sql} a{where(r)}{' order by ' + ', '.join(ks) + ', u' if '*' in some else ''})", names(len(out)))
def sets(r, A, C):
    ks = r.sample(['g', 'b', 'v', 'n'], r.randint(1, 3)); op = r.choice(['union', 'except', 'intersect', 'except all', 'intersect all'])
    return total(f"select {', '.join(ks)} from {A.sql} a{where(r)} {op} select {', '.join(ks)} from {C.sql} c{where(r)}", names(len(ks)))
def join(r, A, C):
    kind = r.choice(['join', 'join', 'left join', 'right join', 'full join', 'semi', 'anti', 'mark', 'range', 'asof', 'grouped'])
    k = r.choice(['v', 'u', 'n', 'e', 'u', 'v']); l, m = A.sql, f"(select * from {C.sql} qualify row_number() over (partition by {k} order by u) <= 2)" if r.random() < .3 else f"(select * from {C.sql} z where {k} is not null)"
    on = f'a.{k} = c.{k}' + r.choice(['', '', ' and a.b = c.b', ' and a.v >= c.b'])
    if k in 'vne' and 'qualify' not in m: m = f"(select {k}, min(b) b, min(u) u, min(v) v, max(n) n from {C.sql} z group by {k})".replace(f'min({k}) {k}, ', '').replace(f', max({k}) {k}', '')
    if kind == 'semi': return total(f"select a.b, a.v, a.u from {l} a where {r.choice(['', 'not ', ''])}exists (select 1 from {m} c where {on})", names(3))
    if kind == 'anti': return total(f"select a.b, a.v, a.u from {l} a where a.{k} not in (select {k} from {C.sql} c where {k} is not null)", names(3))
    if kind == 'mark': return total(f"select a.b, a.u, case when a.{k} in (select {k} from {C.sql} c) then 1 when a.{k} in (select {k} from {C.sql} c) is null then 2 else 0 end from {l} a", names(3))
    if kind == 'range': return total(f"select a.b, a.u, c.u from (select * from {l} where u % 1000 < 3) a join (select * from {C.sql} where u % 1000 < 3) c on a.v between c.v and c.v + {r.choice([1, 100])} and a.u >= c.u", names(3))
    if kind == 'asof': return total(f"select a.b, a.u, c.u from {l} a asof {r.choice(['', 'left '])}join {C.sql} c on a.b = c.b and a.u >= c.u", names(3))
    if kind == 'grouped': return total(f"select a.g, count(*), sum(c.u), count(distinct c.b), count(distinct a.v) from {l} a join {m} c on {on} group by a.g", names(5))
    return total(f"select a.b, a.u, a.n, c.b, c.u from {l} a {kind} {m} c on {on}", names(5))
def window(r, A, C):
    fs = ['row_number() over w', 'sum(v) over w', 'lag(v, 2) over w', 'lead(b) over w', 'min(n) over w', 'max(v) over (partition by {p})', 'count(*) over (partition by {p})', 'first_value(u) over w', 'count(n) over (w rows between 3 preceding and 1 following)',
          'sum(v) over (w rows between unbounded preceding and 1 preceding)', 'rank() over (partition by {p} order by b)', 'dense_rank() over (partition by {p} order by v)', 'ntile(7) over w', 'max(u) over (partition by {p} order by v range between 100 preceding and current row)', 'last_value(n ignore nulls) over w', 'count(distinct b) over (partition by {p})']
    p = r.choice(['g', 'b', 't', 'n', 'e', 'g, b']); some = [f.format(p=p) for f in r.sample(fs, r.randint(1, 3))]
    part = r.choice([f'partition by {p}'] * 4 + ['']); q = f"select u, {', '.join(some)} from {A.sql} a{where(r)} window w as ({part} order by {r.choice(['', 'v, ', 'n desc nulls last, '])}u)"
    if r.random() < .3: q += f' qualify row_number() over w <= {r.choice([1, 3, 100])}'
    return total(q, names(len(some) + 1))
def top(r, A, C):
    lim = f"limit {r.choice([1, 10, 100, 2000, 70000])}" + r.choice(['', '', f' offset {r.choice([1, 50, 66000])}']); o = r.choice(['asc', 'desc']); nulls = r.choice(['first', 'last'])
    kind = r.random()
    if kind < .5:
        c = r.choice(['v', 'n', 'b', 't', 'e', 'x', 'g']); return total(f"select u, v, b from (select * from {A.sql} a{where(r)} order by {c} {o} nulls {nulls}, u {r.choice(['', 'desc'])} {lim})", names(3))
    k = r.choice(['g', 'v', 'n', 't', 'e', 'b']); ag = r.choice(['count(*)', 'sum(v)', 'max(u)', 'count(distinct b)', 'count(distinct v)', 'min(n)'])
    if kind < .85: return total(f"select {A.number(k).replace('substr(' + k, 'substr(k') if k in 'te' else 'k'}, s from (select {k} k, {ag} s from {A.sql} a{where(r)} group by {k} order by {r.choice(['s ' + o + ' nulls ' + nulls + ', ', ''])}k {o} nulls {nulls} {lim})", names(2))
    return total(f"select k from (select distinct {k if k not in 'te' else A.number(k)} k from {A.sql} a order by k {o} nulls {nulls} {lim})", names(1))
KINDS = {'group': group, 'distinct': distinct, 'sets': sets, 'join': join, 'window': window, 'top': top}

def one(seed):
    r = random.Random(seed); kind = ONLY or r.choice(['group', 'group', 'join', 'join', 'window', 'top', 'distinct', 'sets'])
    with tempfile.TemporaryDirectory(prefix='iceblood-uneven-') as dir:
        A, C = Input(r, dir, 'a'), Input(r, dir, 'c', most=4); q = KINDS[kind](r, A, C)
        con = duckdb.connect(config={'threads': 1, 'memory_limit': '1500MB', 'temp_directory': dir + '/spill'})
        try: want = ','.join('NULL' if v is None else str(v) for v in con.execute(q).fetchone())
        except duckdb.Error as e: return seed, kind, 'refused', q, str(e)[:300], ''
        con.close()
        for n in r.sample([2, 4, 16], 2):
            args = ['--workers', str(n)] + (['--memory', '120'] if r.random() < .25 else [])
            try: p = subprocess.run([B, '--no-init', *args, '--mode', 'csv', q], capture_output=True, text=True, timeout=120, env=dict(os.environ, TMPDIR=dir))
            except subprocess.TimeoutExpired: return seed, kind, 'slow', q, ' '.join(args), ''
            got = [l for l in p.stdout.splitlines()[1:] if l and not l.startswith('time_us')]
            if p.returncode: return seed, kind, 'failed', q, ' '.join(args), p.stderr.strip()[-300:]
            if got != [want]: return seed, kind, 'BAD', q, ' '.join(args) + ' got ' + str(got), 'want ' + want
    return seed, kind, 'ok', q, '', ''

if __name__ == '__main__':
    tally = {}; shown = 0
    with F.ThreadPoolExecutor(int(os.environ.get('JOBS', '3'))) as ex:
        for seed, kind, how, q, a, b in ex.map(one, range(SEED * 100000, SEED * 100000 + N)):
            tally[how] = tally.get(how, 0) + 1
            if how != 'ok' and shown < 12: shown += 1; print(f'{how} {seed} {kind} {a}\n  {b}\n  {q[:int(os.environ.get("WIDE", "1500"))]}')
    print(f'uneven {SEED}: {tally}')
    sys.exit(any(tally.get(k) for k in ('BAD', 'failed', 'slow')) or tally.get('refused', 0) > N / 10)
