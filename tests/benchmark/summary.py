"""summary.py PAGE...: the tables of geometric mean times in docs/benchmarks/README.md and the reports, from a page's per-query results.
Times are compared over the queries that all engines of a table answer. Without a page: tpch-sf10.md and tpcds-sf10.md."""
import math, os, re, sys

DOCS = os.path.join(os.path.dirname(os.path.abspath(__file__)), '../../docs/benchmarks')
NAMES = {'iceblood': 'iceblood', 'duckdb': 'DuckDB', 'clickhouse': 'ClickHouse'}


def geomean(xs):
    return math.exp(sum(map(math.log, xs)) / len(xs))


def results(page):
    """{query: {engine: (cold ms, warm ms)}}, without the queries that failed."""
    out = {}
    for line in open(page):
        c = [x.strip() for x in line.split('|')]
        if len(c) > 7 and re.fullmatch(r'Q\d+', c[1]) and c[2] in NAMES and c[3]:
            out.setdefault(c[1], {})[c[2]] = (int(c[3]), int(c[6]))
    return out


def table(got, engines):
    qs = [q for q in got if all(e in got[q] for e in engines)]
    print(f'\n{len(qs)} queries\n\n| Engine | Cold | Warm |\n|---|---:|---:|')
    ours = [geomean([got[q]['iceblood'][k] for q in qs]) for k in (0, 1)]
    for e in engines:
        cells = []
        for k in (0, 1):
            ms = geomean([got[q][e][k] for q in qs])
            wins = sum(got[q]['iceblood'][k] < got[q][e][k] for q in qs)
            cells.append(f'**{ms:,.0f} ms**' if e == 'iceblood' else f'{ms:,.0f} ms (iceblood {ms / ours[k]:.1f}x faster, on {wins} of {len(qs)})')
        print(f'| {"**iceblood**" if e == "iceblood" else NAMES[e]} | {" | ".join(cells)} |')


for page in sys.argv[1:] or [f'{DOCS}/tpch-sf10.md', f'{DOCS}/tpcds-sf10.md']:
    print(f'\n{os.path.basename(page)}', end='')
    got = results(page)
    every = [e for e in NAMES if any(e in r for r in got.values())]
    if any(len(r) < len(every) for r in got.values()):
        table(got, ['iceblood', 'duckdb'])
    table(got, every)
