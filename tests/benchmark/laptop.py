"""laptop.py RUNS.csv [PEAKS.csv [LATER.csv LATER_PEAKS.csv]]: the tables of the laptop reports in docs/benchmarks, from every timed run
(engine,version,round,query,run,ms). A later session adds the engines that the first one lacks; those in both show how far the sessions agree.
Query times are medians over all runs; speedups are geometric means of the other engine's time divided by iceblood's."""
import csv, statistics, sys
from collections import defaultdict

NAMES = {
    'iceblood': 'iceblood', 'iceblood-no-data-cache': 'iceblood, no data cache', 'clickhouse-local': 'ClickHouse', 'quixote': 'Quixote, hand-written plans',
    'quixote-sql-open': 'Quixote, SQL', 'blood-sql': 'blood_sql', 'polars': 'Polars, hand-written plans',
    'duckdb-metadata-cache': 'DuckDB, metadata cache', 'duckdb': 'DuckDB', 'datafusion-own-pushdown': 'DataFusion, filter pushdown', 'datafusion': 'DataFusion'}
OURS, PLAIN = 'iceblood', 'iceblood-no-data-cache'



def read(path):
    into = defaultdict(list)
    for row in csv.DictReader(open(path)):
        into[row['engine'], row['query'], int(row['round'])].append(float(row['ms']))
    return into


runs = read(sys.argv[1])
later = read(sys.argv[3]) if len(sys.argv) > 3 else {}
both = {e for e, _, _ in runs} & {e for e, _, _ in later}
runs.update({k: v for k, v in later.items() if k[0] not in both})
queries = sorted({q for _, q, _ in runs}, key=lambda q: int(q[1:]))
rounds = sorted({r for _, _, r in runs})
engines = [e for e in NAMES if (e, queries[0], rounds[0]) in runs]
unknown = {e for e, _, _ in runs} - set(engines)
assert not unknown, unknown
for e in engines:
    for q in queries:
        assert {len(runs[e, q, r]) for r in rounds} == {3}, (e, q)

time = {(e, q): statistics.median(ms for r in rounds for ms in runs[e, q, r]) for e in engines for q in queries}
total = {e: sum(time[e, q] for q in queries) / 1000 for e in engines}
peak = defaultdict(float)
for path in sys.argv[2::2]:
    for row in csv.DictReader(open(path)):
        if path == sys.argv[2] or row['engine'] not in both:
            peak[row['engine']] = max(peak[row['engine']], float(row['peak_memory_gib']))


def speedup(other, ours):
    slower = [q for q in queries if time[other, q] < time[ours, q]]
    return statistics.geometric_mean(time[other, q] / time[ours, q] for q in queries), slower


print('| Engine | Total | Speedup | Speedup, no data cache | Peak memory |\n|---|---:|---:|---:|---:|')
for e in sorted(engines, key=total.get):
    cells = ['', ''] if e in (OURS, PLAIN) else ['%.2fx (slower on %d)' % (s, len(q)) for s, q in (speedup(e, OURS), speedup(e, PLAIN))]
    print(f'| {NAMES[e]} | {total[e]:.2f} s | {cells[0]} | {cells[1]} | {peak[e]:.1f} GiB |')

print('\nWhere iceblood is slower, by the time it loses:')
for ours in (OURS, PLAIN):
    for e in engines:
        if e not in (OURS, PLAIN):
            lost = sorted(speedup(e, ours)[1], key=lambda q: time[e, q] - time[ours, q])
            print(f'- {NAMES[ours]} against {NAMES[e]}: ' + (', '.join(f'{q} ({time[ours, q]:.0f} against {time[e, q]:.0f} ms)' for q in lost) or 'none'))

print('\n| Engine | ' + ' | '.join(f'Round {r}' for r in rounds) + ' | Spread |\n|---|' + '---:|' * (len(rounds) + 1))
for e in engines:
    each = [sum(statistics.median(runs[e, q, r]) for q in queries) / 1000 for r in rounds]
    print(f'| {NAMES[e]} | ' + ' | '.join(f'{t:.2f} s' for t in each) + f' | {100 * (max(each) / min(each) - 1):.1f}% |')
gaps = []
for e in engines:
    for q in queries:
        each = [statistics.median(runs[e, q, r]) for r in rounds]
        gaps.append((max(each) / min(each) - 1, NAMES[e], q))
print('\nLargest gaps between rounds: ' + ', '.join(f'{e} {q} {100 * g:.0f}%' for g, e, q in sorted(gaps, reverse=True)[:5]))

for e in both:
    again = sum(statistics.median(ms for r in rounds for ms in later[e, q, r]) for q in queries) / 1000
    print(f'{NAMES[e]} in the later session: {again:.2f} s, {100 * (again / total[e] - 1):+.1f}%')

fine = min(time.values()) < 10  # three digits where whole milliseconds are too coarse


def ms(t):
    return f'{t:,.0f}' if t >= 100 or not fine else f'{t:.1f}'


print('\n| Query | ' + ' | '.join(NAMES[e] for e in engines) + ' |\n|---|' + '---:|' * len(engines))
for q in queries:
    print(f'| Q{int(q[1:])} | ' + ' | '.join(ms(time[e, q]) for e in engines) + ' |')
