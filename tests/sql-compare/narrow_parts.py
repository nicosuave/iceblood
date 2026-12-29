# narrow_parts.py BIN SEED N [ROWS]: GROUP BY over multi-part inputs whose parts span exact narrow-column width
# edges (const, 255/256, 65535/65536, 2^32-1/2^32, i64::MIN/MAX, negative bases, NULLs, 64-bit-overflowing sums,
# decimals and doubles) so parts of different widths meet in the same merge piece.
import csv, io, os, random, subprocess, sys, tempfile
from collections import Counter
from decimal import Decimal
import duckdb

BIN, SEED, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
ROWS = int(sys.argv[4]) if len(sys.argv) > 4 else 180_000
db = duckdb.connect()
bad = 0

I64_MIN = -(1 << 63)
I64_MAX = (1 << 63) - 1
U32_MAX = (1 << 32) - 1


def norm(row):
    out = []
    for v in row:
        if v is None:
            out.append('NULL')
        elif isinstance(v, Decimal):
            out.append(str(v))
        elif isinstance(v, float):
            s = f'{v:.9g}'
            out.append('0' if s == '-0' else s)
        else:
            out.append(str(v))
    return tuple(out)


def run_case(d, label, src, q, ordered, workers_list, mem_args):
    global bad
    cur = db.execute(q)
    raw = cur.fetchall()
    types = [c[1] for c in cur.description]
    float_cols = {i for i, t in enumerate(types) if str(t).upper() in ('FLOAT', 'DOUBLE', 'NUMBER') and any(isinstance(r[i], float) for r in raw[:64])}
    want = [norm(r) for r in raw]
    for w, cm, mem in zip(workers_list, ['0', '200', '0'], mem_args):
        cmd = [BIN, '--no-init', '--mode', 'csv', '--workers', str(w), '--cache-memory', cm] + mem + [q]
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        got = []
        for r in list(csv.reader(io.StringIO(p.stdout)))[1:]:
            row = []
            for idx, v in enumerate(r):
                if idx in float_cols and v != 'NULL':
                    s = f'{float(v):.9g}'
                    row.append('0' if s == '-0' else s)
                else:
                    row.append(v)
            got.append(tuple(row))
        ok = (got == want) if ordered else (Counter(got) == Counter(want))
        if p.returncode or not ok:
            bad += 1
            if bad <= 6:
                print(
                    f'FAIL {label} w={w} cm={cm} mem={mem}',
                    f'  sql: {q}',
                    f'  rc={p.returncode} got={len(got)} want={len(want)}',
                    f'  extra={list((Counter(got) - Counter(want)).items())[:3]}',
                    f'  miss={list((Counter(want) - Counter(got)).items())[:3]}',
                    f'  stderr={p.stderr[:300]}',
                    sep='\n',
                )


with tempfile.TemporaryDirectory(prefix='iceblood-narrow-') as d:
    # Deterministic edge-case dataset: 4 files with distinct narrow widths (const, u8, u16, u32, i64 extremes)
    # sharing overlapping keys so different widths meet in the same merge piece.
    n_edge = max(ROWS, 12_000)
    f_specs = [
        # File 0: k2 in [0..255] (u8), v_u8 const 1, v_edge in [0..255], v_big near 2^60, d_val small doubles
        f"""
        select
            (i % {n_edge // 3})::bigint as k1,
            case when i % 97 = 0 then null else (i % 256)::bigint end as k2,
            1::bigint as v_const,
            (i % 256)::bigint as v_u8,
            (i % 65536)::bigint as v_u16,
            (1000000000000000000)::bigint as v_big,
            ((i % 20) - 10)::double / 4.0 as v_dbl,
            cast((i % 500) - 250 as decimal(18, 2)) as v_dec
        from range(0, {n_edge}) t(i)
        """,
        # File 1: k2 in [-256..-1] (u8 neg base) + 256 boundary, v_u8 in [255..256] (edge to u16), v_u16 up to 65536 (u32)
        f"""
        select
            (i % {n_edge // 3})::bigint as k1,
            case when i % 2 = 0 then ((i % 257) - 256)::bigint else (i % 256)::bigint end as k2,
            (case when i % 5 = 0 then null else 1 end)::bigint as v_const,
            (case when i % 2 = 0 then 255 else 256 end)::bigint as v_u8,
            (case when i % 3 = 0 then 65535 else 65536 end)::bigint as v_u16,
            (2000000000000000000)::bigint as v_big,
            (case when i % 7 = 0 then -0.0::double else ((i % 100) - 50)::double * 1.25 end) as v_dbl,
            cast((i % 1000) - 500 as decimal(18, 2)) as v_dec
        from range(0, {n_edge}) t(i)
        """,
        # File 2: k2 spans u32 boundary (0, 2^32-1, 2^32), v_u8 negative, v_u16 spans u32 max
        f"""
        select
            (i % {n_edge // 3})::bigint as k1,
            (case when i % 10 = 0 then 0 when i % 10 = 1 then {U32_MAX} when i % 10 = 2 then {U32_MAX + 1} else (i % 256) end)::bigint as k2,
            (-1000 + (i % 200))::bigint as v_const,
            (-50000 + (i % 300))::bigint as v_u8,
            (case when i % 2 = 0 then 0 else {U32_MAX} end)::bigint as v_u16,
            (5000000000000000000)::bigint as v_big,
            (case when i % 11 = 0 then null else 1e12 + (i % 50)::double end) as v_dbl,
            (9999999999.99)::decimal(18, 2) as v_dec
        from range(0, {n_edge}) t(i)
        """,
        # File 3: i64::MIN and i64::MAX in the same column, plus overlapping keys with files 0..2
        f"""
        select
            (case when i = 0 then {I64_MIN} when i = 1 then {I64_MAX} else (i % {n_edge // 3}) end)::bigint as k1,
            (case when i % 4 = 0 then {I64_MIN} when i % 4 = 1 then {I64_MAX} else (i % 256) end)::bigint as k2,
            (case when i % 2 = 0 then -1 else 1 end)::bigint as v_const,
            (case when i % 8 = 0 then {I64_MIN} when i % 8 = 1 then {I64_MAX} else (i % 100) end)::bigint as v_u8,
            (case when i % 6 = 0 then -100 else 100 end)::bigint as v_u16,
            (case when i % 2 = 0 then 3000000000000000000 else -1000000000000000000 end)::bigint as v_big,
            (case when i % 5 = 0 then -1e100::double else 1e100::double end) as v_dbl,
            (-9999999999.99)::decimal(18, 2) as v_dec
        from range(0, {n_edge}) t(i)
        """,
    ]
    files = []
    for idx, sql in enumerate(f_specs):
        path = f'{d}/edge_{idx}.parquet'
        db.execute(f"copy ({sql}) to '{path}' (row_group_size 8192, compression snappy)")
        files.append(path)
    src = '[' + ', '.join(f"'{p}'" for p in files) + ']'

    edge_queries = [
        # Full multi-width merge with min/max/sum/count/avg + 128-bit sum overflow + doubles + decimals
        (
            'edge-all',
            f"""select k1, k2, count(*) c, count(v_const) cc, sum(v_const) sc,
                       min(v_u8) mn8, max(v_u8) mx8, sum(v_u16) s16, sum(v_big) sbig,
                       min(v_dbl) mnd, max(v_dbl) mxd, sum(v_dec) sdec
                from read_parquet({src}) group by k1, k2""",
            False,
        ),
        # Top-N by count(*) with late states (hits thin_piece + combined 1-Part fetch + narrow late states)
        (
            'edge-topn-ties',
            f"""select k1, k2, count(*) c, sum(v_u16) s16, avg(v_const) ac
                from read_parquet({src}) group by k1, k2
                order by c desc, k1 nulls first, k2 nulls first limit 25""",
            True,
        ),
        # Top-N by count(*) WITHOUT tie-breaker (checks singleton-preserving bar==0 path on mostly-unique keys)
        (
            'edge-topn-count-only',
            f"""select count(*) c, sum(v_u16) s16 from read_parquet({src})
                group by k1, k2 order by c desc, s16 desc limit 15""",
            True,
        ),
        # HAVING floor
        (
            'edge-having',
            f"""select k1, k2, count(*) c, sum(v_u16) s16
                from read_parquet({src}) group by k1, k2 having count(*) >= 3""",
            False,
        ),
    ]
    for label, q, ordered in edge_queries:
        run_case(d, label, src, q, ordered, [1, 4, 18], [[], [], ['--memory', '40']])

    # Randomized width-edge & top-N seeds (including unique-key top-N without tie-breaker)
    for s in range(SEED, SEED + N):
        R = random.Random(s)
        C = R.choice
        n = R.randint(max(ROWS // 2, 8_000), max(ROWS, 16_000))
        n_files = C([2, 3, 4])
        rfiles = []
        for f in range(n_files):
            k_span = C([1, 255, 256, 257, 65535, 65536, U32_MAX, U32_MAX + 2])
            k_base = C([0, -128, -65536, -U32_MAX, 10**12, I64_MIN + 1000])
            v_span = C([1, 2, 255, 256, 65535, 65536, 10**9])
            v_base = C([0, 1, -100, -100000, 10**11])
            path = f'{d}/r_{s}_{f}.parquet'
            lo = n * f // n_files
            hi = n * (f + 1) // n_files
            k1_expr = C([
                f'(hash(i, 1) % {C([n // 2, n, 2000])})::bigint',
                f'i::bigint',
                f'(i // {C([1, 2, 7])})::bigint',
            ])
            k2_expr = f"case when hash(i, 3) % 50 = 0 then null else ({k_base}::bigint + (hash(i, 2) % {k_span})::bigint) end"
            if k_span > U32_MAX:
                k2_expr = f"case when hash(i, 3) % 5 = 0 then ({I64_MIN})::bigint when hash(i, 3) % 5 = 1 then {I64_MAX}::bigint else (hash(i, 2) % 300)::bigint end"
            v1_expr = f"({v_base}::bigint + (hash(i, 4) % {v_span})::bigint)"
            v2_expr = f"case when hash(i, 5) % 13 = 0 then null else (({v_base // 10}::bigint) + (hash(i, 6) % {C([1, 255, 256, 65536])})::bigint) end"
            db.execute(
                f"copy (select {k1_expr} k1, {k2_expr} k2, {v1_expr} v1, {v2_expr} v2 "
                f"from range({lo}, {hi}) t(i)) to '{path}' (row_group_size {C([2048, 8192])}, compression snappy)"
            )
            rfiles.append(path)
        rsrc = '[' + ', '.join(f"'{p}'" for p in rfiles) + ']'
        mode = C(['all', 'topn_tied', 'topn_by_other', 'topn_only_check'])
        if mode == 'all':
            q = f"select k1, k2, count(*) c, sum(v1) s1, min(v2) mn2, max(v2) mx2, count(v2) c2 from read_parquet({rsrc}) group by k1, k2"
            run_case(d, f'seed-{s}-all', rsrc, q, False, [1, 4, 18], [[], [], []])
        elif mode == 'topn_tied':
            lim = C([1, 5, 10, 32])
            q = f"select k1, k2, count(*) c, sum(v1) s1, avg(v2) a2 from read_parquet({rsrc}) group by k1, k2 order by c desc, k1 nulls first, k2 nulls first limit {lim}"
            run_case(d, f'seed-{s}-topn', rsrc, q, True, [1, 4, 18], [[], [], []])
        elif mode == 'topn_by_other':
            # First groups by another aggregate: the other states are merged late, straight from the narrow parts, and only some of the
            # files have nulls, so that a counted state meets one that isn't.
            f0 = f"(select *, case when v1 % 3 = 0 and k1 % 2 = 0 then null else v1 end v3 from read_parquet({rfiles[0]!r}) union all select *, v1 from read_parquet({rfiles[1:]}))"
            q = f"select k1, k2, {C(['sum(v1)', 'max(v1)', 'min(v2)', 'count(v2)'])} o, avg(v3) a3, min(v2) mn2, count(v3) c3, sum(v3) s3 from {f0} group by k1, k2 order by o {C(['desc', 'asc'])} nulls last, k1 nulls first, k2 nulls first limit {C([1, 5, 32])}"
            run_case(d, f'seed-{s}-other', rsrc, q, True, [1, 4, 18], [[], [], []])
        else:
            # Verify no-tiebreaker ORDER BY COUNT(*) DESC LIMIT k returns exact top counts and valid sums
            lim = C([1, 10, 20])
            q = f"select k1, k2, count(*) c, sum(v1) s1 from read_parquet({rsrc}) group by k1, k2 order by c desc limit {lim}"
            full_map = {
                (norm((r[0], r[1]))): (r[2], r[3])
                for r in db.execute(f"select k1, k2, count(*) c, sum(v1) s1 from read_parquet({rsrc}) group by k1, k2").fetchall()
            }
            want_counts = sorted((v[0] for v in full_map.values()), reverse=True)[:lim]
            for w in (1, 4, 18):
                p = subprocess.run([BIN, '--no-init', '--mode', 'csv', '--workers', str(w), '--cache-memory', '0', q], capture_output=True, text=True, timeout=120)
                rows = list(csv.reader(io.StringIO(p.stdout)))[1:]
                got_counts = [int(r[2]) for r in rows]
                valid_rows = all(full_map.get((r[0], r[1])) == (int(r[2]), int(r[3])) for r in rows)
                if p.returncode or got_counts != want_counts or not valid_rows:
                    bad += 1
                    print(f'FAIL seed-{s}-notie w={w} rc={p.returncode} got_c={got_counts[:5]} want_c={want_counts[:5]} valid={valid_rows} err={p.stderr[:200]}')
        for p in rfiles:
            os.unlink(p)

print('bad', bad)
sys.exit(bool(bad))
