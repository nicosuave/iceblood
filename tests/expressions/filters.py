# filters.py BIN [REGEX]: milliseconds of 120 filters below count(*) and a sum over 2 million generated rows, 4 threads each: iceblood,
# DuckDB and the ratio, worst first. About a minute.
import os, re, subprocess, sys, tempfile, time
import duckdb

BIN, only = os.path.abspath(sys.argv[1]), re.compile(sys.argv[2] if len(sys.argv) > 2 else '')
db = duckdb.connect(); db.execute('SET threads = 4')
path = os.path.join(tempfile.gettempdir(), 'iceblood-filters.parquet')
if not os.path.exists(path):
    db.execute(f"""COPY (SELECT i id, CASE WHEN hash(i, 9) % 20 > 0 THEN (hash(i) % 200000)::BIGINT END customer, (hash(i, 2) % 5000)::INTEGER product,
        'category ' || hash(i, 3) % 20 category, ['view', 'click', 'cart', 'purchase'][(1 + hash(i, 4) % 4)::BIGINT] event, ['web', 'app', 'view', 'cart'][(1 + hash(i, 14) % 4)::BIGINT] source,
        '/page/' || hash(i, 5) % 3000 page, md5(i::VARCHAR) token, 'order ' || i || ' of ' || ['red', 'green', 'blue'][(1 + hash(i, 10) % 3)::BIGINT] || ' shoes, size ' || hash(i, 11) % 50 note,
        TIMESTAMP '2026-01-01' + to_microseconds(i * 1300000 + (hash(i, 6) % 60000000)::BIGINT) ts, (hash(i, 7) % 50000 / 100)::DECIMAL(10, 2) price, hash(i, 12) % 1000000 / 997.0::DOUBLE score,
        (1 + hash(i, 8) % 9)::INTEGER quantity, [(hash(i, 20 + x) % 1000)::INTEGER FOR x IN range((hash(i, 13) % 5)::BIGINT)] items,
        {{'kind': 'k' || hash(i, 15) % 6, 'size': hash(i, 16) % 40, 'tags': ['t' || hash(i, 17) % 9, 't' || hash(i, 18) % 9]}}::JSON props FROM range(2000000) t(i)) TO '{path}'""")
PREDICATES = r"""page = '/page/17'|page LIKE '%17%'|page LIKE '%7'|page NOT LIKE '%2%'|page ILIKE '%GE/1%'|page > '/page/2'|page IN ('/page/1', '/page/2', '/page/3')
length(page) > 9|upper(page) = '/PAGE/17'|regexp_matches(page, '[0-9]{4}$')|split_part(page, '/', 3) = '17'|page[2:4] = 'pag'|reverse(page) LIKE '71%'
token LIKE '%abc%'|token LIKE 'ab%'|token LIKE '%ab'|token > 'f'|token BETWEEN '3' AND '4'|token = md5('77')|token IN (md5('7'), md5('77'), md5('777'))
length(token) = 32|upper(token) > 'F'|substr(token, 5, 2) = 'aa'|contains(token, 'dead')|starts_with(token, '00')|regexp_matches(token, '^[0-9]{8}')|token < page
note LIKE '%red%'|note LIKE '%red%size 1%'|note ILIKE '%GREEN%'|note NOT LIKE '%blue%'|note LIKE '%red%' OR note LIKE '%green%'|contains(note, 'blue shoes')|regexp_matches(note, 'size [0-4]?7$')
length(note) > 40|split_part(note, ' ', 4) = 'red'|replace(note, 'red', 'blue') LIKE '%blue%'|lower(note) LIKE '%shoes, size 9'|position('green' IN note) > 0|note <> category
event = 'purchase'|event IN ('purchase', 'view')|event = source|event <> source|event < source|event = 'view' AND source = 'web'|event = 'view' OR source = 'web'|event || source = 'viewweb'
category > 'category 3' AND category < 'category 7'|NOT (event = 'view' OR source = 'app')|CASE WHEN event = 'view' THEN price > 100 ELSE price > 300 END|event IS DISTINCT FROM 'view'
price > 400|price BETWEEN 10 AND 20|price * quantity > 2000|price > 100 AND quantity = 2|quantity IN (1, 3)|quantity IN (1, 3) OR category = 'category 3'|price::INTEGER = 100|round(price) = 100
price::VARCHAR LIKE '1%'|abs(price - 100) < 5|price > score|greatest(price, quantity) > 300|price % 10 = 0|price + quantity * 2 BETWEEN 100 AND 120
score > 500|score BETWEEN 1 AND 2|sqrt(score) < 5|score::INTEGER % 7 = 0|floor(score / 10) = 42|ln(score + 1) > 6|score IN (1, 2, 3)|round(score, 1) = 12.5
customer = 77|customer % 10 = 3|customer IS NULL|customer IS NOT NULL AND price < 50|coalesce(customer, 0) = 0|customer = product|customer < product|customer IN (SELECT product FROM T WHERE id < 1000)
customer NOT IN (SELECT product FROM T WHERE id < 1000)|(product, quantity) IN (SELECT product, quantity FROM T WHERE id < 5000)|EXISTS (SELECT 1 FROM T c WHERE c.id = t.customer AND c.price > 250)
id % 1000 = 1|id BETWEEN 1000 AND 500000|id IN (1, 5000, 1500000)|id & 7 = 3|price > (SELECT avg(price) FROM T)|price = (SELECT max(price) FROM T)|hash(id) % 100 = 0
ts >= TIMESTAMP '2026-01-20'|ts::DATE = DATE '2026-01-15'|extract(hour FROM ts) = 12|extract(dow FROM ts) IN (0, 6)|date_trunc('month', ts) = TIMESTAMP '2026-01-01'|month(ts) = 1|strftime(ts, '%Y-%m') = '2026-01'
ts::TIME > TIME '12:00:00'|ts + INTERVAL 1 DAY > TIMESTAMP '2026-01-20'|epoch(ts)::BIGINT % 60 = 0|date_diff('day', ts, TIMESTAMP '2026-01-31') < 7|ts::VARCHAR LIKE '2026-01-1%'
list_contains(items, 5)|len(items) > 2|items[1] = 7|list_has_any(items, [1, 2, 3])|list_has_all(items, [1, 2])|list_sum(items) > 2500|list_max(items) > 900|len(list_filter(items, lambda x: x > 500)) > 1|len(list_intersect(items, [1, 2, 3])) > 0
props->>'kind' = 'k3'|(props->>'size')::INTEGER > 30|props::VARCHAR LIKE '%k3%'|json_extract_string(props, '$.tags[0]') = 't4'|json_array_length(props->'tags') = 2|json_contains(props, '"t7"')|props->>'missing' IS NULL"""
rows = []
for p in re.split(r'[|](?![|])(?<![|][|])|\n', PREDICATES):
    if not only.search(p): continue
    for out in ['count(*)', 'sum(quantity)']:
        q = f"SELECT {out} FROM '{path}' t WHERE {p.replace('FROM T', f'FROM {chr(39)}{path}{chr(39)}')}"
        theirs = []
        for _ in range(3): start = time.time(); want = db.execute(q).fetchall(); theirs.append((time.time() - start) * 1000)
        run = subprocess.run([BIN, '--no-init', '--workers', '4', '--repeat', '3', '--mode', 'csv', q], capture_output=True, text=True)
        ours = [int(x) / 1000 for x in re.findall('time_us=([0-9]+)', run.stdout + run.stderr)]
        if run.returncode or not ours: sys.exit(f'{q}: {run.stderr[:300]}')
        if 'hash(' not in p and run.stdout.split('\n')[1] != ('NULL' if want[0][0] is None else str(want[0][0])): print('DIFFERS', q, run.stdout.split('\n')[1], want)
        rows.append((min(ours) / min(theirs), min(ours), min(theirs), f'{out:13} {p}'))
print('ratio iceblood  DuckDB')
for r, o, d, call in sorted(rows, reverse=True): print(f'{r:5.2f} {o:8.1f} {d:7.1f} {call}')
print(f'{len(rows)} queries, {sum(r[0] > 1.05 for r in rows)} more than 5% behind DuckDB')
