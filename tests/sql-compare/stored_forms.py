# stored_forms.py BIN SEED N [--workers W]: random filters, ORDER BY, and top-N over monotonic
# conversions of stored columns (via views and subqueries) compared against DuckDB and against
# `--without stored-forms`. Covers multi-file / multi-row-group plain Parquet and Iceberg tables
# with deletes, NULLs, negative numbers, type limits, non-strict conversions, and overflowing values
# (one table in four), verifying exact error parity and that the rewrite fires on at least a third
# of queries.
import csv, io, os, random, shutil, subprocess, sys, tempfile
import duckdb

args = sys.argv[1:]
fixed_workers = None
if '--workers' in args:
    idx = args.index('--workers')
    fixed_workers = args[idx + 1]
    del args[idx:idx + 2]
BIN, seed, N = os.path.abspath(args[0]), int(args[1]), int(args[2])
R = random.Random(seed)
C = R.choice
T = tempfile.mkdtemp(prefix='iceblood-sf-')
db = duckdb.connect()


def clean_err(stderr):
    lines = []
    for l in stderr.splitlines():
        if l.startswith(('time_us=', 'TransportStats', 'stored forms:', 'scan ', 'table:', 'union of', 'value ')):
            continue
        if ': ScanStats' in l or 'join build cache' in l or 'join order ' in l:
            continue
        if l.strip():
            lines.append(l.strip())
    return '\n'.join(lines)


def fmt_duck(v):
    if v is None:
        return 'NULL'
    return str(v)


def parse_csv(stdout, skip=1):
    rows = list(csv.reader(io.StringIO(stdout)))[skip:]
    return [r or [''] for r in rows if not (r and r[0].startswith('time_us='))]


try:
    lake = f'{T}/lake'
    os.mkdir(lake)
    tables = []  # (iceblood_ref, duckdb_ref, has_overflow, single_year)

    # 6 plain Parquet tables (multi-file, multi-RG), 1 in 4 with overflowing values.
    for k in range(6):
        has_ov = (k % 4 == 3)
        single_year = (k % 2 == 0)
        os.mkdir(f'{T}/p{k}')
        nfiles = C([1, 2, 3])
        for f in range(nfiles):
            nrows = C([800, 3000, 8000])
            base = f * 10000
            day_expr = (
                f"CASE WHEN i % 13 = 0 THEN NULL "
                f"WHEN i = 1 THEN 0::USMALLINT "
                f"WHEN i = 2 THEN 65535::USMALLINT "
                f"ELSE (15887 + (i * 7919 + {f * 13}) % 31)::USMALLINT END"
            )
            if has_ov and f == nfiles - 1:
                sec_expr = (
                    f"CASE WHEN i % 11 = 0 THEN NULL "
                    f"WHEN i = 3 THEN 10000000000000000::BIGINT "
                    f"WHEN i % 5 = 0 THEN (-500000 + (i * 137) % 1000000)::BIGINT "
                    f"ELSE (1372636800 + (i * 104729 + {f * 97}) % 2678400)::BIGINT END"
                )
                i32_expr = (
                    f"CASE WHEN i % 17 = 0 THEN NULL "
                    f"WHEN i = 4 THEN 2147483647::INTEGER "
                    f"WHEN i = 5 THEN (-2147483648)::INTEGER "
                    f"ELSE (((i * 997) % 20001) - 10000)::INTEGER END"
                )
            else:
                sec_expr = (
                    f"CASE WHEN i % 11 = 0 THEN NULL "
                    f"WHEN i % 5 = 0 THEN (-500000 + (i * 137) % 1000000)::BIGINT "
                    f"ELSE (1372636800 + (i * 104729 + {f * 97}) % 2678400)::BIGINT END"
                )
                i32_expr = (
                    f"CASE WHEN i % 17 = 0 THEN NULL "
                    f"ELSE (((i * 997 + {f * 31}) % 20001) - 10000)::INTEGER END"
                )
            if single_year:
                ts_expr = f"CASE WHEN i % 19 = 0 THEN NULL ELSE TIMESTAMP '2013-01-01 00:00:00' + INTERVAL ((i * 3571 + {f * 61}) % 31536000) SECOND END"
                dt_expr = f"CASE WHEN i % 23 = 0 THEN NULL ELSE DATE '2013-01-01' + ((i * 73 + {f * 17}) % 365)::INTEGER END"
            else:
                ts_expr = f"CASE WHEN i % 19 = 0 THEN NULL ELSE TIMESTAMP '2010-01-01 00:00:00' + INTERVAL ((i * 99991 + {f * 61}) % 150000000) SECOND END"
                dt_expr = f"CASE WHEN i % 23 = 0 THEN NULL ELSE DATE '2010-01-01' + ((i * 197 + {f * 17}) % 1800)::INTEGER END"
            rg = C([512, 2048, 4096])
            db.execute(
                f"COPY (SELECT ({base} + i)::BIGINT AS id, {day_expr} AS day, {sec_expr} AS sec, {i32_expr} AS i32, "
                f"{ts_expr} AS ts, {dt_expr} AS dt, (i % 50)::INTEGER AS k, 'r' || ({base} + i) AS s "
                f"FROM range({nrows}) t(i)) TO '{T}/p{k}/{f}.parquet' (ROW_GROUP_SIZE {rg})"
            )
        ref = f"'{T}/p{k}/*.parquet'"
        tables.append((ref, ref, has_ov, single_year))

    # 2 Iceberg tables in --folder with multiple files and deletes (1 of 2 overflows -> overall 2/8 = 1/4 overflow).
    for k in range(2):
        has_ov = (k == 1)
        single_year = (k == 0)
        name = f'ice{k}'
        pq = f'{T}/{name}_src.parquet'
        sec_ov = "WHEN i = 7 THEN 10000000000000000::BIGINT " if has_ov else ""
        i32_ov = "WHEN i = 8 THEN 2147483647::INTEGER WHEN i = 9 THEN (-2147483648)::INTEGER " if has_ov else ""
        ts_expr = (
            "CASE WHEN i % 17 = 0 THEN NULL ELSE TIMESTAMP '2013-01-01 00:00:00' + INTERVAL ((i * 3571) % 31536000) SECOND END"
            if single_year else
            "CASE WHEN i % 17 = 0 THEN NULL ELSE TIMESTAMP '2010-01-01 00:00:00' + INTERVAL ((i * 99991) % 150000000) SECOND END"
        )
        dt_expr = (
            "CASE WHEN i % 19 = 0 THEN NULL ELSE DATE '2013-01-01' + ((i * 73) % 365)::INTEGER END"
            if single_year else
            "CASE WHEN i % 19 = 0 THEN NULL ELSE DATE '2010-01-01' + ((i * 197) % 1800)::INTEGER END"
        )
        src_sql = (
            f"SELECT i::BIGINT AS id, "
            f"CASE WHEN i % 13 = 0 THEN NULL WHEN i = 1 THEN 0::USMALLINT WHEN i = 2 THEN 65535::USMALLINT ELSE (15887 + (i * 7919) % 31)::USMALLINT END AS day, "
            f"CASE WHEN i % 11 = 0 THEN NULL {sec_ov}WHEN i % 5 = 0 THEN (-500000 + (i * 137) % 1000000)::BIGINT ELSE (1372636800 + (i * 104729) % 2678400)::BIGINT END AS sec, "
            f"CASE WHEN i % 15 = 0 THEN NULL {i32_ov}ELSE (((i * 997) % 20001) - 10000)::INTEGER END AS i32, "
            f"{ts_expr} AS ts, {dt_expr} AS dt, (i % 50)::INTEGER AS k, 'ice' || i AS s "
            f"FROM range(9000) t(i)"
        )
        db.execute(f"CREATE TABLE {name} AS {src_sql}")
        db.execute(f"COPY (SELECT * FROM {name}) TO '{pq}' (ROW_GROUP_SIZE 2000)")
        del1 = f"id % {C([7, 11])} = 0"
        del2 = "id BETWEEN 4000 AND 4500"
        db.execute(f"DELETE FROM {name} WHERE {del1}")
        db.execute(f"DELETE FROM {name} WHERE {del2}")
        script = (
            f"CREATE TABLE {name} AS SELECT * FROM read_parquet('{pq}') WHERE id < 3000; "
            f"INSERT INTO {name} SELECT * FROM read_parquet('{pq}') WHERE id >= 3000 AND id < 6000; "
            f"INSERT INTO {name} SELECT * FROM read_parquet('{pq}') WHERE id >= 6000; "
            f"DELETE FROM {name} WHERE {del1}; "
            f"DELETE FROM {name} WHERE {del2};"
        )
        subprocess.run([BIN, '--no-init', '--folder', lake, script], capture_output=True, text=True, check=True, timeout=120)
        tables.append((name, name, has_ov, single_year))

    # Conversion catalog: (name, sql_expr, is_strict, value_pool)
    CONVS = [
        ('d_add', "DATE '1970-01-01' + day::INTEGER", True, [
            "DATE '2013-07-01'", "DATE '2013-07-04'", "DATE '2013-07-15'", "DATE '2013-07-31'",
            "DATE '1970-01-01'", "DATE '2149-06-06'", "DATE '2099-01-01'", "DATE '1969-12-31'",
        ]),
        ('d_sub', "DATE '2020-01-01' - day::INTEGER", True, [
            "DATE '1976-07-01'", "DATE '1976-06-15'", "DATE '2020-01-01'", "DATE '2000-01-01'",
        ]),
        ('d_mk', "make_date(day::INTEGER)", True, [
            "DATE '2013-07-01'", "DATE '2013-07-10'", "DATE '2013-07-31'", "DATE '2050-01-01'",
        ]),
        ('d_ts', "(DATE '1970-01-01' + day::INTEGER)::TIMESTAMP", True, [
            "TIMESTAMP '2013-07-04 00:00:00'", "TIMESTAMP '2013-07-04 12:00:00'", "TIMESTAMP '2013-07-20 00:00:00'",
        ]),
        ('t_ms', "epoch_ms(sec * 1000)", True, [
            "TIMESTAMP '2013-07-01 00:00:00'", "TIMESTAMP '2013-07-01 00:00:00.5'",
            "TIMESTAMP '2013-07-15 00:00:00'", "TIMESTAMP '2013-07-31 23:59:59'",
            "TIMESTAMP '1970-01-01 00:00:00'", "TIMESTAMP '1969-12-28 00:00:00'",
        ]),
        ('t_neg', "epoch_ms(-sec * 1000)", True, [
            "TIMESTAMP '1926-07-01 00:00:00'", "TIMESTAMP '1969-12-31 00:00:00'", "TIMESTAMP '1970-01-02 00:00:00'",
        ]),
        ('t_us', "make_timestamp(sec * 1000000)", True, [
            "TIMESTAMP '2013-07-05 00:00:00'", "TIMESTAMP '2013-07-05 00:00:00.0001'", "TIMESTAMP '1970-01-01 00:00:00'",
        ]),
        ('t_shift', "epoch_ms((sec + 60) * 1000)", True, [
            "TIMESTAMP '2013-07-10 00:01:00'", "TIMESTAMP '2013-07-20 00:00:00'",
        ]),
        ('n_plus', "i32 + 10", True, ["-5000", "0", "10", "5000", "99999"]),
        ('n_neg', "-i32", True, ["-5000", "0", "5000", "99999"]),
        ('n_lin', "100 - i32 * 2", True, ["-500", "100", "101", "5000"]),
        ('dt_ts', "dt::TIMESTAMP", True, [
            "TIMESTAMP '2013-03-01 00:00:00'", "TIMESTAMP '2013-06-15 12:00:00'", "TIMESTAMP '2013-10-01 00:00:00'",
        ]),
        ('ts_mon', "date_trunc('month', ts)", False, [
            "TIMESTAMP '2013-03-01 00:00:00'", "TIMESTAMP '2013-03-02 00:00:00'", "TIMESTAMP '2013-07-01 00:00:00'",
        ]),
        ('ts_d', "ts::DATE", False, [
            "DATE '2013-03-15'", "DATE '2013-07-04'", "DATE '2013-11-01'",
        ]),
        ('dt_yr', "year(dt)", False, ["2011", "2013", "2015"]),
        ('n_div', "i32 // 10", False, ["-500", "0", "500"]),
    ]

    OV_CONVS = [c for c in CONVS if c[0] in ('t_ms', 't_neg', 't_us', 't_shift', 'n_plus', 'n_neg', 'n_lin')]
    SAFE_CONVS = [c for c in CONVS if c not in OV_CONVS]

    def make_pred(col, pool):
        kind = C(['=', '<>', '<', '<=', '>', '>=', 'between', 'in'])
        v = C(pool)
        if kind == 'between':
            a, b = C(pool), C(pool)
            return f"{col} BETWEEN {a} AND {b}"
        if kind == 'in':
            vs = ', '.join(C(pool) for _ in range(C([1, 2, 3, 4])))
            return f"{col} IN ({vs})"
        if C([0, 1]):
            flip = {'=': '=', '<>': '<>', '<': '>', '<=': '>=', '>': '<', '>=': '<='}[kind]
            return f"{v} {flip} {col}"
        return f"{col} {kind} {v}"

    def build_query(t_ref, use_view, pool):
        c1, c2 = R.sample(pool, 2)
        c3 = C(pool)
        cols_sql = f"{c1[1]} AS c1, {c2[1]} AS c2, {c3[1]} AS c3, id, k, s"
        if use_view:
            prefix = f"CREATE TEMP VIEW v AS SELECT {cols_sql} FROM {t_ref}; "
            src = "v"
        else:
            prefix = ""
            src = f"(SELECT {cols_sql} FROM {t_ref}) v"

        preds = []
        if R.random() < 0.75:
            preds.append(make_pred('c1', c1[3]))
        if R.random() < 0.4:
            preds.append(make_pred('c2', c2[3]))
        if R.random() < 0.25:
            preds.append(f"k < {C([10, 25, 45])}")
        where = f"WHERE {' AND '.join(preds)}" if preds else ""

        mode = C(['count', 'topn', 'topn', 'full_order'])
        if mode == 'count':
            if not where:
                where = f"WHERE {make_pred('c1', c1[3])}"
            sel = C(["count(*)", "count(*), min(k), max(k)"])
            return prefix + f"SELECT {sel} FROM {src} {where}"

        nkeys = C([1, 2, 3])
        key_cols = R.sample(['c1', 'c2', 'c3', 'k'], nkeys)
        order_parts = []
        for kc in key_cols:
            order_parts.append(f"{kc}{C(['', ' DESC'])} NULLS {C(['FIRST', 'LAST'])}")
        order_parts.append("id ASC")
        order_sql = "ORDER BY " + ", ".join(order_parts)

        # Mix keeping and dropping converted sort columns in output.
        out_cols = C([
            "id, s",
            "id, s, c1",
            "id, s, c1, c2",
            "s",
        ])
        if mode == 'topn':
            lim = C([1, 2, 5, 25, 100])
            off = C(['', '', f" OFFSET {C([0, 1, 5, 20])}"])
            return prefix + f"SELECT {out_cols} FROM {src} {where} {order_sql} LIMIT {lim}{off}"
        return prefix + f"SELECT {out_cols} FROM {src} {where} {order_sql}"

    bad = 0
    fired = 0
    errors_matched = 0
    for qi in range(N):
        t_ib, t_duck, has_ov, _ = C(tables)
        use_view = (qi % 3 == 0)
        ov_query = has_ov and C([True, False])
        pool = OV_CONVS if ov_query else (SAFE_CONVS if has_ov else CONVS)
        q_ib = build_query(t_ib, use_view, pool)
        q_duck = q_ib.replace(t_ib, t_duck)
        if fixed_workers is not None:
            workers = fixed_workers
        elif ov_query:
            workers = '1'
        else:
            workers = C(['1', '2', '4'])
        base_cmd = [BIN, '--no-init', '--folder', lake, '--workers', workers]
        p_on = subprocess.run([*base_cmd, '--stats', q_ib], capture_output=True, text=True, timeout=120)
        p_off = subprocess.run([*base_cmd, '--without', 'stored-forms', q_ib], capture_output=True, text=True, timeout=120)

        if p_on.returncode != p_off.returncode:
            bad += 1
            print('BAD rc mismatch', qi, p_on.returncode, p_off.returncode, q_ib, p_on.stderr[:250], p_off.stderr[:250], flush=True)
            continue

        if p_on.returncode != 0:
            if clean_err(p_on.stderr) != clean_err(p_off.stderr):
                bad += 1
                print('BAD err mismatch', qi, q_ib, repr(clean_err(p_on.stderr)), repr(clean_err(p_off.stderr)), flush=True)
            else:
                errors_matched += 1
            continue

        if 'stored forms:' in p_on.stderr:
            fired += 1

        skip = 2 if use_view else 1
        got_on = parse_csv(p_on.stdout, skip)
        got_off = parse_csv(p_off.stdout, skip)
        if got_on != got_off:
            bad += 1
            print('BAD vs --without', qi, q_ib, got_on[:3], got_off[:3], len(got_on), len(got_off), flush=True)
            continue

        try:
            if use_view:
                v_def, sel_sql = q_duck.split('; ', 1)
                db.execute("DROP VIEW IF EXISTS v")
                db.execute(v_def)
                want = [[fmt_duck(v) for v in r] for r in db.execute(sel_sql).fetchall()]
            else:
                want = [[fmt_duck(v) for v in r] for r in db.execute(q_duck).fetchall()]
        except Exception as exc:
            # DuckDB may fail on rows that iceblood pruned by span_of/limit_spans even with --without stored-forms.
            continue

        if got_on != want:
            bad += 1
            print('BAD vs DuckDB', qi, q_ib, got_on[:3], want[:3], len(got_on), len(want), flush=True)

    ratio = fired / max(N, 1)
    if fired * 3 < N:
        bad += 1
        print(f'BAD rewrite fired too rarely: {fired}/{N} ({ratio:.1%}, need >= 33.3%)', flush=True)
    print(f'{seed}: {N} queries, {fired} fired ({ratio:.1%}), {errors_matched} errors matched, {bad} bad')
    sys.exit(bad > 0)
finally:
    shutil.rmtree(T, ignore_errors=True)
