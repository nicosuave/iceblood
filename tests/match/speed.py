"""Times of MATCH_RECOGNIZE over 5 million rows in a Parquet file, against DuckDB 2.1, 4 threads each, best of 3.

usage: speed.py BINARY [WORD...]: only the queries whose names have one of the words"""
import csv, io, os, subprocess, sys, tempfile, time

import duckdb

BINARY, WORDS = sys.argv[1], sys.argv[2:]
HOME = os.path.join(os.environ.get("ICEBLOOD_TESTS") or os.path.join(tempfile.gettempdir(), "iceblood-tests"), "match")
FILE = os.path.join(HOME, "ticks.parquet")
os.makedirs(HOME, exist_ok=True)
con = duckdb.connect()
con.execute("SET threads = 4")
if not os.path.exists(FILE):
    # 5,000 symbols with 1,000 ticks each. Prices wander; one tick in 5 million symbols and events is rare on purpose.
    con.execute(f"""COPY (
        SELECT s::INT AS sym, epoch_ms(1700000000000 + i * 1000 + (hash(s, i) % 900)::BIGINT) AS ts, i AS n,
            (50 + 10 * sin(i / 9.0 + s) + (hash(i, s, 1) % 1000) / 200.0)::DOUBLE AS price, (hash(i, s, 2) % 100)::INT AS vol,
            CASE hash(i, s, 3) % 20 WHEN 0 THEN 'cart' WHEN 1 THEN 'buy' WHEN 2 THEN 'leave' ELSE 'view' END AS event,
            CASE WHEN hash(i, s, 4) % 20000 = 0 THEN 1 ELSE 0 END AS rare
        FROM range(5000) a(s), range(1000) b(i) ORDER BY hash(s, i, 5)) TO '{FILE}.new' (FORMAT parquet)""")
    os.replace(FILE + ".new", FILE)

EACH = "PARTITION BY sym ORDER BY ts"
QUERIES = {
    "sort only": "SELECT count(*), sum(k) FROM (SELECT row_number() OVER (PARTITION BY sym ORDER BY ts) AS k FROM {t})",
    "v shape": f"SELECT count(*), sum(lo) FROM {{t}} MATCH_RECOGNIZE ({EACH} MEASURES LAST(down.price) AS lo, LAST(up.price) AS hi PATTERN (s down+ up+) DEFINE down AS price < PREV(price), up AS price > PREV(price))",
    "v shape, all rows": f"SELECT count(*), sum(m) FROM {{t}} MATCH_RECOGNIZE ({EACH} MEASURES MATCH_NUMBER() AS m, CLASSIFIER() AS c, sum(vol) AS v ALL ROWS PER MATCH PATTERN (s down+ up+) DEFINE down AS price < PREV(price), up AS price > PREV(price))",
    "long rise": f"SELECT count(*), sum(k) FROM {{t}} MATCH_RECOGNIZE ({EACH} MEASURES count(*) AS k PATTERN (up{{{{5,}}}}) DEFINE up AS price > PREV(price))",
    "funnel": f"SELECT count(*), sum(k) FROM {{t}} MATCH_RECOGNIZE ({EACH} MEASURES count(*) AS k PATTERN (v x*? c y*? b) DEFINE v AS event = 'view', c AS event = 'cart', b AS event = 'buy')",
    "funnel, next row": f"SELECT count(*), sum(k) FROM {{t}} MATCH_RECOGNIZE ({EACH} MEASURES count(*) AS k AFTER MATCH SKIP TO NEXT ROW PATTERN (v x*? c y*? b) DEFINE v AS event = 'view', x AS event <> 'leave', c AS event = 'cart', y AS event <> 'leave', b AS event = 'buy')",
    "never completed": f"SELECT count(*), sum(k) FROM {{t}} MATCH_RECOGNIZE ({EACH} MEASURES count(*) AS k PATTERN ((a | b)* c) DEFINE a AS vol < 60, b AS vol > 40, c AS vol > 1000)",
    "one partition": "SELECT count(*), sum(lo) FROM {t} MATCH_RECOGNIZE (ORDER BY ts, sym MEASURES LAST(down.price) AS lo PATTERN (s down+ up+) DEFINE down AS price < PREV(price), up AS price > PREV(price))",
    "below the start": f"SELECT count(*), sum(k) FROM {{t}} MATCH_RECOGNIZE ({EACH} MEASURES count(*) AS k PATTERN (s low+ back) DEFINE low AS price < s.price, back AS price > s.price)",
    "sum so far": f"SELECT count(*), sum(k) FROM {{t}} MATCH_RECOGNIZE ({EACH} MEASURES count(*) AS k PATTERN (a+ b) DEFINE a AS sum(vol) < 500, b AS sum(vol) >= 500)",
    "lowest so far, 100k rows": f"SELECT count(*), sum(k) FROM (SELECT * FROM {{t}} WHERE sym < 100) t MATCH_RECOGNIZE ({EACH} MEASURES count(*) AS k PATTERN (a b* c) DEFINE b AS price > FIRST(a.price) - 5, c AS price <= min(a.price) - 5 AND count(*) > 3)",
    "rare": f"SELECT count(*), sum(k) FROM {{t}} MATCH_RECOGNIZE ({EACH} MEASURES count(*) AS k PATTERN (r down up) DEFINE r AS rare = 1, down AS price < PREV(price), up AS price > PREV(price))",
    "median": f"SELECT count(*), sum(k) FROM {{t}} MATCH_RECOGNIZE ({EACH} MEASURES median(price) AS k PATTERN (up{{{{3,}}}}) DEFINE up AS price > PREV(price))",
}


def iceblood(sql):
    start = time.time()
    p = subprocess.run([BINARY, "--workers", "4", "--folder", HOME, sql], capture_output=True, text=True)
    return time.time() - start, list(csv.reader(io.StringIO(p.stdout)))[1:] or p.stderr[:300]


def of_duckdb(sql):
    start = time.time()
    try:
        out = con.execute(sql).fetchall()
    except duckdb.Error as e:
        out = str(e)[:200]
    return time.time() - start, out


def near(l, r):
    try:
        return all(a in (b, "NULL") and b in (a, None) or b is not None and abs(float(a) - float(b)) <= 1e-9 * max(1, abs(float(b))) for x, y in zip(l, r, strict=True) for a, b in zip(x, y, strict=True))
    except (ValueError, TypeError):
        return False


bad = 0
print(f"{'':25} iceblood  DuckDB  ratio")
for name, q in QUERIES.items():
    if WORDS and not any(w in name for w in WORDS):
        continue
    sql = q.format(t=f"'{FILE}'") if name == "sort only" else q.format(t=f"(SELECT * FROM '{FILE}') t")
    mine, theirs = min((iceblood(sql) for _ in range(3)), key=lambda x: x[0]), min((of_duckdb(sql) for _ in range(3)), key=lambda x: x[0])
    same = near(mine[1], theirs[1])
    bad += not same
    print(f"{name:25} {mine[0]:8.2f} {theirs[0]:7.2f} {mine[0] / theirs[0]:6.2f}" + ("" if same else f"  DIFFERENT {mine[1]} {theirs[1]}"), flush=True)
sys.exit(bad > 0)
