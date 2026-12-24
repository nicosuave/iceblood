"""spilled_joins.py BIN [ROUNDS [SEED]]: random joins whose build sides don't fit in memory, against DuckDB.

Joins two or three tables of up to 300,000 rows by numbers, texts or both, with nulls, keys that repeat and keys that
most rows share, and ends in rows, groups, totals or the first rows. A table may be read a second time after it was a
build side, in a UNION ALL with a third table, or below a window. Each query runs with --memory of 2 to 64 MB. Says how
many of them wrote to disk, and stops at the first wrong answer."""
import collections
import csv
import io
import random
import re
import subprocess
import sys
import tempfile

import duckdb

binary = sys.argv[1]
rounds = int(sys.argv[2]) if len(sys.argv) > 2 else 200
rng = random.Random(int(sys.argv[3]) if len(sys.argv) > 3 else 1)
folder = tempfile.mkdtemp()
con = duckdb.connect()
con.execute('set enable_progress_bar=false; set threads=4')
SIZES = {'a': 300_000, 'b': 200_000, 'c': 120_000}
for name, n in SIZES.items():
    con.execute(f"""
        copy (select case when hash(i, 1) % 50 = 0 then null when hash(i, 2) % 10 = 0 then 7 + hash(i, 13) % 300 else hash(i, 3) % 400000 end::bigint as k,
                     case when hash(i, 4) % 60 = 0 then null else 't' || hash(i, 5) % 200000 end as t,
                     case when hash(i, 6) % 40 = 0 then null else '{name}-payload-' || hash(i, 7) % 150000 end as s,
                     (hash(i, 8) % 1000)::bigint as v, ((hash(i, 9) % 100000) / 100)::decimal(12, 2) as d, i::bigint as id,
                     (hash(i, 10) % 9)::bigint as g
              from range({n}) r(i)) to '{folder}/{name}.parquet' (format parquet, row_group_size 40000)""")
    con.execute(f"create view {name} as from '{folder}/{name}.parquet'")
WITH = 'with ' + ', '.join(f"{n} as (select * from '{folder}/{n}.parquet')" for n in SIZES)


def on(x, y):
    return rng.choice([f'{x}.k = {y}.k', f'{x}.t = {y}.t', f'{x}.k = {y}.k and {x}.g = {y}.g', f'{x}.t = {y}.t and {x}.v < {y}.v', f'{x}.id = {y}.id',
                       f'{x}.k = {y}.k and {x}.s < {y}.s', f'{x}.id = {y}.id and right({x}.s, 6) <> right({y}.s, 6)'])


def query():
    x, y, z = rng.sample('abc', 3)
    kind = rng.choice(['join', 'join', 'left join', 'right join', 'full join', 'semi join', 'anti join', 'in', 'not exists', 'mark'])
    names, where, source = [x, y], [], ''
    if kind in ('join', 'left join', 'right join', 'full join'):
        source = f'{x} {kind} {y} on {on(x, y)}'
    elif kind in ('semi join', 'anti join'):
        source, names = f'{x} {kind} {y} on {on(x, y)}', [x]
    else:
        source, names = x, [x]
        where.append({'in': f'{x}.k in (select k from {y})', 'not exists': f'not exists (select 1 from {y} where {on(x, y)})',
                      'mark': f'({x}.v < 300 or exists (select 1 from {y} where {y}.t = {x}.t))'}[kind])
    if rng.random() < .4:
        source += f' {rng.choice(["join", "left join"])} {z} on {on(x, z)}'
        names = names + [z]
    if rng.random() < .3:
        where.append(f'{x}.v < {rng.randrange(100, 1000)}')
    p, q = rng.choice(names), rng.choice(names)
    tail = ' where ' + ' and '.join(where) if where else ''
    totals = rng.sample(['count(*)', f'count({q}.s)', f'sum({p}.v)', f'sum({q}.d)', f'min({q}.s)', f'max({p}.t)', f'max({q}.id)', f'avg({p}.v)',
                         f'count(distinct {q}.t)', f'count(distinct {q}.s)', f'sum({p}.v) filter ({q}.g > 3)', f'count(*) filter ({p}.v > 500)', f'min({p}.d)'], rng.randrange(1, 5))
    end = rng.choice(['total', 'total', 'group', 'group', 'group', 'having', 'rows', 'top', 'again', 'rollup', 'union', 'ranked'])
    if end == 'total':
        return f'select {", ".join(totals)} from {source}{tail}'
    if end in ('group', 'having'):
        key = rng.choice([f'{p}.g', f'{q}.s', f'{p}.k', f'{q}.t', f'{q}.id', f'{p}.k, {p}.g', f'{q}.k, {p}.g', f'{p}.g, {q}.t', f'{p}.v % 10'])
        having = f' having count(*) > {rng.randrange(1, 9)}' if end == 'having' else ''
        inner = f'select {key}, {", ".join(totals)} from {source}{tail} group by {key}{having}'
        columns = [f'c{i}' for i in range(len(key.split(',')) + len(totals))]
        return f'select count(*), {", ".join(f"min({c}), max({c})" for c in columns)} from ({inner}) as r({", ".join(columns)})'
    if end == 'rollup':
        return f'select {p}.g, {q}.v % 3, {", ".join(totals)} from {source}{tail} group by rollup({p}.g, {q}.v % 3)'
    if end == 'top':
        order = ', '.join(f'{n}.id nulls first' for n in names)
        return f'select {", ".join(f"{n}.id, {n}.s" for n in names)} from {source}{tail} order by {order} limit {rng.choice([1, 10, 3000])} offset {rng.choice([0, 0, 5])}'
    if end == 'union':
        both = f'(select {p}.id as i, {p}.t as t, {q}.s as s, {q}.d as d, {p}.g as g from {source}{tail} union all select id, t, s, d, g from {z}) as u'
        return rng.choice([f'select count(*), count(s), sum(d), min(t), max(s), sum(i) from {both}', f'select g, count(*), max(s), sum(d) from {both} group by g',
                           f'select t, count(*) as n, sum(d) from {both} group by t order by n desc, t nulls first limit 20',
                           f'select i, t, s, d from {both} order by i nulls first, t nulls first, s nulls first, d nulls first limit 500'])
    if end == 'ranked':
        part = rng.choice(['k', 'id'])
        return (f'select * from (select {p}.{part} as i, {p}.v as v, sum({q}.d) over (partition by {p}.{part} order by {q}.v rows between unbounded preceding and unbounded following) as d, '
                f'count(*) over (partition by {p}.{part}) as n from {source}{tail}) as r where n > {rng.choice([0, 0, 2])} order by i nulls {rng.choice(["first", "last"])}, v nulls first, d limit 100')
    if end == 'again':
        return f'select n, m, (select count(*) from {y} where v < 500), (select max(s) from {y}) from (select count(*) as n, max({p}.s) as m from {source}{tail})'
    few = f'{names[0]}.v < 20'
    return f'select {", ".join(f"{n}.id, {n}.t" for n in names)} from {source}{tail}{" and " if where else " where "}{few}'


def norm(v):
    if v is None or v == 'NULL':
        return None
    try:
        return round(float(v), 6)
    except ValueError:
        return v


spilled = refused = 0
for i in range(rounds):
    q, memory = query(), rng.choice([2, 4, 8, 16, 32, 64])
    want = con.execute(q)
    names = [f'x{j}' for j in range(len(want.description))]
    want = collections.Counter(tuple(norm(v) for v in r) for r in want.fetchall())
    full = f'{WITH} select * from ({q}) as r({", ".join(names)})'
    if ' limit ' in q:
        full = f'{WITH} {q}'
    profile = f'{folder}/profile'
    open(profile, 'w').close()
    run = subprocess.run([binary, '--no-init', '--workers', '4', '--memory', str(memory), '--profile-output', profile, full], capture_output=True, text=True)
    if 'out of memory' in run.stderr:
        refused += 1
        continue
    if run.returncode:
        sys.exit(f'round {i}, --memory {memory}: {run.stderr[-600:]}\n{full}')
    got = collections.Counter(tuple(norm(v) for v in r) for r in list(csv.reader(io.StringIO(run.stdout)))[1:])
    if got != want:
        sys.exit(f'round {i}, --memory {memory}: {sum((got - want).values())} rows too many, {sum((want - got).values())} missing, such as\n'
                 f'{list((got - want).items())[:3]}\n{list((want - got).items())[:3]}\n{full}')
    spilled += any(int(n) > 0 for n in re.findall(r'spill_written_bytes":(\d+)', open(profile).read()))
print(f'{rounds} queries agree, {spilled} of them wrote to disk, {refused} were refused for want of memory')
