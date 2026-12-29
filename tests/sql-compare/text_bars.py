# text_bars.py BIN SEED N [--workers W]: random ORDER BY text LIMIT n, MIN and MAX of text against DuckDB where many
# files, row groups and pages start with the same string, so that which of them may be left out is about ties.
# Covers nulls first/last, ascending/descending, empty strings, common prefixes of 8+ and 300+ bytes, strings over
# 300 bytes, ties across files, LIMIT with OFFSET, DISTINCT / GROUP BY, joins, unions, and Iceberg tables with deletes.
# One query in eight reads long URLs that nearly all differ, with little memory, so that workers drop the strings of
# earlier row groups and number later ones anew.
import csv, io, os, random, shutil, subprocess, sys, tempfile
import duckdb

args = sys.argv[1:]
fixed_workers = None
if '--workers' in args:
    idx = args.index('--workers')
    fixed_workers = args[idx + 1]
    del args[idx:idx + 2]
BIN, seed, N = os.path.abspath(args[0]), int(args[1]), int(args[2])
R = random.Random(seed); C = R.choice; T = tempfile.mkdtemp(prefix='iceblood-bars-'); db = duckdb.connect()

try:
    tables = []
    for k in range(6):
        m, values = R.randrange(1, 9999, 2), C([1, 2, 5, 40, 3000])
        code = C([f'((i * {m}) % {values})', f'(i // {C([700, 5000, 40000])})', f'least(i * {m} % 77, i * 31 % 50)'])
        long_pfx = 'long-common-prefix-0123456789-' * 11  # 330 bytes
        text = C([
            f'{code}::VARCHAR',
            f"'https://a.b/' || {code}",
            f"'Customer#' || lpad({code}::VARCHAR, 9, '0')",
            f"'{long_pfx}' || lpad({code}::VARCHAR, 6, '0')",
            f"strftime(DATE '2026-01-01' + ({code} % 900)::INT, '%Y-%m-%d')",
            f"CASE WHEN {code} % 5 = 0 THEN '' ELSE repeat('é', ({code} % 9)::INT) || {code} END",
        ])
        if C([0, 1]): text = f'CASE WHEN i % {C([2, 13, 9000])} = 0 THEN NULL ELSE {text} END'
        os.mkdir(f'{T}/t{k}')
        for f in range(C([1, 3, 12])):
            n = C([100, 9000, 60000])
            db.execute(f"COPY (SELECT i, i % 50 g, {text} s FROM range({f * 50000}, {f * 50000 + n}) t(i)) TO '{T}/t{k}/{f}.parquet' (ROW_GROUP_SIZE {C([2048, 10000, 122880])}{C(['', ', DICTIONARY_SIZE_LIMIT 1'])})")
        tables.append(f"'{T}/t{k}/*.parquet'")

    # Multi-file table with explicit ties across files, empty strings, nulls, >8B prefixes and >300B strings.
    os.mkdir(f'{T}/ties')
    long320 = 'prefix-shared-across-files-0123456789-' * 9  # 342 bytes
    for f in range(4):
        db.execute(
            f"COPY (SELECT ({f} * 40000 + i)::BIGINT i, (i % 50)::BIGINT g, "
            f"CASE WHEN i % 19 = 0 THEN NULL "
            f"WHEN i % 17 = 0 THEN '' "
            f"WHEN i % 5 = 0 THEN '{long320}' || lpad(((i % 12) + {f % 2})::VARCHAR, 4, '0') "
            f"ELSE 'Customer#' || lpad(((i % 30) + ({f} // 2) * 10)::VARCHAR, 9, '0') END s "
            f"FROM range(30000) t(i)) TO '{T}/ties/{f}.parquet' (ROW_GROUP_SIZE {C([4096, 10000])})"
        )
    tables.append(f"'{T}/ties/*.parquet'")

    # Iceberg tables with multiple files and position/equality deletes.
    lake = f'{T}/lake'
    os.mkdir(lake)
    ice_tables = []
    for k in range(2):
        name = f'ice{k}'
        long_p = 'iceberg-long-prefix-0123456789-' * 11  # 341 bytes
        src_sql = (
            f"SELECT i::BIGINT i, (i % 50)::BIGINT g, "
            f"CASE WHEN i % 11 = 0 THEN NULL "
            f"WHEN i % 9 = 0 THEN '' "
            f"WHEN i % 4 = 0 THEN '{long_p}' || lpad(((i * 7 + {k}) % 60)::VARCHAR, 5, '0') "
            f"ELSE 'Customer#' || lpad(((i // 400) % 40 + (i % 3))::VARCHAR, 9, '0') END s "
            f"FROM range(60000) t(i)"
        )
        pq = f'{T}/{name}_src.parquet'
        db.execute(f"CREATE TABLE {name} AS {src_sql}")
        db.execute(f"COPY (SELECT * FROM {name}) TO '{pq}' (ROW_GROUP_SIZE 10000)")
        del1 = f"i % {C([3, 7])} = 0"
        del2 = f"i BETWEEN {15000 + k * 5000} AND {25000 + k * 5000}"
        db.execute(f"DELETE FROM {name} WHERE {del1}")
        db.execute(f"DELETE FROM {name} WHERE {del2}")
        script = (
            f"CREATE TABLE {name} AS SELECT * FROM read_parquet('{pq}') WHERE i < 20000; "
            f"INSERT INTO {name} SELECT * FROM read_parquet('{pq}') WHERE i >= 20000 AND i < 40000; "
            f"INSERT INTO {name} SELECT * FROM read_parquet('{pq}') WHERE i >= 40000; "
            f"DELETE FROM {name} WHERE {del1}; "
            f"DELETE FROM {name} WHERE {del2};"
        )
        subprocess.run([BIN, '--no-init', '--folder', lake, script], capture_output=True, text=True, check=True, timeout=120)
        ice_tables.append(name)

    os.mkdir(f'{T}/urls')
    db.execute(f"COPY (SELECT i, i % 50 g, 'https://a.b/' || lpad((hash(i // 3) % 100000000)::VARCHAR, 9, '0') || repeat('x', 40) s FROM range(1200000) t(i)) TO '{T}/urls/0.parquet' (ROW_GROUP_SIZE {C([60000, 122880])}, DICTIONARY_SIZE_LIMIT 200000)")

    all_tables = tables + ice_tables

    def query(t):
        where = C(['', '', '', f'WHERE i % {C([2, 500])} = 1', "WHERE s > '2'", 'WHERE g < 7'])
        if R.random() < .25:
            return f"SELECT {C(['min', 'max'])}(s){C(['', '', ' FILTER (WHERE g = 3)'])} FROM {t} {where}"
        way = f"{C(['', ' DESC'])} NULLS {C(['FIRST', 'LAST'])}"
        limit = f"LIMIT {C([1, 2, 10, 100, 5000])}{C(['', '', f' OFFSET {R.randrange(300)}'])}"
        kind = R.randrange(6)
        if kind == 0: return f'SELECT s, i, g FROM {t} {where} ORDER BY s{way}, i{C(["", " DESC"])} {limit}'
        if kind == 1: return f'SELECT s FROM (SELECT * FROM {t} UNION ALL SELECT * FROM {C(all_tables)}) {where} ORDER BY s{way} {limit}'
        if kind == 2: return f'SELECT s, w FROM {t} JOIN (SELECT range g, range % 3 w FROM range(40)) USING (g) {where} ORDER BY s{way}, w {limit}'
        if kind == 3: return f'SELECT DISTINCT s FROM {t} {where} ORDER BY s{way} {limit}'
        if kind == 4: return f'SELECT s, count(*) FROM {t} {where} GROUP BY s ORDER BY s{way} {limit}'
        return f'SELECT s FROM {t} {where} ORDER BY s{way} {limit}'

    bad = 0
    for _ in range(N):
        many = R.random() < .125
        t = f"'{T}/urls/*.parquet'" if many else C(all_tables)
        q = query(t)
        workers = fixed_workers if fixed_workers is not None else C(['1', '2', '4'])
        how = ['--no-init', '--folder', lake, '--workers', workers]
        if many: how += ['--memory', '200']
        want = [['NULL' if v is None else str(v) for v in r] for r in db.execute(q).fetchall()]
        p = subprocess.run([BIN, *how, q], capture_output=True, text=True, timeout=120)
        got = list(csv.reader(io.StringIO(p.stdout)))[1:]
        got = [r or [''] for r in got if not (r and r[0].startswith('time_us='))]
        if p.returncode or got != want:
            bad += 1; print('BAD', how, q, p.stderr[:300], got[:3], want[:3], len(got), len(want), flush=True)
    print(f'{seed}: {N} queries, {bad} bad')
    sys.exit(bad > 0)
finally:
    shutil.rmtree(T, ignore_errors=True)
