# shapes.py BIN [--rows N] [--workers N] [--only TEXT] [--runs N] [--queries FILE] [--compression NAME]: times the queries of shapes.sql, or of FILE beside it, warm, against DuckDB
# and ranks them by how many times as long iceblood takes. Says where results differ, too, but for the last digits of doubles.
# Makes its tables in $SHAPES_DATA or a folder for temporary files, once for each N, whatever the compression. Needs duckdb.
import argparse, csv, io, os, re, subprocess, sys, tempfile, time
import duckdb

a = argparse.ArgumentParser()
a.add_argument('bin'); a.add_argument('--rows', type=int, default=10_000_000); a.add_argument('--workers', type=int, default=4)
a.add_argument('--only', default=''); a.add_argument('--queries', default='shapes.sql'); a.add_argument('--runs', type=int, default=5)
a.add_argument('--compression', default='snappy')
a = a.parse_args()
D = os.path.join(os.environ.get('SHAPES_DATA', os.path.join(tempfile.gettempdir(), 'iceblood-shapes')), str(a.rows))
SQL = os.path.join(os.path.dirname(os.path.abspath(__file__)), a.queries)
TABLES = {
    'e': f"""select i id, (hash(i) % 200000)::bigint user_id, 'event_' || lpad(least(hash(i + 7) % 60, hash(i + 9) % 60)::varchar, 2, '0') event, timestamp '2026-01-01' + to_microseconds(i * (15552000000000 // {a.rows}) + (hash(i + 1) % 1000)::bigint) ts,
        (hash(i + 3) % 1000)::bigint amount, (hash(i + 4) % 40)::int country, (hash(i + 13) % 1000000007) / 1000000007.0::double score, 'https://example.com/p/' || (hash(i + 5) % 5000) || '?id=' || (hash(i + 6) % 1000) url,
        ts::timestamptz tz, '{{"plan":"plan_' || (hash(i + 8) % 5) || '","n":' || (hash(i + 10) % 1000) || ',"os":"' || ['ios', 'android', 'web'][(hash(i + 11) % 3)::int + 1] || '","nested":{{"x":' || (hash(i + 12) % 100) / 4.0 || '}}}}' props,
        list_transform(range((hash(i + 14) % 4)::bigint), lambda x: 'tag_' || (hash(i + x) % 20)) tags, list_transform(range((hash(i + 15) % 5)::bigint), lambda x: (hash(i + x) % 100)::bigint) nums, 'home>c' || (hash(i + 16) % 30) || '>p' || (hash(i + 17) % 300) path,
        (hash(i + 18) % 1000000 / 100)::decimal(12, 2) price, (hash(i + 19) % 10)::int qty, (hash(i + 20) % 30 / 100)::decimal(4, 2) disc, (hash(i + 21) % 1000000000)::hugeint * 10000000000000 big, (hash(i + 22) % 100000000)::varchar num,
        strftime(ts, '%Y-%m-%d %H:%M:%S') tst, case when hash(i + 23) % 10 = 0 then 'n/a' else (hash(i + 24) % 100000)::varchar end messy from range({a.rows}) t(i)""",
    'u': "select i::bigint user_id, date '2025-01-01' + (hash(i) % 400)::int signup, 'plan_' || (hash(i + 1) % 5) plan, 'user' || i || '@x.io' email from range(200000) t(i)",
    'p': "select (i % 40)::int country, timestamp '2025-12-31' + to_minutes((i // 40) * 30) ts, (hash(i) % 10000 / 100)::decimal(8, 2) price from range(350000) t(i)",
    'r': "select i id, (i % 40)::int country, timestamp '2026-01-01' + to_minutes(i * 259) lo, timestamp '2026-01-01' + to_minutes(i * 259 + 300) hi from range(1000) t(i)",
    # A web shop: customers, their sessions of about eight events a few seconds apart, offers for products and changes of their prices.
    's': f"""select i id, (hash(i // 8) % 200000)::int customer_id, (i // 8 + hash(i) % 2)::bigint session_id, ['page_view', 'page_view', 'page_view', 'product_view', 'product_view', 'product_view', 'search', 'add_to_cart', 'add_to_cart', 'checkout', 'purchase', 'signup'][(hash(i + 1) % 12)::int + 1] event,
        timestamp '2026-01-01' + to_seconds((i // 8 * (15000000 // ({a.rows} // 8 + 1) + 1) * 8 + hash(i // 8 + 2) % 86400 + i % 8 * 40 + hash(i) % 30)::bigint % 15552000) ts, (hash(i + 3) % 5000)::int product_id, 'category_' || (hash(i + 3) % 5000 % 20) category, (hash(i + 4) % 30000 / 100)::decimal(10, 2) price, (1 + hash(i + 5) % 3)::int quantity,
        ['direct', 'search', 'mail', 'social', 'partner'][(hash(i // 8 + 6) % 5)::int + 1] channel, ['web', 'ios', 'android'][(hash(i // 8 + 7) % 3)::int + 1] device, '/shop/' || (hash(i + 8) % 300) page,
        list_transform(range((1 + hash(i + 9) % 4)::bigint), lambda x: (hash(i + x) % 5000)::int) items, list_transform(range((1 + hash(i + 9) % 3)::bigint), lambda x: {{'sku': (hash(i + x) % 5000)::int, 'n': x::int}}) lines,
        '{{"campaign":"campaign_' || (hash(i // 8 + 10) % 50) || '","variant":"' || ['a', 'b'][(hash(hash(i // 8) % 200000) % 2)::int + 1] || '","discount":' || (hash(i + 11) % 40) / 2.0 || ',"cart":{{"size":' || (hash(i + 12) % 9) || '}},"tags":["t' || (hash(i + 13) % 10) || '","t' || (hash(i + 14) % 10) || '"]}}' props from range({a.rows}) t(i)""",
    'c': "select i::int customer_id, timestamp '2025-07-01' + to_hours((hash(i) % 4320)::bigint) signed_up, 'country_' || (hash(i + 1) % 30) country from range(200000) t(i)",
    'o': "select i id, (hash(i) % 5000)::int product_id, 'category_' || (hash(i) % 5000 % 20) category, timestamp '2026-01-01' + to_hours((hash(i + 1) % 4200)::bigint) starts, timestamp '2026-01-01' + to_hours((hash(i + 1) % 4200 + 72)::bigint) ends, (hash(i + 2) % 50)::int discount from range(20000) t(i)",
    'f': "select (i % 5000)::int product_id, timestamp '2025-12-31' + to_hours((i // 5000 * 90 + hash(i) % 80)::bigint) ts, (hash(i + 1) % 30000 / 100)::decimal(10, 2) price from range(250000) t(i)",
}
db = duckdb.connect()
db.execute(f"set threads = {a.workers}; set TimeZone = 'UTC'")
os.makedirs(D + '/none', exist_ok=True)
read = set(re.findall(r'\{([a-z])\}', re.sub(r'(?m)^--.*', '', open(SQL).read())))
for t, q in TABLES.items():
    if t not in read: continue
    if not os.path.exists(f'{D}/{t}.parquet'):
        db.execute(f"copy ({q}) to '{D}/{t}.part' (format parquet, compression {a.compression})")
        os.rename(f'{D}/{t}.part', f'{D}/{t}.parquet')


def told(v):
    """A value within a list or a struct as the shell writes it, not as Python does."""
    if v is None: return 'NULL'
    if isinstance(v, dict): return '{' + ', '.join(f'{told(k)}: {told(x)}' for k, x in v.items()) + '}'
    if isinstance(v, (list, tuple)): return '[' + ', '.join(told(x) for x in v) + ']'
    return str(v)


def plain(v):
    if isinstance(v, (dict, list)): v = told(v)
    if v is None or v in ('', 'NULL'): return 'NULL'
    # A map is {k=v} in the shell and a dict in Python.
    v = str(v).lower().replace("'", '').replace('=', ': ').replace('days, ', 'days ').replace('day, ', 'day ')
    if v.endswith('+00:00') or v.endswith('+00'): v = v.rsplit('+', 1)[0]
    return re.sub(r'-?\d+(\.\d+)?(e[-+]?\d+)?', lambda m: '%.8g' % float(m[0]), v)


rows = []
for line in open(SQL):
    if line.startswith('--') or ': ' not in line: continue
    name, q = line.strip().split(': ', 1)
    if a.only not in name: continue
    q = re.sub(r'\{([a-z])\}', lambda m: f"'{D}/{m[1]}.parquet'", q)
    took = []
    try:
        for _ in range(a.runs):
            begin = time.time(); want = db.execute(q).fetchall(); took.append(time.time() - begin)
            if sum(took) > 12: break
    except Exception as x: print('DUCKDB', name, str(x)[:200], flush=True); continue
    p = subprocess.run([a.bin, '--folder', D + '/none', '--workers', str(a.workers), '--repeat', str(a.runs), q], capture_output=True, text=True)
    ms = [int(x) / 1000 for x in re.findall(r'time_us=(\d+)', p.stdout + p.stderr)]
    if p.returncode or not ms: print('FAILED', name, p.stderr[-300:], flush=True); continue
    got = [tuple(plain(v) for v in r) for r in csv.reader(io.StringIO(re.sub(r'time_us=\d+\n?', '', p.stdout)))][1:]
    # Of repeated runs the last one's rows count.
    want = sorted(tuple(plain(v) for v in r) for r in want)
    same = sorted(got[-len(want):]) == want if want else True
    rows.append((min(ms) / (min(took) * 1000), min(ms), min(took) * 1000, name, '' if same or name.startswith(('approx', 'any_value')) else 'DIFFERS'))
    print(f'{rows[-1][0]:6.2f} {rows[-1][1]:8.0f} {rows[-1][2]:8.0f}  {name} {rows[-1][4]}', flush=True)
print(f'\n{a.rows} rows, {a.workers} workers, best of {a.runs}\n ratio iceblood   DuckDB')
for r in sorted(rows, reverse=True): print(f'{r[0]:6.2f} {r[1]:8.0f} {r[2]:8.0f}  {r[3]} {r[4]}')
