# best_groups.py BIN SEED N [OPTIONS...]: random `GROUP BY .. ORDER BY aggregate [, ..] LIMIT n OFFSET m`. Every row must be one of DuckDB's groups over
# all rows, none twice, and the sort keys must be DuckDB's in the same order. For pkg/exec/best_groups.blood: run it on a build of tiny.sh
# too, and with `--memory 1` for groups that spill. Needs duckdb.
import csv, io, os, random, re, subprocess, sys, tempfile
import duckdb

BIN, seed, N, OPTS = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]), sys.argv[4:]
R = random.Random(seed)
T = tempfile.mkdtemp(prefix='iceblood-best-')
C = duckdb.connect()
C.execute(f'select setseed({R.random()})')
# `u` is nearly unique, `s` sorted, `t` a text that few rows share, `z` one with nulls, `d` a double with NaN and infinities, `w` too large to sum in 64 bits.
# `hot` and `hut` have a few very large groups and many small ones, for pkg/exec/count_bins.blood. `top + 1` doesn't fit for its largest value.
# `ran` has the same key in eight rows in a row.
C.execute("""create table b as select (random() * 60000)::bigint u, i // 3 s, 'text ' || (random() * 30000)::int t, case when random() < .9 then 'z' || (random() * 9000)::int end z, i % 50 few,
    case when random() < .3 then null else (random() * 100)::int end h, case i % 997 when 0 then 'nan'::double when 1 then 'inf'::double when 2 then '-inf'::double else (random() * 1000)::int / 8.0 end d,
    9000000000000000000 - i w, (i % 5000 / 4)::decimal(12, 2) p, date '1990-01-01' + (i % 7000)::int a, i v,
    (power(random(), 8) * 60000)::int hot, case when random() < .95 then 'hut ' || (power(random(), 6) * 40000)::int end hut,
    (2147483647 - (power(random(), 8) * 60000)::int)::int top,
    (power((hash(i // 8) % 100000) / 100000.0, 4) * 60000)::int ran from range(150000) x(i)""")
C.execute(f"copy b to '{T}/b.parquet' (row_group_size 20000)")
KEYS = ['u', 's', 't', 'z', 'few', 'h', 'p', 'a', "t || 'x'", 'u % 1000', 'u + 1', 'upper(z)', 'hot', 'hot', 'hut', 'hut', 'hut', 'ran', 'ran', 'ran']
AGGS = ['count(*)', 'count(*)', 'count(h)', 'sum(v)', 'sum(h)', 'sum(w)', 'max(v)', 'min(h)', 'max(d)', 'min(d)', 'avg(h)', 'sum(p)', 'avg(p)', 'min(a)', 'max(z)', 'min(t)', 'count(distinct h)', 'count(distinct z)', 'count(distinct u)', 'count(distinct v)', 'count(distinct w)',
        'sum(v) filter (where few > 25)', 'stddev(h)', 'kurtosis(h)', 'max(p)']


def plain(v):
    if v is None or v in ('', 'NULL'): return 'NULL'
    v = str(v)
    # The nudge has -0.33561375 and what lies a rounding error beside it end in the same digit.
    return ('%.7g' % (float(v) * (1 + 1e-11)) if '.' in v or 'e' in v else v) if re.fullmatch(r'-?\d+(\.\d+)?(e[-+]?\d+)?', v) else v


asked = []
for i in range(N):
    keys = R.sample(KEYS, R.choice([1, 1, 1, 2, 3]))
    # Keys that others determine, of which some fail.
    if R.random() < .25: keys = R.choice([['hot', 'hot - 1', '5 - hot * 3'], ['u', 'u + 7'], ['top', 'top + 1'], ['top', 'top + 1', 'top - 1'], ['h', 'h + 100'], ['ran', 'ran - 1']])
    aggs = R.sample(AGGS, R.choice([1, 1, 2, 3]))
    cols = keys + aggs
    by = [f'{len(keys) + 1}{R.choice([" desc", " desc", " asc", ""])}{R.choice(["", "", " nulls first", " nulls last"])}']
    # Ties by the keys, see pkg/exec/ties.blood, or now and then by any column.
    if R.random() < .6:
        for k in R.sample(range(1, len(keys) + 1), R.randint(1, len(keys))) if R.random() < .7 else [R.randint(1, len(cols))]:
            by.append(f"{k}{R.choice(['', ' desc'])}{R.choice(['', '', ' nulls first', ' nulls last'])}")
    # Equal but for rounding, such values leave the second key without a say.
    if aggs[0] in ('stddev(h)', 'kurtosis(h)'): by = by[:1]
    where = R.choice(['', '', '', ' where v % 3 = 0', " where z <> 'z7'", ' where few = 7', ' where v < 0', ' where top < 2147483647'])
    q = f"select {', '.join(cols)} from b{where} group by {', '.join(keys)}{R.choice(['', '', '', '', ' having count(*) > 2', ' having count(*) > 300', ' having sum(h) > 5000', ' having count(h) >= 40 and sum(v) > 9000000'])}"
    # A limit as large as the result, one that no partition has, and usual ones.
    asked.append((q, by, R.choice([1, 10, 10, 10, 100, 1000, 100000]), R.choice([0, 0, 0, 5, 700])))
bad = 0
run = [BIN, '--no-init', '--mode', 'csv', *OPTS]
for q, by, n, o in asked:
    order = f" order by {', '.join(by)}"
    try: whole = [tuple(plain(v) for v in x) for x in C.execute(q + order).fetchall()]
    except duckdb.OutOfRangeException: whole = None
    p = subprocess.run(run + [q.replace('from b', f"from '{T}/b.parquet'") + order + f' limit {n} offset {o}'], capture_output=True, text=True, timeout=120)
    if whole is None:
        if not p.returncode:
            bad += 1
            print('BAD no error', q + order, n, o, flush=True)
        continue
    got = [tuple(plain(v) for v in x) for x in list(csv.reader(io.StringIO(p.stdout)))[1:] if x]
    at = [int(x.split()[0]) - 1 for x in by]
    want, groups = whole[o:o + n], set(whole)
    off = [x for x in got if x not in groups]
    if p.returncode or off or len(set(got)) != len(got) or [[x[k] for k in at] for x in got] != [[x[k] for k in at] for x in want]:
        bad += 1
        print('BAD', q + order, n, o, len(got), 'of', len(want), 'rows, wrong', off[:3], p.stderr[:300], flush=True)
print(f'{seed}: {N} queries, {bad} bad')
sys.exit(bad > 0)
