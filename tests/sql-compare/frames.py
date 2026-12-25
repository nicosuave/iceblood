# Quantiles, mode, DISTINCT lists and plain aggregates over frames of all three units, with offsets that are constants or
# come from columns, EXCLUDE and FILTER. Functions that take a row of the frame, with counts from columns and orders of their own, which end in
# id: DuckDB sorts more than 24 equal rows in any order. BIN SEED N
import collections, csv, datetime, io, os, random, subprocess, sys, tempfile, duckdb
B, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice
c = duckdb.connect()
work = tempfile.mkdtemp()
T = os.path.join(work, 't.parquet')
c.execute('select setseed(0.%d)' % (seed + 1))
# With many nulls, one side of a row has often nothing.
NULLS = C([.1, .1, .6])
# Offsets `o` are never null or negative, and `p` has nulls, which only RANGE takes.
c.execute(f"""copy (select i::bigint id, (random()*4)::bigint g, case when random()<{NULLS} then null else (random()*20)::bigint end k,
  case when random()<{NULLS} then null else (random()*300)::bigint end n, case when random()<.2 then null else round(random()*50, 2) end d,
  case when random()<{NULLS} then null else (random()*90)::decimal(9,2) end m, case when random()<{NULLS} then null else (random()*1e6)::decimal(30,4) end h,
  case when random()<{NULLS} then null else 'v'||(random()*12)::int end s, date '2024-01-01' + (random()*60)::int t,
  timestamp '2024-01-01' + to_minutes((random()*5000)::int) ts, (random()*2)::int i3, random()<.5 b,
  case when random()<.7 then (random()*4)::bigint else (random()*200)::bigint end o, case when random()<.2 then null else (random()*9)::bigint end p,
  round(random()*6, 1) q
  from range({C([60, 400, 1500])}) r(i)) to '{T}' (format parquet)""")
c.execute(f"create view t as from '{T}'")

def edge(unit, key, col):
    """An offset, and the word that follows it."""
    if unit != 'range': return C(['o', 'o', 'g', 'o + 1', 'i3']) if col else str(C([0, 1, 2, 5, 40, 300]))
    if key in ('t', 'ts'): return C(['to_days(o::int)', 'to_days(p::int)', 'to_months(i3)']) if col else C(["interval 3 day", "interval 1 month", "interval 0 day"])
    if key in ('d', 'm'): return C(['q' if key == 'd' else 'q::decimal(4, 1)', 'p', 'o', 'o + 0.25']) if col else C(['1.5', '4', '0'])
    return C(['p', 'o', 'p', 'g']) if col else C(['0', '1', '7', '50'])

def frame(unit, key):
    side = lambda: C(['preceding', 'following'])
    a = C(['unbounded preceding'] * 3 + ['current row', None, None, 'col', 'col'])
    z = C(['unbounded following', 'current row', 'current row', None, None, 'col', 'col'])
    x, y = side() if R.random() < .3 else 'preceding', side() if R.random() < .3 else 'following'
    if a in (None, 'col'): a = f'{edge(unit, key, a)} {x}'
    if z in (None, 'col'):
        if a == 'current row' or a.endswith('following') and a != 'unbounded following': y = 'following'
        z = f'{edge(unit, key, z)} {y}'
    if a.endswith('following') and z == 'current row': z = 'unbounded following'
    return f"{unit} between {a} and {z}{C([''] * 4 + [' exclude current row', ' exclude group', ' exclude ties'])}"

def over():
    unit = C(['rows', 'rows', 'range', 'groups'])
    key = C(['k', 'n', 'd', 'm', 't', 'ts', 'id'])
    down = lambda: C(['', ' desc']) + C(['', ' nulls first', ' nulls last'])
    order = key + down()
    if unit == 'rows' or unit == 'groups' and R.random() < .3: order += ', id' + C(['', ' desc'])
    p = C(['', 'partition by g ', 'partition by g ', 'partition by b, g ', 'partition by k '])
    return f'({p}order by {order} {frame(unit, key)})', unit == 'rows'

PLACES = ['first_value(n order by k, id)', 'last_value(n order by k desc, id)', 'nth_value(n, o order by k, id)', 'nth_value(n, p)', 'nth_value(n, p ignore nulls)', 'lag(n, o - 1, id)', 'lead(n, p, id)',
          'lead(n, o, id order by k, id)', 'lag(n, p order by k desc, id)', 'lag(n, o ignore nulls)', 'ntile(o + 1)', 'ntile(p + 1 order by k, id)', 'row_number(order by k, id)', 'rank(order by k)', 'cume_dist(order by k)',
          'list(n order by k, id)', 'list(distinct s order by s)', "string_agg(distinct s, '-' order by s desc)", 'min(n, 3)', 'max(n, g + 1)', 'arg_min(n, id, 2)', 'last(n order by k, id)', 'first(n order by k, id ignore nulls)']
SHARES = ['0.5', '0', '1', '0.1', '0.25', '0.99', '-0.2', '[0.1, 0.5, 0.9]', '[0.5]']
def call(w, settled):
    f = C([''] * 4 + [' filter (where b)'])
    x = C(['k', 'n', 'd', 'm', 't', 'ts', 'h', 'i3'])
    what = C(['median'] * 3 + ['disc'] * 3 + ['cont', 'cont'] + ['mode'] * 3 + ['list'] * 3 + ['join'] + ['plain'] * 6 + ['place'] * 4)
    if what == 'median': return f"median({C([x, x, 's'])}){f} over {w}", None
    if what == 'cont': return f'quantile_cont({x}, {C(SHARES)}){f} over {w}', None
    # DuckDB 2.0.1 gives wrong texts for a share below 0 of moving frames, unlike for lists of the same values.
    if what == 'disc': y = C([x, x, 's', 'b']); return f"quantile_disc({y}, {C([q for q in SHARES if y != 's' or q[0] != '-'])}){f} over {w}", None
    if what == 'mode': y = C(['k', 's', 'i3', 'n', 'm', 't', 'b']); return f'mode({y}){f} over {w}', f'list({y}){f} over {w}'
    if what == 'list': return f"list_sort(list(distinct {C([x, 's', 'b'])}){f} over {w})", None
    if what == 'join': return f"string_agg(distinct s, '-' order by s){f} over {w}", None
    if what == 'place' and settled: return f"{C(['first_value(n)', 'last_value(s)', 'nth_value(k, 2)', 'first_value(k ignore nulls)', 'last_value(d order by n, id)', *PLACES])} over {w}", None
    return f"{C(['sum(n)', 'sum(m)', 'count(*)', 'count(s)', 'min(d)', 'max(s)', 'round(avg(m), 6)', 'min(t)', 'count(distinct n)', 'sum(distinct k)', 'min(distinct k)', 'round(sum(distinct d), 5)', 'round(stddev(distinct n), 5)', 'round(avg(distinct m), 5)', 'round(sum(d), 6)', 'round(stddev(n), 6)', 'bit_xor(n)', 'max(h)'])}".replace('round(', 'ROUND(', 1), w + '|' + f

def expected(rows):
    """The most frequent values, the first of them first."""
    out = []
    for (i, l) in rows:
        n = collections.Counter(v for v in l or [] if v is not None)
        top = max(n.values(), default=0)
        out.append((i, [v for v in dict.fromkeys(l or []) if v is not None and n[v] == top] or [None]))
    return out

def show(v):
    if v is None or v == '' or v == 'NULL': return 'NULL'
    if isinstance(v, (list, tuple)): return '[' + ','.join(show(x) for x in v) + ']'
    if isinstance(v, bool): return str(v).lower()
    v = str(v).replace("'", '')
    if v[:1] == '[': return '[' + ','.join(show(x.strip()) for x in v[1:-1].split(',') if x.strip()) + ']'
    try: return '%.8g' % float(v)
    except ValueError: return (v.rstrip('0').rstrip('.') if '.' in v else v).removesuffix(' 00:00:00')

def ask(q):
    r = subprocess.run([B, '--no-init', *os.environ.get('OPTS', '').split(), q.replace('from t', f"from '{T}' t")], capture_output=True, text=True, timeout=120)
    return r, [x for x in csv.reader(io.StringIO(r.stdout))][1:]

ok = bad = refused = failed = 0
for _ in range(N):
    w, settled = over()
    f, more = call(w, settled)
    if more and '|' in more:
        w, fil = more.split('|')
        f = f"round({f[6:-4]}{fil} over {w}, 6)" if f.startswith('ROUND(') else f'{f}{fil} over {w}'
        more = None
    q = f'select id, {f} z from t order by id'
    try:
        want = expected(c.execute(f'select id, {more} z from t order by id').fetchall()) if more else [(i, [v]) for i, v in c.execute(q).fetchall()]
    except duckdb.Error as e:
        r, _ = ask(q)
        refused += 1
        if r.returncode == 0 and 'cannot be' in str(e): print('DuckDB refuses, not we:', str(e)[:100], q); bad += 1
        continue
    r, got = ask(q)
    n = 1 if settled else None
    wrong = r.returncode != 0 or len(got) != len(want) or [(g, w) for g, w in zip(got, want) if show(g[1]) not in [show(v) for v in w[1][:n]]]
    if wrong: bad += 1; print('BAD', q, r.stderr[-300:], wrong if wrong is True else wrong[:3], flush=True)
    else: ok += 1
print(seed, 'ok', ok, 'bad', bad, 'refused by DuckDB', refused)
sys.exit(bool(bad) or refused > N / 3)
