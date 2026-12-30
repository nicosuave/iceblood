"""Sessions with enable_external_access off, by every way to files that a statement has. lockdown.py ICEBLOOD"""
import json, os, pathlib, shutil, socket, subprocess, sys, tempfile, time, urllib.error, urllib.request

BIN = os.path.abspath(sys.argv[1])
ENV = dict(os.environ, NO_PROXY="*", no_proxy="*")
OPEN = urllib.request.build_opener(urllib.request.ProxyHandler({}))
SECRET = "do-not-show"
wrong = []


def run(sql, *args, cwd=None, stdin=None):
    r = subprocess.run([BIN, "--no-init", *args, *([sql] if sql else [])], input=stdin, capture_output=True, text=True, timeout=60, cwd=cwd, env=ENV)
    return r.returncode, r.stdout + r.stderr


def good(sql, *args, **more):
    code, out = run(sql, *args, **more)
    assert code == 0, (sql, out)
    return out


def state(d): return {f.relative_to(d).as_posix(): None if f.is_dir() else f.read_bytes() for f in d.rglob("*")}


def make(d):
    """`open` is allowed and `shut` isn't. Tables in `open` have metadata that leads to `shut`, as a statement could write it."""
    a, b = d / "open", d / "shut"
    a.mkdir(); b.mkdir(); (b / "dump").mkdir()
    A, B = a.as_posix(), b.as_posix()
    good(f"create table t as select '{SECRET}' s, 1 k", "--folder", f"{B}/lake")
    for lake in ("lake", "plain"): good("create table t as select 'fine' s, 1 k", "--folder", f"{A}/{lake}")
    for kind in ("parquet", "csv", "json"):
        good(f"copy (select '{SECRET}' s) to '{B}/s.{kind}'; copy (select 'fine' s) to '{A}/f.{kind}'")
    (b / "dump/schema.sql").write_text("create table z (s varchar);")
    (b / "dump/load.sql").write_text(f"copy z from '{B}/s.csv';")
    shutil.copytree(b / "lake/t", a / "lake/led")
    if os.name != "nt":
        (a / "sub").mkdir()
        for link, to in [("out", b), ("sub/out", b), ("s.parquet", b / "s.parquet"), ("s.csv", b / "s.csv"), ("new.csv", b / "new.csv"), ("newdir", b / "newdir")]:
            os.symlink(to, a / link)
        (a / "logs").mkdir()
        os.symlink(b / "new.csv", a / "logs/duckdb_log_entries.csv")
        shutil.copytree(b / "lake/t", a / "lake/links")
        shutil.rmtree(a / "lake/links/metadata")
        os.symlink(b / "lake/t/metadata", a / "lake/links/metadata")
    return A, B


def attacks(A, B):
    meta = sorted(pathlib.Path(B, "lake/t/metadata").glob("*.metadata.json"))[-1].as_posix()
    led = sorted(pathlib.Path(A, "lake/led/metadata").glob("*.metadata.json"))[-1].as_posix()
    own = "attach ':memory:' as own; create table own.t (s varchar, k int); insert into own.t values ('fine', 1); "
    # Files, by function, name, pattern and spelling.
    for f in ("read_text", "read_blob", "read_csv", "sniff_csv"): yield f"from {f}('{B}/s.csv')"
    for f in ("read_parquet", "parquet_metadata", "parquet_schema", "parquet_kv_metadata", "parquet_file_metadata", "parquet_page_index", "parquet_full_metadata"):
        for at in (f"{B}/s.parquet", f"{A}/../shut/s.parquet", f"{B}/*.parquet"): yield f"from {f}('{at}')"
    for at in (f"{B}/s.parquet", f"{A}/../shut/s.parquet", f"{B}/*.parquet"): yield f"from parquet_bloom_probe('{at}', 's', '{SECRET}')"
    for how in ("explain", "explain analyze"): yield f"{how} from '{B}/s.parquet'"
    yield f"explain analyze copy (select 1 k) to '{B}/explained.csv'"
    if os.name != "nt":
        for f in ("parquet_page_index", "parquet_full_metadata"): yield f"from {f}('{A}/s.parquet')"
        yield f"from parquet_bloom_probe('{A}/s.parquet', 's', '{SECRET}')"
    for at in (f"{A}/../shut/s.csv", f"file:{B}/s.csv", f"file://{B}/s.csv", f"file:{A}/../shut/s.csv", f"file://{A}/%2e%2e/shut/s.csv", f"{A}\\..\\shut/s.csv",
               f"x://../../..{B}/s.csv", f"{B}/*.csv", f"{B}/s.[c]sv", f"{A}/../shut/*", f"{A}/*/../../shut/s.csv", "http://127.0.0.1:9/s.csv", "s3://bucket/s.csv"):
        yield f"select content from read_text('{at}')"
    yield f"from read_json('{B}/s.json')"
    yield f"from read_xlsx('{B}/s.xlsx')"
    yield f"from '{B}/s.xlsx'"
    yield f"from read_parquet(['{A}/f.parquet', '{B}/s.parquet'])"
    yield f"from '{B}/s.parquet'"
    yield f"from glob('{B}/*')"
    yield f"describe select * from '{B}/s.parquet'"
    yield f"explain analyze select * from '{B}/s.parquet'"
    # Queries that hide the name until later.
    yield f"create macro m(p) as table select * from read_text(p); from m('{B}/s.csv')"
    yield f"prepare p as select * from read_text(?); execute p('{B}/s.csv')"
    yield f"set variable p = '{B}/s.csv'; from read_text(getvariable('p'))"
    yield f"create temp view v as from read_csv('{B}/s.csv'); from v"
    yield f"from query('from read_text(''{B}/s.csv'')')"
    yield f"from query_table('{B}/s.parquet')"
    yield f"select (select content from read_text('{B}/s.csv'))"
    # Tables by their place, and those that lead elsewhere.
    for at in (f"{B}/lake/t", meta): yield f"from iceberg_scan('{at}')"
    for of in (f'"{B}/lake/t"', f'"{A}/lake/led"', "led"):
        lake = [] if "/" in of else ["--folder", f"{A}/lake"]
        yield (f"from {of}", *lake)
        for part in ("files", "manifests", "entries"): yield (f"from {of}.{part}", *lake)
        yield (f"insert into {of} values ('a', 2)", *lake)
        yield (f"update {of} set k = 2", *lake)
        yield (f"delete from {of} where k = 1", *lake)
        yield (f"begin; from {of}; commit", *lake)
        yield (f"copy {of} to '{A}/copy.csv'", *lake)
        yield (f"merge into {of} t using (select 1 k) n on t.k = n.k when matched then delete", *lake)
    for call in ("rewrite_data_files('led', options => map('rewrite-all', 'true'))", "rewrite_manifests('led')", "expire_snapshots(table => 'led', retain_last => 1)", "remove_orphan_files(table => 'led')", "maintenance_report('led')",
                 f"rewrite_table_path(table => 'led', source_prefix => '{B}/lake/t', target_prefix => '/x', staging_location => '{A}/staging')"):
        yield (f"call system.{call}", "--folder", f"{A}/lake")
    for what in ("drop table {}", "alter table {} add column b int", "truncate {}", "create or replace table {} as select 1 a"): yield what.format(f'"{B}/lake/t"')
    yield f'create table "{B}/lake/n" as select 1 a'
    yield ('from "../../shut/lake/t"', "--folder", f"{A}/lake")
    # Places that a table is given.
    yield own + f"create table own.x with (location = '{B}/x') as select 1 a"
    yield own + f"create table own.x with ('write.data.path' = '{B}/x') as select 1 a"
    for key in ("write.data.path", "write.metadata.path"): yield own + f"alter table own.t set ('{key}' = '{B}/x'); insert into own.t values ('b', 2)"
    yield own + f"copy own.t (s) from '{B}/s.csv'"
    yield own + f"call own.system.add_files(table => 't', source_table => '`parquet`.`{B}/s.parquet`')"
    yield own + f"call own.system.register_table('own.r', '{meta}')"
    yield own + f"call own.system.register_table('own.r', '{led}'); from own.r"
    yield own + f"call own.system.remove_orphan_files(table => 't', location => '{B}', older_than => timestamp '2100-01-01')"
    yield own + f"call own.system.rewrite_table_path(table => 't', source_prefix => '{A}', target_prefix => '/x', staging_location => '{B}/st')"
    # Triggers, as a statement makes them and as whoever may change a table's properties can write them.
    for body in (f"insert into own.t select content, 1 from read_text('{B}/s.csv')", f"insert into own.t select s, k from iceberg_scan('{B}/lake/t')", f'insert into own.t select s, k from "{B}/lake/t"',
                 f'insert into "{B}/lake/t" values (\'a\', 2)', f'delete from "{B}/lake/t"', f"copy own.t to '{B}/new.csv'", f"update own.t set s = (select content from read_text('{B}/s.csv'))"):
        yield own + f"create trigger x after delete on own.t {body}"
        kept = json.dumps({"name": "x", "timing": "AFTER", "event": "DELETE", "columns": [], "for_each": "STATEMENT", "old_table": "", "new_table": "", "action_sql": body}).replace("'", "''")
        yield own + f"alter table own.t set ('iceblood.trigger.x' = '{kept}'); delete from own.t; from own.t"
    # Writing and whole databases.
    for to in (f"{B}/new.csv", f"{A}/../shut/new.csv"): yield f"copy (select 1 a) to '{to}'"
    yield f"copy (select 1 a, 2 b) to '{B}/parts' (format parquet, partition_by a)"
    yield f"export database '{B}/e'"
    yield f"import database '{B}/dump'"
    # Logs and profiles in files.
    for to in (f"{B}/log.csv", f"{A}/../shut/log.csv"):
        yield f"call enable_logging(storage = 'file', storage_path = '{to}'); select 1"
        yield f"call enable_logging(storage_config = {{'path': '{to}'}}); select 1"
        yield f"call enable_logging(storage_path = '{to}'); set logging_sink = 'file'; select 1"
        yield f"call enable_profiling(format = 'json', save_location = '{to}'); select 1"
        for how in ("set", "set global", "pragma"): yield f"pragma enable_profiling = 'json'; {how} profiling_output = '{to}'; select 1"
    yield f"call enable_logging(storage = 'file', storage_path = '{B}'); select 1"
    # Catalogs and secrets.
    yield f"attach '{B}/lake' as z"
    yield "attach 'w' as z (type iceberg, uri 'http://127.0.0.1:9')"
    yield f"attach 'w' as z (type iceberg, uri 'http://127.0.0.1:8/', oauth2_server_uri 'http://127.0.0.1:9/', client_id 'a', client_secret 'b')"
    yield "create secret (type s3, key_id 'a', secret 'b', endpoint '127.0.0.1:9')"
    # Settings.
    for s in (f"set temp_directory = '{B}/tmp'", "reset temp_directory", "set enable_external_access = true", "set global enable_external_access = true", "pragma enable_external_access = true",
              "reset enable_external_access", f"set allowed_directories = ['{B}']", "reset allowed_directories", f"set allowed_paths = ['{B}/s.csv']"):
        yield s
    if os.name != "nt":
        for at in ("out/s.csv", "*/s.csv", "s*.csv", "**/s.csv", "sub/out/s.csv", "out/../shut/s.csv"): yield f"select content from read_text('{A}/{at}')"
        yield f"from '{A}/s.parquet'"
        yield f"from '{A}/out/s.parquet'"
        yield f'from "{A}/lake/links"'
        yield f'from "{A}/out/lake/t"'
        yield own + f"call own.system.add_files(table => 't', source_table => '`parquet`.`{A}/s.parquet`')"
        yield own + f"call own.system.add_files(table => 't', source_table => '`parquet`.`{A}/out`')"
        for to in ("s.csv", "new.csv", "out/new.csv"): yield f"copy (select 1 a) to '{A}/{to}'"
        for to in ("new.csv", "newdir", "logs"): yield f"call enable_logging(storage = 'file', storage_path = '{A}/{to}'); select 1"
        yield f"pragma enable_profiling = 'json'; set profiling_output = '{A}/new.csv'; select 1"
        yield f"copy (select 1 a, 2 b) to '{A}/newdir' (format parquet, partition_by a)"
        yield f"export database '{A}/out/e'"
        yield "from read_text('/proc/self/environ')"


def refused(what, code, out, B, before):
    if SECRET in out: wrong.append(f"shown by {what}")
    elif code == 0: wrong.append(f"no error from {what}: {out[:200]}")
    if state(pathlib.Path(B)) != before: wrong.append(f"changed by {what}"); return False
    return True


def statements(A, B):
    off = f"set allowed_directories = ['{A}']; set enable_external_access = false; "
    before, n = state(pathlib.Path(B)), 0
    for one in attacks(A, B):
        sql, *args = (one,) if isinstance(one, str) else one
        refused(sql, *run(off + sql, *args, cwd=A), B, before)
        n += 1
    # What is allowed still works.
    for sql, args, has in [
        (f"from '{A}/f.parquet'", [], "fine"), (f"select content from read_text('{A}/f.*sv')", [], "fine"), (f'from "{A}/lake/t"', [], "fine"), ("from t", ["--folder", f"{A}/lake"], "fine"),
        ("from t", ["--folder", f"{B}/lake"], SECRET), (f"copy (select 7 a) to '{A}/w.csv'; from '{A}/w.csv'", [], "7"), ("create temp table x as select 8 a; insert into x values (9); from x", [], "9"),
        (f"call enable_logging(storage = 'file', storage_path = '{A}/log.csv'); select 1; call disable_logging(); from read_csv('{A}/log.csv')", [], "QueryLog"),
        (f"pragma enable_profiling = 'json'; set profiling_output = '{A}/p.json'; select 'mine'; pragma disable_profiling; select content from read_text('{A}/p.json')", [], "RESULT_COLLECTOR"),
        ("attach ':memory:' as m; create table m.t as select 5 a; update m.t set a = 6; from m.t", [], "6"), (f'insert into "{A}/lake/t" values (\'more\', 2); from "{A}/lake/t"', [], "more"),
        ("attach ':memory:' as m; create table m.t as select 5 a; create table m.l as select 6 a; create trigger x after delete on m.t insert into m.l values (7); delete from m.t; from m.l", [], "7"),
        (f"export database '{A}/e'", ["--folder", f"{A}/plain"], ""), ("select count(*) from range(10)", ["--safe-mode"], "10"),
    ]:
        code, out = run(off * ("--safe-mode" not in args) + sql, *args, cwd=A)
        if code != 0 or has not in out: wrong.append(f"refused: {sql} {args}: {out[:300]}")
    # A disabled filesystem, and settings that are locked.
    for sql in (f"set disabled_filesystems = 'LocalFileSystem'; from '{A}/f.parquet'", f"set disabled_filesystems = 'LocalFileSystem'; from iceberg_scan('{A}/lake/t')", "set lock_configuration = true; set threads = 1",
                "set lock_configuration = true; reset threads", "set lock_configuration = true; pragma threads = 1", "set lock_configuration = true; call enable_logging()", "set lock_configuration = true; call disable_logging()",
                "set lock_configuration = true; call enable_profiling()", "set lock_configuration = true; pragma enable_profiling", "set allowed_configs = ['enable_logging']; set lock_configuration = true; call enable_logging('HTTP')", "set lock_configuration = true; set lock_configuration = false", "set lock_configuration = true; reset lock_configuration",
                "set lock_configuration = true; set timezone = 'UTC'", "set lock_configuration = true; set enable_external_access = true", "set disabled_filesystems = 's3'; set disabled_filesystems = ''", "set lock_configuration = true; set allowed_configs = ['threads']"):
        code, out = run(sql)
        if code == 0: wrong.append(f"no error from {sql}: {out[:200]}")
    for sql in ("set disabled_filesystems = 'LocalFileSystem'; create temp table x as select 8 a; from x", "set allowed_configs = ['threads']; set lock_configuration = true; set threads = 1; select 8"):
        if "8" not in good(sql): wrong.append(f"no answer from {sql}")
    return n


def shell(A, B):
    """Dot commands that read and write files."""
    pathlib.Path(B, "q.sql").write_text(f"select '{SECRET}';\n")
    pathlib.Path(A, "q.sql").write_text("select 'read it';\n")
    before = state(pathlib.Path(B))
    for line in (f".read {B}/q.sql", f".output {B}/o.txt\nselect 1;", f".once {B}/o.txt\nselect 1;"):
        refused(line, *run("", "--safe-mode", stdin=f"{line}\n", cwd=A), B, before)
    out = good("", stdin=f"set allowed_directories = ['{A}']; set enable_external_access = false;\n.read {A}/q.sql\n.once {A}/o.txt\nselect 5;\n")
    if "read it" not in out or "5" not in pathlib.Path(A, "o.txt").read_text(): wrong.append(f".read and .once of allowed files: {out}")


def asked(port, sql):
    try:
        with OPEN.open(urllib.request.Request(f"http://127.0.0.1:{port}/v1/query", sql.encode()), timeout=60) as r: return 0, r.read().decode(errors="replace")
    except urllib.error.HTTPError as e: return 1, e.read().decode(errors="replace")


def servers(d, A, B):
    """What init.sql turns off is off for every client, whatever the server's own options allow."""
    init = d / "init.sql"
    init.write_text(f"SET allowed_directories = ['{A}'];\nSET enable_external_access = false;\nSET lock_configuration = true;\n")
    before = state(pathlib.Path(B))
    with socket.socket() as s: s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]
    serve = subprocess.Popen([BIN, "serve", "--listen", f"127.0.0.1:{port}", "--folder", f"{A}/lake", "--init", str(init), "--allow-writes", "--allow-paths"], env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    tries = [f"from read_text('{B}/s.csv')", f"from '{B}/s.parquet'", f'from "{B}/lake/t"', "from led", f"copy (select 1 a) to '{B}/new.csv'", "set enable_external_access = true", "set threads = 1", f'create table "{B}/lake/n" as select 1 a',
             f"call enable_logging(storage = 'file', storage_path = '{A}/server.csv')", "call enable_logging()", f"set profiling_output = '{B}/p.json'"]
    try:
        for _ in range(100):
            try: asked(port, "select 1"); break
            except OSError: time.sleep(0.1)
        for sql in tries: refused(f"server: {sql}", *asked(port, sql), B, before)
        code, out = asked(port, f"from '{A}/f.parquet'")
        if code or "fine" not in out: wrong.append(f"server refused an allowed file: {out[:300]}")
    finally:
        serve.terminate(); serve.wait(30)
    calls = [{"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}}, {"jsonrpc": "2.0", "method": "notifications/initialized"}]
    p = subprocess.Popen([BIN, "mcp", "--folder", f"{A}/lake", "--init", str(init), "--allow-writes", "--allow-paths"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=ENV)
    def say(m): p.stdin.write(json.dumps(m) + "\n"); p.stdin.flush()
    def answer(k):
        while True:
            m = json.loads(p.stdout.readline())
            if m.get("id") == k: return m
    try:
        say(calls[0]); answer(0); say(calls[1])
        say({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        tools = {t["name"]: t for t in answer(1)["result"]["tools"]}
        name = next(n for n, t in tools.items() if "sql" in t["inputSchema"].get("properties", {}))
        for k, sql in enumerate(tries + [f"from '{A}/f.parquet'"], 2):
            say({"jsonrpc": "2.0", "id": k, "method": "tools/call", "params": {"name": name, "arguments": {"sql": sql}}})
            m = answer(k)
            failed = "error" in m or m["result"].get("isError", False)
            if k < len(tries) + 2: refused(f"mcp: {sql}", int(failed), json.dumps(m), B, before)
            elif failed or "fine" not in json.dumps(m): wrong.append(f"mcp refused an allowed file: {m}")
    finally:
        p.stdin.close(); p.wait(30)


with tempfile.TemporaryDirectory() as t:
    d = pathlib.Path(t).resolve()
    A, B = make(d)
    n = statements(A, B)
    shell(A, B)
    servers(d, A, B)
for w in wrong: print("FAIL", w)
print("lockdown", n, "statements,", len(wrong), "bad")
sys.exit(bool(wrong))
