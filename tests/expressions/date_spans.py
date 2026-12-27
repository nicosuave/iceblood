"""date_spans.py BIN [SEED [N]]: N random comparisons of date_trunc, year() and casts of a DATE or TIMESTAMP column with constants, on and
off the boundaries, against DuckDB. Among the values are NULL, infinities, years before 1 and after 9999, and the last and first
microseconds of months. No hours and shorter units of a DATE: there DuckDB 2.0.1 rewrites `<>` wrongly. For `exact_span` in pkg/engine/span.blood, which gives such a filter to the scan as a range of the column."""
import csv
import io
import os
import random
import subprocess
import sys
import tempfile

import duckdb

binary = os.path.abspath(sys.argv[1])
seed = int(sys.argv[2]) if len(sys.argv) > 2 else 1
rounds = int(sys.argv[3]) if len(sys.argv) > 3 else 200
rng = random.Random(seed)
folder = tempfile.TemporaryDirectory()
con = duckdb.connect()
odd = ["'infinity'", "'-infinity'", "'0044-03-15 (BC) 01:00:00'", "'0001-01-01'", "'9999-12-31 23:59:59.999999'", "'12000-01-01'", "'1969-12-31 23:59:59.999999'", "'1970-01-01'", "'1582-10-04'"]
ends = [f"'{y}-{m:02}-01'::timestamp - to_microseconds({k})" for y in (1999, 2000, 2024, 2025) for m in range(1, 13) for k in (0, 1, -1)]
con.execute(f"""create table t as select row_number() over () id, v::timestamp ts, v::timestamp::date d, id % 5 g from (
    select timestamp '2023-12-20' + to_seconds(i * 8641) v, i id from range(12000) r(i) union all select null, 1 from range(50)
    union all select unnest([{', '.join(f'({x})::timestamp' for x in odd + ends)}]), 3)""")
con.execute(f"copy (from t) to '{folder.name}/t.parquet' (row_group_size 2048)")


def constant():
    if rng.random() < .1:
        return rng.choice(["'infinity'", "'0001-01-01'", "'9999-01-01'", "'9998-12-01'", "'1970-01-01'", "'0044-03-01 (BC)'"])
    day = f"{rng.choice([1999, 2000, 2023, 2024, 2024, 2025, 2026])}-{rng.choice([1, 1, 4, 7, 10, 12, rng.randrange(1, 13)]):02}-{rng.choice(['01', '01', '01', '15', '29' if rng.random() < .1 else '28'])}"
    return f"'{day}{rng.choice(['', '', '', ' 03:00:00', ' 00:00:00.000001'])}'"


def comparison():
    c = rng.choice(['ts', 'ts', 'd'])
    if rng.random() < .2:
        f, v = f'year({c})', lambda: str(rng.choice([1, 1969, 1999, 2024, 2025, 9999, 12000]))
    else:
        units = ['year', 'quarter', 'month', 'month', 'week', 'day', 'decade'] + (['hour', 'minute', 'second'] if c == 'ts' else [])
        f = rng.choice([f"date_trunc('{u}', {c})" for u in units] + [f'{c}::date', f'{c}::timestamp'])
        v = lambda: f"{rng.choice(['timestamp', 'timestamp', 'date'])} {constant()}"
    if rng.random() < .15:
        return f'{f} between {v()} and {v()}'
    if rng.random() < .15:
        return f'{f} in ({v()}, {v()})'
    op = rng.choice(['=', '=', '<', '<=', '>', '>=', '<>', 'is distinct from'])
    return f'{f} {op} {v()}' if rng.random() < .8 else f'{v()} {op} {f}'


bad = refused = empty = 0
for _ in range(rounds):
    where = comparison() if rng.random() < .7 else f"{comparison()} {rng.choice(['and', 'or'])} {rng.choice([comparison(), 'g = 3', 'not ' + comparison()])}"
    q = f"select {rng.choice(['count(*), sum(id)', 'count(*), min(id), max(id)', 'count(*)', 'count(ts)'])} from T where {where}"
    try:
        want = [['' if v is None else str(v) for v in row] for row in con.execute(q.replace('from T', 'from t')).fetchall()]
    except duckdb.Error:
        refused += 1
        continue
    p = subprocess.run([binary, '--no-init', '--mode', 'csv', q.replace('from T', f"from '{folder.name}/t.parquet'")], capture_output=True, text=True)
    got = [['' if v == 'NULL' else v for v in row] for row in csv.reader(io.StringIO(p.stdout))][1:]
    empty += want[0][0] == '0'
    if p.returncode or got != want:
        bad += 1
        print('BAD', q, got, want, p.stderr[:200], flush=True)
print(f'seed {seed}: {rounds} queries, {refused} refused by DuckDB, {empty} without rows, {bad} bad')
sys.exit(bool(bad))
