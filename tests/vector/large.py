# large.py BIN LAKE DATA: queries over `emb`, large enough that the rows of a top 10 are found first and read later. Each line has
# our time, DuckDB's, and whether the answers agree to 5 digits: DuckDB sums floats in 32 bits, so a count at a limit may differ by a row.
import sys, subprocess, csv, io, glob, time, duckdb, numpy as np
B, L, D = sys.argv[1:4]
x = np.load(f'{D}/q.npy'); q, q2 = ('[' + ','.join(repr(float(v)) for v in x[i]) + ']' for i in (0, 1))
c = duckdb.connect(); c.sql('set threads = 4'); c.sql(f"create view emb as from read_parquet({sorted(glob.glob(L + '/emb/data/*.parquet'))!r})")
def eq(a, b):
    try: return abs(float(a) - float(b)) < 1e-5 * max(1, abs(float(a)))
    except ValueError: return a == b
for s in ['select id, title, emb <=> Q as d from emb order by d limit 10', 'select id, title from emb order by emb <-> Q limit 5', 'select id, emb <=> Q d, len(emb) n, emb[3] e from emb order by d desc limit 5',
  'select id, 1 - (emb <=> Q) s from emb where id % 7 = 0 order by s desc limit 3', 'select title, emb <=> Q a, emb <=> P b from emb order by b, a limit 4', 'select title, id from emb where emb <=> Q < 0.3 order by emb <=> P limit 4',
  'select count(*) from emb where emb <=> Q < 0.3', 'select title, id + (emb <=> Q) x from emb where id > 50000 order by id + 0, emb <=> Q limit 4', 'select title from (select title, emb <=> Q d from emb) where d > 0.2 order by d limit 3']:
    t = time.time(); p = subprocess.run([B, '--warehouse', L, s.replace('Q', q).replace('P', q2)], capture_output=True, text=True); t = time.time() - t
    u = time.time(); w = [tuple(map(str, r)) for r in c.sql(s.replace('Q', q + '::float[]').replace('P', q2 + '::float[]')).fetchall()]; u = time.time() - u
    g = [tuple(r) for r in list(csv.reader(io.StringIO(p.stdout)))[1:]]
    print(f'{t:.2f} {u:.2f}', 'same' if len(g) == len(w) and all(eq(x, y) for a, b in zip(g, w) for x, y in zip(a, b)) else 'DIFFERS', s, p.stderr[-200:] if p.returncode else '')
