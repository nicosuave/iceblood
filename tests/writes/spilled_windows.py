"""spilled_windows.py ICEBLOOD SEED N: `COPY`, `CREATE TABLE AS` and `INSERT` of windows that don't fit in memory, against DuckDB: lag, lead and moving frames over texts and numbers, over 7, 12 and 30
partitions of 2 million rows whose other columns repeat within a partition, so that files are smaller in the order of the window. `--memory` is 20 to 130 MB. Every row has to be written once, with the values that DuckDB
gives. Counts how many queries carried rows from one range of a partition to the next. Run it on a release build: tiny.sh builds split tables so small that few pieces have several partitions."""
import os, random, subprocess, sys, tempfile
import duckdb
BIN, SEED, N, ROWS = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]), 2_000_000
R = random.Random(SEED); C = R.choice; T = tempfile.TemporaryDirectory(prefix='iceblood-spilled-'); D = T.name
db = duckdb.connect(config={'memory_limit': '4GB', 'threads': 2, 'temp_directory': D + '/duckdb'})
for p in (7, 12, 30):
    db.execute(f"""copy (select range i, (hash(range) % {p})::int a, 'text number ' || (hash(range + 7) % 1000) t, (range * 31) % 100003 v, 'pad of partition ' || (hash(range) % {p}) p,
        'another pad ' || (hash(range) % {p}) p2 from range({ROWS})) to '{D}/{p}.parquet' (row_group_size 100000)""")
def call(j):
    x, k = C(['t', 't', 'v']), C([1, 1, 2, 5, 40]); w = C([f'rows between {k} preceding and current row', f'rows between {k} preceding and {C([0, 1, 3])} following', f'rows between current row and {k} following'])
    return C([f'lag({x}, {k}) over (partition by a order by i)', f'lead({x}, {k}) over (partition by a order by i)', f'max({x}) over (partition by a order by i {w})', f'first_value({x}) over (partition by a order by i {w})',
              f'sum(v) over (partition by a order by i {w})', 'row_number() over (partition by a order by i)']) + f' w{j}'
bad = carried = 0
for k in range(N):
    n, m, how = C([1, 1, 2, 4]), C([20, 30, 40, 60, 80, 100, 130]), C(['COPY', 'COPY', 'CREATE', 'INSERT']); names = ['i', 'a', 't', 'v', 'p', 'p2'] + [f'w{j}' for j in range(n)]
    q = f"select {', '.join(names)} from (select *, {', '.join(call(j) for j in range(n))} from '{D}/{C([7, 12, 30])}.parquet') where v >= {C([0, 0, 50000])}"
    lake, out = f'{D}/lake{k}', f'{D}/out.parquet'; os.mkdir(lake)
    if how == 'COPY': s = f"copy ({q}) to '{out}' (format parquet)"
    elif how == 'CREATE': s = f'create table w as {q}'
    else: s = f'create table w as {q} limit 0; insert into w {q}'
    r = subprocess.run([BIN, '--no-init', '--profile', '--folder', lake, '--memory', str(m), s], capture_output=True, text=True, timeout=120); carried += 'carry rows' in r.stderr
    if how != 'COPY' and r.returncode == 0: r = subprocess.run([BIN, '--no-init', '--folder', lake, f"copy (select * from w) to '{out}' (format parquet)"], capture_output=True, text=True, timeout=120)
    if r.returncode: bad += 1; print('FAILED', how, m, q, r.stderr[-300:], flush=True)
    else:
        # The sum of a hash of every row, and how many different rows there are.
        said = [db.execute(f"select count(*), count(distinct i), sum(hash({', '.join(names)})) from ({x})").fetchall()[0] for x in (q, f"from '{out}'")]
        if said[0] != said[1]: bad += 1; print('BAD', how, m, q, 'DuckDB', said[0], 'ours', said[1], flush=True)
    for f in [out] * os.path.exists(out): os.remove(f)
    subprocess.run(['rm', '-r', lake])
print(f'{SEED}: {N} queries, {carried} carried rows between ranges, {bad} bad'); sys.exit(bad > 0)
