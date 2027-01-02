"""Makes the tables of rewrites.py as Iceberg tables with one version: the same bytes on every machine.

data.py SUITE FOLDER [--scale 10] [--rows 50000] [--codec zstd]   makes others for tests/benchmark/builds.py: larger, with so many rows a file, or
                                                                  compressed by another codec. The queries go to FOLDER.sql/
"""
import argparse
import concurrent.futures
import glob
import os
import pathlib
import re
import shutil
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "sql-compare"), str(HERE.parent / "logic")]
sys.path.append(str(HERE.parent / "benchmark"))  # Last, as its concurrent.py has the name of a standard module.
import duckdb
import place
import suite as logic
import tpch

SUITES = ("tpch", "tpcds", "clickbench", "events")
CLICKBENCH = "benchmark/clickbench/queries"

HITS = 2_000_000
# Columns of ClickBench's table that a query reads. The rest hold one value or few.
DRAWN = {
    "WatchID": "h(1)", "UserID": "if(h(2) % 50 = 0, 435090932899640449, 435090932899640449 + sqrt(h(2) >> 24)::BIGINT % 400000)",
    # Sorted by site, as the real table. Site 62 has one row of a hundred.
    "CounterID": "case when i < {hits} * 0.05 then i * 62 // ({hits} // 20) when i < {hits} * 0.06 then 62 else 63 + (pow(i / {hits} - 0.06, 3) * 200000)::INTEGER end",
    "EventDate": "DATE '2013-07-01' + (h(3) % 31)::INTEGER", "EventTime": "(DATE '2013-07-01' + (h(3) % 31)::INTEGER)::TIMESTAMP + to_seconds(h(4) % 86400)",
    "ClientIP": "h(5) % 300000", "RegionID": "sqrt(h(6) % 25000000)", "ResolutionWidth": "[0, 1024, 1280, 1366, 1920][1 + h(7) % 5]",
    "AdvEngineID": "if(h(8) % 160 = 0, 2 + h(9) % 17, 0)", "SearchEngineID": "if(h(10) % 8 = 0, 1 + h(9) % 5, 0)",
    "SearchPhrase": "if(h(10) % 8 = 0, 'words ' || sqrt(h(11) % 40000000000)::BIGINT, '')", "MobilePhone": "if(h(12) % 16 = 0, 1 + h(13) % 40, 0)",
    "MobilePhoneModel": "if(h(12) % 16 = 0, 'model ' || h(13) % 160, '')",
    "URL": "case when h(14) % 6000 = 0 then 'http://www.google.example/' when h(14) % 6000 < 3 then '' else 'http://site' || h(15) % 5000 || '.example/page/' end || sqrt(h(16) % 160000000000)::BIGINT",
    "Referer": "if(h(17) % 5 = 0, '', 'https://www.site' || h(18) % 3000 || '.example/from/' || h(19) % 300000)",
    "Title": "if(h(20) % 6 = 0, '', if(h(20) % 9000 = 1, 'Google ', 'Title ') || h(21) % 200000)", "IsRefresh": "(h(22) % 7 = 0)::INTEGER", "DontCountHits": "(h(23) % 30 = 0)::INTEGER",
    "IsLink": "(h(24) % 20 = 0)::INTEGER", "IsDownload": "(h(25) % 100 = 0)::INTEGER", "TraficSourceID": "h(26) % 10 - 1",
    "RefererHash": "if(h(27) % 100 = 0, 3594120000172545465, h(27))", "URLHash": "if(h(28) % 100 = 0, 2868770270353813622, h(28))",
    "WindowClientWidth": "h(29) % 2000", "WindowClientHeight": "h(30) % 1200",
}

NAMES = "flatten([[a || '_' || b for b in ['viewed', 'clicked', 'started', 'completed', 'failed', 'dismissed', 'loaded', 'shared']] for a in ['page', 'button', 'product', 'cart', 'session', 'order', 'email', 'account']])"
# The tables of tests/events, much smaller: (partitioned by, transform, days or months, rows of a file).
EVENTS = {
    "events": ("ts", "day", 40, """
        select md5(i::VARCHAR) || md5(i::VARCHAR || 'x')[:16] as event_id, {start} + to_microseconds(h(1) % 86400000000) as ts, names[1 + (64 * pow(h(2) % 100000 / 100000, 3))::INTEGER % 64] as event,
        (h(3) % 240000 * 10 + 1)::BIGINT as user_id, md5((i // 7)::VARCHAR) as session_id,
        if(h(4) % 20 = 0, null, 'https://www.example.com/' || ['Home', 'products', 'Cart', 'orders', 'account', 'help'][1 + h(5) % 6] || '/' || h(6) % 5000 || '?ref=' || ['mail', 'search', 'ad', 'none'][1 + h(7) % 4]) as url,
        'agent ' || h(8) % 360 as agent, '{{"product_id":"p_' || h(9) % 9000 || '","variant":"' || ['A', 'B', 'C'][1 + h(10) % 3] || '","amount":' || h(11) % 10000 || '}}' as properties
        from range({k} * 25000, {next} * 25000) t(i), (select """ + NAMES + """ as names)"""),
    "payments": ("created_at", "day", 120, """
        select i as id, (h(1) % 240000 * 10 + 1)::VARCHAR as user_ref, ['purchase', 'refund', 'transfer', 'fee'][1 + h(2) % 4] as kind, ['settled', 'settled', 'settled', 'pending', 'failed'][1 + h(3) % 5] as status,
        ((1 + h(4) % 500000) / 100)::DECIMAL(12, 2) as amount, {start} + to_seconds(h(5) % 86400) as created_at from range({k} * 5000, {next} * 5000) t(i)"""),
    "users": ("created_at", "month", 24, """
        select i * 10 + if(i % 2 = 0, 1, 9) as id, 'user' || id || '@example.com' as email, ['US', 'CA', 'MX', 'GB', 'DE'][1 + h(1) % 5] as country, {start} + to_seconds(h(2) % 2400000) as created_at,
        '{{"plan":"' || ['free', 'plus', 'pro'][1 + h(3) % 3] || '","score":' || h(4) % 1000 || ',"notes":"' || repeat(md5(i::VARCHAR), 8) || '"}}' as profile from range({k} * 10000, {next} * 10000) t(i)"""),
    "visits": (None, None, 4, "select i as id, h(1) % 1000 as page from range({k} * 250000, {next} * 250000) t(i)"),
    "settings": (None, None, 1, "select 'setting_' || i as name, 'value ' || h(1) % 100 as value from range(1000) t(i)"),
}
START = {"day": "TIMESTAMPTZ '2025-11-08 00:00:00+00' - to_days({back})", "month": "TIMESTAMPTZ '2023-12-01 00:00:00+00' + to_months({k})", None: ""}


def queries(suite, scale=1):
    """The suite's queries by number or name, for tables of this scale factor."""
    if suite == "events":
        return {p.stem: p.read_text().replace("big.d.", "") for p in sorted((HERE.parent / "events/queries").glob("*.sql"))}
    if suite == "clickbench":
        return {str(int(p.stem[1:])): p.read_text() for p in sorted((logic.source() / CLICKBENCH).glob("q*.sql"))}
    con = duckdb.connect()
    place.extensions(con, suite)
    return {str(n): q for n, q in tpch.queries(con, scale, suite).items()}


def connect(file=":memory:"):
    # Four threads on every machine: with one, dbgen gives rows in another order.
    con = duckdb.connect(file, config={"threads": 4})
    con.execute("set timezone = 'UTC'")
    return con


def copy(con, sql, folder, name, file=0, codec="snappy"):
    """Writes a data file. h(3) in the query stands for the third random number of row i."""
    sql = re.sub(r"\bh\((\d+)\)", r"(hash(i * 64 + \1) >> 1)::BIGINT", sql)
    os.makedirs(f"{folder}/{name}/data", exist_ok=True)
    con.execute(f"copy ({sql}) to '{folder}/{name}/data/{file}.parquet' (codec {codec})")


def make(suite, folder, scale=1, rows=None, codec="snappy"):
    """The suite's tables in this folder, which is empty. Those of tests/events have files of their own size."""
    # What dsdgen makes is larger than its Parquet files, so it stays on disk.
    scratch = f"{folder}.duckdb"
    con = connect(scratch if scale > 1 else ":memory:")
    con.execute("set memory_limit = '5GB'")
    by = {}
    if suite == "clickbench":
        text = (logic.source() / CLICKBENCH / "load.sql").read_text()
        columns = re.findall(r"^    (\w+) ([A-Za-z]+)", text.split(");")[0], re.M)
        values = [f"({DRAWN.get(n) or {'TEXT': repr(''), 'VARCHAR': repr('x'), 'CHAR': repr('T'), 'TIMESTAMP': repr('2013-07-15 00:00:00')}.get(t.upper(), 'i % 7')})::{t} as {n}" for n, t in columns]
        hits = HITS * scale
        for k, at in enumerate(range(0, hits, rows or hits)):
            copy(con, f"select {', '.join(values)} from range({at}, {min(hits, at + (rows or hits))}) t(i)".replace("{hits}", str(hits)), folder, "hits", k, codec)
    elif suite == "events":
        for name, (column, unit, files, sql) in EVENTS.items():
            by[name] = (column, unit)
            for k in range(files):
                copy(con, sql.format(k=k, next=k + 1, start=START[unit].format(back=files - 1 - k, k=k)), folder, name, k, codec)
    else:
        place.extensions(con, suite)
        con.execute(f"call {'dbgen' if suite == 'tpch' else 'dsdgen'}(sf = {scale})")
        for (name,) in con.execute("select table_name from duckdb_tables() order by 1").fetchall():
            n = con.execute(f"select count(*) from {name}").fetchone()[0]
            for k, at in enumerate(range(0, n, rows)) if rows else [(0, 0)]:
                copy(con, f"from {name}" + (f" where rowid between {at} and {at + rows - 1}" if rows else ""), folder, name, k, codec)
    con.close()
    pathlib.Path(scratch).unlink(missing_ok=True)
    register(folder, by)


def register(folder, by):
    from pyiceberg.catalog.sql import SqlCatalog
    from pyiceberg.transforms import DayTransform, MonthTransform
    import pyarrow.parquet as pq
    catalog = SqlCatalog("made", uri="sqlite:///:memory:", warehouse=f"file://{folder}")
    catalog.create_namespace("m")
    for folder_of_data in sorted(glob.glob(f"{folder}/*/data")):
        at = os.path.dirname(folder_of_data)
        name = os.path.basename(at)
        files = sorted(glob.glob(f"{folder_of_data}/*.parquet"), key=lambda f: int(pathlib.Path(f).stem))
        table = catalog.create_table(f"m.{name}", pq.read_schema(files[0]), location=f"file://{at}")
        column, unit = by.get(name, (None, None))
        if column:
            with table.update_spec() as spec:
                spec.add_field(column, DayTransform() if unit == "day" else MonthTransform(), unit)
        table.add_files([f"file://{f}" for f in files])
        shutil.copy(table.metadata_location.removeprefix("file://"), f"{at}/metadata/v1.metadata.json")
        pathlib.Path(f"{at}/metadata/version-hint.text").write_text("1")


def ensure(suites):
    """The folder with the tables of these suites, made unless it is there and this file is still the same."""
    root = pathlib.Path(place.TESTS) / "rewrites"
    stamp = pathlib.Path(__file__).read_text()
    with concurrent.futures.ProcessPoolExecutor() as pool:
        jobs = {}
        for s in suites:
            done = root / f"{s}.made"
            if done.exists() and done.read_text() == stamp:
                continue
            shutil.rmtree(root / s, ignore_errors=True)
            os.makedirs(root / s)
            jobs[s] = pool.submit(make, s, str(root / s))
        for s, job in jobs.items():
            job.result()
            (root / f"{s}.made").write_text(stamp)
    return root


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("suite", choices=SUITES)
    ap.add_argument("folder")
    ap.add_argument("--scale", type=int, default=1)
    ap.add_argument("--rows", type=int)
    ap.add_argument("--codec", default="snappy")
    a = ap.parse_args()
    folder = os.path.abspath(a.folder)
    os.makedirs(folder)
    make(a.suite, folder, a.scale, a.rows, a.codec)
    os.makedirs(f"{folder}.sql", exist_ok=True)
    for name, sql in queries(a.suite, a.scale).items():
        pathlib.Path(f"{folder}.sql/{name}.sql").write_text(sql)


if __name__ == "__main__":
    main()
