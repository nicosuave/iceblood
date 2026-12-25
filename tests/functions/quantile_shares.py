"""quantile_shares.py ICEBLOOD SEED N: quantiles and WITHIN GROUP with one share or a list of them, up and down, as aggregates and over
partitions, against DuckDB. Shares of 0 come in every spelling, as -0.0 counts from the greatest value on."""
import csv, io, random, subprocess, sys, tempfile
import duckdb

BIN, SEED, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]); R = random.Random(SEED); C = R.choice; c = duckdb.connect(); bad = lax = strict = 0
T = tempfile.TemporaryDirectory(prefix='iceblood-shares-'); F = f'{T.name}/t.parquet'
c.execute(f"copy (select i % 5 g, (i * 37) % 101 x, ((i * 53) % 97) / 7.0::double y from range(500) t(i)) to '{F}'")
SHARES = ['0', '0.0', '1', '0.25', '0.5', '0::double', '-0.0::double', '-0.0', '-0.5', '-1', '0.999', '-0', '-(0.0)', '-0::int']
for _ in range(N):
    some = [C(SHARES) for _ in range(C([1, 1, 2, 3]))]; share = f"[{', '.join(some)}]" if len(some) > 1 or R.random() < .7 else some[0]
    f, x = C(['quantile_cont', 'quantile_disc', 'quantile']), C('xy')
    e = f"{f}({x}, {share}{C(['', f' order by {x}', f' order by {x} desc', f' order by {x} desc'])})"
    if R.random() < .2: e = f"{C(['percentile_cont', 'percentile_disc'])}({share}) within group (order by {x}{C(['', ' desc'])})"
    q = f"select distinct g, ({e} over (partition by g))::varchar from '{F}' order by 1" if R.random() < .2 else f"select g, ({e})::varchar from '{F}' group by g order by g"
    try: want = [str(r[1]) for r in c.execute(q).fetchall()]
    except duckdb.Error: want = None
    p = subprocess.run([BIN, '--no-init', q], capture_output=True, text=True)
    got = None if p.returncode else [r[1] for r in csv.reader(io.StringIO(p.stdout)) if len(r) == 2][1:]
    if got is None or want is None: strict += want is not None; lax += got is not None
    elif got != want: bad += 1; print('BAD', q, '\n  DuckDB', want, '\n  ours  ', got)
print(f'{SEED}: {N} queries, {lax} only by us, {strict} only by DuckDB, {bad} bad'); sys.exit(bad > 0)
