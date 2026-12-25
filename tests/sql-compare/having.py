"""having.py BIN SEED N: HAVING, ORDER BY and outer filters over distinct counts, sums that may be NaN, and more aggregates, on 100k to 400k rows."""
# The sign of a NaN isn't compared.
import csv, io, random, subprocess, sys, duckdb
BIN, SEED, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]); R = random.Random(SEED); C = R.choice
db = duckdb.connect(); bad = ref = 0
def run(q):
    try: p = subprocess.run([BIN, '--no-init', q], capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired: return 'HUNG'
    return p.stderr[:200] if p.returncode else sorted(list(csv.reader(io.StringIO(p.stdout)))[1:])
def close(a, b):
    if a == b: return True
    try: return abs(float(a) - float(b)) <= 1e-9 * max(1, abs(float(b)))
    except ValueError: return False
for _ in range(N):
    n = C([3000, 120000, 200000, 400000]); g = C([1, 3, 20, 500, 30000]); v = C([2, 50, 5000, n])
    txt = C([f"'t' || (r * 7919 % {v})", f"CASE WHEN r % 3 = 0 THEN 'a long text that fits no number ' || (r % {v}) ELSE (r % {v})::varchar END", f"CASE WHEN r % 5 > 0 THEN md5((r % {v})::varchar) END", f"(r % {v})::varchar", f"repeat('z', (r % 13)::int) || (r % {v})"])
    fl = C(["CASE WHEN r % 1009 = 0 THEN 'inf'::double WHEN r % 1013 = 0 THEN '-inf'::double ELSE r % 10 END", "CASE WHEN r % 9999 = 5 THEN 'nan'::double ELSE (r % 7)::double END", "(r % 100)::double"])
    base = f"SELECT r, CASE WHEN r % 41 > 0 THEN r % {g} END k, 'g' || (r % {g} // 2) kt, {txt} s, {fl} f, r * 31 % {v} i, (r % 97 / 4)::decimal(18, 2) d FROM range({n}) t(r)"
    key = C(['k', 'kt', 'k % 7', 'k, kt', 'length(s)', None]); A = ['count(DISTINCT s)', 'count(DISTINCT i)', 'count(DISTINCT s) FILTER (i % 2 = 0)', 'sum(f)', 'count(*)', 'max(s)', 'count(DISTINCT d)', 'sum(DISTINCT i)', 'avg(d)', 'min(f)', 'max(f)', 'count(DISTINCT upper(s))', 'quantile_disc(i, 0.3)', 'bit_xor(i)', 'avg(DISTINCT i)', 'count(DISTINCT f)', "string_agg(DISTINCT s[1:1], '' ORDER BY s[1:1])"]
    a = [C(A) for _ in range(C([1, 2, 3]))]; h = C(A[:3] + A[4:5] + A[6:7]); lim = C([0, 1, 2, v // 3, v // 2, v - 1, n // g // 2])
    hav = C([f"{h} > {lim}", f"{h} >= {lim} AND {C(A[:3])} < {lim + 50}", f"{h} = {v}", f"{lim} < {h}", f"isnan(sum(f)) OR {h} <= {lim}", f"{h} BETWEEN {lim} AND {2 * lim + 5}", f"NOT {h} > {lim}"])
    keys = f'{key}, ' if key else ''; w = C(['', '', ' WHERE i % 3 > 0', ' WHERE s IS NOT NULL'])
    inner = f"SELECT {keys}{', '.join(f'{x} a{j}' for j, x in enumerate(a))} FROM t{w}{' GROUP BY ' + key if key else ''} HAVING {hav}"
    q = C([inner, inner, f"SELECT {C(['sum(f)', 'max(f)', 'sum(f) + 0'])} x, count(*) c FROM (SELECT k, r % 6 z, sum(f) f FROM t GROUP BY 1, 2) GROUP BY f", f"SELECT DISTINCT sum(f) x FROM t GROUP BY {key or 'k'}",
           f"SELECT x, count(*), sum(c) FROM (SELECT k, sum(f) x, count(DISTINCT s) c FROM t GROUP BY k) GROUP BY x", f"SELECT * FROM (SELECT {key or 'k'} AS y1, count(DISTINCT s) c FROM t GROUP BY {key or 'k'}) WHERE c > {lim}".replace('k, kt AS y1', 'k, kt') , f"SELECT k, count(DISTINCT s) c, count(DISTINCT i) FROM t GROUP BY GROUPING SETS ((k), (), (kt, k)) HAVING count(DISTINCT s) > {lim}"])
    q = f"WITH t AS{C(['', ' MATERIALIZED'])} ({base}) {q}"
    try: want = sorted([['NULL' if x is None else x for x in r] for r in db.execute(f"SELECT COLUMNS(*)::varchar FROM ({q})").fetchall()])
    except duckdb.Error as e: ref += 1; continue
    got = run(f"SELECT COLUMNS(*)::varchar FROM ({q})")
    want = sorted([[x.replace('-nan', 'nan') for x in r] for r in want]); got = got if isinstance(got, str) else sorted([[x.replace('-nan', 'nan') for x in r] for r in got])
    if got != want and not (not isinstance(got, str) and len(got) == len(want) and all(close(a, b) for x, y in zip(got, want) for a, b in zip(x, y))):
        bad += 1; print('BAD', q, '\n   ', got[:3], '\n   ', want[:3], len(got), len(want))
print(SEED, N, 'refused', ref, 'bad', bad)
