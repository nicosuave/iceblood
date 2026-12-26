#!/usr/bin/env python3
"""Compares iceblood with DuckDB on CSV and JSON files whose values don't fit their column's type or the query's format.

    misfits.py BINARY SEED N

Each of N files has a column of numbers near the limits of the integer types, FLOAT and small decimals, or of dates or
timestamps in the order of a random format, with some in another one, and is read with given types or formats, with and without
ignore_errors. JSON keys are written in any case and with escapes. A query that both engines refuse counts as equal.
"""
import json, os, random, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
import duckdb, subprocess

B, SEED, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
TYPES = ['TINYINT', 'SMALLINT', 'INTEGER', 'BIGINT', 'UTINYINT', 'USMALLINT', 'UINTEGER', 'UBIGINT', 'FLOAT', 'DOUBLE', 'DECIMAL(3,1)', 'DECIMAL(9,0)', 'DECIMAL(18,4)']
DATES = ['%Y-%m-%d', '%Y-%d-%m', '%d-%m-%Y', '%m/%d/%Y', '%Y%m%d']
CLOCKS = ['%H:%M:%S', '%S:%M:%H', '%H.%M.%S', '%M:%H:%S', '%H:%M']


def number(r):
    k = r.random()
    if k < .5: return str(r.choice([1, -1]) * (2 ** r.choice([7, 8, 15, 16, 31, 32, 63, 64]) + r.randrange(-2, 3)))
    if k < .7: return str(r.randrange(-130, 131))
    return r.choice(['1e39', '-3.5e38', '3.4028234e38', '1e300', '0.5', '1.5', '2.5', '99.95', '-99.96', '1e2', '12.25', '1e-50'])


def moment(r, form):
    for k, v in [('%Y', '%04d' % r.randrange(1990, 2030)), ('%m', '%02d' % r.randrange(1, 13)), ('%d', '%02d' % r.randrange(1, r.choice([13, 29]))),
                 ('%H', '%02d' % r.randrange(24)), ('%M', '%02d' % r.randrange(r.choice([24, 60]))), ('%S', '%02d' % r.randrange(r.choice([24, 60])))]:
        form = form.replace(k, v)
    return form


def case(i, folder):
    r = random.Random(SEED * 1_000_003 + i)
    rows = r.choice([1, 2, 5, 40, 3000])
    kind, csv, lax = r.choice(['number', 'date', 'timestamp']), r.random() < .5, r.random() < .7
    options = ['ignore_errors = true'] if lax else []
    odd = r.choice([0, 0, .02, .3])
    if kind == 'number':
        typ = r.choice(TYPES)
        easy = r.random() < .3
        values = [str(r.randrange(100)) if easy and r.random() > odd else number(r) for _ in range(rows)]
    else:
        form, other = (r.choice(DATES) for _ in range(2))
        if kind == 'timestamp': form, other = form + ' ' + r.choice(CLOCKS), other + ' ' + r.choice(CLOCKS)
        typ = kind.upper()
        values = [moment(r, other if r.random() < odd else form) for _ in range(rows)]
        options.append(f"{'dateformat' if kind == 'date' else 'timestampformat'} = '{form}'")
    given = kind == 'number' or r.random() < .5
    path = os.path.join(folder, f"{i}.{'csv' if csv else 'json'}")
    if csv:
        end = r.choice(['\n', '\r\n'])
        text = 'a,b' + end + ''.join(f'{v},{k}{end}' for k, v in enumerate(values))
        if given: options.append(f"types = {{'a': '{typ}'}}")
        options.append('header = true')
    else:
        text, loose = '', r.random() < .5
        for k, v in enumerate(values):
            key = r.choice(['a', 'A', '\\u0061', '\\u0041']) if loose else 'a'
            text += f'{{"{key}": {v if kind == "number" else json.dumps(v)}, "b": {k}}}\n'
        if loose: options.append('case_insensitive_keys = true')
        if given: options.append(f"columns = {{'a': '{typ}', 'b': 'BIGINT'}}")
    with open(path, 'w', newline='') as f: f.write(text)
    sql = f"SELECT b, a::VARCHAR AS a, typeof(a) AS t FROM read_{'csv' if csv else 'json'}('{path}', {', '.join(options)}) ORDER BY ALL"
    try: want = [tuple('NULL' if v is None else str(v) for v in row) for row in duckdb.connect().execute(sql).fetchall()]
    except duckdb.Error as e: want = 'refused: ' + str(e)[:150]
    done = subprocess.run([B, '--no-init', '--folder', folder, "COPY (" + sql + f") TO '{path}.out' (FORMAT csv, HEADER false, DELIMITER '|', NULL 'NULL')"], capture_output=True, text=True, timeout=60)
    if done.returncode: got = 'refused: ' + (done.stderr or done.stdout)[:150]
    else:
        with open(path + '.out') as f: got = [tuple(line.rstrip('\n').split('|')) for line in f]
    if isinstance(want, str) and isinstance(got, str) or want == got: return isinstance(want, str), None
    # DuckDB takes some dates for ones with an offset and then can't read them.
    if isinstance(want, str) and 'TIMESTAMP WITH TIME ZONE' in str(got) and not given: return True, None
    first = next((x for x in zip(want, got) if x[0] != x[1]), (len(want), len(got))) if isinstance(want, list) and isinstance(got, list) else (want if isinstance(want, str) else want[:2], got if isinstance(got, str) else got[:2])
    return False, f'{sql}\n  duckdb:   {first[0]}\n  iceblood: {first[1]}'


with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(4) as pool:
    told = list(pool.map(lambda i: case(i, folder), range(N)))
wrong = [w for _, w in told if w]
for w in wrong[:10]: print(w)
print(f'{N} files, {sum(r for r, _ in told)} refused by both, {len(wrong)} different')
sys.exit(1 if wrong else 0)
