"""The interactive shell on a pseudo-terminal, and scripts from a pipe.

    python tests/shell/check.py ICEBLOOD [CHECK...]
"""
import json, os, re, subprocess, sys, tempfile, time

from terminal import Terminal

BIN = os.path.abspath(sys.argv[1])
CHECKS = []


def check(f):
    CHECKS.append(f)
    return f


def pipe(text, *args, cwd=None):
    r = subprocess.run([BIN, *args], input=text, capture_output=True, text=True, cwd=cwd, env={**os.environ, "HOME": "/nonexistent"}, timeout=60)
    return r.returncode, r.stdout, r.stderr


def same(got, want):
    assert got == want, f"\n--- got\n{got}\n--- want\n{want}"


def holds(got, *parts):
    for p in parts:
        assert p in got, f"no {p!r} in\n{got}"


@check
def results():
    t = Terminal(BIN)
    t.prompt()
    holds(t.text(), 'Enter ".help"', "iceblood>")
    holds(t.run("select 1 as a, null as b;"), "│ int32 │", "NULL", "Run Time: ")
    holds(t.run("select 1;; select 2 as two;"), "│  two  │")
    holds(t.run("select\r  nope\rfrom range(3);"), "there is no column nope", "LINE 2:   nope\n          ^")
    holds(t.run(".maxrows 4"), "")
    holds(t.run("from range(100);"), "100 rows (4 shown)")
    for mode, want in [("csv", "a,b\n1,x\n"), ("json", '[{"a":1,"b":"x"}]\n'), ("line", "a = 1\nb = x\n"), ("list", "a|b\n1|x\n")]:
        t.run(".mode " + mode)
        assert t.run("select 1 as a, 'x' as b;").startswith(want), t.text()
    holds(t.run(".nope"), "there is no command .nope")
    t.send("\x04")
    same(t.end(), 0)


@check
def colors():
    t = Terminal(BIN, env={"NO_COLOR": ""})
    t.prompt()
    holds(t.run("select null as b;"), "\x1b[90mNULL\x1b[0m")
    d = tempfile.mkdtemp()
    t.run(f".once {d}/plain")
    t.run("select null as b;")
    assert "\x1b" not in open(d + "/plain").read()


@check
def session_state():
    t = Terminal(BIN, cols=100)
    t.prompt()
    t.run(".timer off")
    same(t.run("create temp table t as select 42 as n;").count("Error"), 0)
    t.run("set variable v = 7;")
    holds(t.run("select n + getvariable('v') as sum from t;"), "49")
    t.run("begin;")
    holds(t.text(), "iceblood*>")
    t.run("rollback;")
    assert t.lines()[t.screen.cursor.y] == "iceblood>"
    t.send("quit\r")
    same(t.end(), 0)


@check
def editing():
    t = Terminal(BIN, cols=40, rows=8)
    t.prompt()
    text = "select '" + "漢é" * 30 + "' as wide, 1"
    t.send(text)
    lines = t.lines()
    assert "".join(lines[t.screen.cursor.y - 3:t.screen.cursor.y + 1]).replace(" ", "").endswith("漢é' as wide, 1".replace(" ", "")), t.text()
    t.send("\x01X\x1b[3~\x15")  # Home, a letter, Delete, and kill to the line's start.
    t.send("\x05\x15\x0b")
    same(t.lines()[t.screen.cursor.y], "iceblood>")
    t.send("\x1b[200~select 1 as a,\n\t2 as b;\x1b[201~")
    holds(t.text(), "iceblood> select 1 as a,\n     ...>     2 as b;")
    t.run("")
    # Taller than the terminal.
    t.send("\r".join(["select"] + [f"  {i}," for i in range(20)] + ["  20"]))
    holds(t.text(), "20", "14,")
    t.send("\x1b[A" * 21)
    holds(t.text(), "iceblood> select", "  0,")
    t.send("\x1b[B" * 21 + "\x05")
    t.run(" as last;")
    holds(t.text(), "21 columns")
    t.send("select 'dropped\x03")
    same(t.lines()[t.screen.cursor.y], "iceblood>")


@check
def completion():
    d = tempfile.mkdtemp()
    open(d + "/points.csv", "w").write("x_one,y\n1,2\n")
    t = Terminal(BIN, "--folder", d + "/lake", cols=60, cwd=d)
    t.prompt()
    t.run(".timer off")
    os.makedirs(d + "/lake", exist_ok=True)
    t.run("create table orders as select 1 as order_id, 2 as region, 3 as \"Total Sum\";")
    t.run("create table order_items as select 1 as item_id;")
    t.run("create temp table orphans as select 1 as z;")

    def tab(text, want):
        t.send(text + "\t")
        line = t.lines()[t.screen.cursor.y][: t.screen.cursor.x]
        same(line.replace("*", ""), "iceblood> " + want)
        t.send("\x05\x15")

    tab("sel", "select")
    tab("CREA", "CREATE")
    tab("select 1 betw", "select 1 between")
    tab("select approx_q", "select approx_quantile(")
    tab("from or", "from or")
    holds(t.text(), "order_items  orders       orphans\niceblood>")
    tab("from orde", "from order")
    tab("from order_", "from order_items")
    tab("from read_pa", "from read_parquet(")
    tab("from orders o where o.r", "from orders o where o.region")
    tab("from orders where tot", 'from orders where "Total Sum"')
    tab("from 'po", "from 'points.csv")
    tab("from 'points.csv' select x_", "from 'points.csv' select x_one")
    tab("with near as (select 1) from ne", "with near as (select 1) from near")
    for text, want in [("with a as (select region as area from orders), b as (select area as zone_no from a) select zone_| from b", "zone_no"),
                       ("with near as (select 1 as nearest, 2 as b) select neares| from near", "nearest"),
                       ("with b (first_x) as (select 1) select b.fir| from b", "first_x"),
                       ("select s.dou| from (select order_id * 2 as doubled from orders) s", "doubled"),
                       ("select tot| from (values (1, 2)) v(tot_a, y)", "tot_a"),
                       ("select o.reg| from (orders o join order_items i on true)", "region")]:
        t.send(text.replace("|", "") + "\x1b[D" * (len(text) - text.index("|") - 1) + "\t")
        holds("".join(t.lines()).replace(" ", ""), text.replace(re.search(r"\w+\|", text)[0], want).replace(" ", ""))
        t.send("\x03")
    tab(".mo", ".mode")
    tab(".mode mark", ".mode markdown")
    tab(".read po", ".read points.csv")
    # In the middle, with a table that comes after.
    t.send("select regio from orders" + "\x1b[D" * 12 + "\t")
    holds(t.text(), "iceblood> select region from orders")
    t.send("\x05\x15")
    t.run("create table orderly as select 1 as a;")
    tab("from orderl", "from orderly")
    # What Tab reads, and what it can't, leaves a transaction as it was.
    t.run("begin;")
    tab("from nothing_here n where n.a", "from nothing_here n where n.a")
    t.run("insert into orders values (2, 2, 2);")
    holds(t.text(), "iceblood*>")
    t.run("commit;")
    holds(t.run("select count(*) as n from orders;"), "2 │")
    t.send("\x04")
    same(t.end(), 0)


@check
def highlighting():
    t = Terminal(BIN, env={"NO_COLOR": ""})
    t.prompt()
    t.send("select 'from' as x -- all")
    holds(t.raw.decode(), "\x1b[1;32mselect", "\x1b[33m'from'", "\x1b[90m-- all")
    t = Terminal(BIN)
    t.prompt()
    t.send("select 1")
    assert "\x1b[1;32m" not in t.raw.decode()


@check
def history():
    t = Terminal(BIN)
    t.prompt()
    t.run("select 1 as first;")
    t.run("select\r2 as second;")
    t.run("create secret k (type s3, key_id 'AKIAX', secret 'hush');")
    t.run("creat secret (key 'hush');")
    t.send("\x04")
    t.end()
    path = t.home + "/.iceblood/history"
    same(open(path).read(), "select 1 as first;\nselect\\n2 as second;\n")
    if os.name == "posix":
        same(os.stat(path).st_mode & 0o777, 0o600)
    t = Terminal(BIN, home=t.home)
    t.prompt()
    t.send("\x1b[A")
    holds(t.text(), "iceblood> select\n     ...> 2 as second;")
    t.send("\x03\x12first")
    holds(t.text(), "(search) first: select 1 as first;")
    holds(t.run(""), "first")


@check
def ctrl_c():
    t = Terminal(BIN, cols=100)
    t.prompt()
    t.run("create temp table kept as select 5 as n;")
    for q in ["select count(*) from range(100000000000) a, range(1000) b;", "select sum(a.range * b.range) from range(1000000) a, range(1000000) b;"]:
        t.send(q + "\r", 0.5)
        began = time.time()
        t.send("\x03")
        t.until(lambda: "interrupted" in t.text(), "the query to stop")
        assert time.time() - began < 10
        t.prompt()
        holds(t.run("select n + 1 as still from kept;"), "│     6 │")
        t.send("\x0c")
    t.run(".mode csv")
    t.send("from range(30000000);\r", 0)
    t.until(lambda: b"\n1000\r" in t.raw, "rows")
    began = time.time()
    os.write(t.fd, b"\x03")
    t.prompt()
    assert time.time() - began < 10
    holds(t.run("select 'after' as x;"), "after")


@check
def progress():
    d = tempfile.mkdtemp()
    # One worker, so that the query lasts for enough redraws on any machine.
    t = Terminal(BIN, "--folder", d + "/lake", "--workers", "1", cols=60)
    t.prompt()
    t.run("create table big as select range as a, hash(range) as h from range(3000000);")
    slow = "select count(distinct md5(h::varchar)) as n from big;"
    t.run("set progress_bar_time = 0;")
    before = len(t.raw)
    holds(t.run(slow), "3000000")
    drawn = t.raw[before:].decode()
    done = [int(x) for x in re.findall(r"\r\x1b\[K +(\d+)% ▕", drawn)]
    assert len(done) > 3 and done == sorted(done) and done[-1] > 50, done
    assert "▕" not in t.text(), t.text()
    for off in ["set enable_progress_bar = false;", "pragma enable_progress_bar; pragma disable_progress_bar;", "pragma enable_progress_bar; set progress_bar_time = 60000;"]:
        t.run(off)
        before = len(t.raw)
        t.run(slow)
        assert "▕" not in t.raw[before:].decode(), off
    # A statement without a scan has only its time. Ctrl-C takes that away too.
    t.run("set progress_bar_time = 0;")
    t.send("select count(*) from range(100000000000) a, range(1000) b;\r", 0.5)
    holds(t.raw.decode(), "\r\x1b[K0 s")
    t.send("\x03")
    t.until(lambda: "interrupted" in t.text(), "the query to stop")
    t.prompt()
    assert not any(re.fullmatch(r"\d+ s", line) for line in t.lines()), t.text()
    code, out, err = pipe("set progress_bar_time = 0;\ncreate table t as select range as a from range(3000000);\nselect count(distinct md5(a::varchar)) as n from t;", "--folder", d + "/other")
    assert "▕" not in out + err


@check
def catalogs():
    home = tempfile.mkdtemp()
    os.mkdir(home + "/.iceblood")
    with open(home + "/.iceblood/init.sql", "w") as f:
        f.write("ATTACH 'w' AS prod (TYPE iceberg, URI 'http://127.0.0.1:9', TOKEN 'x'); USE prod.sales;")
    t = Terminal(BIN, home=home)
    t.prompt()
    holds(t.text(), "prod.sales>")
    t.run("use prod.other;")
    holds(t.text(), "prod.other>")
    holds(t.run(".tables"), "Error:")


@check
def folder():
    d = tempfile.mkdtemp()
    t = Terminal(BIN, "--folder", d, cols=100)
    t.prompt()
    same("Error" in t.run("create table shop.orders (id bigint, total decimal(9,2));"), False)
    holds(t.run("insert into shop.orders values (1, 2.5), (2, 4);"), "Count", "2")
    holds(t.run(".tables shop"), "orders")
    holds(t.run(".columns shop.orders"), "total", "DECIMAL(9,2)")
    holds(t.run(".schema orders"), "CREATE TABLE")
    out = d + "/out.csv"
    t.run(".mode csv")
    t.run(".once " + out)
    t.run("from shop.orders order by id;")
    same(open(out).read(), "id,total\n1,2.50\n2,4.00\n")
    holds(t.run("select 'here' as x;"), "here")


@check
def scripts():
    code, out, err = pipe("-- a comment\n.mode json\nselect 1 as a;\n.print done\nselect ';\n.x' as b")
    same((code, out), (0, '[{"a":1}]\ndone\n[{"b":";\\n.x"}]\n'))
    code, out, err = pipe("select 1 as a;\n\nselect nope;\nselect 2 as b;")
    same((code, out), (1, "a\n1\n"))
    holds(err, "3:8: there is no column nope")
    code, out, err = pipe(".bail off\nselect nope;\nselect 2 as b;")
    same((code, out), (1, "b\n2\n"))
    same(pipe("")[:2], (0, ""))
    d = tempfile.mkdtemp()
    with open(d + "/a.sql", "w") as f:
        f.write(".headers off\nselect 'inner';\n")
    with open(d + "/loop.sql", "w") as f:
        f.write(".read loop.sql\n")
    same(pipe(".read a.sql\nselect 'outer';", "--mode", "list", cwd=d)[:2], (0, "inner\nouter\n"))
    code, out, err = pipe(".read loop.sql", cwd=d)
    same(code, 1)
    holds(err, "is read by a file that it reads")


@check
def one_statement():
    r = subprocess.run([BIN, "--no-init", "--mode", "json", "select 1 as a, true as b, null as c"], capture_output=True, text=True)
    same(json.loads(r.stdout), [{"a": 1, "b": True, "c": None}])
    r = subprocess.run([BIN, "--no-init", "select 1 as a"], capture_output=True, text=True)
    same(r.stdout, "a\n1\n")
    holds(r.stderr, "time_us=")


failed = 0
for f in [f for f in CHECKS if f.__name__ in sys.argv[2:] or len(sys.argv) < 3]:
    began = time.time()
    try:
        f()
        print(f"ok   {f.__name__} ({time.time() - began:.1f} s)", flush=True)
    except Exception as e:
        failed += 1
        print(f"FAIL {f.__name__}: {type(e).__name__}: {e}")
sys.exit(failed > 0)
