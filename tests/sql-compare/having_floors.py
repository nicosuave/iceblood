"""having_floors.py BIN SEED N: GROUP BY one to three keys HAVING a count or a sum above a floor, from one that all groups reach to one that none does, on Parquet files of 300k to 1.5M rows."""
import csv, io, os, random, subprocess, sys, tempfile, duckdb
BIN, SEED, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(SEED); C = R.choice
db = duckdb.connect(); bad = some = 0
KEYS = ['g', 'g % 997', '(hash(g) >> 1)::BIGINT', "'t' || g % 5003", "date '2020-01-01' + (g % 3000)::INT", '(g % 7) = 0']
with tempfile.TemporaryDirectory() as d:
    path = os.path.join(d, 't.parquet')
    for k in range(N):
        if k % 6 == 0:
            rows, groups = C([300_000, 700_000, 1_500_000]), C([2_000, 40_000, 200_000, 600_000])
            # Even, skewed, or in runs that each worker has to itself.
            g = C([f'hash(i, {k}) % {groups}', f'least(hash(i, {k}) % {groups}, hash(i, {k}, 1) % {groups}, hash(i, {k}, 2) % {groups})', f'i * {groups} // {rows}'])
            db.execute(f"COPY (SELECT ({g})::BIGINT g, (hash(i, 5) % 100)::INT v FROM range({rows}) r(i)) TO '{path}' (ROW_GROUP_SIZE {C([20_000, 100_000])})")
        keys = R.sample(KEYS, C([1, 2, 2, 3]))
        what = C(['count(*)', 'count(v)', 'sum(v)', 'count(DISTINCT v)'])
        of = f"SELECT {', '.join(f'{x} AS k{i}' for i, x in enumerate(keys))}, {what} AS n, min(v) AS lo FROM '{path}' GROUP BY ALL"
        floor = db.execute(f'SELECT quantile_disc(n, {C([0.0, 0.3, 0.5, 0.7, 0.8, 0.95, 0.999, 1.0])}) FROM ({of})').fetchone()[0]
        test = C(['>', '>=']) + f' {floor}'
        q = f"SELECT count(*) AS c, sum(n) AS s, sum(lo) AS l, min(k0::VARCHAR) AS h FROM ({of} HAVING {what} {test}) AS x"
        want = [['NULL' if x is None else str(x) for x in db.execute(q).fetchone()]]
        p = subprocess.run([BIN, '--no-init', '--mode', 'csv', '--workers', str(C([2, 4, 7])), q], capture_output=True, text=True, timeout=120)
        got = p.stderr[:300] if p.returncode else list(csv.reader(io.StringIO(p.stdout)))[1:]
        some += want[0][0] != '0'
        if got != want:
            bad += 1
            print('DIFFERS', q, want, got)
print(SEED, 'queries', N, 'bad', bad, 'with groups', some)
sys.exit(bad > 0)
