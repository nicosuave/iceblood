"""aggregate_pairs.py BIN SEED N [OPTIONS...]: every ordered pair of about 50 aggregates of one table side by side, as two subqueries, against DuckDB: over texts, lists,
structs, maps, JSON, UUIDs and wide numbers, by their values, lengths, parts, NULLs and distinct values. Then N random sets of two to four such groupings
under a UNION ALL or a join, by different keys and with filters. Pipelines that share a scan must each get every column the way they read it.
TABLE=2 or 3 reads an Iceberg table of that format in place of the file, after two DELETEs and an UPDATE by iceblood."""
import csv, io, itertools, os, random, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
import duckdb

BIN, SEED, N, OPTS = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]), sys.argv[4:]
R = random.Random(SEED); C = R.choice; T = tempfile.TemporaryDirectory(prefix='iceblood-pairs-'); F = f"'{T.name}/t.parquet'"
csv.field_size_limit(1 << 30); db = duckdb.connect()
db.execute(f"""copy (select i, i % 7 g, case when i % 5 > 0 then 'é' || (i * {C([1, 7, 31])} % 900) end s, 'wörd ü' || i u, case when i % 4 > 0 then [i % 3, i % 11, null] end l,
    {{'a': i % 5, 'b': 'x' || (i % 13), 'c': [i % 2]}} st, case when i % 6 > 0 then i * 0.5 end x, map {{'k' || (i % 3): i % 4}} m, case when i % 9 > 0 then json_object('p', i % 6, 'q', 'v' || (i % 40)) end j,
    ('00000000-0000-0000-0000-' || lpad((i % 700)::text, 12, '0'))::uuid id, ((i % 300)::hugeint * 1000000007 * 1000000007)::decimal(38, 0) h, (i % 1000 / 8)::decimal(9, 3) d, encode('é' || i % 50) b, timestamp '2026-01-01' + to_minutes(i % 3000) t,
    case when i % 3 > 0 then ['é' || i % 20, ''] end ls from range({C([30000, 50000])}) r(i)) to {F} (row_group_size {C([3000, 20000])})""")
if os.environ.get('TABLE'):
    # Rows that a DELETE leaves out, and rows of a second file.
    make = f"""create table e with ('format-version' = '{os.environ['TABLE']}') as from {F} where i % 5 > 0; insert into e from {F} where i % 5 = 0; delete from e where i % 17 = 3; delete from e where i between 4000 and 4400; update e set x = i where i % 1009 = 5"""
    OPTS += ['--folder', T.name + '/lake']; os.mkdir(T.name + '/lake'); p = subprocess.run([BIN, '--no-init', *OPTS, make], capture_output=True, text=True); assert p.returncode == 0, p.stderr
    db.execute(f"create table e as select * replace (case when i % 1009 = 5 then i else x end as x) from {F} where i % 17 <> 3 and i not between 4000 and 4400"); F = 'e'
AGGS = ['max(l)', 'min(l)', 'count(l)', 'sum(len(l))', 'count(distinct l)', 'sum(l[1])', 'sum(l[2])', 'max(st)', 'sum(st.a)', 'max(st.b)', 'count(distinct st.b)', 'count(st)', 'min(st.c)', 'count(distinct st)', 'sum(length(s))',
    'sum(strlen(s))', 'count(s)', 'max(s)', 'count(distinct s)', 'sum(length(u))', 'sum(strlen(u))', 'min(u)', 'sum(length(s) + strlen(s))', 'count(*)', 'sum(x)', 'sum(i)', 'count(x)', 'min(m)', 'count(distinct m)',
    'sum(cardinality(m))', 'max(g)', 'count(distinct g)', 'max(l::varchar)', "count(nullif(s, 'é1'))", 'bool_or(s is null)', 'max(upper(s))', "sum((j ->> 'p')::int)", "max(j ->> 'q')", 'count(j)', 'count(distinct j::varchar)',
    'max(id)', 'count(distinct id)', 'sum(h)', 'count(distinct h)', 'max(d)', 'sum(octet_length(b))', 'count(distinct b)', 'max(t)', 'count(distinct t)', 'max(ls[1])', 'sum(length(ls[1]))', 'count(distinct ls)']


def ours(q):
    p = subprocess.run([BIN, '--no-init', *OPTS, q], capture_output=True, text=True, timeout=120)
    return p.stderr[:300] if p.returncode else sorted(csv.reader(io.StringIO(p.stdout)))


def theirs(q):
    r = db.execute(q); names = [x[0] for x in r.description]
    return sorted([names] + [['NULL' if v is None else str(v) for v in x] for x in r.fetchall()])


def grouping():
    where = C(['', '', '', ' where i > 9000', ' where i between 5000 and 20000', " where s > 'é5'", ' where g in (1, 5)', ' where x is not null'])
    by = C(['g', 'i % 3', 's', 'st.a', 'd', 'l', "'all'"])
    return f"select ({by})::varchar k, ({C(AGGS)})::varchar v, ({C(AGGS)})::varchar w from {F}{where} group by {by}"


one = {a: [v for v in theirs(f"select ({a})::varchar v from {F}") if v != ['v']][0][0] for a in AGGS}
asked = [(f"select (select ({a})::varchar from {F}) p, (select ({b})::varchar from {F}) q", sorted([['p', 'q'], [one[a], one[b]]])) for a, b in itertools.permutations(AGGS, 2)]
for _ in range(N):
    parts = [grouping() for _ in range(C([2, 2, 3, 4]))]
    q = ' union all '.join(parts) if R.random() < .6 else f"select x.k, x.v, x.w, y.v v2, y.w w2 from ({parts[0]}) x full join ({parts[1]}) y on x.k = y.k"
    asked.append((q, theirs(q)))
bad = 0
with ThreadPoolExecutor(3) as pool:
    for (q, want), got in zip(asked, pool.map(lambda x: ours(x[0]), asked)):
        if got == want: continue
        bad += 1
        if bad <= 20: print('BAD', q, got[:300] if isinstance(got, str) else [x for x in zip(got, want) if x[0] != x[1]][:2] or (len(got), len(want)), flush=True)
print(f'{SEED}: {len(asked)} queries, {bad} bad'); sys.exit(bad > 0)
