"""laptop.py RUNS.csv PEAKS.csv [LATER.csv LATER_PEAKS.csv]..: the tables of the laptop reports in docs/benchmarks, from every timed run
(engine,version,round,query,run,ms); `-` for PEAKS.csv leaves peak memory out. Later sessions add engines or replace their rows. Runs of CONTROLS in them are controls and only show how far the sessions agree.
Query times are medians over all runs; speedups are geometric means of the other engine's time divided by iceblood's."""
import csv, statistics, sys
from collections import defaultdict

NAMES = {
    'iceblood': 'iceblood', 'iceblood-no-data-cache': 'iceblood, no data cache', 'clickhouse-server': 'ClickHouse, server', 'clickhouse-local': 'ClickHouse, clickhouse-local', 'quixote': 'Quixote, hand-written plans',
    'quixote-sql-open': 'Quixote, SQL', 'blood-sql': 'blood_sql', 'polars': 'Polars, hand-written plans',
    'duckdb-metadata-cache': 'DuckDB, metadata cache', 'duckdb': 'DuckDB', 'datafusion-own-pushdown': 'DataFusion, filter pushdown', 'datafusion': 'DataFusion',
    'pivot': 'Pivot', 'pivot-no-data-cache': 'Pivot, no decompressed pages', 'lakeserve': 'Lakeserve', 'lakeserve-no-data-cache': 'Lakeserve, no data cache', 'lakeserve-join-reuse': 'Lakeserve, keeps join tables'}
OURS, PLAIN = 'iceblood', 'iceblood-no-data-cache'
RENAMED = {'blood-sql-read-files': 'blood-sql'}  # with SET blood_sql.map_files = false



def read(path):
    into = defaultdict(list)
    for row in csv.DictReader(open(path)):
        into[RENAMED.get(row['engine'], row['engine']), row['query'], int(row['round'])].append(float(row['ms']))
    return into


CONTROLS = (OURS, PLAIN, 'duckdb', 'clickhouse-local')
REPEATED = 'duckdb-control'  # DuckDB again, in the second session of a file that joins two
runs, peaks, again = {}, {}, []
for path, peak_path in zip(sys.argv[1::2], sys.argv[2::2]):
    session = read(path)
    if control := {('duckdb', q, r): v for (e, q, r), v in session.items() if e == REPEATED}:
        session = {key: v for key, v in session.items() if key[0] != REPEATED}
        again.append((path, control))
    new = {e for e, _, _ in session} - (set(CONTROLS) & {e for e, _, _ in runs})
    if runs:
        again.append((path, session))
    runs = {key: v for key, v in runs.items() if key[0] not in new} | {key: v for key, v in session.items() if key[0] in new}
    highest = defaultdict(float)
    for row in csv.DictReader(open(peak_path)) if peak_path != '-' else ():
        engine = RENAMED.get(row['engine'], row['engine'])
        highest[engine] = max(highest[engine], float(row['peak_memory_gib']))
    peaks |= {e: highest[e] for e in new if e in highest}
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

def speedup(other, ours):
    slower = [q for q in queries if time[other, q] < time[ours, q]]
    return statistics.geometric_mean(time[other, q] / time[ours, q] for q in queries), slower


print('| Engine | Total | Speedup | Speedup, no data cache |' + (' Peak memory |' if peaks else '') + '\n|---|---:|---:|---:|' + ('---:|' if peaks else ''))
for e in sorted(engines, key=total.get):
    cells = ['', ''] if e in (OURS, PLAIN) else ['%.2fx (slower on %d)' % (s, len(q)) for s, q in (speedup(e, OURS), speedup(e, PLAIN))]
    print(f'| {NAMES[e]} | {total[e]:.2f} s | {cells[0]} | {cells[1]} |' + (f' {peaks[e]:.1f} GiB |' if e in peaks else ' |' if peaks else ''))

print('\nWhere iceblood is slower, by the time it loses:')
for ours in (OURS, PLAIN):
    for e in engines:
        if e not in (OURS, PLAIN):
            lost = sorted(speedup(e, ours)[1], key=lambda q: time[e, q] - time[ours, q])
            print(f'- {NAMES[ours]} against {NAMES[e]}: ' + (', '.join(f'{q} ({time[ours, q]:.1f} against {time[e, q]:.1f} ms)' for q in lost) or 'none'))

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

for path, session in again:
    for e in sorted({e for e, _, _ in session} & set(CONTROLS)):
        later = sum(statistics.median(ms for r in rounds for ms in session[e, q, r]) for q in queries) / 1000
        print(f'{NAMES[e]} as a control in {path}: {later:.2f} s, {100 * (later / total[e] - 1):+.1f}%')

fine = min(time.values()) < 10  # three digits where whole milliseconds are too coarse


def ms(t):
    return f'{t:,.0f}' if t >= 100 or not fine else f'{t:.1f}'


print('\n| Query | ' + ' | '.join(NAMES[e] for e in engines) + ' |\n|---|' + '---:|' * len(engines))
for q in queries:
    print(f'| Q{int(q[1:])} | ' + ' | '.join(ms(time[e, q]) for e in engines) + ' |')

# ClickHouse's times for the shortest queries are mostly overhead that a longer query hides.
for e in ('clickhouse-server', 'clickhouse-local'):
    if e in engines:
        for ours in (OURS, PLAIN):
            longer = [q for q in queries if time[e, q] >= 30]
            print(f'\n{NAMES[ours]} against {NAMES[e]} on the {len(longer)} queries of 30 ms or more: {statistics.geometric_mean(time[e, q] / time[ours, q] for q in longer):.2f}x', end='')
print()
