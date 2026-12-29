"""delta_pages.py ICEBLOOD [SEED [N]]: random INT32, INT64, DATE, TIMESTAMP and DECIMAL(15,2) columns with nulls
written as DELTA_BINARY_PACKED pages by PyArrow (small V1/V2 pages) and DuckDB 2.0.1 (PARQUET_VERSION v2, one page per
row group), comparing filters, sums, joins, LIMIT and OFFSET queries against DuckDB 2.0.1, plus mid-page corruption checks."""
import csv, datetime, decimal, io, os, random, subprocess, sys, tempfile
import duckdb, pyarrow as pa, pyarrow.parquet as pq

if len(sys.argv) < 2:
    sys.exit("usage: delta_pages.py ICEBLOOD [SEED [N]]")

BIN = os.path.abspath(sys.argv[1])
SEED = int(sys.argv[2]) if len(sys.argv) > 2 else 1
N = int(sys.argv[3]) if len(sys.argv) > 3 else 100
if N <= 0:
    sys.exit("N must be positive")

R = random.Random(SEED)
C = R.choice
D = decimal.Decimal
BASE_DAY = datetime.date(2000, 1, 1)
BASE_TS = datetime.datetime(2020, 1, 1)


def make_table(n, null_rate, wide_i32=True):
    ids = list(range(n))
    keys = [None if R.random() < null_rate else R.randrange(0, max(1, n // 4)) for _ in range(n)]
    filt = [None if R.random() < null_rate else R.randrange(0, 100) for _ in range(n)]
    i32 = []
    i64 = []
    days = []
    tss = []
    decs = []
    cur32 = R.randrange(-1000, 1000)
    cur64 = R.randrange(-10**9, 10**9)
    for i in range(n):
        if R.random() < null_rate:
            i32.append(None)
        elif wide_i32 and i % 17 == 0:
            i32.append(C([-2**31, 2**31 - 1, -2_000_000_000, 2_000_000_000]))
        else:
            cur32 = ((cur32 + R.randrange(-5000, 5000) + 2**31) % 2**32) - 2**31
            i32.append(cur32)
        if R.random() < null_rate:
            i64.append(None)
        elif i % 23 == 0:
            i64.append(R.randrange(-(1 << 60), 1 << 60))
        else:
            cur64 += R.randrange(-100_000, 100_000)
            i64.append(cur64)
        days.append(None if R.random() < null_rate else BASE_DAY + datetime.timedelta(days=R.randrange(-4000, 4000)))
        tss.append(None if R.random() < null_rate else BASE_TS + datetime.timedelta(microseconds=R.randrange(-10**12, 10**12)))
        decs.append(None if R.random() < null_rate else D(R.randrange(-999_999_999_999_999, 999_999_999_999_999)).scaleb(-2))
    return pa.table({
        "id": pa.array(ids, pa.int64()),
        "k": pa.array(keys, pa.int32()),
        "f": pa.array(filt, pa.int32()),
        "i32": pa.array(i32, pa.int32()),
        "i64": pa.array(i64, pa.int64()),
        "d": pa.array(days, pa.date32()),
        "ts": pa.array(tss, pa.timestamp("us")),
        "dec": pa.array(decs, pa.decimal128(15, 2)),
    })


def verify_has_delta(path, label):
    pf = pq.ParquetFile(path)
    found = []
    for rg in range(pf.num_row_groups):
        for c in range(pf.metadata.num_columns):
            col = pf.metadata.row_group(rg).column(c)
            if "DELTA_BINARY_PACKED" in col.encodings:
                found.append(col.path_in_schema)
    if not found:
        sys.exit(f"FAIL: {label} ({path}) has no DELTA_BINARY_PACKED pages")


def read_uvarint(buf, pos):
    v = 0
    shift = 0
    while True:
        b = buf[pos]
        pos += 1
        v |= (b & 0x7F) << shift
        if b < 0x80:
            return v, pos
        shift += 7


def corrupt_mid_delta_page(good_path, bad_mid_path, bad_hdr_path):
    """Locate the uncompressed single-page DELTA_BINARY_PACKED stream in good_path and damage
    (1) a miniblock bit-width past row 4096 to 65, and (2) the block_size varint in the delta header."""
    raw = bytearray(open(good_path, "rb").read())
    pf = pq.ParquetFile(good_path)
    col = pf.metadata.row_group(0).column(0)
    assert "DELTA_BINARY_PACKED" in col.encodings
    off = col.data_page_offset
    # Locate delta header: block_size=128 or 256, minis=4, total=10000 (0x90 0x4e).
    at = -1
    for sig in (bytes([0x80, 0x02, 0x04, 0x90, 0x4E]), bytes([0x80, 0x01, 0x04, 0x90, 0x4E])):
        at = raw.find(sig, off)
        if at >= 0:
            break
    if at < 0:
        sys.exit("FAIL: could not locate DELTA_BINARY_PACKED header in test file")
    # Bad header copy: set block_size to 100 (not a multiple of 128).
    bad_hdr = bytearray(raw)
    bad_hdr[at] = 100
    bad_hdr[at + 1] = 0x04
    open(bad_hdr_path, "wb").write(bad_hdr)
    # Walk blocks to past 4096 values (35 blocks = 4480 values > BATCH=4096).
    p = at
    block_size, p = read_uvarint(raw, p)
    minis, p = read_uvarint(raw, p)
    total, p = read_uvarint(raw, p)
    _first, p = read_uvarint(raw, p)
    vals_per_mini = block_size // minis
    emitted = 1
    target_bw_off = -1
    while emitted < total:
        _min_delta, p = read_uvarint(raw, p)
        bw_off = p
        p += minis
        if emitted > 4200:
            target_bw_off = bw_off
            break
        for m in range(minis):
            if emitted >= total:
                break
            bw = raw[bw_off + m]
            p += (vals_per_mini // 8) * bw
            emitted += min(vals_per_mini, total - emitted)
    if target_bw_off < 0:
        sys.exit("FAIL: could not locate mid-page miniblock past row 4096")
    bad_mid = bytearray(raw)
    bad_mid[target_bw_off] = 65
    open(bad_mid_path, "wb").write(bad_mid)


def norm(x):
    if x is None or x == "NULL" or x == "":
        return None
    if isinstance(x, datetime.datetime):
        s = x.isoformat(" ")
        return s.rstrip("0").rstrip(".") if "." in s else s
    s = str(x)
    if len(s) > 20 and s[4] == "-" and s[10] == " " and "." in s:
        return s.rstrip("0").rstrip(".")
    return s


def run_iceblood(tmp, opts, sql):
    return subprocess.run(
        [BIN, "--no-init", "--temp", tmp, *opts, sql],
        capture_output=True,
        text=True,
    )


def parse_csv(stdout):
    rows = list(csv.reader(io.StringIO(stdout)))
    if not rows:
        return None
    return [[norm(v) for v in r] for r in rows[1:]]


with tempfile.TemporaryDirectory(prefix="iceblood-delta-") as tmp:
    db = duckdb.connect()
    db.execute("SET timezone = 'UTC'")

    # 1. PyArrow small-page V2 delta file (INT32, INT64, DATE, TIMESTAMP as DELTA_BINARY_PACKED; DECIMAL(15,2) in DuckDB is INT64 delta).
    t_pa_v2 = make_table(9500, 0.15)
    pa_v2_path = f"{tmp}/pa_v2.parquet"
    enc_map = {name: "DELTA_BINARY_PACKED" for name in t_pa_v2.column_names if name != "dec"}
    pq.write_table(
        t_pa_v2, pa_v2_path,
        use_dictionary=False, column_encoding=enc_map,
        data_page_version="2.0", data_page_size=2048, compression="zstd",
    )
    verify_has_delta(pa_v2_path, "pa_v2")

    # 2. PyArrow small-page V1 delta file.
    t_pa_v1 = make_table(7500, 0.25)
    pa_v1_path = f"{tmp}/pa_v1.parquet"
    pq.write_table(
        t_pa_v1, pa_v1_path,
        use_dictionary=False, column_encoding=enc_map,
        data_page_version="1.0", data_page_size=2048, compression="snappy",
    )
    verify_has_delta(pa_v1_path, "pa_v1")

    # 3. PyArrow 1-row delta file.
    t_one = make_table(1, 0.0, wide_i32=False)
    one_path = f"{tmp}/one.parquet"
    pq.write_table(
        t_one, one_path,
        use_dictionary=False, column_encoding=enc_map,
        data_page_version="2.0", data_page_size=2048, compression="zstd",
    )
    verify_has_delta(one_path, "one")

    # 4. DuckDB 2.0.1 PARQUET_VERSION v2, one page per row group (~25,000 rows, high cardinality so delta is chosen).
    t_duck = make_table(25000, 0.12)
    db.register("src_duck", t_duck)
    duck_v2_path = f"{tmp}/duck_v2.parquet"
    db.execute(
        f"COPY (SELECT * FROM src_duck) TO '{duck_v2_path}' "
        "(FORMAT parquet, CODEC zstd, PARQUET_VERSION v2, ROW_GROUP_SIZE 1048576)"
    )
    verify_has_delta(duck_v2_path, "duck_v2")

    # 5. Dimension table written by DuckDB V2 for joins.
    t_dim = make_table(3000, 0.10)
    db.register("src_dim", t_dim)
    dim_v2_path = f"{tmp}/dim_v2.parquet"
    db.execute(
        f"COPY (SELECT * FROM src_dim) TO '{dim_v2_path}' "
        "(FORMAT parquet, CODEC zstd, PARQUET_VERSION v2, ROW_GROUP_SIZE 1048576)"
    )
    verify_has_delta(dim_v2_path, "dim_v2")

    # 6. Mid-page and header corruption checks (including under LIMIT after batch 1).
    t_good = pa.table({"x": pa.array([i * 7 - 500 for i in range(10000)], pa.int64())})
    good_path = f"{tmp}/good_mid.parquet"
    bad_mid_path = f"{tmp}/bad_mid.parquet"
    bad_hdr_path = f"{tmp}/bad_hdr.parquet"
    pq.write_table(
        t_good, good_path,
        use_dictionary=False, column_encoding={"x": "DELTA_BINARY_PACKED"},
        data_page_version="2.0", data_page_size=1024 * 1024, compression="NONE",
    )
    corrupt_mid_delta_page(good_path, bad_mid_path, bad_hdr_path)

    for label, sql in [
        ("full scan damaged mid-page", f"SELECT sum(x) FROM '{bad_mid_path}'"),
        ("LIMIT 5000 past batch 0 into damage", f"SELECT x FROM '{bad_mid_path}' LIMIT 5000"),
        ("LIMIT 10 with damaged delta header", f"SELECT x FROM '{bad_hdr_path}' LIMIT 10"),
    ]:
        res = run_iceblood(tmp, ["--workers", "1", "--cache-memory", "0"], sql)
        if res.returncode == 0:
            sys.exit(f"FAIL: expected error for {label}, got exit 0 and stdout={res.stdout[:200]!r}")

    # LIMIT 10 on mid-page damage must NOT read past the first batch and returns 10 valid rows.
    res_lim10 = run_iceblood(tmp, ["--workers", "1", "--cache-memory", "0"], f"SELECT x FROM '{bad_mid_path}' LIMIT 10")
    if res_lim10.returncode != 0:
        sys.exit(f"FAIL: LIMIT 10 before mid-page damage failed: {res_lim10.stderr}")
    got_lim10 = parse_csv(res_lim10.stdout)
    if got_lim10 != [[str(i * 7 - 500)] for i in range(10)]:
        sys.exit(f"FAIL: LIMIT 10 before mid-page damage returned {got_lim10}")

    # Register views in DuckDB and substitute file paths for iceblood (avoiding CREATE VIEW stdout lines).
    tables = {
        "pa_v2": pa_v2_path,
        "pa_v1": pa_v1_path,
        "duck_v2": duck_v2_path,
        "dim_v2": dim_v2_path,
        "one_row": one_path,
    }
    for k, v in tables.items():
        db.execute(f"CREATE TEMP VIEW {k} AS SELECT * FROM read_parquet('{v}')")

    def tpath(name):
        return f"'{tables[name]}'"

    def pred(alias=""):
        p = f"{alias}." if alias else ""
        return C([
            f"{p}f = {R.randrange(100)}",
            f"{p}f < {C([1, 2, 5, 20, 50, 95])}",
            f"{p}f BETWEEN {R.randrange(0, 60)} AND {R.randrange(60, 100)}",
            f"{p}i32 > {R.randrange(-1_000_000, 1_000_000)}",
            f"{p}i32 IS NULL",
            f"{p}i32 IS NOT NULL",
            f"{p}i64 >= {R.randrange(-10**9, 10**9)}",
            f"{p}i64 IS NOT NULL AND {p}f < {C([2, 15, 40])}",
            f"{p}d >= DATE '{BASE_DAY + datetime.timedelta(days=R.randrange(-3500, 3000))}'",
            f"{p}d < DATE '{BASE_DAY + datetime.timedelta(days=R.randrange(-3000, 3500))}' AND {p}d IS NOT NULL",
            f"{p}ts >= TIMESTAMP '{BASE_TS + datetime.timedelta(days=R.randrange(-100, 100))}'",
            f"{p}dec > {R.randrange(-10**10, 10**10)}.00",
            f"{p}dec IS NULL",
            f"{p}k IN ({R.randrange(500)}, {R.randrange(500)}, {R.randrange(500)})",
            f"{p}id % {C([3, 17, 97, 503])} = 0",
        ])

    def make_query():
        kind = C(["agg", "agg", "group", "filter_proj", "join", "limit_offset"])
        t = C(["pa_v2", "pa_v1", "duck_v2", "duck_v2", "one_row"])
        if kind == "agg":
            aggs = R.sample([
                "count(*)", "count(i32)", "count(i64)", "count(d)", "count(ts)", "count(dec)",
                "sum(i32)", "sum(i64)", "sum(dec)", "min(i32)", "max(i32)", "min(i64)", "max(i64)",
                "min(d)", "max(d)", "min(ts)", "max(ts)", "min(dec)", "max(dec)",
            ], R.randrange(2, 7))
            wh = " WHERE " + " AND ".join(pred() for _ in range(R.randrange(1, 3))) if R.random() < 0.85 else ""
            return f"SELECT {', '.join(aggs)} FROM {t}{wh}", f"SELECT {', '.join(aggs)} FROM {tpath(t)}{wh}"
        if kind == "group":
            key = C(["f", "k % 17", "i32 % 11"])
            aggs = R.sample(["count(*)", "sum(i32)", "sum(i64)", "sum(dec)", "min(d)", "max(ts)", "count(dec)"], R.randrange(1, 5))
            wh = " WHERE " + " AND ".join(pred() for _ in range(R.randrange(1, 3))) if R.random() < 0.8 else ""
            tail = f"{wh} GROUP BY 1 ORDER BY 1 NULLS LAST LIMIT 50"
            return f"SELECT {key} AS g, {', '.join(aggs)} FROM {t}{tail}", f"SELECT {key} AS g, {', '.join(aggs)} FROM {tpath(t)}{tail}"
        if kind == "filter_proj":
            cols = R.sample(["id", "k", "f", "i32", "i64", "d", "ts", "dec"], R.randrange(2, 6))
            if "id" not in cols:
                cols.insert(0, "id")
            wh = " WHERE " + " AND ".join(pred() for _ in range(R.randrange(1, 3)))
            lim = C([5, 25, 100, 500])
            off = C([0, 0, 10, 123])
            tail = f"{wh} ORDER BY id LIMIT {lim} OFFSET {off}"
            return f"SELECT {', '.join(cols)} FROM {t}{tail}", f"SELECT {', '.join(cols)} FROM {tpath(t)}{tail}"
        if kind == "join":
            left = C(["duck_v2", "pa_v2", "pa_v1"])
            right = C(["dim_v2", "pa_v1", "pa_v2"])
            jtype = C(["INNER JOIN", "LEFT JOIN"])
            wh = " WHERE " + " AND ".join([pred("a"), pred("b")][:R.randrange(1, 3)]) if R.random() < 0.8 else ""
            sel = "SELECT count(*), sum(a.i32), sum(a.i64), sum(a.dec), min(a.d), max(b.ts), sum(b.dec)"
            return (
                f"{sel} FROM {left} a {jtype} {right} b ON a.k = b.k{wh}",
                f"{sel} FROM {tpath(left)} a {jtype} {tpath(right)} b ON a.k = b.k{wh}",
            )
        # limit_offset
        wh = " WHERE " + pred() if R.random() < 0.6 else ""
        lim = C([0, 1, 7, 33, 250, 5000])
        off = C([0, 1, 15, 4095, 4096, 4097, 8200])
        tail = f"{wh} ORDER BY id LIMIT {lim} OFFSET {off}"
        return f"SELECT id, i32, i64, d, ts, dec FROM {t}{tail}", f"SELECT id, i32, i64, d, ts, dec FROM {tpath(t)}{tail}"

    ok = 0
    bad = 0
    opt_choices = [
        [],
        ["--workers", "1"],
        ["--workers", "4", "--cache-memory", "0"],
        ["--workers", "4", "--cache-memory", "64"],
        ["--workers", "2", "--verify-files"],
        ["--workers", "4", "--without", "join-cache", "--cache-memory", "0"],
    ]

    for idx in range(N):
        q_duck, q_ib = make_query()
        opts = C(opt_choices)
        want = [[norm(v) for v in row] for row in db.execute(q_duck).fetchall()]
        # Run twice when cache is enabled to exercise cached/lent delta pages too.
        cached = "--cache-memory" in opts and "64" in opts
        sql_ib = f"{q_ib};\n{q_ib};\n" if cached else f"{q_ib};\n"
        res = run_iceblood(tmp, opts, sql_ib)
        if res.returncode != 0:
            bad += 1
            print(f"BAD[{idx}] rc={res.returncode} opts={opts} sql={q_duck}\n  stderr={res.stderr[-400:]}")
            continue
        if cached:
            lines = [r for r in csv.reader(io.StringIO(res.stdout))]
            half = len(lines) // 2
            got1 = [[norm(v) for v in r] for r in lines[1:half]]
            got2 = [[norm(v) for v in r] for r in lines[half + 1:]]
            if got1 != want or got2 != want:
                bad += 1
                print(f"BAD[{idx}] cached mismatch opts={opts} sql={q_duck}\n  got1={got1[:2]} got2={got2[:2]} want={want[:2]}")
                continue
            ok += 1
            continue
        got = parse_csv(res.stdout)
        if got is None or got != want:
            bad += 1
            print(f"BAD[{idx}] opts={opts} sql={q_duck}\n  got={got[:3] if got else got}\n  want={want[:3]}")
        else:
            ok += 1

    print(f"seed={SEED}: {ok} ok, {bad} bad")
    if ok == 0 or bad > 0:
        sys.exit(1)
