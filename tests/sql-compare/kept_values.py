"""kept_values.py BIN [SEED [N]]: N random queries with quantiles, min(x, n) and max(x, n) by group against DuckDB.

The aggregation keeps the values of these. The tables are Parquet in a temporary directory: 200,000 rows of whole numbers, decimals,
doubles with NaN and infinities, dates and times, with nulls, and keys with few or many values. Random shares, FILTERs, other
aggregates beside them, HAVING, joins below, approx_quantile against our own answer from sorted rows, ORDER BY with a limit, workers, memory limits that make it sort the rows instead,
and `--without kept-values`."""
import datetime
import random
import subprocess
import sys
import tempfile

import duckdb

binary = sys.argv[1]
seed = int(sys.argv[2]) if len(sys.argv) > 2 else 1
count = int(sys.argv[3]) if len(sys.argv) > 3 else 100
rng = random.Random(seed)
VALUES = {
    'a': '(hash(i, 1) % 1000)::int - 500',
    'b': '(hash(i, 2) % 4000000000000000000)::bigint - 2000000000000000000',
    'c': '(hash(i, 3) % 5)::smallint',
    'd': '((hash(i, 4) % 100000) / 100)::decimal(9, 2)',
    'e': '((hash(i, 5) % 1000000000) / 7)::decimal(18, 4)',
    'f': "case hash(i, 6) % 40 when 0 then 'nan'::double when 1 then '-inf'::double when 2 then 'inf'::double when 3 then -0.0 else (hash(i, 7) % 10007)::double / 13 - 300 end",
    'g': "date '1970-01-01' + (hash(i, 8) % 20000)::int",
    'h': "timestamp '2020-01-01' + to_microseconds((hash(i, 9) % 100000000000)::bigint)",
    'm': "time '00:00:00' + to_seconds((hash(i, 10) % 86400)::int)",
}
KEYS = ['k', 'l', 'm2', 't', 'k::hugeint * 100000000000000000000', 'k, l', 't, k', 'k % 3', 'i // 3', 'l, t']


def shown(v):
    if v is None:
        return 'NULL'
    if isinstance(v, bool):
        return str(v).lower()
    if isinstance(v, float):
        return f'{v:.12g}'
    if isinstance(v, (list, tuple)):
        return '[' + ', '.join(shown(x) for x in v) + ']'
    if isinstance(v, datetime.timedelta):
        # As an interval is written, where days are never made of hours.
        clock = str(v).split(', ')[-1]
        clock = '' if clock == '0:00:00' and v.days else clock if clock[2] == ':' else '0' + clock
        s = f'{v.days}day{"s" * (v.days != 1)}{clock}' if v.days else clock
    else:
        s = str(v)
    return s.rstrip('0').rstrip('.') if ':' in s and '.' in s else s


def read(text):
    """Numbers of our output, rounded as `shown` does."""
    out = []
    for x in text.replace('"', '').replace("'", '').replace('[', ' [ ').replace(']', ' ] ').replace(',', ' , ').split(' '):
        try:
            out.append(f'{float(x):.12g}' if '.' in x or 'e' in x else x)
        except ValueError:
            out.append(x)
    return ''.join(out)


with tempfile.TemporaryDirectory() as d:
    con = duckdb.connect()
    con.execute(f"copy (select k, 'name' || k as name from range(0, 50, 2) r(k)) to '{d}/dim.parquet' (format parquet)")
    for name, nulls in {'few': 0, 'some': 10, 'most': 2}.items():
        for part in range(2):
            values = [f'case when {nulls} > 0 and hash(i, 20 + {n}) % {max(nulls, 1)} = 0 then null else {e} end {c}' for n, (c, e) in enumerate(VALUES.items())]
            con.execute(f"""copy (select i, (hash(i, 13) % 50)::int k, case when hash(i, 15) % 9 > 0 then (hash(i, 14) % 700)::int end l, (hash(i, 16) % 60000)::bigint * 1000000007 m2,
                't' || hash(i, 17) % 90 t, {', '.join(values)} from range({part * 100000}, {(part + 1) * 100000}) r(i)) to '{d}/{name}{part}.parquet' (format parquet, row_group_size 40000)""")
    wrong = 0

    def one():
        x = rng.choice(list(VALUES))
        only = rng.choice(['', '', '', ' filter (where c < 2)', ' filter (where i % 7 = 0)', f' filter (where {rng.choice(list(VALUES))} is null)', ' filter (where i < 0)'])
        q = rng.choice(['0.5', '0', '1', '0.25', '0.99', '0.333'])
        return rng.choice([
            f'median({x})', f'median({x})', f'quantile_cont({x}, {q})', f'quantile_disc({x}, {q})', f'quantile_disc({x}, {q})', f'max({x}, {rng.choice([1, 2, 3, 16, 17])})',
            f'min({x}, {rng.choice([1, 2, 5])})', f'quantile_cont({x}, [0.1, {q}])', f'quantile_disc({x}, [{q}, 0.9, {q}])',
            f'mad({x})', f'mad({x})', f'approx_quantile({x}, {q})', f'approx_quantile({x}, [{q}, 0.6])',
        ]) + only

    def others():
        return rng.choice(['count(*)', 'sum(a)', 'min(b)', 'max(t)', 'count(distinct c)', 'avg(a)', 'count(d) filter (where a > 0)', 'sum(distinct c)', 'count(distinct t)', 'max(g)'])

    for n in range(count):
        t = f"'{d}/{rng.choice(['few', 'some', 'most'])}*.parquet'"
        where = rng.choice(['', '', '', ' where a > 0', ' where i > 150000', ' where i < 0'])
        key = rng.choice(KEYS)
        aggs = [one() for _ in range(rng.randint(1, 3))] + [others() for _ in range(rng.randint(0, 3))]
        rng.shuffle(aggs)
        listed = ', '.join(f'{a} v{i}' for i, a in enumerate(aggs))
        q = rng.choice([
            f'select {key}, {listed} from {t}{where} group by {key} order by all limit 400',
            f'select {key}, {listed} from {t}{where} group by {key} order by all limit 400',
            f'select {key}, {listed} from {t}{where} group by {key} having median(a) > 0 order by all limit 400',
            f'select count(*), count(v0), min(v0), max(v0) from (select {key}, {listed} from {t}{where} group by {key})',
            f'select name, {listed} from {t} join \'{d}/dim.parquet\' using (k){where} group by name order by all',
            f'select {key}, median(a) v from {t}{where} group by {key} order by v desc nulls last, {key} limit 7',
            f'select {key}, unnest(max(b, 2)) v from {t}{where} group by {key} order by all limit 400',
        ])
        if 'approx' in q:
            # DuckDB's are estimates, so ours by the other way.
            r = subprocess.run([binary, '--no-init', '--without', 'kept-values', q], capture_output=True, text=True)
            assert r.returncode == 0, (q, r.stderr)
            want = [x for x in r.stdout.splitlines()[1:] if not x.startswith('time_us')]
        else:
            want = [','.join(shown(v) for v in r) for r in con.execute(q).fetchall()]
        options = rng.choice([[], [], [], ['--memory', '40'], ['--memory', '12']]) + ['--workers', rng.choice('1249')] + rng.choice([[], [], [], [], ['--without', 'kept-values']])
        r = subprocess.run([binary, '--no-init', *options, q], capture_output=True, text=True)
        got = [read(x) for x in r.stdout.splitlines()[1:] if not x.startswith('time_us')]
        if r.returncode or got != [read(x) for x in want]:
            wrong += 1
            bad = next((i for i, (x, y) in enumerate(zip(got, [read(x) for x in want])) if x != y), 0)
            print(f'{options} {q}\n  ours   {len(got)} {got[bad:bad + 2]} {r.stderr[:300]}\n  DuckDB {len(want)} {want[bad:bad + 2]}')
    print(f'{count} queries, seed {seed}, {wrong} different')
    sys.exit(wrong > 0)
