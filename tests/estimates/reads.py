"""Which files a predicate prunes when its value comes from another part of the query, against DuckDB.

Usage: reads.py BIN DIR      makes DIR/lake first if it is missing: 60 day files of 100,000 rows, and 200,000 users
Prints files read by each scan, in the order they ran, and the bytes both engines read. DuckDB reads the same Parquet files.
"""
import duckdb, glob, json, os, re, shutil, subprocess, sys

EVENTS = """SELECT DATE '2026-01-01' + {d} AS day, TIMESTAMP '2026-01-01' + INTERVAL {d} DAY + INTERVAL (i % 86400) SECOND AS ts,
    (hash(i * 7 + {d}) % 200000)::BIGINT AS user_id, 'event_' || (hash(i + {d}) % 221) AS event,
    (hash(i + {d}) % 221)::INT AS event_id, (hash(i + {d}) % 221)::INT * 1000 AS cat_id,
    md5((hash(i * 7 + {d}) % 200000)::VARCHAR) AS user_key, (i % 1000) / 10.0 AS v FROM range(100000) t(i)"""
USERS = "SELECT i::BIGINT AS user_id, md5(i::VARCHAR) AS user_key, i % 50 AS city, (i % 50) // 5 AS country FROM range(200000) t(i)"


def make(w):
    from pyiceberg.catalog.sql import SqlCatalog
    os.makedirs(w)
    cat = SqlCatalog("x", uri=f"sqlite:///{w}/cat.db", warehouse=f"file://{w}")
    cat.create_namespace("m")
    con = duckdb.connect()
    for name, parts in (("events", [EVENTS.format(d=d) for d in range(60)]), ("users", [USERS])):
        table = None
        for sql in parts:
            rows = con.sql(sql).to_arrow_table()
            table = table or cat.create_table(f"m.{name}", rows.schema, location=f"file://{w}/{name}")
            table.append(rows)
        meta = f"{w}/{name}/metadata"
        shutil.copy(table.metadata_location.replace("file://", ""), f"{meta}/v1.metadata.json")
        with open(f"{meta}/version-hint.text", "w") as f:
            f.write("1")


A, B = "DATE '2026-02-20'", "DATE '2026-02-22'"
ONE_DAY = "(SELECT max(day) AS d FROM events WHERE event_id = 3)"
RANKED = "(SELECT day, user_id, row_number() OVER (PARTITION BY day, user_id ORDER BY ts) AS r FROM events)"
FULL = "events e FULL JOIN users u ON e.user_id = u.user_id"
ROWS = {
    "constant": f"SELECT {A} AS a, {B} AS b",
    "VALUES": f"SELECT * FROM (VALUES ({A}, {B})) t(a, b)",
    "max()": "SELECT max(day) AS a, max(day) AS b FROM events",
}
WHERE = {
    "day BETWEEN a AND b": "day BETWEEN p.a AND p.b",
    "day >= a - 1": "day >= p.a - 1 AND day <= p.b + 1",
    "ts < a + INTERVAL": "ts >= p.a AND ts < p.a + INTERVAL 2 DAY",
    "date_trunc(ts) = a": "date_trunc('day', ts) = p.a",
    "day = a OR day = b": "(day = p.a OR day = p.b)",
}


def cases():
    for kind, one_row in ROWS.items():
        for name, where in WHERE.items():
            yield f"CTE {kind}, read once: {name}", f"WITH p AS ({one_row}) SELECT count(*), sum(v) FROM events, p WHERE {where}"
            yield f"CTE {kind}, read twice: {name}", (f"WITH p AS ({one_row}) SELECT (SELECT count(*) FROM events, p WHERE {where}), "
                                                      f"(SELECT sum(v) FROM events, p WHERE {where})")
    yield "FULL JOIN, constant on the left", f"SELECT count(*), sum(e.v) FROM {FULL} WHERE e.day = {A}"
    yield "FULL JOIN, join key on the left", f"SELECT count(*), sum(e.v) FROM {FULL} JOIN {ONE_DAY} s ON s.d = e.day"
    yield "LEFT JOIN, join key on the left", f"SELECT count(*), sum(e.v) FROM {FULL.replace('FULL', 'LEFT')} JOIN {ONE_DAY} s ON s.d = e.day"
    yield "window, constant partition key", f"SELECT count(*) FROM {RANKED} x WHERE day = {A} AND r = 1"
    yield "window, join on partition key", f"SELECT count(*) FROM {RANKED} x JOIN {ONE_DAY} s ON s.d = x.day WHERE r = 1"
    for e in ("day + 1", "ts::DATE", "date_trunc('day', ts)"):
        yield f"{e} IN (SELECT …)", f"SELECT count(*), sum(v) FROM events WHERE {e} IN (SELECT {e} FROM events WHERE day = {A})"
    yield "unused LEFT JOIN on a grouping", ("SELECT count(*), sum(e.v) FROM events e LEFT JOIN "
                                             "(SELECT user_key, count(*) AS n FROM events GROUP BY 1) g ON g.user_key = e.user_key")

    for order in ("ORDER BY e.ts DESC, e.user_id, e.v ", ""):
        yield f"LEFT JOIN, {'top 10 by the left side' if order else 'LIMIT 10'}", (
            f"SELECT count(*){', sum(v), sum(city)' if order else ''} FROM (SELECT e.v, u.city, u.user_key FROM events e LEFT JOIN users u ON e.user_id = u.user_id {order}LIMIT 10) x")


def scanned(n): return (n.get("bytes_scanned") or 0) + sum(map(scanned, n.get("children", [])))


if __name__ == "__main__":
    binary, lake = sys.argv[1], os.path.abspath(sys.argv[2]) + "/lake"
    if not os.path.exists(lake): make(lake)
    con = duckdb.connect()
    for t in ("events", "users"):
        con.execute(f"CREATE VIEW {t} AS SELECT * FROM read_parquet({glob.glob(f'{lake}/{t}/data/**/*.parquet', recursive=True)})")
    con.execute("SET explain_output = 'all'")
    unit = {"bytes": 1e-6, "MB": 1, "GB": 1000}
    print(f"{'case':52} {'iceblood MB':>11} {'DuckDB MB':>10}  files read by iceblood")
    for name, sql in cases():
        out = subprocess.run([binary, "--no-init", "--folder", lake, "EXPLAIN ANALYZE " + sql], capture_output=True, text=True)
        if out.returncode: sys.exit(f"{name}: {(out.stderr or out.stdout)[-300:]}")
        files = re.findall(r"read [\d,]+ rows of ([\d,]+) of ([\d,]+) files", out.stdout)
        ours = sum(float(n.replace(",", "")) * unit[u] for n, u in re.findall(r"pages with ([\d,.]+) (bytes|MB|GB)", out.stdout))
        theirs = json.loads(con.execute("EXPLAIN (ANALYZE, FORMAT JSON) " + sql).fetchall()[-1][1])
        # Both must agree, or the bytes mean nothing.
        rows = subprocess.run([binary, "--no-init", "--folder", lake, sql], capture_output=True, text=True).stdout
        want = con.execute(sql).fetchall()
        got = [x for x in re.findall(r"-?\d+\.?\d*", rows.splitlines()[-1])] if rows else []
        same = len(got) == len(want[0]) and all(abs(float(g) - float(w or 0)) <= 1e-6 * max(1, abs(float(w or 0))) for g, w in zip(got, want[0]))
        print(f"{name:52} {ours:11.2f} {sum(map(scanned, theirs['operator'])) / 1e6:10.2f}  {', '.join(f'{a}/{b}' for a, b in files)}{'' if same else '  ANSWERS DIFFER ' + str((got, want))}")
