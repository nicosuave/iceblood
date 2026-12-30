# Random groupings by structs that the query makes or a file holds, beside their fields, expressions over them and windows over
# both, against DuckDB.
# Usage: struct_keys.py BIN SEED COUNT
import sys, random, subprocess, duckdb, csv, io, tempfile
B, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]); R = random.Random(seed); C = R.choice; c = duckdb.connect(); bad = ref = 0; tmp = tempfile.TemporaryDirectory()
def lit(k): return C(['i % 3', "'t' || i % 4", '[i % 2]', "['a' || i % 3, null]", 'case when i % 5 = 0 then null else i % 2 end', "{'q': i % 2, 'r': [i % 3]}", '7', 'null', '(i % 4)::double / 2', "date '2020-01-01' + (i % 3)::int", 'x'])
for n in range(N):
    fs = 'abcd'[:C([1, 2, 3, 4])]; st = '{' + ', '.join(f"'{f}': {lit(f)}" for f in fs) + '}'
    if R.random() < .2: st = f"case when i % 4 = 0 then null else {st} end"
    src = f"(select {st} s, {{'z': i % 2, 'l': [x]}} s2, i, x, i % 3 g from (select i, (i * 7 % 5)::bigint x from range({C([12, 5000])}) r(i)){C(['', ' limit 10', ' where i % 7 <> 1'])}) t"
    if R.random() < .5:
        c.execute(f"copy (select * from {src}) to '{tmp.name}/{n}.parquet'"); src = f"'{tmp.name}/{n}.parquet' t"
    f = lambda: f's.{C(fs)}'
    ks = R.sample(['s', 's', f(), f(), 's2', 's2.z', 's2.l', 's2.l[1]', 's2.z + g', f'[{f()}]', f'{{"k": s.{fs[0]}}}'.replace('"', "'"), 'g', f'coalesce({f()}::varchar, g::varchar)', 'row(s, s2.z)', 's is null', f'({f()}::varchar || x)', f'(s2.z + x)', f'({f()} is null and g > 0)'], C([1, 2, 3, 4]))
    ag = R.sample(['count(*)', 'max(x)', 'count(s)', f'count({f()})', f'min({f()}::varchar)', 'count(distinct s2)', 'sum(i)', 'max(s2)', 'arg_max(x, i)', 'count(distinct s)'], C([1, 1, 2]))
    if R.random() < .3:  # windows, UNNEST and HAVING that read what the keys leave
        k = C(ks + [f'{x}.{fs[0]}' for x in ks if x == 's'] + ['s2.z' for x in ks if x == 's2'])
        ag.append(C([f'count(*) over (partition by {k})', f'max(({k})::varchar) over ()', f'dense_rank() over (order by ({k})::varchar)', f'unnest([({k})::varchar, null])', f'max(count(*)) over (partition by ({k})::varchar)']))
    how = R.random() if 'row(s, s2.z)' not in ks else 0  # in GROUPING SETS, DuckDB takes ROW(a, b) for the two keys a, b
    q = f"select {', '.join(ks + ag)} from {src} group by " + (', '.join(ks) if how < .8 else f"grouping sets (({', '.join(ks)}), ({ks[0]}))" if how < .9 else 'all')
    if R.random() < .2: q += f' having ({C(ks)})::varchar is not null'
    if R.random() < .1: q = f"select distinct {', '.join(ks)} from {src}"
    try: c.execute(q)
    except (duckdb.BinderException, duckdb.ParserException): continue  # one of its own refusals
    z = [f'c{k}' for k in range(len(c.execute(q).description))]; q = f"select {', '.join(k + '::varchar' for k in z)} from ({q}) w({', '.join(z)})"
    want = sorted(['NULL' if v is None else v for v in r] for r in c.execute(q).fetchall()); x = subprocess.run([B, '--no-init', q], capture_output=True, text=True)
    if x.returncode: ref += 1; print('REFUSED', x.stderr[:120], q[:500]); continue
    if sorted(list(csv.reader(io.StringIO(x.stdout)))[1:]) != want: bad += 1; print('BAD', q[:900])
print(f'{seed}: {N} groupings, {bad} bad, {ref} refused')
sys.exit(bool(bad or ref))
