# text_extremes.py BIN SEED N: random MIN and MAX of strings against DuckDB, with and without groups, filters, FILTER clauses,
# DISTINCT, joins and unions, also below a GROUP BY, count(DISTINCT) or join on the result,
# and of the text or other value of the row that a number, a text or a struct of two to five fields puts first. Strings come from dictionary and plain pages, share prefixes, and are empty, null or not ASCII.
import csv, io, os, random, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice; T = tempfile.mkdtemp(prefix='iceblood-texts-'); db = duckdb.connect()
tables = []
for k in range(6):
    # Only big tables are read by one scan for each text (pkg/engine/extremes.blood).
    n, m, values = 400000 if k == 0 else C([0, 1, 5000, 30000, 90000]), R.randrange(1, 9999, 2), C([1, 3, 200, 7000, 10 ** 6])
    code = f'((i * {m}) % {values})'
    text = C([f'{code}::VARCHAR', f"'prefix-' || {code}", f"'same-long-prefix-' || lpad({code}::VARCHAR, 9, '0')", f"CASE WHEN {code} % 5 = 0 THEN '' WHEN {code} % 5 = 1 THEN 'é' || {code} WHEN {code} % 5 = 2 THEN chr(({code} % 90 + 33)::INT) ELSE '日本' || {code} END"])
    if C([0, 1]): text = f'CASE WHEN i % {C([1, 2, 13])} = 0 THEN NULL ELSE {text} END'
    path = f'{T}/t{k}.parquet'
    db.execute(f"COPY (SELECT i, i % {C([1, 7, 3000])} g, {text} s, reverse({text}) z FROM range({n}) t(i)) TO '{path}' (ROW_GROUP_SIZE {C([2048, 20000, 122880])}{C(['', ', DICTIONARY_SIZE_LIMIT 1'])})")
    tables.append(f"'{path}'")
def query():
    if R.random() < .15: return f"SELECT {', '.join(R.sample(['min(s)', 'max(s)', 'min(z)', 'max(z)', 'max(b)', 'min(b)'], R.randrange(1, 4)))} FROM (SELECT s, z, g || s b FROM {tables[0]}{C(['', '', ' WHERE g > 0'])})"
    t = C(tables)
    s = lambda: C(['s', 's', 'z', "s || 'x'", 'upper(s)', 'left(z, 2)', "coalesce(s, 'none')"])
    agg = lambda: f"{C(['min', 'max'])}({C(['', '', '', 'DISTINCT '])}{s()}){C(['', '', '', f' FILTER (WHERE i % {C([2, 1000])} = 0)', ' FILTER (WHERE false)'])}"
    def pick():
        # The text of the row that a number and then the text itself put first.
        e, k = s(), C(['i % 10', 'i % 3', 'g', 'CASE WHEN i % 7 = 0 THEN NULL ELSE i % 10 END', '(i % 5) * 0.5::DOUBLE - 1', "DATE '2025-01-01' + (i % 9)::INT", '(i % 10)::HUGEINT * 100000000000000000000'])
        way = lambda: C(['', ' DESC']) + C(['', ' NULLS FIRST', ' NULLS LAST'])
        f = C(['', '', f' FILTER (WHERE {e} IS NOT NULL)', f' FILTER (WHERE i % {C([3, 1000])} = 0)'])
        if R.random() < .6:
            # Another text decides, and the values of its row are asked for, whatever their type. Rows level in both have the same i.
            t = C(['s', 'z']); one = f"({C(['s', 'z'])} || '-' || i)"; v = [C([one, 's', 'z', 'g', 'i', "i * 0.5::DOUBLE", "i::HUGEINT * 10000000000000000000000", "DATE '2020-01-01' + i::INT", "CASE WHEN i % 4 = 0 THEN NULL ELSE i END", 'i % 2 = 0', "[i, g]"]) for _ in range(C([1, 1, 2, 3]))]
            u = f"(CASE WHEN i <> 14 THEN coalesce({t}, '') || '-' || i END)"
            by = C([f'({k}, {u})', f"{{'a': {k}, 'b': {u}}}", u, f'({k}, i % 4, i)', f'({k}, i)', f'({t}, {k}, i)', f"{{'a': {k}, 'b': {t}, 'c': [i, g]}}", f'({k}, 7, {t}, i % 11, i)'])
            order = C([f'{k}{way()}, {u}{way()}', f'{u}{way()}', f'{k}{way()}, i{way()}'])
            return ', '.join(C([f'arg_min({x}, {by}){f}', f'arg_max({x}, {by}){f}', f'first({x} ORDER BY {order}){f}', f'last({x} ORDER BY {order}){f}']) for x in v)
        return C([f'arg_min({e}, ({k}, {e})){f}', f"arg_max({e}, {{'a': {k}, 'b': {e}}}){f}", f'first({e} ORDER BY {k}{way()}, {e}{way()}){f}', f'last({e} ORDER BY {k}{way()}, {e}{way()}){f}', f"({C(['min', 'max'])}({{'a': {C(['i % 10', 'g'])}, 'b': {e}}}){f}).{C('ab')}"])
    if R.random() < .4: agg = pick
    aggs = ', '.join([agg() for _ in range(R.randrange(1, 4))] + C([[], ['count(s)'], ['count(*)', 'max(i)'], ['any_value(g)'][:0]]))
    source = C([t, t, t, f'(SELECT * FROM {t} UNION ALL SELECT i + 1000000 i, g, s, z FROM {C(tables)})', f'(SELECT a.i, a.g, b.s, a.z FROM {t} a JOIN {C(tables)} b ON a.i = b.i)', f'(SELECT i, g, max(s) s, min(z) z FROM {t} GROUP BY i, g)'])
    where = C(['', '', f'WHERE i % {C([2, 500])} = 1', "WHERE s > '5'", 'WHERE false'])
    if R.random() < .3:
        # Results whose strings a later step compares: they need one number for each string.
        f = C(['min(s)', 'max(s)', 'min(s) FILTER (WHERE i % 5 > 0)', 'arg_min(s, (z, s))', 'arg_max(s, (z, s))', 'max(left(s, 9))'])
        one = f'(SELECT {C(["g", "i // 7", "i"])} k, {f} m, max(s) o FROM {source} t {where} GROUP BY 1)'
        return C([f'SELECT m, count(*) FROM {one} GROUP BY m ORDER BY m NULLS LAST LIMIT 500', f'SELECT count(DISTINCT m), count(DISTINCT o), count(m), min(m), max(m) FROM {one}',
                  f'SELECT count(*), min(a.m), max(b.o) FROM {one} a JOIN (SELECT DISTINCT s, s o FROM {t}) b ON a.m = b.s', f'SELECT count(*), count(m) FROM {one} WHERE m = o'])
    if C([0, 1]): return f'SELECT {aggs} FROM {source} t {where}'
    return f'SELECT g, {aggs} FROM {source} t {where} GROUP BY g ORDER BY g'
bad = 0
for _ in range(N):
    q, opts = query(), C([[], [], ['--workers', '1'], ['--memory', '1']])
    want = [['NULL' if v is None else str(v).lower() if isinstance(v, bool) else str(v) for v in x] for x in db.execute(q).fetchall()]
    r = subprocess.run([BIN, '--no-init', *opts, q], capture_output=True, text=True)
    got = list(csv.reader(io.StringIO(r.stdout)))[1:]
    if r.returncode or [x or [''] for x in got] != want: bad += 1; print('BAD', opts, q, r.stderr[-300:], got[:2], want[:2], flush=True)
print(f'{seed}: {N} queries, {bad} bad')
sys.exit(bad > 0)
