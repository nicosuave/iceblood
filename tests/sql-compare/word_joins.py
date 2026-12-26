"""word_joins.py BIN [SEED [N [ROWS]]]: N random joins against DuckDB on text columns that a scan can read as numbers of 128 bits (engine/id_joins.blood):
short texts with and without a common prefix, UUIDs as text, and both with a few or many other texts between them, NULLs, repeated keys and
values close to each other. Some also return the keys, group by them or count them. A third are groupings
of one table by such texts and other keys instead, of which few or none are returned. The tables are Parquet files with plain, dictionary and delta encoded pages, or Iceberg tables with deletes and rows
older than the column. ROWS is how many a table has, 120,000 unless given: fewer only take this way with the limits of tiny.sh."""
import csv
import io
import random
import subprocess
import sys
import tempfile

import duckdb

binary = sys.argv[1]
seed = int(sys.argv[2]) if len(sys.argv) > 2 else 1
rounds = int(sys.argv[3]) if len(sys.argv) > 3 else 60
size = int(sys.argv[4]) if len(sys.argv) > 4 else 120000
rng = random.Random(seed)
folder = tempfile.TemporaryDirectory()
con = duckdb.connect()

UUID = 'md5(v::varchar)::uuid::varchar'
KEYS = {
    'short': "'k' || v",
    'plain': "(v * 7919 % 1000003)::varchar",
    'session': "'session-' || v || '-' || v % 3",
    'zeros': "'a' || repeat(chr(1 + (v % 3)::int), (v % 9)::int) || v",
    'rest': "'https://a.b/c/' || case when v % 1000 = 3 then repeat('long', (v % 20)::int) else '' end || v",
    'lost': "case when v % 500 = 1 then 'other ' || v when v % 500 = 2 then '' else 'session-' || v end",
    'umlaut': "'schlüssel-' || v || 'ß'",
    'id': UUID,
    'mixed': f"case when v % 41 = 0 then 'not an id ' || v when v % 43 = 0 then upper({UUID}) when v % 47 = 0 then '' else {UUID} end",
    'half': f"case when v % 2 = 0 then upper({UUID}) else {UUID} end",
    'marked': f"case when v % 3 = 0 then substr({UUID}, 1, 18) || '-f0dd-f0ddf0ddf0dd' when v % 3 = 1 then substr({UUID}, 1, 18) || '-ddf0-ddf0ddf0ddf0' else {UUID} end",
}


def run(sql):
    r = subprocess.run([binary, '--no-init', '--folder', folder.name, '--mode', 'csv', sql], capture_output=True, text=True, timeout=120)
    return r.stderr.strip() if r.returncode else sorted(tuple(x) for x in list(csv.reader(io.StringIO(r.stdout)))[1:])


def made(k):
    """Two tables with all keys, as both engines name them."""
    values = rng.choice([size // 100, size // 3, size * 2])
    names = []
    kind = rng.choice(['parquet', 'parquet', 'iceberg'])
    for t in 'fg':
        cols = ', '.join(f"case when i % {rng.choice([7, 97])} = {j % 5} then null else {e} end \"{c}\"" for j, (c, e) in enumerate(KEYS.items()))
        parts = rng.choice([1, 3])
        less = rng.choice([0, 50])
        for p in range(parts):
            options = rng.choice(['', ', dictionary_size_limit 1', ', parquet_version v2, dictionary_size_limit 1', ', compression zstd'])
            con.execute(f"""copy (select i, i % 50 s, {cols} from range({size * p // parts}, {size * (p + 1) // parts}) r(i), lateral (select (hash(i + {less}) % {values})::bigint v))
                to '{folder.name}/{t}{k}_{p}.parquet' (format parquet, row_group_size {rng.choice([3000, 40000])}{options})""")
        files = f"read_parquet([{', '.join(repr(f'{folder.name}/{t}{k}_{p}.parquet') for p in range(parts))}])"
        if kind == 'parquet':
            names.append((files, files))
            continue
        name = f'{t}{k}'
        late = rng.random() < 0.4
        steps = [f"create table {name} (i bigint, s bigint{'' if late else ''.join(f', {chr(34)}{c}{chr(34)} varchar' for c in KEYS)})"]
        if late:
            steps.append(f'insert into {name} select i, s from {files} where i < 100')
            steps += [f"alter table {name} add column \"{c}\" varchar{rng.choice(['', '', chr(32) + 'default ' + repr('session-7')])}" for c in KEYS]
        steps.append(f'insert into {name} select * from {files}')
        if rng.random() < 0.5:
            steps.append(f'delete from {name} where i % 13 = {rng.randrange(13)}')
        for sql in steps:
            got = run(sql)
            if isinstance(got, str):
                sys.exit(f'{sql}\n{got}')
            con.execute(sql)
        names.append((name, name))
    return names


def grouping(tables):
    """A grouping by one or two of the texts and another key, whose texts are read for the first groups or not at all."""
    texts = rng.sample(list(KEYS), rng.choice([1, 1, 2]))
    keys = [f'"{c}"' for c in texts] + rng.sample(['s', 'i % 7', 'i // 3', '"half"'], rng.choice([0, 1, 1, 2]))
    rng.shuffle(keys)
    names = [f'k{j}' for j in range(len(keys))]
    value = rng.choice(['count(*)', 'count(*)', 'max(i)', 'sum(s)', 'min(i % 11)', 'max(case when i % 5 = 0 then s end)', 'avg(s)', 'count(distinct s)'])
    inner = f"select {', '.join(f'{e} {n}' for e, n in zip(keys, names))}, {value} n from {rng.choice(tables)[0]}{rng.choice(['', '', ' where s < 40'])} group by all"
    if rng.random() < 0.3:
        # Sums of averages depend on their order.
        inner = inner.replace('avg(s) n', 'min(s) n')
        return rng.choice([f'select count(*), sum(n), max(n) from ({inner})', f'select n, count(*), count({names[0]}) from ({inner}) group by n',
                           f'select {names[-1]}, count(*), sum(n) from ({inner}) group by all', f'select count(*), min({names[0]}) from ({inner})'])
    order = ', '.join(f"{n}{rng.choice(['', '', ' desc'])}{rng.choice(['', '', ' nulls first', ' nulls last'])}" for n in rng.sample(names, len(names)))
    return f"{inner} order by n{rng.choice(['', ' desc'])}, {order} limit {rng.choice([1, 10, 10, 300])}"


bad = matched = 0
for k in range(rounds):
    if k % 12 == 0:
        tables = made(k)
    if rng.random() < 0.35:
        q = grouping(tables)
        want = con.execute(q).fetchall()
        matched += len(want) > 0
        want = sorted(tuple('NULL' if v is None else str(v) for v in r) for r in want)
        got = run(q)
        if got != want:
            bad += 1
            print('DIFFERENT', q, '\n  want', want[:2], '\n  got ', got[:2] if isinstance(got, list) else got)
        continue
    some = rng.sample(list(KEYS), rng.choice([1, 1, 1, 2]))
    both = lambda a, b: ' and '.join(f'{a}."{c}" = {b}."{c}"' for c in some)
    few = [rng.choice(['', '', ' where s < 40', ' where i % 3 <> 0']) for _ in range(3)]
    side = [rng.choice(tables)[0] for _ in range(3)]
    if rng.random() < 0.6:
        side[0], side[1] = tables[0][0], tables[1][0]
    on = both('a', 'b') + rng.choice(['', '', '', ' and a.s = b.s', ' and a.i < b.i', f' and a."{some[0]}" <> \'session-5\''])
    out = rng.choice(['count(*), sum(a.i), sum(b.s)', 'count(*), sum(a.i), min(b."short")', f'count(*), max(a."{some[0]}"), sum(b.i)', 'a.s, count(*), sum(b.i)', 'a.s, b.s % 3, count(*)',
                      f'a."{some[0]}", count(*), sum(b.s)', f'b."{some[-1]}", a.s % 3, max(a."{some[0]}"), count(*)', f'count(distinct a."{some[0]}"), count(distinct b."{some[-1]}"), count(*)',
                      f'a.s, count(distinct b."{some[0]}"), min(a."{some[0]}"), count(*)', f'a.i, b.i, a."{some[0]}", b."{some[-1]}"'])
    q = f'select {out} from (from {side[0]}{few[0]}) a {rng.choice(["join", "join", "join", "left join", "semi join"])} (from {side[1]}{few[1]}) b on {on}'
    if 'semi join' in q:
        q = q.replace(out, 'count(*), sum(a.i)', 1)
        out = 'count(*)'
    elif rng.random() < 0.3:
        c = rng.choice(['i', 'i', *KEYS])
        q += f' join (from {side[2]}{few[2]}) c on {rng.choice("ab")}."{c}" = c."{c}"'
    if out.startswith('a.i'):
        q += ' order by all limit 500'
    elif not out.startswith('count'):
        q += ' group by all'
    # Of few values each has so many rows that joins of them would take minutes.
    n = con.execute(f"select sum(n * m) from (select count(*) n, {', '.join(chr(34) + c + chr(34) for c in some)} from {side[0]} group by all) a join (select count(*) m, {', '.join(chr(34) + c + chr(34) for c in some)} from {side[1]} group by all) b on {both('a', 'b')}").fetchone()[0] or 0
    if n > 50 * size or ' c on ' in q and n > 3 * size:
        q = q.replace(few[0] + ') a', (few[0] + ' and' if few[0] else ' where') + ' i % 500 = 1) a', 1) if few[0] else q.replace(') a', ' where i % 500 = 1) a', 1)
    want = con.execute(q).fetchall()
    matched += len(want) > 0 and want[0] != (0, None, None)
    want = sorted(tuple('NULL' if v is None else str(v) for v in r) for r in want)
    got = run(q)
    if got != want:
        bad += 1
        print('DIFFERENT', q, '\n  want', want[:2], '\n  got ', got[:2] if isinstance(got, list) else got)
print(f'{rounds} joins on texts as numbers, seed {seed}, {matched} with matches, {bad} different')
sys.exit(bad > 0)
