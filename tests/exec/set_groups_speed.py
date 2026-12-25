# set_groups_speed.py DATA BIN [OTHER BIN...]: GROUPING SETS, ROLLUP, CUBE and several groupings of one table over the 16 million sales that survey.py makes in DATA, whose keys together
# are nearly unique or not, against DuckDB. Medians of 7 runs in one process, in ms, without the data cache.
import re, statistics, subprocess, sys, time
import duckdb

DATA, BINS = sys.argv[1], sys.argv[2:]
QUERIES = {
    'pair, item, ()': 'grouping sets ((shop, status), (item), ())',
    'three keys': 'grouping sets ((shop), (item), (cust))',
    'overlapping': 'grouping sets ((shop, status), (status, qty), (item))',
    'few groups': 'grouping sets ((shop), (status), (qty))',
    'rollup': 'rollup (shop, status, qty)',
    'cube': 'cube (shop, item)',
}

UNITED = ["select shop::varchar k, sum(amount) s, count(*) n from t group by shop", "select status, sum(amount), count(*) from t group by status", "select item::varchar, sum(amount), max(qty) from t group by item"]
ALIKE = {
    'union all': f"select count(*), sum(s), max(n) from ({' union all '.join(UNITED)})",
    'joined': "select a.n, b.n, c.n from (select count(*) n from (select shop, item % 10 from t group by all)) a, (select count(*) n from (select cust, sum(price) from t group by all having sum(price) > 100000)) b, (select max(n) n from (select item, count(*) n from t group by all)) c",
    'filtered': "select count(*), sum(s) from (select shop k, sum(amount) s from t where qty > 5 group by shop union all select item, sum(price)::decimal(20, 2) from t where qty > 5 group by item)",
}

con = duckdb.connect()
con.execute('set threads = 4; set parquet_metadata_cache = true')
print(f"{'':16}{'DuckDB':>9}" + ''.join(f'{b.split("/")[-1]:>12}' for b in BINS))
def written(by):
    keys = [k for k in ('shop', 'status', 'item', 'cust', 'qty') if re.search(rf'\b{k}\b', by)]
    return f"select count(*), sum(s), max(n) from (select {', '.join(keys)}, sum(amount) s, count(*) n from '{DATA}/sale.parquet' group by {by})"

for name, q in ({k: written(by) for k, by in QUERIES.items()} | {k: re.sub(r'\bt\b', f"'{DATA}/sale.parquet'", q) for k, q in ALIKE.items()}).items():
    times = []
    for _ in range(7):
        t = time.time(); want = con.execute(q).fetchall(); times.append((time.time() - t) * 1000)
    row = f'{name:16}{statistics.median(times):9.0f}'
    for b in BINS:
        p = subprocess.run([b, '--no-init', '--workers', '4', '--cache-memory', '0', '--repeat', '7', q], capture_output=True, text=True)
        ran = [int(x) / 1000 for x in re.findall(r'time_us=(\d+)', p.stderr)]
        row += f'{statistics.median(ran):12.0f}' if ran else f'  {p.stderr[-80:]!r}'
    print(row, flush=True)
