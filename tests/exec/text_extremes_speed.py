"""text_extremes_speed.py [--footer-only | --ordered] [--rows N] [--runs N] BIN..: latency and rows read of
MIN, MAX and ORDER BY .. LIMIT of strings (with BIGINT controls) against DuckDB, on local files, warm, data cache off.

Modes:
  default        runs grouped/filtered scans (8M and 12M rows), whole-table MIN/MAX (1, 2, 6, 49 row groups),
                 and ordered scans with WHERE hash(n) % 7 <> 3 (6 and 49 row groups).
  --footer-only  runs only the whole-table MIN/MAX shapes (1, 2, 6, 49 row groups).
  --ordered      runs only the ordered scan shapes (6 and 49 row groups, 1, 2, 4 workers).
"""
import argparse, os, platform, re, shutil, statistics, subprocess, sys, tempfile, time
import duckdb

ap = argparse.ArgumentParser()
ap.add_argument('--footer-only', action='store_true')
ap.add_argument('--ordered', action='store_true')
ap.add_argument('--rows', type=int, default=6_000_000)
ap.add_argument('--runs', type=int, default=0)
ap.add_argument('bins', nargs='+')
opts = ap.parse_args()

BINS = [os.path.abspath(b) for b in opts.bins]
ROWS = opts.rows
W = tempfile.mkdtemp(prefix='iceblood-text-speed-')
db = duckdb.connect()
db.execute('SET enable_progress_bar = false')


def median(run, times=5):
    run()  # warm
    out = []
    for _ in range(times):
        t = time.perf_counter()
        run()
        out.append((time.perf_counter() - t) * 1000)
    return round(statistics.median(out), 1)


def warm_duckdb(sql, threads, runs=7):
    db.execute(f'SET threads = {threads}')
    out = []
    want = None
    for _ in range(runs):
        t = time.perf_counter()
        want = db.execute(sql).fetchone()[0]
        out.append((time.perf_counter() - t) * 1000)
    return want, statistics.median(out[1:] or out)


def warm_iceblood(binary, sql, workers, want, runs=7):
    p = subprocess.run([binary, '--no-init', '--workers', str(workers), '--cache-memory', '0', '--repeat', str(runs), sql],
                       capture_output=True, text=True, check=True)
    took = [int(t) / 1000.0 for t in re.findall(r'time_us=(\d+)', p.stdout + p.stderr)]
    if want not in p.stdout:
        sys.exit(f'{binary} mismatch on {sql}: got {p.stdout[:200]}, want {want}')
    return statistics.median(took[1:] or took)


def rows_read(bin_path, workers, sql):
    p = subprocess.run(
        [bin_path, '--no-init', '--cache-memory', '0', '--workers', str(workers), 'EXPLAIN ANALYZE ' + sql],
        capture_output=True, text=True, check=True,
    )
    m = re.search(r'read ([\d,]+) rows', p.stdout)
    return int(m.group(1).replace(',', '')) if m else -1


def time_bin(bin_path, workers, sql, times=5):
    return median(
        lambda: subprocess.run(
            [bin_path, '--no-init', '--cache-memory', '0', '--workers', str(workers), sql],
            capture_output=True, check=True,
        ),
        times=times,
    )


def time_duck(workers, sql, times=5):
    db.execute(f'SET threads = {workers}')
    return median(lambda: db.execute(sql).fetchall(), times=times)


try:
    print(f'machine: {platform.machine()}, {os.cpu_count()} cores, DuckDB {duckdb.__version__}', flush=True)
    run_grouped = not opts.footer_only and not opts.ordered
    run_footer = opts.footer_only or not opts.ordered
    run_ordered = opts.ordered or not opts.footer_only

    if run_grouped:
        t_rows = ROWS * 4 // 3
        k_rows = ROWS * 2
        g_runs = opts.runs or 3
        s_runs = opts.runs or 7
        db.execute(f"""COPY (SELECT 'val' || ((i * 7919) % 1000) v, 'name' || lpad(((i * 2654435761) % {t_rows})::VARCHAR, 9, '0') u, i % 100 f
                       FROM range({t_rows}) t(i)) TO '{W}/t.parquet'""")
        # 12 million rows of 1.5 million keys that return at random, so that a string that leads in one worker mostly loses in the merge.
        db.execute(f"""COPY (SELECT (hash(i, 1) % 1500000)::INT k, md5(i::VARCHAR) || (i % 1000) s FROM range({k_rows}) t(i)) TO '{W}/k.parquet'""")

        db.execute('SET threads = 4')
        for f in ['max(s)', 'first(s ORDER BY k)']:
            sql = f"SELECT count(*), min(m) FROM (SELECT k, {f} m FROM '{W}/k.parquet' GROUP BY k)"
            ours = [median(lambda b=b: subprocess.run([b, '--no-init', '--workers', '4', sql], capture_output=True, check=True), g_runs) for b in BINS]
            print(f'{f} of 1.5M groups, 4 threads: iceblood {ours} ms, DuckDB {median(lambda: db.execute(sql).fetchall(), g_runs)} ms', flush=True)
        db.execute('SET threads = 1')
        for q in ['SELECT max(v), min(v) FROM t WHERE f < 90', 'SELECT f, max(v) FROM t GROUP BY f', 'SELECT f, max(u) FROM t GROUP BY f']:
            sql = q.replace(' t ', f" '{W}/t.parquet' ")
            ours = [median(lambda b=b: subprocess.run([b, '--no-init', '--workers', '1', sql], capture_output=True, check=True), s_runs) for b in BINS]
            print(f'{q:<46} iceblood {ours} ms, DuckDB {median(lambda: db.execute(sql).fetchall(), s_runs)} ms', flush=True)

    if run_footer:
        f_runs = opts.runs or 7
        rg_shapes = [(1, max(ROWS, 1)), (2, max(ROWS // 2, 1)), (6, max(ROWS // 6, 1)), (49, max(ROWS // 49, 1))]
        for rgs, rg_size in rg_shapes:
            db.execute(f"""COPY (
                SELECT 'row_' || lpad(i::VARCHAR, 14, '0') rising,
                       'row_' || lpad(({ROWS - 1} - i)::VARCHAR, 14, '0') falling,
                       'rnd_' || lpad(((i * 2654435761) % {ROWS})::VARCHAR, 14, '0') rand,
                       'val_' || lpad(((i * 7919) % 2000)::VARCHAR, 14, '0') few
                FROM range({ROWS}) t(i)
            ) TO '{W}/rg{rgs}.parquet' (ROW_GROUP_SIZE {rg_size})""")

        print(f'\n--- Whole-table MIN/MAX ({ROWS:,} rows, 18-byte text, warm, --cache-memory 0) ---', flush=True)
        for rgs, _ in rg_shapes:
            path = f'{W}/rg{rgs}.parquet'
            for col in ('rising', 'falling', 'rand', 'few'):
                for fn in ('min', 'max'):
                    sql = f"SELECT {fn}({col}) FROM '{path}'"
                    row = [f'{rgs:>2}rg {fn}({col:<7})']
                    for w in (1, 4):
                        want, d_ms = warm_duckdb(sql, w, f_runs)
                        ib_ms = [warm_iceblood(b, sql, w, want, f_runs) for b in BINS]
                        ib_str = '/'.join(f'{x:.2f}' for x in ib_ms)
                        row.append(f'{w}w: ib={ib_str} ms ddb={d_ms:.2f} ms')
                    print('  '.join(row), flush=True)

    if run_ordered:
        o_runs = opts.runs or 5
        ord_shapes = [
            ('6 row groups', 1_048_576 if ROWS == 6_000_000 else max(ROWS // 6, 1)),
            ('49 row groups', 122_880 if ROWS == 6_000_000 else max(ROWS // 49, 1)),
        ]
        for label, rg_size in ord_shapes:
            path = f'{W}/ord_{rg_size}.parquet'
            db.execute(f"""COPY (
                SELECT i::BIGINT n,
                       ({ROWS} - i)::BIGINT dn,
                       (hash(i) >> 1)::BIGINT rn,
                       'Customer#' || lpad((i + 1)::VARCHAR, 9, '0') t,
                       'Customer#' || lpad(({ROWS} - i)::VARCHAR, 9, '0') dt,
                       md5(i::VARCHAR) md
                FROM range({ROWS}) r(i)
            ) TO '{path}' (ROW_GROUP_SIZE {rg_size})""")

            shapes = [
                ('max(n), rising BIGINT',             f"SELECT max(n) FROM '{path}' WHERE hash(n) % 7 <> 3"),
                ('max(text), rising Customer#',       f"SELECT max(t) FROM '{path}' WHERE hash(n) % 7 <> 3"),
                ('max(rn), random BIGINT',            f"SELECT max(rn) FROM '{path}' WHERE hash(n) % 7 <> 3"),
                ('max(md5), random text',             f"SELECT max(md) FROM '{path}' WHERE hash(n) % 7 <> 3"),
                ('min(dn), falling BIGINT',           f"SELECT min(dn) FROM '{path}' WHERE hash(n) % 7 <> 3"),
                ('min(dt), falling text',             f"SELECT min(dt) FROM '{path}' WHERE hash(n) % 7 <> 3"),
                ('ORDER BY n DESC LIMIT 10 (rising)', f"SELECT n FROM '{path}' WHERE hash(n) % 7 <> 3 ORDER BY n DESC LIMIT 10"),
                ('ORDER BY t DESC LIMIT 10 (rising)', f"SELECT t FROM '{path}' WHERE hash(n) % 7 <> 3 ORDER BY t DESC LIMIT 10"),
                ('ORDER BY n DESC LIMIT 1000 (ris)',  f"SELECT n FROM '{path}' WHERE hash(n) % 7 <> 3 ORDER BY n DESC LIMIT 1000"),
                ('ORDER BY t DESC LIMIT 1000 (ris)',  f"SELECT t FROM '{path}' WHERE hash(n) % 7 <> 3 ORDER BY t DESC LIMIT 1000"),
                ('ORDER BY rn DESC LIMIT 10 (rand)',  f"SELECT rn FROM '{path}' WHERE hash(n) % 7 <> 3 ORDER BY rn DESC LIMIT 10"),
                ('ORDER BY md DESC LIMIT 10 (rand)',  f"SELECT md FROM '{path}' WHERE hash(n) % 7 <> 3 ORDER BY md DESC LIMIT 10"),
                ('ORDER BY rn DESC LIMIT 1000 (rnd)', f"SELECT rn FROM '{path}' WHERE hash(n) % 7 <> 3 ORDER BY rn DESC LIMIT 1000"),
                ('ORDER BY md DESC LIMIT 1000 (rnd)', f"SELECT md FROM '{path}' WHERE hash(n) % 7 <> 3 ORDER BY md DESC LIMIT 1000"),
            ]

            print(f'\n=== {label} ({ROWS:,} rows, warm, --cache-memory 0) ===', flush=True)
            for name, sql in shapes:
                parts = []
                for b in BINS:
                    rr = [rows_read(b, w, sql) for w in (1, 2, 4)]
                    ms = [time_bin(b, w, sql, times=o_runs) for w in (1, 2, 4)]
                    parts.append(f"{os.path.basename(b)} rows={rr[0]:,}|{rr[1]:,}|{rr[2]:,} ms={ms[0]}|{ms[1]}|{ms[2]}")
                dms = [time_duck(w, sql, times=o_runs) for w in (1, 2, 4)]
                parts.append(f"DuckDB ms={dms[0]}|{dms[1]}|{dms[2]}")
                print(f'{name:<36} ' + '  '.join(parts), flush=True)
finally:
    shutil.rmtree(W, ignore_errors=True)
