# shifted.py BIN... [DATA.npy]: recall@10 of approx_list_distance where the vectors lie off the origin, for one or several builds. Moving all vectors
# and queries by the same amount leaves every distance as it was, so recall has to stay as well, unless something is rounded by the length of a
# vector instead of its distance from a cluster. The first build makes the tables. DATA is an array of vectors, the last 100 of them the queries;
# without it they are random, around 200 centers. Much further off (100), distances from centroids are lost in 32-bit floats, by any build. Exits with 1 where a build loses more than 5 points against no shift.
import os, re, shutil, subprocess, sys, tempfile
import numpy as np, pyarrow as pa, pyarrow.parquet as pq
data = [a for a in sys.argv[1:] if a.endswith('.npy')]; bins = [a for a in sys.argv[1:] if not a.endswith('.npy')]
r = np.random.default_rng(3)
if data: x = np.load(data[0]).astype('f4')
else: x = (r.normal(0, .08, (200, 128))[r.integers(0, 200, 30100)] + r.normal(0, .05, (30100, 128))).astype('f4')
side = r.choice([-1, 1], x.shape[1]); first = {}; bad = 0
for by in (0, 1, 10):
    moved = (x + side * by).astype('f4'); rows, queries = moved[:-100], moved[-100:]
    with tempfile.TemporaryDirectory() as d:
        pq.write_table(pa.table({'id': np.arange(len(rows)), 'emb': pa.array(list(rows))}), f'{d}/rows.parquet'); os.mkdir(f'{d}/lake')
        def run(b, sql):
            with open(f'{d}/q.sql', 'w') as f: f.write(sql)
            p = subprocess.run([b, '--folder', f'{d}/lake', '--file', f'{d}/q.sql'], capture_output=True, text=True)
            if p.returncode: sys.exit(p.stderr)
            return {int(l) for l in p.stdout.split('\n') if re.fullmatch(r'\d+', l)}
        run(bins[0], f"create table emb as select id, emb::float[] as emb from read_parquet('{d}/rows.parquet')")
        run(bins[0], 'create index on emb using ivf (emb)')
        wide = rows.astype('f8'); true = [set(np.argsort(((wide - q) ** 2).sum(1))[:10].tolist()) for q in queries.astype('f8')]
        for b in bins:
            found = [run(b, f"select id from emb order by approx_list_distance(emb, [{','.join(map(repr, map(float, q)))}]) limit 10") for q in queries]
            recall = sum(len(f & t) for f, t in zip(found, true)) / 1000; low = recall < first.setdefault(b, recall) - .05; bad += low
            print(f'shift {by:3} {os.path.basename(b)}: recall@10 {recall:.3f}{" LOW" if low else ""}', flush=True)
sys.exit(bad > 0)
