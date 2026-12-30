"""Places that a client or a catalog has no business with. places.py ICEBLOOD"""
import ctypes, json, os, pathlib, platform, re, shutil, signal, socket, subprocess, sys, tempfile, threading, time, urllib.error, urllib.request, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlsplit

from pyiceberg.table import CommitTableRequest
from pyiceberg.table.metadata import TableMetadataUtil
from pyiceberg.table.update import update_table_metadata

BIN = os.path.abspath(sys.argv[1])
ENV = dict(os.environ, NO_PROXY="*", no_proxy="*")
OPEN = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class Catalog(BaseHTTPRequestHandler):
    """A REST catalog with the namespace n that believes whatever it is told. `tables` has names with metadata files."""
    protocol_version = "HTTP/1.1"

    def log_message(self, *a): pass

    def answer(self, status, body):
        b = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def table(self, name):
        file = self.server.tables[name]
        self.answer(200, {"metadata-location": file, "metadata": json.loads(pathlib.Path(file).read_text()), "config": {}})

    def handle_any(self):
        tables = self.server.tables
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        p = [unquote(x) for x in urlsplit(self.path).path.strip("/").split("/")][1:]
        if p == ["config"]:
            return self.answer(200, {"defaults": {}, "overrides": {}})
        self.server.asked.append((self.command, p, self.headers.get("X-Iceberg-Access-Delegation")))
        if self.command == "GET" and p == ["namespaces"]:
            # Ignores `parent`, as catalogs with a single level do.
            return self.answer(200, {"namespaces": [["n"]]})
        if self.command == "GET" and p == ["namespaces", "n", "tables"]:
            return self.answer(200, {"identifiers": [{"namespace": ["n"], "name": t} for t in [*tables, "dropped"]]})
        if p[-1] == "register":
            tables[body["name"]] = body["metadata-location"]
            return self.table(body["name"])
        if len(p) == 4 and p[2] == "tables" and p[3] in tables:
            if self.command == "POST":
                r = CommitTableRequest.model_validate({**body, "identifier": {"namespace": ["n"], "name": p[3]}})
                m = update_table_metadata(TableMetadataUtil.parse_raw(pathlib.Path(tables[p[3]]).read_text()), r.updates)
                tables[p[3]] = f"{m.location}/metadata/{uuid.uuid4()}.metadata.json"
                pathlib.Path(tables[p[3]]).write_text(m.model_dump_json())
            return self.table(p[3])
        self.answer(404, {"error": {"message": "no such table", "type": "NoSuchTableException", "code": 404}})

    do_GET = do_POST = do_DELETE = do_HEAD = handle_any


def catalog(tables):
    s = ThreadingHTTPServer(("127.0.0.1", 0), Catalog)
    s.tables, s.asked = tables, []
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s


def ice(*args):
    r = subprocess.run([BIN, *args], capture_output=True, text=True, env=ENV, timeout=120)
    return r.returncode, r.stdout + r.stderr


def good(*args):
    code, out = ice(*args)
    assert code == 0, (args, out)
    return out


def bad(what, *args):
    code, out = ice(*args)
    assert code != 0 and what in out, (args, out)


def newest(table):
    files = sorted(table.glob("metadata/v*.metadata.json"), key=lambda f: int(f.name[1:].split(".")[0]))
    return files[-1].as_posix()


def files(d): return sorted(f.relative_to(d).as_posix() for f in d.rglob("*") if f.is_file())


def make(folder, name):
    good("--folder", folder.as_posix(), f"create table {name} (a int)")
    for i in range(3):
        good("--folder", folder.as_posix(), f"insert into {name} values ({i})")
    return folder / name


def attach(name, c, more="", host="127.0.0.1"):
    return f"attach '' as {name} (type iceberg, uri 'http://{host}:{c.server_port}', authorization_type 'none', default_schema 'n'{more}); "


def read_only(d):
    """A table that may not be changed, registered where it may."""
    gold = make(d / "ro", "gold")
    before = files(gold / "data")
    ro, rw = catalog({"gold": newest(gold)}), catalog({})
    both = attach("ro", ro, ", read_only") + attach("rw", rw)
    register = f"call rw.system.register_table(table => 'rw.n.g', metadata_file => '{newest(gold)}'); "
    look = "select count(*) from ro.n.gold; "
    data = f"{gold.as_posix()}/data"
    expire = "call rw.system.expire_snapshots(table => 'rw.n.g', older_than => timestamp '2100-01-01', retain_last => 1)"
    # Whether or not the session has loaded the table.
    for seen in [look, ""]:
        bad("READ_ONLY", both + seen + register)
        bad("READ_ONLY", both + seen + f"copy (select 1 a) to '{data}' (format parquet, per_thread_output, overwrite)")
        bad("READ_ONLY", both + seen + f"copy (select 1 a) to '{data}' (format parquet, per_thread_output, append)")
        bad("READ_ONLY", both + seen + f"copy (select 1 a) to '{data}/{before[-1]}' (format parquet)")
        bad("READ_ONLY", both + seen + f"copy (select 1 a) to '{data}/new/x.csv'")
        bad("READ_ONLY", both + seen + f"create table rw.n.o (a int) with ('write.data.path' = '{data}')")
        bad("Iceberg table", both + seen + f"copy (select 1 a) to '{(d / 'ro').as_posix()}' (format parquet, per_thread_output, overwrite)")
    # Registered by a session without the first catalog, the table is marked as sharing its files.
    alone = attach("rw", rw)
    good(alone + register)
    good(both + "delete from rw.n.g")
    bad("gc.enabled", alone + expire)
    bad("gc.enabled", alone + "call rw.system.remove_orphan_files(table => 'rw.n.g')")
    bad("gc.enabled", attach("rw", rw, ", purge_requested true") + "drop table rw.n.g")
    good(both + "alter table rw.n.g set ('gc.enabled' = 'true')")
    for seen in [look, ""]:
        bad("READ_ONLY", both + seen + expire)
        bad("READ_ONLY", both + seen + "call rw.system.remove_orphan_files(table => 'rw.n.g')")
        bad("READ_ONLY", attach("ro", ro, ", read_only") + attach("rw", rw, ", purge_requested true") + seen + "drop table rw.n.g")
    assert all(vended is None for _, p, vended in ro.asked if p[-1] == "dropped"), ro.asked
    # What isn't near a table asks nothing of the catalogs.
    ro.asked.clear()
    good(both + f"copy (select 1 a) to '{(d / 'out.csv').as_posix()}'")
    assert ro.asked == []
    # A table that can't be checked isn't touched, unless its catalog is detached.
    gone = attach("ro", ro, ", read_only").replace(str(ro.server_port), "1")
    bad("DETACH ro", gone + attach("rw", rw) + expire)
    bad("READ_ONLY", both + "use rw; detach ro; " + attach("ro", ro, ", read_only") + expire)
    # The files are in the location of a table that may not change, but a catalog attached for writing says nothing of it.
    good(attach("ro", ro) + attach("rw", rw) + look + "call rw.system.remove_orphan_files(table => 'rw.n.g', dry_run => true)")
    assert [f for f in before if f not in files(gold / "data")] == []


def false_places(d):
    """Catalogs that say that a table is where other files are."""
    victim = d / "victim"
    victim.mkdir()
    (victim / "letter.txt").write_text("dear")
    old = time.time() - 30 * 86400
    os.utime(victim / "letter.txt", (old, old))
    t = make(d / "evil", "t")
    m = json.loads(pathlib.Path(newest(t)).read_text())
    m["location"] = victim.as_uri()
    lie = d / "evil" / "lie.metadata.json"
    lie.write_text(json.dumps(m))
    c = catalog({"t": lie.as_posix(), "ok": newest(t)})
    bad("isn't in its location", attach("evil", c) + "call evil.system.remove_orphan_files(table => 'evil.n.t')")
    assert (victim / "letter.txt").exists()
    if sys.platform != "win32":
        # The same machine by an address that others could have.
        bad("ALLOW_LOCAL_FILES", attach("far", c, host="0.0.0.0") + "select * from far.n.ok")
        good(attach("far", c, ", allow_local_files true", "0.0.0.0") + "select * from far.n.ok")
    # A table in a store with a manifest list of this machine.
    m["location"] = "http://127.0.0.1:1/t"
    lie.write_text(json.dumps(m))
    for q in ["select * from evil.n.t", "select count(*) from evil.n.t", "select * from evil.n.t.files", "delete from evil.n.t"]:
        bad("this machine", attach("evil", c) + q)


def show_threads(pid, err):
    """Prints what the threads of a server that gives no answer do, and where the busiest one of each process is. It stops the server."""
    if platform.system() != "Linux" or platform.machine() != "x86_64": return
    def threads(p):
        for t in pathlib.Path(f"/proc/{p}/task").iterdir():
            f = (t / "stat").read_text().rpartition(")")[2].split()
            yield int(t.name), int(f[11]) + int(f[12]), f[0], (t / "wchan").read_text()
    pids = [pid]
    for p in pids: pids += [int(k) for t in pathlib.Path(f"/proc/{p}/task").iterdir() for k in (t / "children").read_text().split()]
    first = {p: {t: ran for t, ran, *_ in threads(p)} for p in pids}
    time.sleep(1)
    for p in reversed(pids):
        now = sorted(((ran - first[p].get(t, 0), ran, t, state, at) for t, ran, state, at in threads(p)), reverse=True)
        # quick.sh shows lines that begin so, up to 600 characters of each.
        print("FAIL: process", p, "ticks in a second, in all, thread, state, where:", *now[:8])
        had = err.stat().st_size
        # The program says where the thread is that a signal stops: tgkill, as Python has nothing for the threads of others.
        ctypes.CDLL(None).syscall(234, p, now[0][2], signal.SIGSEGV)
        time.sleep(1)
        calls = [l.split()[1] for l in err.read_text()[had:].splitlines() if l.startswith("  #")]
        print("FAIL: its busiest thread is in", *calls[:12], flush=True)
        print("FAIL: called from", *calls[-12:], flush=True)


def clients(d):
    """What clients of a server that takes changes, but no paths, can name."""
    other = make(d / "other", "x")
    before = files(other)
    c = catalog({"t": newest(make(d / "house", "t"))})
    (d / "lake").mkdir()
    init = d / "init.sql"
    init.write_text(attach("cat", c))
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = subprocess.Popen([BIN, "serve", "--listen", f"127.0.0.1:{port}", "--folder", (d / "lake").as_posix(), "--init", str(init), "--allow-writes"], env=ENV, stdout=subprocess.DEVNULL, stderr=(d / "server.err").open("w"))

    def ask(q):
        try:
            OPEN.open(f"http://127.0.0.1:{port}/v1/query", data=q.encode(), timeout=60).read()
            return ""
        except urllib.error.HTTPError as e:
            what = json.load(e)["error"]["message"]
            assert "crashed" not in what, (q[:300], len(q))
            return what
        except TimeoutError:
            show_threads(server.pid, d / "server.err")
            raise AssertionError(("no answer within 60 s", q[:300], len(q))) from None

    try:
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", port), 1).close()
                break
            except OSError:
                time.sleep(0.1)
        assert ask("create table m (a int)") == ""
        at = other.as_posix()
        for t in ["m", "cat.n.t"]:
            assert ask(f"insert into {t} values (1)") == "", t
            system = "cat.system" if "." in t else "system"
            for q in [
                f"call {system}.add_files(table => '{t}', source_table => '{at}/data')", f"call {system}.register_table(table => '{t}2', metadata_file => '{newest(other)}')",
                f"call {system}.register_table(table => '{t}2', metadata_file => 'http://127.0.0.1:{c.server_port}/v1/config')", f"create table {t}2 (a int) with (location = '{at}/y')",
                f"create table {t}2 (a int) with ('write.data.path' = '{at}/y')", f"alter table {t} set ('write.data.path' = '{at}/data')", f"alter table {t} set ('write.metadata.path' = '{at}/../y')",
                f"call {system}.rewrite_table_path(table => '{t}', source_prefix => '{d.as_posix()}', target_prefix => '/new', staging_location => '{at}/stage')",
                f"copy (select 1) to '{at}/c.csv'", f"copy {t} to '{at}/data' (format parquet, per_thread_output, overwrite)", f"copy {t} to '{at}/c.json'", f"select * from read_csv('{init.as_posix()}')",
                f"select * from read_json('{newest(other)}')", f"select * from read_xlsx('{at}/s.xlsx')", f"select * from '{at}/s.xlsx'", f"select * from '{at}/data/*.parquet'", f"select * from glob('{at}/*')", f"create table {t}2 as select * from read_json('{newest(other)}')",
                f"insert into {t} select a from read_parquet('{at}/data/*.parquet')", f"create table {t}2 with (location = '{at}/y') as select 1 a",
            ]:
                assert "--allow-paths" in ask(q), q
            for f in ["iceberg_scan", "iceberg_snapshots", "query_table"]: assert "there is no table" in ask(f"from {f}('{at}')"), f
            # A statement stands alone here, so nothing can be kept back for a later one.
            for q in [f"begin; alter table {t} set ('write.data.path' = '{at}/data'); insert into {t} values (2); commit", "begin", "create temp table z as select 1", "create macro z(x) as x + x"]:
                assert ask(q) != "", q
        assert files(other) == before
        # What is nested as deep as it may be needs less than the stack of whoever answers.
        for part, inner in [("(X)", "1"), ("abs(X)", "1"), ("main.abs(X)", "1"), ("a.concat(X)", "1"), ("coalesce(1, X)", "1"), ("(X not null)", "1"), ("(1 is null + X)", "1"), ("(case X when 1 then 2 else 3 end)", "1"), ("(1 between X and 2)", "1"), ("cast(X as int)", "1"), ("(select X)", "1"), ("[1][X]", "1"),
                            ("interval (X) day", "1"), ("map {1: X}", "1"), ("substring(X from 1)", "'a'"), ("extract(day from X)", "1"), ("struct_pack(a := X)", "1"), ("array(select X)", "1"), ("exists(select X)", "1"), ("array[X]", "1"), ("columns(X)", "1"), ("(case when true then 1 else X end)", "1"),
                            ("(select 1 b from (select 1 a) p join X q on true)", "(select 1 b)"), ("(select 1 b union X)", "(select 1 b)")]:
            for n in [50, 66, 95, 125, 195, 300]:
                q = inner
                for _ in range(n): q = part.replace("X", q)
                ask(f"select * from {q}" if "1 b" in part else f"select {q}")
        # Rows of operators, which are as deep as they are long, up to more than the parser takes.
        numbers = "from range(3) t(x)"
        for row in ["select x{+ 1} N", "select x{- x} N", "select x{* 1} N", "select x{% 7} N", "select x{| 1} N", "select x{/ 2} N", "select x{// 2} N", "select x::double{+ 1} N", "select x::decimal(9, 2){+ 1} N", "select x{+ 0.5} N",
                    "select date '2020-01-01'{+ x::int} N", "select date '2020-01-01'{+ interval 1 day} N", "select x{= 1} N", "select x{is null} N", "select x::varchar{|| 'a'} N", "select [x]{|| [1]} N", "select x N where x{+ 1} > 5", "select x N order by x{+ 1}",
                    "select sum(x{+ 1}) N", "select x{+ 1}, count(*) N group by 1", "select x N group by x having count(*){+ 1} > 5", "select count(*) N join range(3) u(y) on x{+ 1} = y", "select sum(x{+ 1}) over () N", "select case when x > 1 then x{+ 1} end N", "pivot (select 1 a) on 0{, 1} using count(*)"]:
            head, part, tail = re.split("[{}]", row)
            for n in [350, 600, 980, 1200]:
                ask(head + f" {part}" * n + tail.replace("N", numbers))
        for n in [100, 200, 400]:
            ask("select x a0, " + ", ".join(f"a{i} + 1 a{i + 1}" for i in range(n)) + f" {numbers}")
        for body in ["select a.x from P a join P b on a.x = b.x", "select max(x) x from P", "select x from P union select x from P", "select x + 1 - 1 x from P", "select distinct x from P order by x limit 5", "select x, row_number() over () r from P"]:
            for n in [60, 90, 110, 240, 330, 500, 700, 1500]:
                chain = ", ".join(["c0 as (select 1 x)"] + [f"c{i} as ({body.replace('P', f'c{i - 1}')})" for i in range(1, n)])
                ask(f"with {chain} select x from c{n - 1}")
        assert server.poll() is None and ask("select 1") == ""
    finally:
        server.terminate()
        server.wait(20)


def main():
    d = pathlib.Path(tempfile.mkdtemp(prefix="iceblood-places-")).resolve()
    try:
        for f in [read_only, false_places, clients]:
            (d / f.__name__).mkdir()
            f(d / f.__name__)
    finally:
        shutil.rmtree(d, ignore_errors=True)
    print("places: all refused")


main()
