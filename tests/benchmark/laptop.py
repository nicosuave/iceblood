"""laptop.py [--short] SAMPLES.csv..: the tables of the laptop reports in docs/benchmarks, as Markdown, from every timed run
(engine,version,round,query,run,ms). --short prints only the table for docs/benchmarks/README.md: no counts, and one row where an engine has two builds or settings.
A query's time is the median over the rounds of each round's median; speedups are geometric means of the other engine's time divided by iceblood's."""
import csv, statistics, sys
from collections import defaultdict

OURS, PLAIN = 'iceblood', 'iceblood, no data cache'
# The row's name with its version, the short name of the other tables.
ROWS = {
    OURS: ('**iceblood {}**', 'iceblood'),
    PLAIN: ('**iceblood {}, no data cache**', 'iceblood, no data cache'),
    'clickhouse-server': ('ClickHouse {}, server', 'ClickHouse, server'),
    'clickhouse-local': ('ClickHouse {}, `clickhouse-local`', 'ClickHouse, `clickhouse-local`'),
    'quixote hand-written plans': ('Quixote {}, hand-written plans', 'Quixote, hand-written plans'),
    'quixote sql, from source': ('Quixote {}, SQL', 'Quixote, SQL'),
    'quixote sql, PyPI package': ('Quixote {}, SQL, PyPI package', 'Quixote, SQL, PyPI package'),
    'blood-sql-read-files': ('blood_sql {}', 'blood_sql'),
    'polars': ('Polars {}, hand-written plans', 'Polars, hand-written plans'),
    'duckdb-metadata-cache': ('DuckDB {}, metadata cache', 'DuckDB, metadata cache'),
    'duckdb': ('DuckDB {}', 'DuckDB'),
    'datafusion-pushdown': ('DataFusion {}, filter pushdown', 'DataFusion, filter pushdown'),
    'datafusion-own-pushdown': ('DataFusion {}, filter pushdown and reordering', 'DataFusion, filter pushdown and reordering'),
    'datafusion': ('DataFusion {}', 'DataFusion'),
    'pivot': ('Pivot {}, our macOS build', 'Pivot'),
    'pivot, no data cache': ('Pivot {}, our macOS build, no decompressed pages', 'Pivot, no decompressed pages'),
    'lakeserve': ('Lakeserve {}', 'Lakeserve'),
    'lakeserve, no data cache': ('Lakeserve {}, no data cache', 'Lakeserve, no data cache'),
    'lakeserve-join-reuse': ('Lakeserve {}, keeps join tables', 'Lakeserve, keeps join tables')}
NOT_COMPARABLE = 'lakeserve-join-reuse'  # the last row
REPORTS_ONLY = ('quixote sql, PyPI package', 'datafusion-own-pushdown', NOT_COMPARABLE)  # one of two rows for the same engine
RELEASES = {'669ff66e': '0.4.2'}

short = '--short' in sys.argv
runs, versions = defaultdict(list), {}
for path in (a for a in sys.argv[1:] if a != '--short'):
    for row in csv.DictReader(open(path)):
        runs[row['engine'], row['query'], int(row['round'])].append(float(row['ms']))
        versions[row['engine']] = RELEASES.get(row['version'], row['version'])
assert set(versions) <= set(ROWS), set(versions) - set(ROWS)
queries = sorted({q for _, q, _ in runs}, key=lambda q: int(q[1:]))
engines = [e for e in ROWS if e in versions]
rounds = {e: sorted({r for other, _, r in runs if other == e}) for e in engines}
most_rounds = range(max(map(len, rounds.values())))
for e in engines:
    for q in queries:
        assert {len(runs[e, q, r]) for r in rounds[e]} == {3}, (e, q)

median = {(e, q, r): statistics.median(runs[e, q, r]) for e in engines for q in queries for r in rounds[e]}
time = {(e, q): statistics.median(median[e, q, r] for r in rounds[e]) for e in engines for q in queries}
total = {e: sum(time[e, q] for q in queries) / 1000 for e in engines}


def table(header, rows, column='---:|'):
    print('| ' + ' | '.join(header) + ' |\n|---|' + column * (len(header) - 1))
    for row in rows:
        print(('| ' + ' | '.join(row) + ' |').replace('  ', ' '))
    print()


def lost(other, ours):
    """Queries on which iceblood is slower, the largest loss first."""
    return sorted((q for q in queries if time[other, q] < time[ours, q]), key=lambda q: time[other, q] - time[ours, q])


def speedup(other, ours):
    if other in (OURS, PLAIN):
        return ''
    mean = '%.2fx' % statistics.geometric_mean(time[other, q] / time[ours, q] for q in queries)
    return mean if short else f'{mean} (slower&nbsp;on&nbsp;{len(lost(other, ours))})'


def results():
    shown = [e for e in engines if not (short and e in REPORTS_ONLY)]
    for e in sorted(shown, key=lambda e: (e not in (OURS, PLAIN), e == NOT_COMPARABLE, total[e])):
        seconds = f'{total[e]:.2f}&nbsp;s'
        yield ROWS[e][0].format(versions[e]), f'**{seconds}**' if e in (OURS, PLAIN) else seconds, speedup(e, OURS), speedup(e, PLAIN)


def losses(other, ours, least=5, most=10):
    """The losses of at least `least` ms with both times, the rest counted; only the number where more than `most` would be named."""
    all_lost = lost(other, ours)
    named = [q for q in all_lost if time[ours, q] - time[other, q] >= least]
    if len(named) > most:
        return f'{len(all_lost)}, see the per-query times'
    cells = [f'Q{int(q[1:])} ({time[ours, q]:.0f} ms vs. {time[other, q]:.0f} ms)' for q in named]
    small = all_lost[len(named):]
    if small:
        cells.append((f'{len(small)}' if len(small) > 4 else ', '.join(f'Q{int(q[1:])}' for q in small)) + f' by less than {least} ms')
    return ', '.join(cells) or 'none'


table(('Engine', 'Total', 'Speedup', 'Speedup, no data cache'), results())
if short:
    sys.exit()

print('Slower on:\n')
table(('Engine', 'iceblood', 'iceblood, no data cache'), ((ROWS[e][1], losses(e, OURS), losses(e, PLAIN)) for e in engines if e not in (OURS, PLAIN)), '---|')

each = {e: [sum(median[e, q, r] for q in queries) / 1000 for r in rounds[e]] for e in engines}
table(('Engine', *(f'Round {i + 1}' for i in most_rounds)), ((ROWS[e][1], *(f'{each[e][i]:.2f}&nbsp;s' if i < len(each[e]) else '' for i in most_rounds)) for e in engines))
print('Totals differ by at most %.1f%% between rounds.\n' % max(100 * (max(t) / min(t) - 1) for t in each.values()))

fine = min(time.values()) < 10  # three digits where whole milliseconds are too coarse
table(('Query', *(ROWS[e][1].replace('`', '') for e in engines)), ((f'Q{int(q[1:])}', *(f'{t:,.0f}' if t >= 100 or not fine else f'{t:.1f}' for t in (time[e, q] for e in engines))) for q in queries))

# ClickHouse's times for the shortest queries are mostly overhead that a longer query hides.
for e in ('clickhouse-server', 'clickhouse-local'):
    if e in engines:
        longer = [q for q in queries if time[e, q] >= 30]
        print(f'Against {e} on the {len(longer)} queries of 30 ms or more: ' + ', '.join('%.2fx' % statistics.geometric_mean(time[e, q] / time[ours, q] for q in longer) for ours in (OURS, PLAIN)))
