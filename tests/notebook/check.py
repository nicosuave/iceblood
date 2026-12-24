"""`iceblood notebook --engine`, spoken to as the notebook's window does: a line of JSON for each message.

    python tests/notebook/check.py ICEBLOOD
"""
import json, os, subprocess, sys, tempfile, time

BIN = os.path.abspath(sys.argv[1])
SLOW = "select count(*) from range(200000) a, range(200000) b where a.range * b.range % 7 = 3"


class Engine:
    def __init__(self, folder):
        self.p = subprocess.Popen([BIN, "notebook", "--engine", "--no-init", "--folder", folder], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.ready = self.hear("Ready")

    def say(self, kind, **fields):
        self.p.stdin.write(json.dumps({kind: fields}) + "\n")
        self.p.stdin.flush()

    def hear(self, kind):
        reply = json.loads(self.p.stdout.readline())
        while "Going" in reply:
            assert 0 < reply["Going"]["ppm"] <= 1_000_000, reply
            reply = json.loads(self.p.stdout.readline())
        assert list(reply) == [kind], reply
        return reply[kind]

    def run(self, text, want="Done"):
        self.say("Run", id=7, text=text)
        reply = self.hear(want)
        assert reply["id"] == 7, reply
        return reply["table"] if want == "Done" else reply


def same(got, want):
    assert got == want, f"\n--- got\n{got}\n--- want\n{want}"


def main():
    with tempfile.TemporaryDirectory() as folder:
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
        e.say("Run", id=8, text=SLOW)
        time.sleep(0.5)
        start = time.time()
        e.say("Stop", id=8)
        assert "interrupted" in e.hear("Failed")["what"]
        assert time.time() - start < 5, "a run took too long to stop"
        same(e.run("select 1 as a")["cells"], ["1"])
        # A window that is gone takes the engine with it, a running query too.
        e.say("Run", id=9, text=SLOW)
        time.sleep(0.3)
        e.p.stdin.close()
        e.p.wait(10)
    print("notebook engine: all as expected")


main()
