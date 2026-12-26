"""DuckDB's logging and profiling settings: the same statements in iceblood and DuckDB, and what their logs and profiles have. logs.py ICEBLOOD"""
import json, os, pathlib, subprocess, sys, tempfile
import duckdb

BIN = os.path.abspath(sys.argv[1])
# DuckDB sorts the types, and has no format rather than an empty one while profiling is off.
SETTINGS = ("select current_setting('enable_logging')::boolean, " + ", ".join(f"current_setting('logging_{s}')" for s in ("level", "mode", "sink"))
            + ", " + ", ".join(f"list_sort(string_split(current_setting('{s}'), ','))::varchar" for s in ("enabled_log_types", "disabled_log_types")))
PROFILING = "select coalesce(current_setting('enable_profiling')::varchar, ''), current_setting('profiling_coverage')::varchar"
CASES = [
    *[[f"describe select * from {of}"] for of in ("duckdb_logs", "duckdb_logs()", "duckdb_log_contexts()", "duckdb_logs_parsed('FileSystem')", "duckdb_logs_parsed('QueryLog')")],
    [SETTINGS], [PROFILING],
    *[[f"call enable_logging({a})", SETTINGS] for a in ("", "'FileSystem'", "'HTTP'", "['QueryLog', 'FileSystem']", "level = 'debug'", "'QueryLog', level = 'warning'", "'QueryLog', storage = 'memory'")],
    ["call enable_logging()", "call disable_logging()", SETTINGS],
    ["set logging_level = 'TRACE'", "set logging_mode = 'ENABLE_SELECTED'", "set enabled_log_types = 'QueryLog,HTTP'", SETTINGS],
    ["set logging_mode = 'DISABLE_SELECTED'", "set disabled_log_types = 'QueryLog'", "set enable_logging = true", "select 1", SETTINGS, "select count(*) from duckdb_logs"],
    ["call enable_logging()", "select 42", "select 'it''s'", "call disable_logging()", "select 43", "select type, log_level, message from duckdb_logs order by timestamp"],
    ["call enable_logging()", "begin", "select 1", "commit", "call disable_logging()", "select scope, thread_id, message from duckdb_logs order by timestamp"],
    ["call enable_logging()", "select 1", "call truncate_duckdb_logs()", "call disable_logging()", "call truncate_duckdb_logs()", "select count(*) from duckdb_logs"],
    ["call enable_logging('QueryLog')", "select 5", "call disable_logging()", "select message from duckdb_logs_parsed('QueryLog') order by timestamp"],
    ["call enable_logging('FileSystem')", "select count(*) from '{dir}/t.parquet'", "call disable_logging()", "select distinct fs, path, op from duckdb_logs_parsed('FileSystem') where op = 'READ'"],
    *[[s] for s in ("call enable_logging('nope')", "call enable_logging(storage = 'nope')", "call enable_logging(level = 'nope')", "from duckdb_logs_parsed('nope')", "set logging_level = 'nope'", "call disable_logging(1)")],
    *[[s, PROFILING] for s in ("pragma enable_profiling", "pragma enable_profiling = 'json'", "call enable_profiling()", "call enable_profiling(format = 'json')", "call enable_profiling(format = 'json', coverage = 'all')",
                               "set enable_profiling = 'no_output'", "set enable_profiling = 'graphviz'", "set enable_profiling = 'nope'", "set profiling_coverage = 'ALL'")],
]
NULL = "<none>"


def ours(statements, d):
    code = subprocess.run([BIN, "--no-init", "--folder", d, "--mode", "jsonlines", "; ".join(statements)], capture_output=True, text=True, timeout=60)
    return None if code.returncode else [list(json.loads(l).values()) for l in code.stdout.splitlines()]


def theirs(statements):
    con = duckdb.connect()
    try:
        for s in statements: out = con.execute(s)
        return [list(r) for r in out.fetchall()]
    except duckdb.Error: return None


def shown(rows, n):
    """The last statement's rows: ours has those of all."""
    return rows if rows is None else [[NULL if v is None else str(v).lower() for v in r] for r in rows[len(rows) - n:]]


def profile(run, d, name):
    out = f"{d}/{name}.json"
    run([f"pragma enable_profiling = 'json'", f"set profiling_output = '{out}'", f"select k % 3 g, sum(k) from '{d}/t.parquet' where k > 10 group by g order by g"])
    return json.loads(pathlib.Path(out).read_text())


bad = 0
with tempfile.TemporaryDirectory() as d:
    d = pathlib.Path(d).as_posix()
    duckdb.sql(f"copy (select range k from range(100)) to '{d}/t.parquet'")
    for case in CASES:
        case = [s.replace("{dir}", d) for s in case]
        b = theirs(case)
        a = shown(ours(case, d), len(b or []))
        if case[0].startswith("describe"): a, b = a and [r[:2] for r in a], b and [r[:2] for r in b]
        if a != shown(b, len(b or [])):
            bad += 1
            print("DIFFERS", case, "\n  iceblood", a, "\n  DuckDB  ", shown(b, len(b or [])))
    a, b = profile(lambda s: ours(s, d), d, "a"), profile(theirs, d, "b")
    if list(a) != list(b): bad += 1; print("DIFFERS groups", list(a), list(b))
    # Every metric of ours is one of DuckDB's. The phases are our own.
    for group in ("io", "query", "system"):
        if set(a[group]) - set(b[group]): bad += 1; print("DIFFERS", group, sorted(set(a[group]) - set(b[group])))
    def fields(nodes): return {k for n in nodes for k in n} | {k for n in nodes for k in fields(n.get("children", []))}
    if fields(a["operator"]) - fields(b["operator"]): bad += 1; print("DIFFERS operator", fields(a["operator"]) - fields(b["operator"]))
print(len(CASES) + 1, "cases,", bad, "differ from DuckDB", duckdb.__version__)
sys.exit(bool(bad))
