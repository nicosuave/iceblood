# nested_complete.py BIN SEED N [OPTIONS...]: random 2- and 3-level nested groupings over clustered, overlapping (multi-threaded
# DuckDB style), and unordered Parquet tables, with 1-3 inner keys (integer, date, decimal, text), NULLs, HAVING on any level,
# projections/filters between levels, 1/4/16 workers, and `--memory 100`, compared against DuckDB 2.0.1 and `--without complete-groups`.
# Fails if the per-row-group nested complete-groups path never runs.
import csv, io, math, os, random, shutil, subprocess, sys, tempfile
import duckdb

B, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
opts = sys.argv[4:]
R = random.Random(seed)
C = R.choice
c = duckdb.connect(config={'threads': 1})
D = tempfile.mkdtemp(prefix='nested-complete-')


def make_tables():
    tables = []
    # 0: tightly clustered sorted multi-file table (boundary keys shared across files/RGs)
    # 1: clustered with DuckDB-style multi-threaded overlaps (widest-gap Seen + Rival)
    # 2: clustered with NULLs in keys and values, date and decimal keys
    # 3: unordered (random order — must not use nested path or lose correctness)
    specs = [
        ('clustered', 3, 25000, 4096, False, False, False),
        ('overlaps', 3, 30000, 4096, True, False, False),
        ('nulls_types', 2, 25000, 4096, True, True, False),
        ('unordered', 2, 20000, 4096, False, True, True),
    ]
    for idx, (name, nfiles, rows, G, overlap, nulls, rand_ord) in enumerate(specs):
        d = f'{D}/{name}'
        os.mkdir(d)
        at = 0
        for f in range(nfiles):
            per = C([2, 3, 5])
            k_expr = f'{at} + i // {per}'
            if nulls:
                k_expr = f'case when i % 97 = 0 then null else {k_expr} end'
            g_expr = 'case when i % 53 = 1 then null else (hash(i * 7 + ' + str(f) + ') % 11)::int end' if nulls else f'(hash(i * 7 + {f}) % 11)::int'
            b_expr = 'case when i % 41 = 2 then null else (hash(i * 11 + ' + str(f) + ') % 5)::int end' if nulls else f'(hash(i * 11 + {f}) % 5)::int'
            d_expr = f"date '2020-01-01' + (({at} + i // {per * 15}) % 4000)::int"
            if nulls:
                d_expr = f'case when i % 101 = 3 then null else {d_expr} end'
            dec_expr = f'(({at} + i // {per * 3})::decimal(12, 2)) / 10'
            if nulls:
                dec_expr = f'case when i % 89 = 4 then null else {dec_expr} end'
            if rand_ord:
                order = f' order by hash(i, {f + 17})'
            elif overlap:
                # Multi-threaded DuckDB write pattern: tail of even RG swaps with head of odd RG.
                order = f' order by case when i // {G} % 2 = 0 and i % {G} >= {G // 4 * 3} then i // {G} + 1 when i // {G} % 2 = 1 and i % {G} < {G // 4} then i // {G} - 1 else i // {G} end, i'
            else:
                order = ''
            c.execute(f"""copy (
                select
                    ({k_expr})::bigint as k,
                    {g_expr} as g,
                    {b_expr} as b,
                    {d_expr} as d,
                    {dec_expr} as dm,
                    case when i % 19 = 0 then null else 't' || (hash(i * 3) % 13) end as s,
                    case when i % 13 = 0 then null else (hash(i + {f}) % 41)::bigint - 10 end as v,
                    case when i % 17 = 0 then null else ((hash(i * 5 + {f}) % 99)::decimal(9, 2)) / 4 end as m,
                    (hash(i * 13 + {f}) % 200) / 8.0::double as x
                from range({rows}) r(i){order}
            ) to '{d}/{f:03}.parquet' (row_group_size {G})""")
            at += rows // per + C([1, 0, -1, -2])
        c.execute(f"create view t{idx} as from read_parquet('{d}/*.parquet')")
        tables.append((name, f"read_parquet('{d}/*.parquet')", f't{idx}'))
    return tables


def gen_query(t_expr):
    # Mix 2-level, 3-level, target TPC-H shape, non-leading clustered key, decimal/date keys, text/DISTINCT/any_value fallbacks.
    mode = C(['tpch_shape', 'two_level', 'two_level', 'three_level', 'three_level', 'distinct_zero_agg', 'fallback'])
    where0 = C(['', '', ' where v > -5', ' where g is not null', " where s <> 't0'"])
    if mode == 'tpch_shape':
        inner_keys = C([['k', 'g'], ['g', 'k'], ['k', 'g', 'b']])
        having_out = C([
            ' having count(*) > 1 and sum(case when late > 0 then 1 else 0 end) = 1',
            ' having count(*) > 2 and sum(late) > 0',
            ' having sum(case when late > 0 then 1 else 0 end) >= 1',
            '',
        ])
        inner_hav = C(['', ' having count(*) >= 1', ' having sum(case when v > 0 then 1 else 0 end) >= 0'])
        return (
            f"select k, max(case when late > 0 then g end) a1, sum(late) a2, count(*) a3 "
            f"from (select {', '.join(inner_keys)}, sum(case when v > 5 then 1 else 0 end) as late "
            f"from {t_expr}{where0} group by {', '.join(inner_keys)}{inner_hav}) "
            f"group by k{having_out} order by k nulls last"
        )
    if mode == 'distinct_zero_agg':
        k1 = C(['k', 'd', 'dm'])
        k2 = C(['g', 'b'])
        return (
            f"select {k1} c0, count(*) c1, max({k2}) c2 "
            f"from (select {k1}, {k2} from {t_expr}{where0} group by {k1}, {k2}) "
            f"group by {k1}{C(['', ' having count(*) > 1'])} order by 1 nulls last"
        )
    if mode == 'fallback':
        kind = C(['text_key', 'distinct_agg', 'any_value_agg', 'first_agg', 'string_agg'])
        if kind == 'text_key':
            return f"select s c0, count(*) c1, sum(sv) c2 from (select s, k, sum(v) sv from {t_expr}{where0} group by s, k) group by s order by 1 nulls last"
        if kind == 'distinct_agg':
            return f"select k c0, count(distinct sv) c1, sum(sv) c2 from (select k, g, sum(v) sv from {t_expr}{where0} group by k, g) group by k having count(*) > 1 order by 1 nulls last"
        if kind == 'any_value_agg':
            return f"select k c0, count(*) c1, min(av) is not null c2 from (select k, g, any_value(v) av from {t_expr}{where0} group by k, g) group by k order by 1 nulls last"
        if kind == 'first_agg':
            return f"select k c0, count(*) c1 from (select k, g, first(v order by v) fv from {t_expr}{where0} group by k, g) group by k order by 1 nulls last"
        return f"select k c0, count(*) c1, sum(len(sa)) c2 from (select k, g, string_agg(s, ',' order by s) sa from {t_expr}{where0} group by k, g) group by k order by 1 nulls last"

    if mode == 'three_level':
        lead = C(['k', 'k', 'd', 'dm'])
        k_in = [lead, 'g', 'b']
        if R.random() < 0.35:
            R.shuffle(k_in)
        k_mid = [lead, 'g']
        if R.random() < 0.35:
            k_mid = ['g', lead]
        hav0 = C(['', ' having count(*) >= 1', ' having sum(v) > -20'])
        hav1 = C(['', ' having count(*) > 1', ' having sum(s1) > 0'])
        hav2 = C(['', ' having count(*) > 1', ' having sum(s2) > 10', ' having sum(s2) = 0'])
        mid_proj = C(['', ' where s1 is not null'])
        return (
            f"select {lead} c0, count(*) c1, sum(s2) c2, max(m2) c3 "
            f"from (select {', '.join(k_mid)}, sum(s1) s2, max(mx1) m2, count(*) cnt1 "
            f"from (select {', '.join(k_in)}, sum(v) s1, max(m) mx1 from {t_expr}{where0} group by {', '.join(k_in)}{hav0}){mid_proj} "
            f"group by {', '.join(k_mid)}{hav1}) "
            f"group by {lead}{hav2} order by 1 nulls last"
        )

    # two_level
    lead = C(['k', 'k', 'd', 'dm'])
    nk = C([1, 2, 2, 3])
    others = [x for x in ['g', 'b', 'd', 'dm'] if x != lead]
    inner_keys = [lead] + R.sample(others, nk - 1)
    if R.random() < 0.4:
        R.shuffle(inner_keys)
    outer_keys = [lead] if nk == 1 or R.random() < 0.7 else [lead, inner_keys[0] if inner_keys[0] != lead else inner_keys[1]]
    if R.random() < 0.3 and len(outer_keys) > 1:
        outer_keys = [outer_keys[1], outer_keys[0]]
    inner_aggs = R.sample(['sum(v) a0', 'count(*) a1', 'sum(m) a2', 'min(v) a3', 'max(v) a4', 'avg(x) a5', 'count(m) a6'], C([1, 2, 3]))
    # Ensure a0 or a1 exists for outer expressions
    if not any('a0' in a or 'a1' in a for a in inner_aggs):
        inner_aggs.append('sum(v) a0')
    names = [a.split()[-1] for a in inner_aggs]
    pick = C(names)
    hav_in = C(['', '', f' having {pick} > 0', ' having count(*) >= 1'])
    between = C([
        '',
        f' where {pick} is not null',
        f' where {pick} > -50',
    ])
    outer_aggs = [
        'count(*) o0',
        f'sum({pick}) o1',
        f'min({pick}) o2',
        f'max({pick}) o3',
        f'sum(case when {pick} > 0 then 1 else 0 end) o4',
    ]
    hav_out = C([
        '',
        ' having count(*) > 1',
        f' having sum(case when {pick} > 0 then 1 else 0 end) = 1',
        f' having count(*) > 1 and sum(case when {pick} > 0 then 1 else 0 end) >= 1',
        f' having sum({pick}) > 10',
    ])
    order = ', '.join(f'{i + 1} nulls last' for i in range(len(outer_keys)))
    return (
        f"select {', '.join(outer_keys)}, {', '.join(outer_aggs)} "
        f"from (select {', '.join(inner_keys)}, {', '.join(inner_aggs)} from {t_expr}{where0} group by {', '.join(inner_keys)}{hav_in}){between} "
        f"group by {', '.join(outer_keys)}{hav_out} order by {order}"
    )


def norm(v):
    if v is None or v in ('NULL', ''):
        return 'NULL'
    if isinstance(v, bool):
        return str(v).lower()
    if isinstance(v, str) and v.lower() in ('true', 'false'):
        return v.lower()
    if isinstance(v, float):
        return 0.0 if v == 0.0 else v
    if isinstance(v, str):
        try:
            if '.' in v or 'e' in v or 'E' in v:
                f = float(v)
                return 0.0 if f == 0.0 else f
        except ValueError:
            pass
    return str(v)


def same_cell(a, b):
    if a == b:
        return True
    if isinstance(a, float) or isinstance(b, float):
        try:
            return math.isclose(float(a), float(b), rel_tol=1e-9, abs_tol=1e-9)
        except (ValueError, TypeError):
            return False
    return False


def same_rows(got, want):
    if got is None or len(got) != len(want):
        return False
    return all(len(r1) == len(r2) and all(same_cell(a, b) for a, b in zip(r1, r2)) for r1, r2 in zip(got, want))


def run_ib(q, extra):
    r = subprocess.run([B, '--no-init', '--stats', *extra, *opts, q], capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        return None, r.stderr
    rows = [[norm(v) for v in x] for x in csv.reader(io.StringIO(r.stdout))][1:]
    return rows, r.stderr


ok = bad = refused = used_nested = spilled_checks = 0
try:
    tables = make_tables()
    for i in range(N):
        tname, tpath, tview = C(tables)
        q_tpl = gen_query('{t}')
        try:
            want = [[norm(v) for v in r] for r in c.execute(q_tpl.replace('{t}', tview)).fetchall()]
        except duckdb.Error:
            refused += 1
            continue
        q = q_tpl.replace('{t}', tpath)
        workers = str(C([1, 4, 16]))
        flags = ['--workers', workers]
        # Periodically stress spilling with --memory 100.
        if i % 4 == 0:
            flags += ['--memory', '100']
            spilled_checks += 1
        got, err = run_ib(q, flags)
        if not same_rows(got, want):
            bad += 1
            diff = [(a, b) for a, b in zip(got or [], want) if not all(same_cell(x, y) for x, y in zip(a, b))][:2]
            print('BAD', tname, flags, q, '\n  err:', err[-300:], '\n  lens:', len(got) if got is not None else None, len(want), 'diff:', diff, flush=True)
            continue
        if 'nested complete groups:' in err:
            used_nested += 1
            # Cross-check against --without complete-groups whenever the new path ran.
            got_off, err_off = run_ib(q, flags + ['--without', 'complete-groups'])
            if not same_rows(got_off, want):
                bad += 1
                print('BAD --without', tname, flags, q, err_off[-300:], flush=True)
                continue
        ok += 1
    # Explicit spill stress test: large enough to force w.nested spill chunks under --memory 100.
    sd = f'{D}/spill'
    os.mkdir(sd)
    c.execute(f"""copy (
        select (i // 2)::bigint as k, (i % 7)::int as g, (i * 13 % 29)::bigint - 5 as v
        from range(600000) r(i)
    ) to '{sd}/000.parquet' (row_group_size 20480)""")
    sq_tpl = (
        "select k, count(*) c, sum(late) s, max(case when late > 0 then g end) mx "
        "from (select k, g, sum(case when v > 0 then 1 else 0 end) late from {t} group by k, g) "
        "group by k order by k"
    )
    want_spill = [[norm(v) for v in r] for r in c.execute(sq_tpl.replace('{t}', f"read_parquet('{sd}/*.parquet')")).fetchall()]
    for w_cnt in ['1', '4']:
        got_s, err_s = run_ib(sq_tpl.replace('{t}', f"read_parquet('{sd}/*.parquet')"), ['--workers', w_cnt, '--memory', '100'])
        if not same_rows(got_s, want_spill):
            bad += 1
            print('BAD spill', w_cnt, err_s[-300:], len(got_s) if got_s is not None else None, len(want_spill), flush=True)
        elif 'nested complete groups:' not in err_s:
            bad += 1
            print('BAD spill did not use nested complete groups', w_cnt, flush=True)
        else:
            used_nested += 1
            spilled_checks += 1
            ok += 1
    # Large row groups whose keys come in no order and rarely twice: a table that stops looking for equal keys would count a group twice.
    fd = f'{D}/rare'
    os.mkdir(fd)
    c.execute(f"""copy (
        select i // 122880 * 10000 + (hash(i) % 9000)::int as k, (hash(i, 1) % 9)::int as g, (hash(i, 2) % 3)::int as b, (hash(i, 3) % 99)::int as v
        from range(368640) r(i)
    ) to '{fd}/000.parquet' (row_group_size 122880)""")
    for keys in ['k, b', 'k']:
        fq_tpl = (
            f"select {keys}, sum(g) s, count(*) c, max(sv) m from (select {keys}, g, sum(v) sv, min(v) mv from {{t}} group by {keys}, g) "
            f"where sv > 1 group by {keys} order by all nulls last"
        )
        want_rare = [[norm(v) for v in r] for r in c.execute(fq_tpl.replace('{t}', f"read_parquet('{fd}/*.parquet')")).fetchall()]
        got_r, err_r = run_ib(fq_tpl.replace('{t}', f"read_parquet('{fd}/*.parquet')"), ['--workers', '2'])
        if not same_rows(got_r, want_rare):
            bad += 1
            print('BAD rare', keys, err_r[-300:], len(got_r) if got_r is not None else None, len(want_rare), flush=True)
        else:
            ok += 1
    # Keys that go back once within each row group, after thousands of groups: a level's table ends there and another one starts.
    bd = f'{D}/back'
    os.mkdir(bd)
    c.execute(f"""copy (
        select i // 30000 * 15000 + (i % 30000 // 2 + 7000) % 15000 as k, i % 5 as g, (hash(i) % 50)::int as v from range(200000) r(i)
    ) to '{bd}/000.parquet' (row_group_size 50000)""")
    bq = f"select count(*), sum(c), max(m) from (select k, count(*) c, max(s) m from (select k, g, sum(v) s from read_parquet('{bd}/*.parquet') group by k, g) group by k)"
    want_back = [[norm(v) for v in r] for r in c.execute(bq).fetchall()]
    for w_cnt in ['1', '2', '16']:
        got_b, err_b = run_ib(bq, ['--workers', w_cnt])
        if not same_rows(got_b, want_back):
            bad += 1
            print('BAD back', w_cnt, err_b[-300:], got_b, want_back, flush=True)
        else:
            ok += 1
finally:
    shutil.rmtree(D, ignore_errors=True)

if used_nested == 0 and ok > 0:
    print('FAIL: nested complete groups path never ran!')
    bad += 1
print(f'{seed}: ok {ok}, bad {bad}, refused {refused}, nested_used {used_nested}, mem100 {spilled_checks}')
sys.exit(bad > 0)
