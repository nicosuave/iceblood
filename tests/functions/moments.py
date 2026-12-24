"""moments.py BINARY SEED ROUNDS: STRFTIME, STRPTIME and casts between text and dates or timestamps, with random formats over
4,000 random values at a time, compared with DuckDB row by row. Texts are written by DuckDB, and some are then damaged."""
import random, subprocess, sys, tempfile, duckdb
B, SEED, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]); R = random.Random(SEED); D = tempfile.mkdtemp().replace('\\', '/')
c = duckdb.connect(); c.sql("set timezone = 'UTC'"); c.sql(f'select setseed({R.random()})')
WRITE = ['%Y', '%m', '%d', '%H', '%M', '%S', '%f', '%g', '%n', '%y', '%j', '%a', '%b', '%A', '%B', '%p', '%I', '%w', '%u', '%U', '%W', '%V', '%G', '%-d', '%-m', '%-H', '%-I', '%-M', '%-S', '%-j', '%-y', '%c', '%x', '%X', '%%']
READ = ['%Y', '%m', '%d', '%H', '%M', '%S', '%b', '%B', '%y', '%-d', '%j', '%%']
USUAL = ['%Y-%m-%d', '%Y-%m-%d %H:%M:%S', '%Y-%m-%dT%H:%M:%S.%f', '%d/%b/%Y:%H:%M:%S', '%Y%m%d', '%Y-%m-%d %H:%M', '%d.%m.%Y', '%m/%d/%Y %H', '%H:%M', '%Y-%m', '%H:%M:%S.%f']
MARKS = ['-', '/', ' ', ':', '.', '', 'T', ', ', ' at ', '  ', '', 'x']
def form(parts):
    if R.random() < .4: return R.choice(USUAL)
    return ''.join(R.choice(parts) + R.choice(MARKS) for _ in range(R.randint(1, 6))) + (R.choice(['.%f', '%f', ' ', '']) if parts is READ else '')
def moments():
    lo, hi = R.choice([('1969-11-01', '1970-02-01'), ('2024-01-01', '2024-12-31'), ('2024-03-01', '2024-03-03'), ('0001-01-01', '9999-12-31'), ('9990-01-01', '10010-01-01'), ('1677-10-01', '2262-01-01')])
    to = R.choice(['day', 'hour', 'minute', 'second', 'millisecond', 'microseconds'])
    v = f"date_trunc('{to}', timestamp '{lo}' + to_microseconds((random() * date_diff('microseconds', timestamp '{lo}', timestamp '{hi}'))::bigint))"
    if R.random() < .15: v = f"case when random() < .1 then timestamp '0044-03-15 (BC) 12:00:01' + to_days((random() * 900)::int) else {v} end"
    return v if R.random() < .5 else f'case when random() < .9 then {v} end'
def damaged(t):
    # Another letter in place of one, one more, one less, or blanks around it.
    k = '(1 + random() * (length(s) + 1))::int'
    return f"""select i, case when r < .75 then s when r < .82 then left(s, k - 1) || substr('0123456789-:. TxZ+/', 1 + (random() * 19)::int, 1) || substr(s, k + 1)
        when r < .87 then left(s, k) || substr('0123456789 ', 1 + (random() * 11)::int, 1) || substr(s, k + 1) when r < .92 then left(s, k - 1) || substr(s, k + 1) when r < .95 then ' ' || s || '  '
        when r < .96 then 'epoch' when r < .98 then s || '+02' else s || 'Z' end as s from (select *, random() as r, {k} as k from ({t}))"""
def ours(q):
    p = subprocess.run([B, f"copy ({q}) to '{D}/o.parquet'"], capture_output=True, text=True)
    if p.returncode: return p.stderr.strip()
    return c.sql(f"select * from '{D}/o.parquet' order by i").fetchall()
bad = refused = 0
for n in range(N):
    t = f'{D}/t.parquet'; plain = R.random() < .5
    if R.random() < .5:
        f = form(WRITE); x = 't'
        try: c.sql(f"copy (select i, {moments()} as t from range(4000) r(i)) to '{t}' ({'dictionary_size_limit 1, ' if plain else ''}row_group_size 2048)")
        except duckdb.Error: refused += 1; continue
        q = [f"strftime(t, '{f}')", 't::varchar', 't::date::varchar', f"strftime(t::date, '{f}')", 't::timestamptz::varchar'] + ([f"strftime(t::timestamp_ns, '{f}')"] if R.random() < .2 else [])
    else:
        f = form(READ); w = R.choice([f, f, '%Y-%m-%d %H:%M:%S', '%Y-%m-%d', '%Y-%m-%d %H:%M:%S.%f'])
        try: c.sql(f"copy ({damaged(f'''select i, strftime({moments()}, '{w}') as s from range(4000) r(i)''')}) to '{t}' ({'dictionary_size_limit 1, ' if plain else ''}row_group_size 2048)")
        except duckdb.Error: refused += 1; continue
        q = [f"try_strptime(s, '{f}')", f"try_strptime(s, ['{f}', '{form(READ)}'])", 'try_cast(s as timestamp)', 'try_cast(s as date)', 'try_cast(s as timestamptz)']
    for e in q:
        s = f"select i, {e} as v from '{t}'"
        try: want = c.sql(f'select i, v::varchar as v from ({s}) order by i').fetchall()
        except duckdb.Error as x: want = 'DuckDB: ' + str(x)
        got = ours(f"select i, {'v::varchar as v' if 'strp' in e or 'try' in e else 'v'} from ({s})")
        if isinstance(want, str) or isinstance(got, str): refused += 1; same = isinstance(want, str) and isinstance(got, str)
        else: same = want == got
        if not same:
            bad += 1; print('BAD', e, 'plain' if plain else '')
            if isinstance(want, str) or isinstance(got, str): print('  ', str(want)[:150], '|', str(got)[:150])
            else:
                k = [i for i in range(len(want)) if want[i] != got[i]]; src = c.sql(f"select * from '{t}' where i = {want[k[0]][0]}").fetchall()
                print('  ', len(k), 'rows, such as', src, 'DuckDB', want[k[0]][1], 'ours', got[k[0]][1])
print(N, 'rounds', bad, 'bad', refused, 'refused'); sys.exit(bad > 0)
