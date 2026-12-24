"""The interactive shell on a pseudo-terminal, and scripts from a pipe.

    python tests/shell/check.py ICEBLOOD
"""
import json, os, subprocess, sys, tempfile, time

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
for f in CHECKS:
    began = time.time()
    try:
        f()
        print(f"ok   {f.__name__} ({time.time() - began:.1f} s)", flush=True)
    except Exception as e:
        failed += 1
        print(f"FAIL {f.__name__}: {type(e).__name__}: {e}")
sys.exit(failed > 0)
