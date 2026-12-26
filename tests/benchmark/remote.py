"""remote.py RUNS.csv [LEFT_OUT_ENGINE..]: the tables of the SF10 reports in docs/benchmarks, from every run of the series on R2.
Cold times are medians over the rounds, warm times over all warm runs; speedups are geometric means of the other engine's time divided by iceblood's."""
import csv, statistics, sys
from collections import defaultdict

NAMES = {
    'iceblood': 'iceblood 0.1.2', 'iceblood-nocache': 'iceblood 0.1.2, no data cache', 'duckdb-parquet': 'DuckDB 2.0.1, Parquet files',
    'datafusion': 'DataFusion 56.0.0, Parquet files', 'polars': 'Polars 2.2.0', 'duckdb': 'DuckDB 2.0.1', 'clickhouse': 'ClickHouse 26.12.7.8',
    'datafusion-pushdown': 'DataFusion 56.0.0, Parquet files, filter pushdown'}
PLANS = ', hand-written plans'  # Polars has them for TPC-H; it runs the SQL text of TPC-DS
OURS, PLAIN = 'iceblood', 'iceblood-nocache'

runs, received, rounds, failed, suites = defaultdict(list), defaultdict(list), defaultdict(set), set(), set()
for row in csv.DictReader(open(sys.argv[1])):
    engine, query = row['engine'], int(row['query'])
    suites.add(row['suite'])
    rounds[engine, query].add(row['round'])
    if row['failed']:
        failed.add((engine, query))
        continue
    warm = [float(row[f'warm_{k}_ms']) for k in (1, 2, 3) if row[f'warm_{k}_ms']]
    runs[engine, query, 'cold'].append(float(row['cold_with_open_ms']))
    runs[engine, query, 'opened'].append(float(row['cold_ms']))
    runs[engine, query, 'warm'] += warm
    # Engines without a cache of data receive it again in every run of the process.
    again = engine in (PLAIN, 'polars', 'datafusion', 'datafusion-pushdown')
    received[engine, query].append(int(row['received_bytes']) / (1 + len(warm) if again else 1))
suite, = suites
if suite == 'tpch':
    NAMES['polars'] += PLANS
queries = sorted({q for _, q in rounds})
engines = [e for e in NAMES if any((e, q) in rounds for q in queries)]
others = [e for e in engines if e not in (OURS, PLAIN)]
assert {e for e, _ in rounds} == set(engines), 'an engine without a name'
assert len({len(rounds[e, q]) for e in engines for q in queries if (e, q) not in failed}) == 1, 'an engine or a query misses a round'
LEAVE_OUT = set(sys.argv[2:])  # engines, so that the others are compared on more queries
engines = [e for e in engines if e not in LEAVE_OUT]
others = [e for e in others if e not in LEAVE_OUT]
common = [q for q in queries if not any((e, q) in failed for e in engines)]
time = {k: statistics.median(v) for k, v in runs.items()}


def mean(engine, kind):
    return statistics.geometric_mean(time[engine, q, kind] for q in common)


others.sort(key=lambda e: mean(e, 'cold'))
engines = [e for e in (OURS, PLAIN) if e in engines] + others


def ratio(engine, ours, kind):
    return f'{mean(engine, kind) / mean(ours, kind):.2f}x'


print(f'{len(common)} of {len(queries)} queries run in every engine; failed: {sorted(f for f in failed if f[0] in engines) or "none"}\n')
print('| Engine | Cold | Cold without opening | Warm |\n|---|---:|---:|---:|')
for e in engines:
    if e in (OURS, PLAIN):
        print(f'| **{NAMES[e]}** | **{mean(e, "cold"):,.0f} ms** | **{mean(e, "cold"):,.0f} ms** (included) | **{mean(e, "warm"):,.0f} ms** |')
    else:
        print(f'| {NAMES[e]} | ' + ' | '.join(f'{mean(e, kind):,.0f} ms' for kind in ('cold', 'opened', 'warm')) + ' |')

print('\n| iceblood\'s speedup over | Cold | Cold without opening | Warm | Cold, no data cache | Warm, no data cache |\n|---|---:|---:|---:|---:|---:|')
for e in others:
    print(f'| {NAMES[e]} | ' + ' | '.join([ratio(e, OURS, kind) for kind in ('cold', 'opened', 'warm')] + [ratio(e, PLAIN, kind) for kind in ('cold', 'warm')]) + ' |')

print('\nWhere iceblood is slower (its time, the other):')
for kind in ('cold', 'opened', 'warm'):
    for ours in (OURS, PLAIN):
        for e in others:
            lost = [q for q in common if time[e, q, kind] < time[ours, q, kind]]
            if lost:
                print(f'- {kind}, {NAMES[ours]} against {NAMES[e]}, {len(lost)}: ' + ', '.join(f'Q{q} ({time[ours, q, kind]:.0f}, {time[e, q, kind]:.0f})' for q in lost))

print('\n| Engine | Round 1 | Round 2 | Round 3 | Warm, total | Received, cold |\n|---|---:|---:|---:|---:|---:|')
for e in engines:
    each = [sum(r) / 1000 for r in zip(*(runs[e, q, 'cold'] for q in common))]
    print(f'| {NAMES[e]} | ' + ' | '.join(f'{t:.1f} s' for t in each) + f' | {sum(time[e, q, "warm"] for q in common) / 1000:.1f} s | {sum(statistics.median(received[e, q]) for q in common) / 1e9:.1f} GB |')

print('\n| Query | Engine | Cold ms | Without opening ms | Warm ms | Received MB |\n|---|---|---:|---:|---:|---:|')
for q in queries:
    for e in engines:
        if (e, q) not in failed:
            opened = '' if e in (OURS, PLAIN) else f'{time[e, q, "opened"]:,.0f}'
            print(f'| Q{q} | {NAMES[e]} | {time[e, q, "cold"]:,.0f} | {opened} | {time[e, q, "warm"]:,.0f} | {statistics.median(received[e, q]) / 1e6:,.0f} |')
