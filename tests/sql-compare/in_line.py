# Rows of tables of up to 100,000 rows keep their order (docs/queries.md), whatever the files, row groups and workers: plain selects, UNNEST,
# UNION ALL, CTEs, LIMIT below, and first, last, any_value, list, string_agg, arg_min and arg_max without ORDER BY. DuckDB on one thread says the order.
# Usage: in_line.py BIN SEED N
import csv, io, os, random, subprocess, sys, tempfile
import duckdb
B, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]); r = random.Random(seed); C = r.choice
c = duckdb.connect(config={'threads': 1}); bad = refused = 0
dir = tempfile.TemporaryDirectory(prefix='iceblood-in-line-'); d = dir.name


def table(name):
    """Files of one table: few or many rows, few or many row groups, short lists or few very long ones."""
    files, long = C([1, 1, 2, 3, 5]), r.random() < .25
    rows = r.randint(3, 40) if long else C([200, 5000, 60000, 99000])
    each, group = max(rows // files, 1), C([2048, 10240, 122880])
    n = f'{r.randint(20000, 60000) // files}+i%7' if long else C(['i%4', '2', '(i%50=0)::int*60'])
    for f in range(files):
        c.execute(f"""copy (select i id, (i*7919)%{C([1, 5, 300, 20000])} g, case when i%{C([3, 11])}=0 then null else i*31%97 end v,
            's'||(i*17%1000) s, list_transform(range({n}), lambda x: x*7+i) a from range({f * each},{(f + 1) * each}) t(i))
            to '{d}/{name}_{f}.parquet' (row_group_size {group})""")
    return f"'{d}/{name}_*.parquet'"


def query():
    where = C(['', '', 'where id%7<>3', 'where v>20', "where s like '%3%'"])
    k = r.random()
    if k < .2: src = f'(select id,g,v,s from {table("a")} {where}) t'
    elif k < .55: src = f'(select id,g,s,unnest(a) v from {table("a")} {where}) t'
    elif k < .7: src = f'(select id,g,v,s from {table("a")} {where} union all select id+1000000,g,v,s from {table("b")}) t'
    elif k < .8: src = f'(select id,g,v,s from {table("a")} union all select id+1000000,g,unnest(a),s from {table("b")} {where}) t'
    elif k < .9: src = f'(select id,g,s,v from (select id,g,s,unnest(a) v from {table("a")}) u where v%3>0) t'
    else: src = f'(select id,g,v+1 v,upper(s) s from (from {table("a")} limit {r.randint(1, 50000)}) u {where}) t'
    if r.random() < .3: return f'select {C(["id,v", "*", "s, v*2", "g"])} from {src}'
    one = ['first(id)', 'last(id)', 'any_value(id)', 'first(v)', 'last(v)', 'any_value(v)', 'last(s)', 'first(s)', 'md5(list(id)::varchar)', 'md5(list(v)::varchar)',
           "md5(string_agg(id::varchar,','))", "md5(string_agg(s,','))", 'arg_max(id,g)', 'arg_min(id,g)', 'arg_min(s,v)', 'count(*)', 'sum(v)', 'count(distinct s)', 'max(s)', 'first(id) filter (v>30)', 'md5(list(id order by v, id)::varchar)', "md5(string_agg(s,',' order by s desc))",
           'list(id) filter (v>30)[1]', 'last(v) filter (id%2=0)']
    aggs = ', '.join(r.sample(one, r.randint(1, 5)))
    cte = r.random() < .2
    of = 't' if cte else src
    q = C([f'select {aggs} from {of}', f'select g, {aggs} from {of} group by g order by g', f'select g, {aggs} from {of} group by g order by g', f'select g%3 k, s, {aggs} from {of} group by k, s order by k, s',
           f'select (id*31+v)*7919%{C([9000, 2000000])} k, {aggs} from {of} group by k order by k'])
    return f'with t as (from {src}) {q}' if cte else q


def in_steps(q):
    """DuckDB runs the branches of a UNION ALL in any order where one unnests, so it gets their rows one after the other."""
    if ' union all ' not in q: return q
    at = q.index('(select id,g,v,s from'); end = q.index(') t', at); one, two = q[at + 1:end].split(' union all ')
    c.execute(f'create or replace temp table u as {one}'); c.execute(f'insert into u {two}')
    return q[:at] + '(from u' + q[end:]


def told(rows): return [['NULL' if x is None else str(x) for x in w] for w in rows]


for i in range(N):
    q = query(); want = told(c.execute(in_steps(q)).fetchall())
    for workers in (4, C([2, 3, 8, 16])):
        p = subprocess.run([B, '--no-init', '--workers', str(workers), q], capture_output=True, text=True)
        if p.returncode: refused += 1; print('REFUSED', q, p.stderr[:200]); break
        got = list(csv.reader(io.StringIO(p.stdout)))[1:]
        if got != want:
            bad += 1; at = next((k for k in range(min(len(got), len(want))) if got[k] != want[k]), min(len(got), len(want)))
            print(f'BAD {i} workers {workers}, row {at} of {len(want)}: {got[at:at + 1]} for {want[at:at + 1]}\n  {q}'); break
    for f in os.listdir(d): os.remove(f'{d}/{f}')
print(f'{seed}: {N} queries, {bad} bad, {refused} refused'); sys.exit(bad > 0 or refused > 0)
