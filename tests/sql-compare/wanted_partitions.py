# wanted_partitions.py BIN SEED N [ROWS]: random window queries filtered or joined on non-partition columns,
# against DuckDB and `--without wanted-partitions`.
# Covers skewed partitions, NULL keys, 1..3 keys of int/date/text/collated text/decimal/double (-0.0, +0.0, NaN),
# row_number/rank/lag/lead/first_value/sum/min/avg/count/any_value, FILTER/DISTINCT aggregates, moving frames,
# multi-PARTITION BY, OR filters, inner/left/semi/anti joins (window on outer or inner/right side,
# EXISTS/NOT EXISTS/IN/NOT IN/LEFT JOIN), correlated EXISTS with <>, NULL join keys, CTEs read twice,
# empty tables, duplicate rows, failing/volatile filters, 1/4/16 workers, and `--memory 60` / `100` / `200`.
import csv, io, os, random, subprocess, sys, tempfile
import duckdb

BIN = os.path.abspath(sys.argv[1])
SEED = int(sys.argv[2])
N = int(sys.argv[3])
ROWS = int(sys.argv[4]) if len(sys.argv) > 4 else 250_000

R = random.Random(SEED)
C = R.choice
db = duckdb.connect()
TMP = tempfile.TemporaryDirectory()

base_a = f"{TMP.name}/base_0.parquet"
base_b = f"{TMP.name}/base_1.parquet"
dim_p = f"{TMP.name}/dim.parquet"
outer_p = f"{TMP.name}/outer.parquet"
empty_p = f"{TMP.name}/empty.parquet"
dup_p = f"{TMP.name}/dup.parquet"
half = ROWS // 2
OUTER_ROWS = max(ROWS // 3, 80_000)  # OUTER_ROWS * 4 > ROWS so old `x.raw * 4 <= reads` would skip it

for idx, (path, lo, hi) in enumerate([(base_a, 0, half), (base_b, half, ROWS)]):
    db.execute(
        f"""
        copy (
            select
                i::bigint as id,
                case
                    when hash(i, 1) % 20 = 0 then null
                    when hash(i, 1) % 10 = 1 then 0::bigint
                    else (1 + hash(i, 2) % 5000)::bigint
                end as ki,
                case
                    when hash(i, 3) % 20 = 0 then null
                    when hash(i, 3) % 30 = 1 then ''
                    when hash(i, 3) % 12 = 2 then case when i % 2 = 0 then 'Hot' else 'hot' end
                    else 'p' || (hash(i, 4) % 4000) || case when i % 7 = 0 then 'é' else '' end
                end as ks,
                case
                    when hash(i, 5) % 20 = 0 then null
                    else date '2022-01-01' + (hash(i, 6) % 1000)::int
                end as kd,
                case
                    when hash(i, 7) % 20 = 0 then null
                    else ((hash(i, 8) % 4000) / 4.0)::decimal(12, 2)
                end as kdec,
                case
                    when hash(i, 9) % 20 = 0 then null
                    when hash(i, 9) % 40 = 1 then 'nan'::double
                    when hash(i, 9) % 40 = 2 then -0.0::double
                    when hash(i, 9) % 40 = 3 then 0.0::double
                    else ((hash(i, 10) % 4000)::int)::double
                end as kdbl,
                case when hash(i, 11) % 40 = 0 then null else (hash(i, 12) % 1000)::int end as tag,
                case
                    when hash(i, 13) % 200 = 0 then 'hot'
                    when hash(i, 13) % 50 = 1 then 'warm'
                    when hash(i, 13) % 15 = 2 then null
                    else 'cold'
                end as flag,
                case when hash(i, 14) % 15 = 0 then null else (hash(i, 15) % 500)::int - 100 end as val,
                ((hash(i, 16) % 10000) / 100.0)::decimal(10, 2) as amt,
                repeat('w' || (i % 17), 4) as note,
                case when hash(i, 17) % 40 = 0 then null else (hash(i, 17) % {OUTER_ROWS})::bigint end as jkey
            from range({lo}, {hi}) t(i)
        ) to '{path}' (row_group_size 32768)
        """
    )

db.execute(
    f"""
    copy (
        select
            i::bigint as jkey,
            (i % 5000)::bigint as ki,
            (i % 50)::int as dcat,
            'd' || i as dlabel
        from range(0, 600) t(i)
    ) to '{dim_p}' (row_group_size 256)
    """
)

db.execute(
    f"""
    copy (
        select
            i::bigint as oid,
            case when i % 25 = 0 then null else i::bigint end as jkey,
            (i % 50)::int as ocat,
            (i % 200)::int - 50 as oval,
            'o' || i as olabel
        from range(0, {OUTER_ROWS}) t(i)
    ) to '{outer_p}' (row_group_size 16384)
    """
)

BASE_GLOB = f"'{TMP.name}/base_*.parquet'"
DIM_FILE = f"'{dim_p}'"
OUTER_FILE = f"'{outer_p}'"
EMPTY_FILE = f"'{empty_p}'"
DUP_FILE = f"'{dup_p}'"
db.execute(f"copy (select * from {BASE_GLOB} where 1 = 0) to '{empty_p}'")
db.execute(
    f"""
    copy (
        select
            (i // 3)::bigint as id,
            (1 + (i // 3) % 9973)::bigint as ki,
            (1 + (i // 3) % 7)::bigint as k2,
            ((i // 3) % 499)::int as tag,
            ((i // 3) % 40)::int as val
        from range(0, 180000) t(i)
    ) to '{dup_p}' (row_group_size 32768)
    """
)
db.execute(f"create view base as from {BASE_GLOB}")
db.execute(f"create view dim as from {DIM_FILE}")
db.execute(f"create view outer_t as from {OUTER_FILE}")
db.execute(f"create view empty_t as from {EMPTY_FILE}")
db.execute(f"create view dup_t as from {DUP_FILE}")

PLAIN_KEYS = ["ki", "ks", "kd", "kdec", "kdbl"]
ALL_KEYS = PLAIN_KEYS + ["ks collate nocase", "ki % 400"]

WIN_CALLS = [
    ("row_number()", True, False),
    ("rank()", True, False),
    ("lag(val)", True, False),
    ("lead(val, 2)", True, False),
    ("first_value(val)", True, False),
    ("sum(val)", False, False),
    ("min(val)", False, False),
    ("avg(val)", False, True),
    ("count(val)", False, False),
    ("sum(val) filter (where val > 0)", False, False),
    ("count(distinct val)", False, False),
    ("sum(val)", True, False),
    ("avg(val)", True, True),
]


def make_over(part_cols, need_order, moving):
    p = f"partition by {', '.join(part_cols)}" if part_cols else ""
    o = " order by id" if (need_order or moving) else ""
    f = " rows between 2 preceding and current row" if moving else ""
    return f"over ({p}{o}{f})"


def gen_query(idx):
    # Pick 1..3 partition keys; bias toward plain keys so wanted-partitions fires often,
    # while still exercising collated text, doubles, decimals, dates, and computed keys.
    nkeys = C([1, 1, 1, 2, 2, 3])
    pool = PLAIN_KEYS if R.random() < 0.78 else ALL_KEYS
    part = R.sample(pool, min(nkeys, len(pool)))
    # Ensure at least one plain key sometimes when testing multi-key.
    ncalls = C([1, 1, 2, 3])
    calls = []
    float_cols = set()
    # Output columns of the window subquery: id, ki, tag, jkey, w0..w{ncalls-1}
    for ci in range(ncalls):
        fn, ord_req, is_flt = C(WIN_CALLS)
        moving = fn in ("sum(val)", "avg(val)") and R.random() < 0.35
        if ci == 0:
            pcols = part
        else:
            mode = C(["same", "same", "same", "subset", "superset", "disjoint"])
            if mode == "same":
                pcols = part
            elif mode == "subset" and len(part) > 1:
                pcols = part[:1]
            elif mode == "superset":
                extra = C([k for k in PLAIN_KEYS if k not in part] or ["kd"])
                pcols = part + [extra]
            elif mode == "disjoint":
                pcols = [C([k for k in PLAIN_KEYS if k not in part] or ["kd"])]
            else:
                pcols = part
        over = make_over(pcols, ord_req, moving)
        calls.append(f"{fn} {over} as w{ci}")
        if is_flt:
            float_cols.add(ci)

    # Optional pre-filter below the window (including NOT NULL on partition keys so scan-key path fires often).
    pre_preds = []
    if R.random() < 0.65:
        for pk in part:
            if pk in PLAIN_KEYS:
                pre_preds.append(f"{pk} is not null")
    if R.random() < 0.25:
        pre_preds.append(C(["val is not null", "amt > 10.00", "id >= 0"]))
    pre_where = (" where " + " and ".join(pre_preds)) if pre_preds else ""

    # Include wide payload `note` on half the queries to exercise narrow-windows interaction.
    extra_sel = ", note" if R.random() < 0.5 else ""
    win_sub = (
        f"select id, ki, ks, kd, kdec, kdbl, tag, flag, val, jkey{extra_sel}, "
        + ", ".join(calls)
        + f" from {{BASE}}{pre_where}"
    )

    # Build W (non-partition filters), window-result filters, joins, or CTE-twice.
    w_pred = C([
        "tag = 7",
        "tag < 2",
        "tag in (3, 11)",
        "flag = 'hot'",
        "flag = 'hot' and tag < 200",
        "tag = 13 and val > 100",
        "tag < 0",  # empty Pass 1
        "tag is null and flag = 'hot'",
    ])
    win_pred = C([
        "w0 = 1",
        "w0 <= 3",
        "w0 > 5",
        "w0 is not null",
    ])

    shape = C([
        "filter_w",
        "filter_both",
        "filter_or",
        "filter_win_only",
        "inner_join_nonpart",
        "inner_join_large_outer",
        "left_join",
        "left_join_right_window",
        "semi_join",
        "exists_inner_window",
        "in_inner_window",
        "not_exists_inner_window",
        "not_in_inner_window",
        "anti_join",
        "cte_twice",
    ])

    w_out = ", ".join(f"w{i}" for i in range(ncalls))
    # Track which final select columns are floats (0-indexed).
    out_floats = set()

    if shape == "filter_w":
        sql = f"select id, ki, tag, {w_out} from ({win_sub}) t where {w_pred}"
        out_floats = {3 + c for c in float_cols}
    elif shape == "filter_both":
        sql = f"select id, ki, tag, {w_out} from ({win_sub}) t where {w_pred} and {win_pred}"
        out_floats = {3 + c for c in float_cols}
    elif shape == "filter_or":
        # OR across window result and non-partition column (both guarded and unguarded).
        if R.random() < 0.5:
            sql = f"select id, ki, tag, {w_out} from ({win_sub}) t where ({win_pred} or tag = 7) and flag = 'hot'"
        else:
            sql = f"select id, ki, tag, {w_out} from ({win_sub}) t where {win_pred} or tag = 7"
        out_floats = {3 + c for c in float_cols}
    elif shape == "filter_win_only":
        sql = f"select id, ki, tag, {w_out} from ({win_sub}) t where {win_pred} and id % 500 = 0"
        out_floats = {3 + c for c in float_cols}
    elif shape == "inner_join_nonpart":
        # Join on non-partition column jkey with selective dim filter -> exercises dropped ks!
        dcond = C(["d.dcat = 1", "d.dcat in (2, 3)", "d.jkey < 10"])
        extra_w = f" and t.{w_pred}" if R.random() < 0.35 else ""
        sql = (
            f"select t.id, t.ki, d.dlabel, {', '.join(f't.w{i}' for i in range(ncalls))} "
            f"from ({win_sub}) t join {{DIM}} d on t.jkey = d.jkey where {dcond}{extra_w}"
        )
        out_floats = {3 + c for c in float_cols}
    elif shape == "inner_join_large_outer":
        ocond = C(["o.ocat = 1", "o.ocat in (2, 3)", "o.oid < 800"])
        extra_w = f" and t.{win_pred}" if R.random() < 0.5 else ""
        sql = (
            f"select t.id, t.ki, o.olabel, {', '.join(f't.w{i}' for i in range(ncalls))} "
            f"from ({win_sub}) t join {{OUTER}} o on t.jkey = o.jkey where {ocond}{extra_w}"
        )
        out_floats = {3 + c for c in float_cols}
    elif shape == "left_join":
        sql = (
            f"select t.id, t.ki, d.dlabel, {', '.join(f't.w{i}' for i in range(ncalls))} "
            f"from ({win_sub}) t left join (select jkey, dlabel from {{DIM}} where dcat < 5) d on t.jkey = d.jkey "
            f"where t.{w_pred}"
        )
        out_floats = {3 + c for c in float_cols}
    elif shape == "left_join_right_window":
        ocond = C(["o.ocat = 1", "o.oid < 500"])
        extra_on = f" and t.{win_pred}" if R.random() < 0.5 else ""
        sql = (
            f"select o.oid, o.jkey, t.id, {', '.join(f't.w{i}' for i in range(ncalls))} "
            f"from {{OUTER}} o left join ({win_sub}) t on t.jkey = o.jkey{extra_on} "
            f"where {ocond}"
        )
        out_floats = {3 + c for c in float_cols}
    elif shape == "semi_join":
        if R.random() < 0.5:
            sql = (
                f"select id, ki, tag, {w_out} from ({win_sub}) t "
                f"where jkey in (select jkey from {{DIM}} where dcat = 1)"
            )
        else:
            sql = (
                f"select id, ki, tag, {w_out} from ({win_sub}) t "
                f"where exists (select 1 from {{DIM}} d where d.jkey = t.jkey and d.dcat = 1)"
            )
        out_floats = {3 + c for c in float_cols}
    elif shape == "exists_inner_window":
        ocond = C(["o.ocat = 1", "o.oid < 600"])
        ne_pred = " and t.val <> o.oval" if R.random() < 0.5 else ""
        sql = (
            f"select o.oid, o.jkey, o.oval from {{OUTER}} o "
            f"where {ocond} and exists (select 1 from ({win_sub}) t where t.jkey = o.jkey and t.{win_pred}{ne_pred})"
        )
    elif shape == "in_inner_window":
        ocond = C(["o.ocat = 1", "o.oid < 600"])
        sql = (
            f"select o.oid, o.jkey, o.oval from {{OUTER}} o "
            f"where {ocond} and o.jkey in (select t.jkey from ({win_sub}) t where t.{win_pred})"
        )
    elif shape == "not_exists_inner_window":
        ocond = C(["o.ocat = 1", "o.oid < 600"])
        sql = (
            f"select o.oid, o.jkey, o.oval from {{OUTER}} o "
            f"where {ocond} and not exists (select 1 from ({win_sub}) t where t.jkey = o.jkey and t.{win_pred})"
        )
    elif shape == "not_in_inner_window":
        ocond = C(["o.ocat = 1", "o.oid < 400"])
        # Half keep NULLs in subquery jkey (NOT IN must yield 0 rows), half exclude NULLs.
        nonnull = " and t.jkey is not null" if R.random() < 0.5 else ""
        sql = (
            f"select o.oid, o.jkey, o.oval from {{OUTER}} o "
            f"where {ocond} and o.jkey not in (select t.jkey from ({win_sub}) t where t.{win_pred}{nonnull})"
        )
    elif shape == "anti_join":
        sql = (
            f"select id, ki, tag, {w_out} from ({win_sub}) t "
            f"where not exists (select 1 from {{DIM}} d where d.jkey = t.jkey and d.dcat < 25) and {w_pred}"
        )
        out_floats = {3 + c for c in float_cols}
    else:
        # Same window read twice as a CTE.
        if R.random() < 0.5:
            sql = (
                f"with w as ({win_sub}) "
                f"select a.id, a.ki, a.w0, b.w0 as bw0 from w a join w b on a.id = b.id where a.{w_pred}"
            )
            if 0 in float_cols:
                out_floats = {2, 3}
        else:
            sql = (
                f"with w as ({win_sub}) "
                f"select id, ki, w0 from w where {w_pred} "
                f"union all select id, ki, w0 from w where tag = 19 and flag = 'hot'"
            )
            if 0 in float_cols:
                out_floats = {2}

    return sql, out_floats, shape


def norm_val(v, is_float=False):
    if v is None or v == "" or v == "NULL":
        return "NULL"
    if isinstance(v, bool):
        return str(v).lower()
    if is_float or isinstance(v, float):
        try:
            f = float(v)
        except (ValueError, TypeError):
            return str(v)
        if f != f:
            return "nan"
        if f == 0.0:
            return "0"
        return f"{f:.7g}"
    return str(v)


def norm_rows(rows, float_cols):
    return sorted(tuple(norm_val(v, i in float_cols) for i, v in enumerate(r)) for r in rows)


def run_iceblood(sql, workers, mem_args, extra_args=()):
    cmd = [BIN, "--no-init", "--mode", "csv", "--workers", str(workers), *mem_args, *extra_args, sql]
    return subprocess.run(cmd, capture_output=True, text=True, timeout=180)


def outer_before_base(stderr):
    """True when outer.parquet was scanned before base_*.parquet in `--stats` trace."""
    oi = stderr.find("outer.parquet:")
    bi = stderr.find("base_*.parquet:")
    return oi != -1 and bi != -1 and oi < bi


# Deterministic checks proving the new join-before-window order ran across inner, EXISTS, IN, NOT EXISTS,
# and RIGHT side of LEFT JOIN (with `--memory 100`), plus soundness traps (NOT IN with NULLs, LEFT side of
# LEFT JOIN, OUTER side of NOT EXISTS, all-NULL outer keys, correlated EXISTS with <>, CTE read twice).
DET_WIN = (
    "select id, ki, ks, val, flag, jkey, "
    "lag(val) over (partition by ki, ks order by id) as pv "
    "from {BASE}"
)
DET_CASES = [
    (
        "det_inner_large_outer",
        True,
        ["--memory", "100"],
        f"with h as ({DET_WIN}) select o.oid, h.id, h.pv from h join {{OUTER}} o on h.jkey = o.jkey where o.ocat = 1 and h.flag = 'cold' and h.pv is not null",
    ),
    (
        "det_exists_inner_corr_ne",
        True,
        ["--memory", "100"],
        f"with h as ({DET_WIN}) select o.oid, o.jkey from {{OUTER}} o where o.ocat = 1 and exists (select 1 from h where h.jkey = o.jkey and h.val <> o.oval and h.pv is not null)",
    ),
    (
        "det_in_inner",
        True,
        ["--memory", "100"],
        f"with h as ({DET_WIN}) select o.oid, o.jkey from {{OUTER}} o where o.ocat = 1 and o.jkey in (select h.jkey from h where h.pv is not null)",
    ),
    (
        "det_not_exists_inner",
        True,
        ["--memory", "100"],
        f"with h as ({DET_WIN}) select o.oid, o.jkey from {{OUTER}} o where o.ocat = 1 and not exists (select 1 from h where h.jkey = o.jkey and h.pv > 0)",
    ),
    (
        "det_left_join_right_window",
        True,
        ["--memory", "100"],
        f"with h as ({DET_WIN}) select o.oid, o.jkey, h.id, h.pv from {{OUTER}} o left join h on h.jkey = o.jkey and h.pv > 0 where o.ocat = 1",
    ),
    (
        "det_not_in_with_nulls",
        False,
        ["--memory", "100"],
        f"with h as ({DET_WIN}) select o.oid, o.jkey from {{OUTER}} o where o.ocat = 1 and o.jkey not in (select h.jkey from h where h.pv > 0)",
    ),
    (
        "det_not_in_without_nulls",
        False,
        ["--memory", "100"],
        f"with h as ({DET_WIN}) select o.oid, o.jkey from {{OUTER}} o where o.ocat = 1 and o.jkey not in (select h.jkey from h where h.pv > 0 and h.jkey is not null)",
    ),
    (
        "det_left_join_left_window",
        False,
        ["--memory", "100"],
        f"with h as ({DET_WIN}) select count(*), count(o.oid), sum(coalesce(h.pv, 0)) from h left join (select oid, jkey from {{OUTER}} where ocat = 1) o on o.jkey = h.jkey where h.flag = 'hot'",
    ),
    (
        "det_not_exists_outer_window",
        False,
        [],
        f"with h as ({DET_WIN}) select count(*), sum(coalesce(h.pv, 0)) from h where h.flag = 'hot' and not exists (select 1 from {{OUTER}} o where o.jkey = h.jkey and o.ocat = 1)",
    ),
    (
        "det_all_null_outer_left",
        False,
        ["--memory", "100"],
        f"with h as ({DET_WIN}) select o.oid, h.id from {{OUTER}} o left join h on h.jkey = o.jkey and h.pv > 0 where o.ocat = 1 and o.jkey is null",
    ),
    (
        "det_cte_twice",
        False,
        ["--memory", "100"],
        f"with h as ({DET_WIN}) select (select count(*) from {{OUTER}} o where o.ocat = 1 and exists (select 1 from h where h.jkey = o.jkey and h.pv > 0)) + (select count(*) from {{OUTER}} o where o.ocat = 2 and exists (select 1 from h where h.jkey = o.jkey and h.pv < 0))",
    ),
]

ok = bad = skipped = used = totals_joined_used = semi_used = empty_used = new_order_used = 0

# Deterministic checks for joining whole-partition totals back to stored wanted rows:
# covers 1/4/16 workers, --memory 60 and 100, multi-column keys, NULL keys, NaN/-0.0 double keys,
# text keys, computed keys, empty tables, FILTER and DISTINCT aggregates, any_value, failing/volatile
# filters, base filter below window vs above window, and duplicate rows staying duplicated.
TOTALS_CASES = [
    (
        "tot_multi_key_min_w1_m60", True, 1, ["--memory", "60"], set(),
        "select ki, sum(amt) from (select ki, kd, val, amt, min(kd) over (partition by ki, kdec) as first_d from {BASE}) where kd >= date '2022-01-01' and kd < date '2022-02-01' and kd = first_d group by ki",
    ),
    (
        "tot_multi_key_min_w4_m100", True, 4, ["--memory", "100"], set(),
        "select ki, sum(amt) from (select ki, kd, val, amt, min(kd) over (partition by ki, kdec) as first_d from {BASE}) where kd >= date '2022-01-01' and kd < date '2022-02-01' and kd = first_d group by ki",
    ),
    (
        "tot_multi_key_min_w16_m60", True, 16, ["--memory", "60"], set(),
        "select ki, sum(amt) from (select ki, kd, val, amt, min(kd) over (partition by ki, kdec) as first_d from {BASE}) where kd >= date '2022-01-01' and kd < date '2022-02-01' and kd = first_d group by ki",
    ),
    (
        "tot_sum_avg_count_w4_m60", True, 4, ["--memory", "60"], {2},
        "select id, s, a, c from (select id, ki, kd, tag, val, sum(val) over (partition by ki, kd) as s, avg(val) over (partition by ki, kd) as a, count(*) over (partition by ki, kd) as c from {BASE}) where tag = 7 and c >= 1",
    ),
    (
        "tot_null_part_keys", True, 4, ["--memory", "60"], set(),
        "select id, ki, c, mv from (select id, ki, tag, val, count(*) over (partition by ki) as c, min(val) over (partition by ki) as mv from {BASE}) where tag = 7",
    ),
    (
        "tot_double_nan_negzero", True, 4, ["--memory", "100"], {1},
        "select id, kdbl, c, sv from (select id, kdbl, tag, val, count(*) over (partition by kdbl) as c, sum(val) over (partition by kdbl) as sv from {BASE}) where tag = 7 and val > 100",
    ),
    (
        "tot_text_key_w16_m100", True, 16, ["--memory", "100"], set(),
        "select id, ks, c, mv from (select id, ks, tag, val, count(*) over (partition by ks) as c, max(val) over (partition by ks) as mv from {BASE}) where tag = 7 and mv > 0",
    ),
    (
        "tot_computed_key", True, 4, ["--memory", "60"], set(),
        "select id, ki, c, sv from (select id, ki, tag, val, count(*) over (partition by coalesce(ki, -1)) as c, sum(val) over (partition by coalesce(ki, -1)) as sv from {BASE} where ki > 0) where tag = 7 and sv is not null",
    ),
    (
        "tot_filter_and_distinct", True, 4, ["--memory", "60"], set(),
        "select id, cd, sf from (select id, ki, tag, val, count(distinct val) over (partition by ki) as cd, sum(val) filter (where val > 0) over (partition by ki) as sf from {BASE}) where tag = 7 and cd > 0",
    ),
    (
        "tot_any_value_const", True, 4, ["--memory", "100"], set(),
        "select id, ki, av from (select id, ki, tag, val, any_value(ki) over (partition by ki) as av from {BASE}) where tag = 7",
    ),
    (
        "tot_base_filter_vs_outer", True, 4, ["--memory", "100"], set(),
        "select id, c, sv from (select id, ki, tag, val, count(*) over (partition by ki) as c, sum(val) over (partition by ki) as sv from {BASE} where val > 0) where tag = 7 and sv > 100",
    ),
    (
        "tot_can_fail_filter", True, 4, ["--memory", "100"], set(),
        "select id, mv from (select id, ki, tag, val, min(val) over (partition by ki) as mv from {BASE}) where tag = 7 and val > 10 and (100 / val) >= 0 and mv is not null",
    ),
    (
        "tot_volatile_filter", False, 4, ["--memory", "100"], set(),
        "select id, mv from (select id, ki, tag, val, min(val) over (partition by ki) as mv from {BASE}) where tag = 7 and random() >= 0.0 and mv is not null",
    ),
    (
        "tot_empty_table", False, 4, ["--memory", "60"], set(),
        "select id, mv from (select id, ki, tag, val, min(val) over (partition by ki) as mv from {EMPTY}) where tag = 7 and mv is not null",
    ),
    (
        "tot_duplicates_preserved", True, 4, ["--memory", "60"], set(),
        "select id, ki, k2, c, sv from (select id, ki, k2, tag, val, count(*) over (partition by ki) as c, sum(val) over (partition by ki) as sv from {DUP}) where tag = 7",
    ),
]

for name, expect_tj, workers, mem_args, float_cols, tmpl in TOTALS_CASES:
    duck_sql = tmpl.format(BASE="base", DIM="dim", OUTER="outer_t", EMPTY="empty_t", DUP="dup_t")
    ice_sql = tmpl.format(BASE=BASE_GLOB, DIM=DIM_FILE, OUTER=OUTER_FILE, EMPTY=EMPTY_FILE, DUP=DUP_FILE)
    want = norm_rows(db.execute(duck_sql).fetchall(), float_cols)
    p = run_iceblood(ice_sql, workers, mem_args, ("--stats",))
    if p.returncode != 0:
        bad += 1
        print(f"BAD TOT rc={p.returncode} {name} w={workers} mem={mem_args}\n  {ice_sql}\n  {p.stderr[-500:]}", flush=True)
        continue
    got = norm_rows([r for r in list(csv.reader(io.StringIO(p.stdout)))[1:] if r], float_cols)
    if got != want:
        bad += 1
        print(f"BAD TOT MISMATCH {name} w={workers} mem={mem_args}: got({len(got)}) vs want({len(want)})\n  {ice_sql}", flush=True)
        continue
    fired = "wanted partitions:" in p.stderr
    tj = "(totals joined)" in p.stderr
    if expect_tj and not tj:
        bad += 1
        print(f"BAD TOT PATH {name}: expected (totals joined) in --stats\n  {p.stderr[-800:]}", flush=True)
        continue
    if fired:
        used += 1
    if tj:
        totals_joined_used += 1
    if "(semi join)" in p.stderr:
        semi_used += 1
    p2 = run_iceblood(ice_sql, workers, mem_args, ("--without", "wanted-partitions"))
    if p2.returncode != 0:
        bad += 1
        print(f"BAD TOT --without rc={p2.returncode} {name}\n  {p2.stderr[-400:]}", flush=True)
        continue
    got2 = norm_rows([r for r in list(csv.reader(io.StringIO(p2.stdout)))[1:] if r], float_cols)
    if got2 != want:
        bad += 1
        print(f"BAD TOT --without MISMATCH {name}: got2({len(got2)}) vs want({len(want)})", flush=True)
        continue
    ok += 1

for name, expect_new_order, mem_args, tmpl in DET_CASES:
    duck_sql = tmpl.format(BASE="base", DIM="dim", OUTER="outer_t")
    ice_sql = tmpl.format(BASE=BASE_GLOB, DIM=DIM_FILE, OUTER=OUTER_FILE)
    want = norm_rows(db.execute(duck_sql).fetchall(), set())
    p = run_iceblood(ice_sql, 4, mem_args, ("--stats",))
    if p.returncode != 0:
        bad += 1
        print(f"BAD DET rc={p.returncode} {name}\n  {ice_sql}\n  {p.stderr[-500:]}", flush=True)
        continue
    got = norm_rows([r for r in list(csv.reader(io.StringIO(p.stdout)))[1:] if r], set())
    if got != want:
        bad += 1
        print(f"BAD DET MISMATCH {name}: got({len(got)}) vs want({len(want)})\n  {ice_sql}", flush=True)
        continue
    fired = "wanted partitions:" in p.stderr
    ordered = outer_before_base(p.stderr)
    if expect_new_order:
        if not (ordered and fired):
            bad += 1
            print(f"BAD DET ORDER {name}: outer_before_base={ordered} wanted_fired={fired}\n  {p.stderr[-800:]}", flush=True)
            continue
        new_order_used += 1
    if fired:
        used += 1
    p2 = run_iceblood(ice_sql, 4, mem_args, ("--without", "wanted-partitions"))
    if p2.returncode != 0:
        bad += 1
        print(f"BAD DET --without rc={p2.returncode} {name}\n  {p2.stderr[-400:]}", flush=True)
        continue
    got2 = norm_rows([r for r in list(csv.reader(io.StringIO(p2.stdout)))[1:] if r], set())
    if got2 != want:
        bad += 1
        print(f"BAD DET --without MISMATCH {name}: got2({len(got2)}) vs want({len(want)})", flush=True)
        continue
    ok += 1

for i in range(N):
    tmpl, float_cols, shape = gen_query(i)
    duck_sql = tmpl.format(BASE="base", DIM="dim", OUTER="outer_t")
    ice_sql = tmpl.format(BASE=BASE_GLOB, DIM=DIM_FILE, OUTER=OUTER_FILE)
    try:
        want = norm_rows(db.execute(duck_sql).fetchall(), float_cols)
    except duckdb.Error:
        skipped += 1
        continue

    workers = C([1, 4, 16])
    mem_args = C([[], ["--memory", "60"], ["--memory", "100"], ["--memory", "200"]])
    p = run_iceblood(ice_sql, workers, mem_args, ("--stats",))
    if p.returncode != 0:
        bad += 1
        print(f"BAD rc={p.returncode} i={i} shape={shape} w={workers} mem={mem_args}\n  {ice_sql}\n  {p.stderr[-500:]}", flush=True)
        continue

    fired = "wanted partitions:" in p.stderr
    if fired:
        used += 1
        if "(totals joined)" in p.stderr:
            totals_joined_used += 1
        if outer_before_base(p.stderr):
            new_order_used += 1
        if "(semi join)" in p.stderr:
            semi_used += 1
        if "wanted partitions: 0 of" in p.stderr:
            empty_used += 1

    got = norm_rows([r for r in list(csv.reader(io.StringIO(p.stdout)))[1:] if r], float_cols)
    if got != want:
        bad += 1
        print(
            f"BAD MISMATCH i={i} shape={shape} fired={fired} w={workers} mem={mem_args}\n  {ice_sql}\n"
            f"  got({len(got)}) vs want({len(want)})\n"
            f"  extra={got[:3] if len(got) != len(want) else [x for x in got if x not in want][:3]}\n"
            f"  miss ={want[:3] if len(got) != len(want) else [x for x in want if x not in got][:3]}",
            flush=True,
        )
        continue

    # Differential check against `--without wanted-partitions` whenever it fired (or every 4th query).
    if fired or i % 4 == 0:
        p2 = run_iceblood(ice_sql, workers, mem_args, ("--without", "wanted-partitions"))
        if p2.returncode != 0:
            bad += 1
            print(f"BAD --without rc={p2.returncode} i={i}\n  {ice_sql}\n  {p2.stderr[-400:]}", flush=True)
            continue
        got2 = norm_rows([r for r in list(csv.reader(io.StringIO(p2.stdout)))[1:] if r], float_cols)
        if got2 != want:
            bad += 1
            print(f"BAD --without MISMATCH i={i}\n  {ice_sql}\n  got2({len(got2)}) vs want({len(want)})", flush=True)
            continue

    ok += 1

print(f"seed={SEED} ok={ok} bad={bad} skipped={skipped} wanted_used={used} totals_joined={totals_joined_used} new_order={new_order_used} semi={semi_used} empty={empty_used}")
if bad > 0 or (ok >= 10 and used == 0) or new_order_used < 5 or totals_joined_used < 10:
    if ok >= 10 and used == 0:
        print("FAIL: wanted partitions never ran!", flush=True)
    if new_order_used < 5:
        print(f"FAIL: new join-before-window order ran only {new_order_used} times!", flush=True)
    if totals_joined_used < 10:
        print(f"FAIL: totals-joined wanted partitions ran only {totals_joined_used} times!", flush=True)
    sys.exit(1)
