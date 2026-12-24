# near_shares.py BIN SEED N: approx_quantile by group, which is exact here, against its definition written out in DuckDB: value i of n stands
# at i + 0.5, and share q lies between the two values around q * n. NaN, infinities, nulls, dates, decimals, several shares, FILTER.
# Without GROUP BY a sample is taken from 4,096 rows on, so there the answer's rank may be off by 1%.
import csv, io, os, random, struct, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice; T = tempfile.mkdtemp(prefix='iceblood-shares-'); db = duckdb.connect()
tables = []
for n in [0, 1, 40, 5000, 60000]:
    v = lambda: C(['i', '-i', '(i * 7919) % 100003', 'i % 3', '(i * 31 % 1000) ** 3', 'CASE WHEN i % 100 < 97 THEN 5 ELSE i END', '42'])
    null = lambda e: f'CASE WHEN i % {C([2, 17])} = 0 THEN NULL ELSE {e} END' if C([0, 0, 1]) else e
    real = C(['{} / 7.0', "CASE WHEN i % 5 = 0 THEN 'nan'::DOUBLE WHEN i % 5 = 1 THEN 'inf'::DOUBLE WHEN i % 5 = 2 THEN '-inf'::DOUBLE ELSE {} / 3.0 END"])
    cols = [f'{null(v())}::BIGINT a', f'{null(real.format(v()))}::DOUBLE b', f"{null(f'(DATE {chr(39)}2020-01-01{chr(39)} + ({v()} % 9000)::INT)')}::DATE c", f'{null(f"make_timestamp(({v()} * 1000003)::BIGINT)")} d',
            f'(({null(v())}) % 1000000)::DECIMAL(12,3) e', f'({null(v())} % 1000)::DECIMAL(30,2) f']
    db.execute(f"COPY (SELECT i, i % 7 k, i // 3 m, i * 7919 % 211 p, {', '.join(cols)} FROM range({n}) t(i)) TO '{T}/t{n}.parquet' (ROW_GROUP_SIZE {C([10000, 122880])})")
    tables.append(f"'{T}/t{n}.parquet'")
# What a value is as a number, and how it is read back.
WORD = {'c': "(epoch_us({0}::TIMESTAMP) / 86400000000)::DOUBLE", 'd': 'epoch_us({0})::DOUBLE'}
def number(c): return WORD.get(c, '{0}::DOUBLE').format(c)
bad = refused = 0
for _ in range(N):
    t, by = C(tables + tables[2:]), C(['k', 'm', 'p', 'i % 2', 'i', ''])
    parts = []
    for _ in range(C([1, 1, 2, 3])):
        qs = [round(R.random(), 3) if R.random() < .5 else C([0, .5, .95, .99, 1]) for _ in range(C([1, 1, 1, 2, 3, 6]))]
        parts.append((C('abcdef'), qs, C(['', '', 'i % 3 = 1', 'a > 5'])))
    keep = lambda w: f' FILTER (WHERE {w})' if w else ''
    ours, want = [], []
    for c, qs, w in parts:
        x = f"approx_quantile({c}, {qs[0] if len(qs) == 1 else qs}){keep(w)}"
        for i in range(len(qs)): ours.append(number(x if len(qs) == 1 else f'({x})[{i + 1}]') if c not in 'cd' else number(c).replace(c + '::TIMESTAMP', f"({x if len(qs) == 1 else f'({x})[{i + 1}]'})::TIMESTAMP") if c == 'c' else f"epoch_us({x if len(qs) == 1 else f'({x})[{i + 1}]'})::DOUBLE")
        want.append(f"list_sort(list({number(c)}) FILTER (WHERE isfinite({number(c)}){f' AND {w}' if w else ''}))")
    group = f' GROUP BY {by} ORDER BY {by}' if by else ''
    q = f'SELECT {", ".join(ours)} FROM {t}{group}'
    rows = db.execute(f'SELECT {", ".join(want)} FROM {t}{group}').fetchall()
    p = subprocess.run([BIN, *C([[], [], ['--memory', '4'], ['--workers', '1']]), q], capture_output=True, text=True, timeout=120)
    got = [g or [''] for g in list(csv.reader(io.StringIO(p.stdout)))[1:]]
    why = p.stderr[:300] if p.returncode else 'rows' if len(got) != len(rows) else ''
    for g, r in zip(got, rows):
        if why: break
        at = 0
        for (c, qs, _), xs in zip(parts, r):
            for s in qs:
                o = g[at]; at += 1
                if not xs or o == 'NULL':
                    if (o == 'NULL') != (not xs): why = (c, s, o, xs and xs[:5])
                    continue
                o, n, s = float(o), len(xs), struct.unpack('f', struct.pack('f', s))[0]
                if not by and n >= 4096:
                    if not xs[max(0, int((s - .01) * n))] - 1 <= o <= xs[min(n - 1, int((s + .01) * n) + 1)] + 1: why = (c, s, o, 'sample')
                    continue
                place = min(max(s * n - .5, 0), n - 1); i = int(place); e = xs[i] + (xs[min(i + 1, n - 1)] - xs[i]) * (place - i)
                # Whole numbers, days and decimals are rounded to what their type has.
                if abs(o - e) > {'a': .501, 'c': .501, 'd': .501, 'e': .000501, 'f': .00501}.get(c, 0) + 1e-9 * abs(e): why = (c, s, o, e, n)
    if why: bad += 1; print('BAD', q, why)
print(f'{seed}: {N} queries, {bad} bad')
