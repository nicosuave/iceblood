#!/usr/bin/env python3
"""Differential test for stray-row buffering during single-key rising grouping against DuckDB.

Usage: stray_rows.py BIN [SEED] [N]

Covers 0 / 1 / few-per-RG / 1% / 10% strays, high and low strays, consecutive strays, batch and
row-group boundary strays, mixed rival/non-rival row groups, 1- and 4-thread Parquet writes,
multiple files, negative keys, keys with nulls, many and few rows per key, HAVING, top-N by
aggregate, WHERE and FILTER, join above, two-level grouping, 1/4/16 workers, --memory 100 and
small-data spilling, and parity with --without stray-rows. Also asserts via EXPLAIN ANALYZE that
the stray-row path actually ran.
"""
import csv, io, os, random, shutil, subprocess, sys, tempfile, duckdb

B = sys.argv[1]
seed = int(sys.argv[2]) if len(sys.argv) > 2 else 1
N = int(sys.argv[3]) if len(sys.argv) > 3 else 40
R = random.Random(seed)
D = tempfile.mkdtemp(prefix='stray_rows_')


def norm(v):
    if v is None or v in ('NULL', ''):
        return 'NULL'
    if isinstance(v, bool):
        return str(v).lower()
    try:
        f = float(v)
        if f == 0.0:
            return '0'
        return f'{f:.9g}'
    except (ValueError, TypeError):
        return str(v)


def run_iceblood(sql, extra=()):
    cmd = [B, '--no-init', *extra, sql]
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode:
        raise RuntimeError(f'iceblood failed ({p.returncode}) for {cmd}:\n{p.stderr[-800:]}')
    rows = [[norm(v) for v in (r or [''])] for r in csv.reader(io.StringIO(p.stdout))][1:]
    return rows, p.stdout, p.stderr


def run_duckdb(con, sql):
    return [[norm(v) for v in r] for r in con.execute(sql).fetchall()]


def make_tables(con):
    tables = {}

    def write_pq(name, select_sql, rg=16384, threads=1):
        con.execute(f'set threads = {threads}')
        path = f'{D}/{name}.parquet'
        con.execute(f"copy ({select_sql}) to '{path}' (format parquet, row_group_size {rg})")
        con.execute(f"create or replace view {name} as select * from read_parquet('{path}')")
        tables[name] = f"read_parquet('{path}')"

    # 1. Pure sorted (0 strays), single file, 1 thread.
    write_pq('t_zero', """
        select (i // 4)::bigint k, (hash(i) % 50)::bigint - 10 v,
               ((hash(i * 3) % 200) / 4.0)::double x,
               case when i % 7 = 0 then null else ((hash(i * 5) % 100)::decimal(9, 2)) end m,
               (i % 3 = 0) f, date '2020-01-01' + (i // 400)::int d, 's' || (i % 11) s
        from range(80000) r(i)
    """, rg=16384, threads=1)

    # 2. Exactly 1 stray row (moved high) and 1 low stray in a 160k-row table.
    write_pq('t_one', """
        select case when i = 40000 then 39990::bigint when i = 120000 then 5::bigint else (i // 4)::bigint end k,
               (hash(i) % 50)::bigint - 10 v, ((hash(i * 3) % 200) / 4.0)::double x,
               case when i % 9 = 0 then null else ((hash(i * 5) % 100)::decimal(9, 2)) end m,
               (i % 4 = 0) f, date '2020-01-01' + (i // 400)::int d, 's' || (i % 11) s
        from range(160000) r(i)
    """, rg=16384, threads=1)

    # 3. Few strays per row group + batch boundaries (first/last of 1024-row batch and RG) + consecutive strays.
    write_pq('t_boundaries', """
        select case
                 when i % 1024 = 0 and i > 0 then (i // 4 - 200)::bigint
                 when i % 1024 = 1023 then (i // 4 + 50000)::bigint
                 when i % 16384 in (0, 16383) and i > 0 then (hash(i) % 45000)::bigint
                 when i % 4096 in (500, 501, 502) then (i // 4 + 30000 + (i % 3))::bigint
                 when i % 4096 in (700, 701, 702) then (i // 4 - 300)::bigint
                 else (i // 4)::bigint
               end k,
               (hash(i) % 80)::bigint - 20 v, ((hash(i * 3) % 200) / 4.0)::double x,
               case when i % 11 = 0 then null else ((hash(i * 5) % 100)::decimal(9, 2)) end m,
               (i % 5 = 0) f, date '2020-01-01' + (i // 400)::int d, 's' || (i % 11) s
        from range(196608) r(i)
    """, rg=16384, threads=1)

    # 4. 1% random strays (high & low), large enough to trigger Zones + sorted-stray absorb (> 131,072 groups!).
    write_pq('t_1pct', """
        select case when hash(i * 13 + 7) % 100 = 0 then (hash(i * 17 + 3) % 160000)::bigint else (i // 3)::bigint end k,
               (hash(i) % 70)::bigint - 15 v, ((hash(i * 3) % 200) / 4.0)::double x,
               case when i % 13 = 0 then null else ((hash(i * 5) % 100)::decimal(9, 2)) end m,
               (i % 3 = 1) f, date '2020-01-01' + (i // 400)::int d, 's' || (i % 11) s
        from range(480000) r(i)
    """, rg=32768, threads=1)

    # 5. 10% strays (exceeds STRAY_SHARE = 16 -> fallback to hashing).
    write_pq('t_10pct', """
        select case when hash(i * 19 + 5) % 10 = 0 then (hash(i * 23 + 1) % 40000)::bigint else (i // 4)::bigint end k,
               (hash(i) % 60)::bigint - 10 v, ((hash(i * 3) % 200) / 4.0)::double x,
               case when i % 8 = 0 then null else ((hash(i * 5) % 100)::decimal(9, 2)) end m,
               (i % 2 = 0) f, date '2020-01-01' + (i // 400)::int d, 's' || (i % 11) s
        from range(160000) r(i)
    """, rg=16384, threads=1)

    # 6. Mixed rivals: first half has clean non-overlapping RGs (w.whole = true -> drop_complete);
    #    second half has strays spanning into earlier and later RGs (rivals / non-whole mix).
    write_pq('t_mixed_rivals', """
        select case
                 when i < 98304 then (i // 4)::bigint
                 when i % 200 = 13 then (hash(i * 29) % 60000)::bigint
                 else (i // 4)::bigint
               end k,
               (hash(i) % 90)::bigint - 5 v, ((hash(i * 3) % 200) / 4.0)::double x,
               case when i % 10 = 0 then null else ((hash(i * 5) % 100)::decimal(9, 2)) end m,
               (i % 3 = 0) f, date '2020-01-01' + (i // 400)::int d, 's' || (i % 11) s
        from range(229376) r(i)
    """, rg=16384, threads=1)

    # 7. Written by 4 threads (interleaved row-group ranges) + 1% strays.
    write_pq('t_4threads', """
        select case when hash(i * 31) % 100 = 0 then (hash(i * 37) % 60000)::bigint else (i // 4)::bigint end k,
               (hash(i) % 50)::bigint - 10 v, ((hash(i * 3) % 200) / 4.0)::double x,
               case when i % 9 = 0 then null else ((hash(i * 5) % 100)::decimal(9, 2)) end m,
               (i % 3 = 0) f, date '2020-01-01' + (i // 400)::int d, 's' || (i % 11) s
        from range(240000) r(i)
    """, rg=16384, threads=4)

    # 8. Negative keys, keys with nulls, and many rows per key (~50 rows/key) with 1% strays.
    write_pq('t_neg_null_many', """
        select case
                 when i % 500 = 11 then null
                 when hash(i * 41) % 100 = 0 then -2000::bigint + (hash(i * 43) % 4000)::bigint
                 else -2000::bigint + (i // 50)::bigint
               end k,
               (hash(i) % 40)::bigint - 20 v, ((hash(i * 3) % 200) / 4.0)::double x,
               case when i % 7 = 0 then null else ((hash(i * 5) % 100)::decimal(9, 2)) end m,
               (i % 4 = 0) f, date '2020-01-01' + (i // 500)::int d, 's' || (i % 11) s
        from range(200000) r(i)
    """, rg=16384, threads=1)

    # 9. Multiple files (4 Parquet files in one directory) with 1% strays and 1 row per key.
    multi_dir = f'{D}/multi'
    os.mkdir(multi_dir)
    con.execute('set threads = 1')
    for fidx in range(4):
        base = fidx * 45000
        con.execute(f"""
            copy (
                select case when hash((i + {base}) * 53) % 100 = 0 then (hash((i + {base}) * 59) % 180000)::bigint else (i + {base})::bigint end k,
                       (hash(i + {base}) % 50)::bigint - 10 v, ((hash(i * 3 + {base}) % 200) / 4.0)::double x,
                       case when i % 11 = 0 then null else ((hash(i * 5 + {base}) % 100)::decimal(9, 2)) end m,
                       (i % 3 = 0) f, date '2020-01-01' + ((i + {base}) // 500)::int d, 's' || (i % 11) s
                from range(50000) r(i)
            ) to '{multi_dir}/part_{fidx}.parquet' (format parquet, row_group_size 16384)
        """)
    con.execute(f"create or replace view t_multi as select * from read_parquet('{multi_dir}/*.parquet')")
    tables['t_multi'] = f"read_parquet('{multi_dir}/*.parquet')"

    # 10. Clustered row groups (<= 8 rivals, non-rival interior) with within-RG and neighbor-RG strays so
    #     per-row-group `nested_levels` completion fires on unsorted inner hash tables and feeds strays to `lw`.
    write_pq('t_nested_strays', """
        select case
                 when hash(i * 61 + 3) % 100 = 0 then ((i // 8192) * 2048 + (hash(i * 67) % 2048))::bigint
                 when hash(i * 71 + 5) % 400 = 0 and i >= 8192 then ((i // 8192 - 1) * 2048 + 1800 + (hash(i * 73) % 248))::bigint
                 else (i // 4)::bigint
               end k,
               (hash(i * 7) % 5)::int g,
               (hash(i) % 50)::bigint - 10 v, ((hash(i * 3) % 200) / 4.0)::double x,
               case when i % 9 = 0 then null else ((hash(i * 5) % 100)::decimal(9, 2)) end m,
               (i % 3 = 0) f, date '2020-01-01' + (i // 400)::int d, 's' || (i % 11) s
        from range(65536) r(i)
    """, rg=8192, threads=1)

    # Dimension table for join-above tests.
    write_pq('dim', """
        select (i * 17)::bigint dk, ('d' || (i % 23)) dlabel from range(10000) r(i)
    """, rg=8192, threads=1)

    return tables


def check_query(con, tables, sql_tmpl, workers, extra=(), compare_without=True):
    want = run_duckdb(con, sql_tmpl.format(**{k: k for k in tables}))
    ib_sql = sql_tmpl.format(**tables)
    got, _, _ = run_iceblood(ib_sql, ('--workers', str(workers), *extra))
    if got != want:
        raise AssertionError(
            f'DuckDB mismatch (workers={workers}, extra={extra}):\nSQL: {sql_tmpl}\n'
            f'len got={len(got)} want={len(want)}\nfirst diff: {[(a, b) for a, b in zip(got, want) if a != b][:3]}'
        )
    if compare_without:
        got_off, _, _ = run_iceblood(ib_sql, ('--workers', str(workers), '--without', 'stray-rows', *extra))
        if got_off != want:
            raise AssertionError(
                f'--without stray-rows mismatch (workers={workers}, extra={extra}):\nSQL: {sql_tmpl}'
            )


def main():
    con = duckdb.connect()
    try:
        tables = make_tables(con)

        # 1. Verify the new path actually runs on 1% strays (and does NOT run with --without stray-rows).
        ea_sql = f"explain analyze select count(*) from (select k from {tables['t_1pct']} group by k having sum(v) > 100)"
        _, ea_on, _ = run_iceblood(ea_sql, ('--workers', '4'))
        if 'strays set aside' not in ea_on:
            raise AssertionError(f'Expected "strays set aside" in EXPLAIN ANALYZE:\n{ea_on}')
        _, ea_off, _ = run_iceblood(ea_sql, ('--workers', '4', '--without', 'stray-rows'))
        if 'strays set aside' in ea_off:
            raise AssertionError(f'Did not expect "strays set aside" with --without stray-rows:\n{ea_off}')

        # Also verify tail-break path ran on t_boundaries.
        ea_tb_sql = f"explain analyze select count(*) from (select k, sum(v) s from {tables['t_boundaries']} group by k)"
        _, ea_tb, _ = run_iceblood(ea_tb_sql, ('--workers', '4'))
        if 'strays set aside' not in ea_tb or 'rising tail breaks' not in ea_tb:
            raise AssertionError(f'Expected stray and tail-break stages in EXPLAIN ANALYZE:\n{ea_tb}')

        # 2. Deterministic matrix covering all tables, query shapes, worker counts (1, 4, 16), and memory limits.
        shapes = [
            # Two-level aggregation (covers all groups + absorbs into alone stretches).
            "select count(*), min(c), max(c), sum(sv), min(mv), max(xv), count(sm) from (select k, count(*) c, sum(v) sv, min(v) mv, max(v) xv, sum(m) sm from {{{t}}} group by k) q",
            # HAVING selective & non-selective (tests drop_complete interaction on t_mixed_rivals too).
            "select k, count(*) c, sum(v) sv, min(x) mx, max(x) xx from {{{t}}} group by k having sum(v) > 120 order by k nulls last limit 50",
            # Top-N by aggregate.
            "select k, sum(v) sv, avg(x) ax, count(m) cm from {{{t}}} group by k order by sv desc nulls last, k nulls last limit 25",
            # WHERE + FILTER (WHERE ...) aggregates.
            "select count(*), sum(sf), sum(cf) from (select k, sum(v) filter (where f) sf, count(*) filter (where m is not null) cf from {{{t}}} where v > -15 group by k) q",
            # Join above grouping.
            "select dlabel, count(*) n, sum(sv) total from (select k, sum(v) sv from {{{t}}} group by k having sum(v) > 20) g join {dim} on g.k = dk group by dlabel order by dlabel",
            # Date key (single-key non-int eligible type).
            "select d, count(*) c, sum(v) sv from {{{t}}} group by d order by d nulls last",
            # UNION ALL across two branches (verifies per-branch StrayBuf column mapping through Worker.leave).
            "select d, count(*) c, sum(m) sm, sum(v) sv from (select * from {{{t}}} union all select * from {{{t}}}) q group by d having sum(v) > 10 order by d nulls last limit 40",
            # Ineligible shapes (multi-key, distinct, text key) must stay exact.
            "select count(*), sum(dc) from (select k, count(distinct s) dc, sum(v) sv from {{{t}}} group by k) q",
            "select count(*), sum(sv) from (select k, f, sum(v) sv from {{{t}}} group by k, f) q",
        ]

        checked = 0
        for tname in ['t_zero', 't_one', 't_boundaries', 't_1pct', 't_10pct', 't_mixed_rivals', 't_4threads', 't_neg_null_many', 't_multi']:
            for sidx, tmpl in enumerate(shapes):
                sql = tmpl.replace('{{{t}}}', '{' + tname + '}')
                workers = [1, 4, 16][(checked + sidx) % 3]
                check_query(con, tables, sql, workers)
                checked += 1

        # 3. Grouped groupings by the same key and subset key (exercises nested_levels + StrayBuf on inner/outer tables, with HAVING on either or both levels).
        # Verify per-row-group nested completion actually fires on t_nested_strays (unsorted inner RG with strays).
        ea_nested_sql = f"explain analyze select cc, count(*) from (select k, count(*) cc from (select k, count(*) a0 from {tables['t_nested_strays']} group by k having count(*) is not null) group by k) group by cc"
        _, ea_nested, _ = run_iceblood(ea_nested_sql, ('--workers', '4'))
        if 'nested complete groups' not in ea_nested:
            raise AssertionError(f'Expected "nested complete groups" in EXPLAIN ANALYZE on t_nested_strays:\n{ea_nested}')

        nested_shapes = [
            # Exact regression shape 1: same-key nested grouping with HAVING on inner (`count(*) is not null`).
            "select cc, count(*) from (select k, count(*) cc from (select k, count(*) a0 from {{{t}}} group by k having count(*) is not null) inner_g group by k) outer_g group by cc order by cc",
            # Exact regression shape 2: multi-key inner (`k, f`) with HAVING > 1 below single-key outer (`k`) with HAVING < 3.
            "select count(*), sum(c2), min(k), max(k) from (select k, count(*) c2 from (select k, f, count(*) a0 from {{{t}}} group by k, f having count(*) > 1) inner_g group by k having count(*) < 3) outer_g",
            # No HAVING on either level.
            "select count(*), sum(s2), min(m2), max(x2) from (select k, sum(sv) s2, min(mv) m2, max(xv) x2, count(*) c2 from (select k, sum(v) sv, min(v) mv, max(x) xv, count(*) c from {{{t}}} group by k) inner_g group by k) outer_g",
            # HAVING on inner level only.
            "select count(*), sum(s2), sum(c2), max(s2) from (select k, sum(sv) s2, sum(c) c2 from (select k, sum(v) sv, count(*) c from {{{t}}} group by k having sum(v) > 60) inner_g group by k) outer_g",
            # HAVING on outer level only.
            "select k, s2, c2 from (select k, sum(sv) s2, sum(c) c2 from (select k, sum(v) sv, count(*) c from {{{t}}} group by k) inner_g group by k having sum(sv) > 120) outer_g order by k nulls last limit 50",
            # HAVING on both inner and outer levels, with WHERE.
            "select k, s2, m2 from (select k, sum(sv) s2, sum(sm) m2 from (select k, sum(v) sv, sum(m) sm, count(*) c from {{{t}}} where v > -15 group by k having count(*) >= 2) inner_g group by k having sum(sv) > 80) outer_g order by k nulls last limit 50",
            # Three-level same-key grouping with HAVING on middle and outer levels.
            "select count(*), sum(s3), max(s3) from (select k, sum(s2) s3 from (select k, sum(sv) s2 from (select k, sum(v) sv from {{{t}}} group by k) l1 group by k having sum(sv) > 40) l2 group by k having sum(s2) > 90) l3",
        ]
        for tname in ['t_nested_strays', 't_mixed_rivals', 't_1pct', 't_4threads']:
            for sidx, tmpl in enumerate(nested_shapes):
                sql = tmpl.replace('{{{t}}}', '{' + tname + '}')
                workers = [1, 4, 16][(checked + sidx) % 3]
                check_query(con, tables, sql, workers)
                checked += 1
            # Also exercise spilled finish_nested + finish_disk under tight memory.
            spill_nested = f"select count(*), sum(s2) from (select k, sum(sv) s2 from (select k, sum(v) sv, count(*) c from {{{tname}}} group by k having count(*) >= 2) g1 group by k having sum(sv) > 50) g2"
            check_query(con, tables, spill_nested, 4, extra=('--memory', '100'))
            checked += 1
        # Also test multi-key inner `(k, g)` with 5-way `g` below single-key outer `k` on `t_nested_strays` across 1/4/16 workers.
        for workers in [1, 4, 16]:
            sql_kg = "select count(*), sum(c2), min(k), max(k) from (select k, count(*) c2 from (select k, g, count(*) a0 from {t_nested_strays} group by k, g having count(*) > 1) inner_g group by k having count(*) < 3) outer_g"
            check_query(con, tables, sql_kg, workers)
            checked += 1

        # 4. Memory-limited & small-data spilling checks (1, 4, 16 workers; --memory 100 and --memory 8).
        for tname in ['t_1pct', 't_boundaries', 't_mixed_rivals', 't_multi']:
            for workers, mem in [(1, '100'), (4, '100'), (16, '100'), (4, '8')]:
                sql = f"select count(*), sum(sv), min(mv), max(xv) from (select k, sum(v) sv, min(v) mv, max(x) xv from {{{tname}}} group by k) q"
                check_query(con, tables, sql, workers, extra=('--memory', mem))
                checked += 1

        # 5. Randomized fuzz checks up to N.
        tlist = ['t_zero', 't_one', 't_boundaries', 't_1pct', 't_10pct', 't_mixed_rivals', 't_4threads', 't_neg_null_many', 't_multi']
        agg_pool = ['count(*)', 'sum(v)', 'min(v)', 'max(v)', 'avg(x)', 'sum(x)', 'min(x)', 'max(x)', 'count(m)', 'sum(m)', 'sum(v) filter (where f)', 'count(*) filter (where not f)']
        for _ in range(N):
            tname = R.choice(tlist)
            aggs = R.sample(agg_pool, R.choice([1, 2, 3, 4]))
            where = R.choice(['', '', ' where v >= -10', ' where f', ' where m is not null'])
            having = R.choice(['', '', ' having count(*) > 2', ' having sum(v) > 50', ' having sum(v) < 0'])
            cols = ', '.join(f'{a} a{i}' for i, a in enumerate(aggs))
            inner = f'select k, {cols} from {{{tname}}}{where} group by k{having}'
            if R.random() < 0.5:
                q = f'select k, {", ".join(f"a{i}" for i in range(len(aggs)))} from ({inner}) z order by a0 desc nulls last, k nulls last limit 20'
            else:
                outer = ', '.join(f'min(a{i}), max(a{i})' for i in range(len(aggs)))
                q = f'select count(*), {outer} from ({inner}) z'
            workers = R.choice([1, 4, 16])
            extra = ('--memory', '100') if R.random() < 0.25 else ()
            check_query(con, tables, q, workers, extra=extra, compare_without=(R.random() < 0.5))
            checked += 1

        print(f'stray_rows seed={seed} ok={checked}')
    finally:
        shutil.rmtree(D, ignore_errors=True)


if __name__ == '__main__':
    main()
