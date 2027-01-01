"""`iceblood notebook --engine`, spoken to as the notebook's window does: a line of JSON for each message, answered with JSON and
Arrow.

    python tests/notebook/check.py ICEBLOOD
"""
import json, os, subprocess, sys, tempfile, threading, time
import ipc
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "../tracing"))
import sink

BIN = os.path.abspath(sys.argv[1])
SLOW = "select count(*) from range(200000) a, range(200000) b where a.range * b.range % 7 = 3"


class Engine:
    def __init__(self, folder, **env):
        self.p = subprocess.Popen([BIN, "notebook", "--engine", "--no-init", "--folder", folder], stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=os.environ | env)
        self.ready = self.hear("Ready")

    def say(self, kind, **fields):
        self.p.stdin.write((json.dumps({kind: fields}) + "\n").encode())
        self.p.stdin.flush()

    def message(self):
        text, rows = map(int, self.p.stdout.readline().split())
        return json.loads(self.p.stdout.read(text)), self.p.stdout.read(rows)

    def hear_with(self, kind):
        """The next message, which has to be a `kind`, and what comes with it."""
        reply, rows = self.message()
        while "Going" in reply:
            assert 0 < reply["Going"]["ppm"] <= 1_000_000, reply
            reply, rows = self.message()
        assert list(reply) == [kind], reply
        return reply[kind], rows

    def hear(self, kind): return self.hear_with(kind)[0]

    def start(self, id, text, effect=None):
        """Asks for a run, as the window does once those that have to come first are over."""
        reads = text.lstrip().lower().startswith(("select", "with", "from", "values"))
        self.say("Run", id=id, text=text, effect=effect or ("Reads" if reads else "Changes"))

    def run(self, text, want="Done"):
        self.start(7, text)
        reply, rows = self.hear_with(want)
        assert reply["id"] == 7, reply
        return filled(reply["table"], rows) if want == "Done" else reply

    def block(self, result, view, row, column=0):
        """The columns of a block of a result that the engine keeps."""
        span = dict(result=result, view_id=view, row=row, column=column)
        self.say("Rows", spans=[span])
        reply, rows = self.hear_with("Rows")
        same((reply["span"], reply["what"]), (span, ""))
        return ipc.columns(rows)

    def arrange(self, result, view, instead=0, filter="", order=""):
        self.say("Arrange", result=result, view_id=view, instead=instead, filter=filter, order=order)
        return self.hear("Arranged")


def filled(table, rows):
    table["cells"] = [v for row in zip(*ipc.columns(rows)) for v in row] if rows else []
    return table


def same(got, want):
    assert got == want, f"\n--- got\n{got}\n--- want\n{want}"


def large(e):
    """What the window asks of a result that it has the first rows of only."""
    n = 300_000
    t = e.run(f"select range as r, range * 7919 % 100003 as k, 'n' || range % 1000 as s, case when range % 3 = 0 then null else range / 4 end as x from range({n})")
    big = t["result"]
    same(t["rows"], n)
    # Any rows, and those at the end.
    b = e.block(big, 0, 299_520)
    same([len(b), len(b[0]), b[0][0], b[0][-1], b[3][:2]], [4, 480, "299520", "299999", [None, "74880.25"]])
    # Sorted and filtered ones, with equal ones in their order, and nulls last.
    order = sorted(range(n), key=lambda r: (-(r * 7919 % 100003), r))
    a = e.arrange(big, 1, order="c1 desc nulls last")
    same((a["view_id"], a["rows"], a["what"]), (1, n, ""))
    same(e.block(big, 1, 512 * 200)[0], [str(r) for r in order[512 * 200:512 * 201]])
    some = [r for r in range(n) if r % 1000 == 77]
    same(e.arrange(big, 2, 1, "c2 = 'n77'", "c1 nulls last")["rows"], len(some))
    same(e.block(big, 2, 0)[0], [str(r) for r in sorted(some, key=lambda r: r * 7919 % 100003)])
    # Long ones aren't taken for stopped.
    e.run("select range as r from range(3000000)")
    same(e.arrange(big, 3, 2, "contains(lower(cast(c0 as varchar) || c2), '99n99') and regexp_matches(c2, 'n(9|8)+$')", "c2, c1")["what"], "")
    same(e.arrange(big, 2, 3, "c2 = 'n77'", "c1 nulls last")["rows"], len(some))
    # The first view is gone with that. A condition that can't be is said so, and leaves the last view.
    e.say("Rows", spans=[dict(result=big, view_id=1, row=0, column=0)])
    assert e.hear("Rows")["what"]
    assert e.arrange(big, 3, 2, "nope = 1")["what"]
    same(len(e.block(big, 2, 0)[0]), len(some))
    # Queries about all of it, whole values, and text for the clipboard.
    e.say("Query", id=5, result=big, text="select count(*), sum(c0), count(c3) from result")
    q, rows = e.hear_with("Queried")
    same((q["id"], q["what"], filled(q["table"], rows)["cells"]), (5, "", [str(n), str(n * (n - 1) // 2), "200000"]))
    e.say("Value", id=6, result=big, view_id=0, row=4, column=3)
    same(e.hear("Value"), {"id": 6, "value": "1.0"})
    e.say("Text", id=7, result=big, view_id=0, row=1000, rows=1500, columns=[0, 2], names=True)
    q, rows = e.hear_with("Text")
    lines = rows.decode().split("\n")
    same((q["what"], len(lines), lines[:2], lines[-1]), ("", 1501, ["r\ts", "1000\tn0"], "2499\tn499"))
    # Blocks come while a query runs, and long values are cut in them.
    long = e.run("select repeat('é', 1000) as s from range(20000)")["result"]
    e.start(8, SLOW)
    time.sleep(0.3)
    same(e.block(long, 0, 10240)[0][0], "é" * 256 + "…")
    e.say("Stop", id=8)
    assert "interrupted" in e.hear("Failed")["what"]
    # What the window forgets is gone.
    e.say("Forget", results=[big, long])
    e.say("Value", id=9, result=big, view_id=0, row=0, column=0)
    same(e.hear("Value")["value"], None)
    e.say("Rows", spans=[dict(result=big, view_id=0, row=0, column=0)])
    assert e.hear("Rows")["what"]


def beside(e):
    """Queries go beside each other in the state that the session had when they started."""
    e.run("set variable wanted = 41")
    e.run("create temp table few as select range as n from range(3)")
    e.run("create macro twice(x) as x * 2")
    e.start(11, SLOW)
    time.sleep(0.3)
    if e.ready["lanes"] < 3:
        e.say("Stop", id=11)
        same(e.hear("Failed")["id"], 11)
        return
    for id in (12, 13):
        e.start(id, "select getvariable('wanted') + 1, (select sum(n) from few), twice(4)")
        reply, rows = e.hear_with("Done")
        same((reply["id"], filled(reply["table"], rows)["cells"]), (id, ["42", "3", "8"]))
    # A result of another lane is there for all questions, also while the first one is busy.
    big = e.run("select range as n from range(50000)")["result"]
    same(e.block(big, 0, 49_920)[0][-1], "49999")
    # One that is stopped or fails leaves the others alone.
    e.start(14, SLOW)
    time.sleep(0.3)
    e.say("Stop", id=14)
    reply = e.hear("Failed")
    same((reply["id"], "interrupted" in reply["what"]), (14, True))
    e.run("select nope", want="Failed")
    same(e.run("select 5")["cells"], ["5"])
    e.say("Stop", id=11)
    same(e.hear("Failed")["id"], 11)
    # A setting goes past a query that runs, which doesn't see it.
    e.start(16, "select getvariable('wanted') + 0 * max(x.range * y.range) from range(30000) x, range(30000) y")
    e.start(17, "set variable wanted = 7", "Repeats")
    same(e.hear("Done")["id"], 17)
    reply, rows = e.hear_with("Done")
    same((reply["id"], filled(reply["table"], rows)["cells"]), (16, ["41"]))
    # What changes afterwards, they see.
    e.run("set variable wanted = 1")
    e.run("drop table few")
    e.start(15, SLOW)
    same(e.run("select getvariable('wanted')")["cells"], ["1"])
    e.run("select * from few", want="Failed")
    e.say("Stop", id=15)
    same(e.hear("Failed")["id"], 15)


def traced(folder, lanes):
    """An exporter takes the spans of all lanes, which follow TRACEPARENT alike."""
    for sampled in "01", "00":
        to = sink.Sink()
        trace = "4bf92f3577b34da6a3ce929d0e0e4736"
        e = Engine(folder, OTEL_EXPORTER_OTLP_ENDPOINT=to.url, ICEBLOOD_TRACE_SQL="full", TRACEPARENT=f"00-{trace}-00f067aa0ba902b7-{sampled}")
        same(e.ready["lanes"], lanes)
        beside(e)
        for id in range(20, 60): e.start(id, f"select {id} as lane_{id}")
        same(sorted(e.hear("Done")["id"] for _ in range(20, 60)), list(range(20, 60)))
        e.p.stdin.close()
        e.p.wait(10)
        sent = b"".join(body for _, _, body in to.got)
        same([id for id in range(20, 60) if f"as lane_{id}".encode() in sent], list(range(20, 60)) if sampled == "01" else [])
        same(bytes.fromhex(trace) in sent, sampled == "01")
        to.http.shutdown()


def overfull(folder):
    """A client that keeps queueing commands while a query runs gets a definite end."""
    e = Engine(folder)
    try:
        e.start(1, SLOW, "Changes")  # where the session is, as the commands are
        try:
            e.p.stdin.write(b'{"Look":{"path":[]}}\n' * 4097)
            e.p.stdin.flush()
        except BrokenPipeError:
            pass  # The query may itself have counted in the queue.
        same(e.p.wait(10), 1)
    finally:
        if e.p.poll() is None:
            e.p.kill()
            e.p.wait()
        try:
            e.p.stdin.close()
        except BrokenPipeError:
            pass
        e.p.stdout.close()


def no_reader(folder):
    """Either the command loop or the block sender can lose the window first."""
    for blocks in (False, True):
        e = Engine(folder)
        try:
            if blocks:
                result = e.run("select range from range(25000)")["result"]
            e.p.stdout.close()
            if blocks:
                e.say("Rows", spans=[dict(result=result, view_id=0, row=0, column=0)])
            else:
                e.start(1, "select 1")
            same(e.p.wait(10), 1)
        finally:
            e.p.stdin.close()
            if e.p.poll() is None:
                e.p.kill()
                e.p.wait()


def main():
    with tempfile.TemporaryDirectory() as folder:
        overfull(folder)
        no_reader(folder)
        e = Engine(folder)
        assert "select" in e.ready["loud"]
        # A cell of several statements shows the last that has a result, and what it makes stays.
        t = e.run("create table t (n int, s varchar); insert into t values (1, 'a;b'), (2, null); select * from t order by n;")
        same((t["names"], t["types"], t["rows"], t["cells"]), (["n", "s"], ["INTEGER", "VARCHAR"], 2, ["1", "a;b", "2", None]))
        same(e.run("create temp table u as select 5 as five")["cells"], ["1"])
        same(e.run("from u")["cells"], ["5"])
        same(e.run("-- only a comment")["names"], [])
        # Errors say where in the cell they are.
        f = e.run("select 1;\nselect nope from t", "Failed")
        same((f["line"], f["column"]), (2, 8))
        # The first 10,000 rows, and the number of all.
        t = e.run("select range as r from range(25000)")
        same((t["rows"], len(t["cells"]), t["cells"][-1]), (25000, 10000, "9999"))
        same(t["result"] > 0, True)
        large(e)
        beside(e)
        # The app view filters a result from the outside, and its rows keep their order.
        by, place = "((range * 7919) % 100003)", '"row\'s place"'
        want = [str(r) for r in sorted(range(100000), key=lambda r: r * 7919 % 100003) if r >= 50000][:10000]
        same(e.run(f"select * from (\nselect range as r, {by} as k from range(100000) order by k\n) where \"r\" >= 50000\norder by k")["cells"][::2], want)
        same(e.run(f"select * exclude ({place}) from (select *, row_number() over () as {place} from (\nselect range as r from range(100000) order by {by}\nlimit 9223372036854775807\n)) where \"r\" >= 50000\norder by {place}")["cells"], want)
        # An export has all rows of a result, also those that the window didn't get, and says how many.
        for kind, how in ("csv", "format csv, header"), ("tsv", "format csv, header, delimiter '\t'"), ("json", "format json, array"), ("parquet", "format parquet"):
            path = os.path.join(folder, "it's out." + kind)
            quoted = path.replace("'", "''")
            same(e.run(f"copy (\nselect range as r from range(25000)\n) to '{quoted}' ({how})")["cells"], ["25000"])
            if kind == "json":
                with open(path) as f: same(len(json.load(f)), 25000)
            elif kind == "parquet":
                same(e.run(f"select count(*), max(r) from read_parquet('{quoted}')")["cells"], ["25000", "24999"])
            else:
                with open(path) as f: same(len(f.readlines()), 25001)
        e.say("Look", path=[])
        assert "t" in e.hear("Names")["tables"]
        e.say("Columns", path=["t"])
        c = e.hear("Columns")
        same((c["names"], c["types"], c["what"]), (["n", "s"], ["INTEGER", "VARCHAR"], ""))
        e.say("Columns", path=["gone"])
        assert e.hear("Columns")["what"]
        e.run("create table parts (\"a b\" int, day date) partitioned by (month(day)); create view seen as select n from t")
        e.say("Define", path=["parts"])
        d = e.hear("Defined")
        same((d["text"], d["view"]), ('CREATE TABLE "parts" (\n    "a b" INTEGER,\n    "day" DATE\n)\nPARTITIONED BY (month("day"));', False))
        e.say("Define", path=["seen"])
        d = e.hear("Defined")
        same((d["text"], d["view"]), ('CREATE VIEW "seen" AS\nselect n from t;', True))
        e.say("Define", path=["gone"])
        assert e.hear("Defined")["what"]
        same(e.run("summarize (\nselect range as r from range(25000)\n)")["cells"][:4], ["r", "BIGINT", "0", "24999"])
        e.say("Suggest", id=7, text="select * from t where ", at=22)
        assert "s" in e.hear("Suggested")["names"]
        # A run ends when it is told to, and the next isn't touched by that.
        e.start(8, SLOW)
        time.sleep(0.5)
        start = time.time()
        # A late stop for a previous cell must not mask this one.
        timeout = threading.Timer(10, e.p.kill)
        timeout.start()
        try:
            e.p.stdin.write(b'{"Stop":{"id":8}}\n{"Stop":{"id":7}}\n')
            e.p.stdin.flush()
            assert "interrupted" in e.hear("Failed")["what"]
        finally:
            timeout.cancel()
        assert time.time() - start < 5, "a run took too long to stop"
        same(e.run("select 1 as a")["cells"], ["1"])
        # A window that is gone takes the engine with it, a running query too.
        e.start(9, SLOW)
        time.sleep(0.3)
        e.p.stdin.close()
        e.p.wait(10)
        traced(folder, e.ready["lanes"])
    print("notebook engine: all as expected")


main()
