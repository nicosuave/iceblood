# windows.py BIN [REGEX]: milliseconds of 28 window functions by 4 partitionings and without one, over 2 million generated rows, 4 threads each:
# iceblood, DuckDB and the ratio, worst first. A minute and a half.
import os, re, subprocess, sys, tempfile, time
import duckdb

BIN, only = os.path.abspath(sys.argv[1]), re.compile(sys.argv[2] if len(sys.argv) > 2 else '')
db = duckdb.connect(); db.execute('SET threads = 4')
path = os.path.join(tempfile.gettempdir(), 'iceblood-windows.parquet')
if not os.path.exists(path):
    db.execute(f"""COPY (SELECT i id, (hash(i) % 200000)::BIGINT customer, (i // 8 + (hash(i, 1) % 50)::BIGINT) session, (hash(i, 2) % 5000)::INTEGER product,
        'category ' || hash(i, 3) % 20 category, ['view', 'click', 'cart', 'purchase'][(1 + hash(i, 4) % 4)::BIGINT] event, '/page/' || hash(i, 5) % 3000 page,
        TIMESTAMP '2026-01-01' + to_microseconds(i * 1300000 + (hash(i, 6) % 60000000)::BIGINT) ts, (hash(i, 7) % 50000 / 100)::DECIMAL(10, 2) price,
        (1 + hash(i, 8) % 9)::INTEGER quantity FROM range(2000000) t(i)) TO '{path}'""")
CALLS = """row_number() OVER (P O)|rank() OVER (P ORDER BY price)|dense_rank() OVER (P ORDER BY quantity)|percent_rank() OVER (P ORDER BY price)
cume_dist() OVER (P ORDER BY price)|ntile(4) OVER (P O)|lag(price) OVER (P O)|lead(page, 2) OVER (P O)|first_value(product) OVER (P O)
last_value(page) OVER (P O)|nth_value(price, 3) OVER (P O)|sum(price) OVER (P O)|sum(price) OVER (P)|count(*) OVER (P ORDER BY ts::DATE)
avg(price) OVER (P O ROWS BETWEEN 3 PRECEDING AND 3 FOLLOWING)|max(price) OVER (P O ROWS BETWEEN 20 PRECEDING AND CURRENT ROW)
min(ts) OVER (P O ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING)|lag(price IGNORE NULLS) OVER (P O)
sum(quantity) OVER (P ORDER BY ts RANGE BETWEEN INTERVAL 1 HOUR PRECEDING AND CURRENT ROW)|count(DISTINCT product) OVER (P)|median(price) OVER (P)
string_agg(event, ',') OVER (P O ROWS BETWEEN 2 PRECEDING AND CURRENT ROW)|sum(price) FILTER (event = 'purchase') OVER (P O)
arg_max(product, price) OVER (P)|any_value(page) OVER (P)|first(event ORDER BY ts) OVER (P)
stddev(price) OVER (P O ROWS BETWEEN 10 PRECEDING AND CURRENT ROW)|median(price) OVER (P O ROWS BETWEEN 10 PRECEDING AND CURRENT ROW)"""
rows = []
for p in ['PARTITION BY customer', 'PARTITION BY category', 'PARTITION BY session', 'PARTITION BY product', '']:
    for f in re.split(r'[|\n]', CALLS):
        call = re.sub(r'\bO\b', 'ORDER BY ts, id', re.sub(r'\bP\b', p, f))
        if not only.search(call): continue
        q = f"SELECT count(x), max(x) FROM (SELECT {call} x FROM '{path}')"
        theirs = []
        for _ in range(2): start = time.time(); db.execute(q).fetchall(); theirs.append((time.time() - start) * 1000)
        run = subprocess.run([BIN, '--no-init', '--workers', '4', '--repeat', '2', q], capture_output=True, text=True)
        ours = [int(x) / 1000 for x in re.findall('time_us=([0-9]+)', run.stdout + run.stderr)]
        if run.returncode or not ours: sys.exit(f'{q}: {run.stderr[:300]}')
        rows.append((min(ours) / min(theirs), min(ours), min(theirs), call))
print('ratio iceblood  DuckDB')
for r, o, d, call in sorted(rows, reverse=True): print(f'{r:5.2f} {o:8.1f} {d:7.1f} {call}')
print(f'{len(rows)} calls, {sum(r[0] > 1.05 for r in rows)} more than 5% behind DuckDB')
