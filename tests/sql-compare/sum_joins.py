"""sum_joins.py BIN SEED N: random join regions of 3 to 6 small tables with additive equalities over 2 to 4 tables,
inequalities, NULLs, duplicates, negatives, BIGINT limits, HUGEINT, dates (finite and infinite), decimals and doubles,
compared against DuckDB 2.0.1 with 1 and 4 workers.

Any query that fails only by overflow in one engine is listed explicitly rather than skipped silently.
"""
import concurrent.futures
import csv
import io
import os
import random
import subprocess
import sys

import duckdb
from place import TESTS

BIN, SEED, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
DIR = f'{TESTS}/sum_joins'
os.makedirs(DIR, exist_ok=True)

TABLES = [
    ('t0', 18, 101),
    ('t1', 16, 202),
    ('t2', 14, 303),
    ('t3', 12, 404),
    ('t4', 10, 505),
    ('t5', 11, 606),
]

BIG_POOL = [
    None, -5, -2, -1, 0, 1, 2, 5,
    (1 << 63) - 1, (1 << 63) - 2, (1 << 63) - 3,
    -(1 << 63), -(1 << 63) + 1, -(1 << 63) + 2,
    1 << 62, -(1 << 62),
]

HUGE_POOL = [
    None, -4, -1, 0, 1, 3, 5,
    (1 << 63) + 7, -((1 << 63) + 7),
    (1 << 64) + 2, -((1 << 64) + 2),
    (1 << 90) + 1, (1 << 90) - 1,
]


def make_tables():
    con = duckdb.connect()
    for name, rows, tseed in TABLES:
        path = f'{DIR}/{name}.parquet'
        if os.path.exists(path):
            continue
        r = random.Random(tseed)
        recs = []
        for i in range(rows):
            k = None if i % 7 == 0 else r.choice([-4, -3, -2, -1, 0, 0, 1, 2, 3, 4])
            b = r.choice(BIG_POOL) if i < rows // 2 else r.choice([-3, -2, -1, 0, 1, 2, 3, None])
            h = r.choice(HUGE_POOL)
            d = None if i % 6 == 0 else f"DATE '2024-01-{r.randint(1, 10):02d}'"
            if i == 1:
                di = "DATE 'infinity'"
            elif i == 2:
                di = "DATE '-infinity'"
            else:
                di = d
            m = None if i % 5 == 0 else f"{r.choice([-3, -2, -1, 0, 1, 2, 3])}.{r.choice(['00', '25', '50', '75'])}"
            m2 = None if i % 6 == 1 else f"{r.choice([-3, -1, 0, 1, 2, 3])}.{r.choice(['00', '25', '50', '75'])}"
            f = None if i % 7 == 2 else r.choice([-2.5, -1.0, 0.0, 0.5, 1.0, 1.5, 2.5])
            o = None if i % 9 == 0 else r.randint(-2, 8)
            recs.append((i, k, b, h, d, di, m, m2, f, o))
        vals = ', '.join(
            f"({i}::bigint, "
            f"{'NULL' if k is None else k}::int, "
            f"{'NULL' if b is None else f'({b})::bigint'}, "
            f"{'NULL' if h is None else f'({h})::hugeint'}, "
            f"{'NULL::date' if d is None else d}, "
            f"{'NULL::date' if di is None else di}, "
            f"{'NULL::decimal(9,2)' if m is None else f'{m}::decimal(9,2)'}, "
            f"{'NULL::decimal(18,2)' if m2 is None else f'{m2}::decimal(18,2)'}, "
            f"{'NULL::double' if f is None else f'{f}::double'}, "
            f"{'NULL' if o is None else o}::int)"
            for i, k, b, h, d, di, m, m2, f, o in recs
        )
        tmp = f'{DIR}/{name}.{os.getpid()}.parquet'
        con.execute(f"COPY (SELECT * FROM (VALUES {vals}) v(id, k, b, h, d, di, m, m2, f, o)) TO '{tmp}' (FORMAT PARQUET)")
        os.replace(tmp, path)
    con.close()


def expr_sum(rng, terms, const_choices):
    """Builds a random additive expression from terms (each a SQL string) and optional constants."""
    parts = list(terms)
    if const_choices and rng.random() < 0.45:
        parts.append(rng.choice(const_choices))
    rng.shuffle(parts)
    e = parts[0]
    if rng.random() < 0.25 and not e.startswith('DATE'):
        e = f'(-({e}))'
    for p in parts[1:]:
        op = rng.choice(['+', '-'])
        if rng.random() < 0.2 and not p.startswith('DATE'):
            p = f'(-({p}))'
        e = f'({e} {op} {p})'
    return e


def make_equality(rng, aliases, kind):
    """Builds one additive equality touching 2 to min(4, len(aliases)) tables."""
    span = rng.randint(2, min(4, len(aliases)))
    picked = rng.sample(aliases, span)
    if kind == 'int':
        terms = [f'{a}.k' for a in picked]
        split = rng.randint(1, len(terms) - 1)
        return f"{expr_sum(rng, terms[:split], ['0', '1', '2', '-1', '3'])} = {expr_sum(rng, terms[split:], ['0', '1', '-2'])}"
    if kind == 'bigint':
        terms = [f'{a}.b' for a in picked]
        split = rng.randint(1, len(terms) - 1)
        return f"{expr_sum(rng, terms[:split], ['0::bigint', '1::bigint', '-1::bigint', '2::bigint'])} = {expr_sum(rng, terms[split:], ['0::bigint', '1::bigint'])}"
    if kind == 'hugeint':
        terms = [f'{a}.h' for a in picked]
        split = rng.randint(1, len(terms) - 1)
        return f"{expr_sum(rng, terms[:split], ['0::hugeint', '1::hugeint', '-2::hugeint'])} = {expr_sum(rng, terms[split:], ['0::hugeint', '1::hugeint'])}"
    if kind == 'decimal':
        terms = [f'{a}.{rng.choice(["m", "m2"])}' for a in picked]
        split = rng.randint(1, len(terms) - 1)
        return f"{expr_sum(rng, terms[:split], ['0.00::decimal(9,2)', '0.50::decimal(9,2)', '-0.25::decimal(9,2)'])} = {expr_sum(rng, terms[split:], ['0.00::decimal(9,2)', '0.25::decimal(9,2)'])}"
    if kind == 'date_diff':
        # a.d - b.d = c.k (+ ...)
        if len(picked) == 2:
            return f"({picked[0]}.d - {picked[1]}.d) = {rng.choice(['0', '1', '-1', '2'])}"
        rest = [f'{a}.k' for a in picked[2:]]
        if rng.random() < 0.5:
            return f"({picked[0]}.d - {picked[1]}.d) = {expr_sum(rng, rest, ['0', '1', '-1'])}"
        return f"(({picked[0]}.d - {picked[1]}.d) {rng.choice(['+', '-'])} {rest[0]}) = {expr_sum(rng, rest[1:] or ['0'], ['0', '1', '-1'])}"
    if kind in ('date_shift', 'date_inf'):
        col = 'd' if kind == 'date_shift' else 'di'
        # a.d + c.k = b.d (+ ...)
        if len(picked) == 2:
            op = rng.choice(['+', '-'])
            return f"({picked[0]}.{col} {op} {rng.choice(['0', '1', '2'])}) = {picked[1]}.{col}"
        lhs = f"({picked[0]}.{col} {rng.choice(['+', '-'])} {picked[2]}.k)"
        rhs = f"{picked[1]}.{col}" if len(picked) == 3 else f"({picked[1]}.{col} {rng.choice(['+', '-'])} {picked[3]}.k)"
        if rng.random() < 0.35:
            lhs = f"({lhs} {rng.choice(['+', '-'])} {rng.choice(['1', '2'])})"
        return f"{lhs} = {rhs}"
    # double (must not be rewritten into wrapping int hash keys)
    terms = [f'{a}.f' for a in picked]
    split = rng.randint(1, len(terms) - 1)
    return f"{expr_sum(rng, terms[:split], ['0.0::double', '0.5::double'])} = {expr_sum(rng, terms[split:], ['0.0::double'])}"


def make_query(rng):
    nt = rng.randint(3, 6)
    chosen = [rng.choice(TABLES)[0] for _ in range(nt)]
    aliases = [f'a{i}' for i in range(nt)]
    kind = rng.choices(
        ['int', 'bigint', 'hugeint', 'decimal', 'date_diff', 'date_shift', 'date_inf', 'double'],
        weights=[24, 20, 12, 14, 10, 10, 5, 5],
    )[0]

    # Inner region uses either all nt tables, or nt - 1 tables plus a LEFT / SEMI / ANTI join outside it.
    outer_mode = rng.choices(['none', 'left', 'semi', 'anti'], weights=[78, 8, 7, 7])[0]
    inner_n = nt - 1 if outer_mode != 'none' and nt >= 4 else nt
    inner_aliases = aliases[:inner_n]

    from_parts = [f"'{DIR}/{chosen[0]}.parquet' {aliases[0]}"]
    for i in range(1, inner_n):
        from_parts.append(f"INNER JOIN '{DIR}/{chosen[i]}.parquet' {aliases[i]} ON true")
    where = []

    # 1 or 2 additive equalities spanning 2..4 tables of the inner region.
    n_eq = 1 if inner_n <= 3 or rng.random() < 0.65 else 2
    for _ in range(n_eq):
        where.append(make_equality(rng, inner_aliases, kind))

    # Add inequalities to keep intermediate/output sizes bounded and test mixed range + sum hash plans.
    n_ineq = rng.randint(1, min(3, inner_n - 1))
    pairs = rng.sample([(inner_aliases[i], inner_aliases[i + 1]) for i in range(inner_n - 1)], n_ineq)
    for x, y in pairs:
        op = rng.choice(['<', '<=', '>', '>=', '<>'])
        col = rng.choice(['o', 'o', 'id', 'k'])
        where.append(f'{x}.{col} {op} {y}.{col}')

    # Optional extra filter on one table.
    if rng.random() < 0.3:
        a = rng.choice(inner_aliases)
        where.append(rng.choice([f'{a}.o >= 0', f'{a}.k IS NOT NULL', f'{a}.id < 12']))

    # Attach outer / semi / anti join if chosen.
    if outer_mode == 'left' and inner_n < nt:
        last = aliases[-1]
        ref1, ref2 = rng.sample(inner_aliases, 2)
        from_parts.append(f"LEFT JOIN '{DIR}/{chosen[-1]}.parquet' {last} ON {last}.k = {ref1}.k + {ref2}.k")
    elif outer_mode in ('semi', 'anti') and inner_n < nt:
        last = aliases[-1]
        ref1, ref2 = rng.sample(inner_aliases, 2)
        neg = '' if outer_mode == 'semi' else 'NOT '
        where.append(f"{neg}EXISTS (SELECT 1 FROM '{DIR}/{chosen[-1]}.parquet' {last} WHERE {last}.k = {ref1}.k + {ref2}.k)")

    from_sql = ' '.join(from_parts)
    where_sql = ' AND '.join(where)
    sel_aliases = aliases if outer_mode in ('none', 'left') else inner_aliases

    # Either an exact aggregate over the joined region or deterministic top-N rows.
    if rng.random() < 0.7:
        cols = [f'count(*) c']
        for a in sel_aliases[:3]:
            cols.append(f'count({a}.id) c_{a}')
            cols.append(f'min({a}.id) mn_{a}')
            cols.append(f'max({a}.id) mx_{a}')
        agg_col = {'int': 'k', 'bigint': 'k', 'hugeint': 'k', 'decimal': 'm', 'date_diff': 'd', 'date_shift': 'd', 'date_inf': 'di', 'double': 'k'}[kind]
        cols.append(f'min({sel_aliases[0]}.{agg_col}) mn_v')
        cols.append(f'max({sel_aliases[-1]}.{agg_col}) mx_v')
        return f"SELECT {', '.join(cols)} FROM {from_sql} WHERE {where_sql}"

    id_cols = ', '.join(f'{a}.id id_{a}' for a in sel_aliases)
    ord_cols = ', '.join(f'{a}.id NULLS LAST' for a in sel_aliases)
    return f"SELECT {id_cols} FROM {from_sql} WHERE {where_sql} ORDER BY {ord_cols} LIMIT 25"


def is_overflow(msg):
    low = msg.lower()
    return 'overflow' in low or 'out of range' in low


def run_iceblood(q, workers):
    wrapped = f"SELECT COLUMNS(*)::VARCHAR FROM ({q}) z"
    p = subprocess.run([BIN, '--no-init', '--workers', str(workers), wrapped], capture_output=True, text=True, timeout=60)
    if p.returncode != 0:
        return None, p.stderr.strip()
    rows = []
    for row in list(csv.reader(io.StringIO(p.stdout)))[1:]:
        if row and row[0].startswith('time_us='):
            continue
        rows.append(tuple(row))
    return rows, ''


def check_one(idx_q):
    idx, q = idx_q
    con = duckdb.connect()
    duck_err = ''
    want = None
    try:
        res = con.execute(f"SELECT COLUMNS(*)::VARCHAR FROM ({q}) z").fetchall()
        want = [tuple('NULL' if v is None else v for v in row) for row in res]
    except Exception as e:
        duck_err = str(e)
    con.close()

    got1, err1 = run_iceblood(q, 1)
    got4, err4 = run_iceblood(q, 4)
    return idx, q, want, duck_err, got1, err1, got4, err4


def main():
    make_tables()
    rng = random.Random(SEED)
    queries = [(i, make_query(rng)) for i in range(N)]

    equal = both_overflow = bad = 0
    one_sided = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        for idx, q, want, duck_err, got1, err1, got4, err4 in ex.map(check_one, queries):
            duck_ov = bool(duck_err) and is_overflow(duck_err)
            ice1_ov = bool(err1) and is_overflow(err1)
            ice4_ov = bool(err4) and is_overflow(err4)

            if (err1 and not ice1_ov) or (err4 and not ice4_ov) or (duck_err and not duck_ov):
                bad += 1
                print(f'BAD #{idx} error: duck={duck_err[:200]!r} w1={err1[:200]!r} w4={err4[:200]!r}\n  SQL: {q}', flush=True)
                continue

            if ice1_ov != ice4_ov:
                bad += 1
                print(f'BAD #{idx} w1 vs w4 overflow mismatch: w1={err1[:150]!r} w4={err4[:150]!r}\n  SQL: {q}', flush=True)
                continue

            if duck_ov and ice1_ov:
                both_overflow += 1
                continue

            if duck_ov != ice1_ov:
                side = 'duckdb-only' if duck_ov else 'iceblood-only'
                msg = duck_err if duck_ov else err1
                one_sided.append((idx, side, msg.splitlines()[0][:180], q))
                continue

            if got1 != got4:
                bad += 1
                print(f'BAD #{idx} w1 vs w4 differ: w1={got1[:3]} w4={got4[:3]}\n  SQL: {q}', flush=True)
                continue

            if got1 != want:
                bad += 1
                print(f'BAD #{idx} differs: iceblood={got1[:3]} duckdb={want[:3]}\n  SQL: {q}', flush=True)
                continue

            equal += 1

    for idx, side, msg, q in one_sided:
        print(f'OVERFLOW ({side}) #{idx}: {msg}\n  SQL: {q}', flush=True)
    print(f'{SEED}: {N} queries, {equal} equal, {both_overflow} both overflow, {len(one_sided)} one-sided overflow, {bad} different')
    sys.exit(bad > 0)


if __name__ == '__main__':
    main()
