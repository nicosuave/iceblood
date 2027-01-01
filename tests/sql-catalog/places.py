"""Where new tables of a catalog in PostgreSQL go: each to a directory of its own, whoever else makes, renames or drops one of its name meanwhile.
And `remove_orphan_files` keeps away from a directory that another table of the database is in.

    places.py ICEBLOOD        needs psycopg2-binary, openssl and PostgreSQL's server"""
import json, os, subprocess, sys, tempfile, time
from pg import Ice, Postgres

bad = 0


def check(what, ok, more=""):
    global bad
    bad += not ok
    print("ok  " if ok else "FAIL", what, "" if ok else f"\n  {more}", flush=True)


def places(db): return {n: p.removeprefix("file://").split("/metadata/")[0] for n, p in pg.sql("SELECT table_name, metadata_location FROM iceberg_tables ORDER BY 1", db)}


def aged(where, days=11):
    """Dates all files back, as if they had been there for a while."""
    t = time.time() - days * 86400
    for d, _, names in os.walk(where):
        for n in names: os.utime(f"{d}/{n}", (t, t))


class Session:
    """A session that stays open, by `iceblood pipe` (docs/pipe.md). Returns what went wrong, or nothing."""
    def __init__(self, ice):
        self.p = subprocess.Popen([ice.bin, "pipe", "--no-init"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.n = 0
        self.frame()
        self(ice.attach)

    def frame(self): return self.p.stdout.read(int.from_bytes(self.p.stdout.read(8), "little"))

    def __call__(self, q):
        self.n += 1
        b = json.dumps({"id": self.n, "sql": q, "stop": 0}).encode()
        self.p.stdin.write(len(b).to_bytes(8, "little") + b + bytes(8)); self.p.stdin.flush()
        head = json.loads(self.frame())
        if "error" in head or "types" not in head: return head.get("error", {}).get("message", "")
        while self.frame(): pass
        return json.loads(self.frame()).get("error", {}).get("message", "")

    def end(self): self.p.stdin.close(); self.p.wait()


def fresh(db):
    pg.sql(f"CREATE DATABASE {db}")
    ice = Ice(BIN, pg.uri(db), f"{place}/{db}")
    ice("CREATE SCHEMA lake.s")
    return ice


def whole(what, ice, db, want):
    """Each table of `want` has a directory of its own, and still its rows after orphans were removed from all of them."""
    at = places(db)
    check(f"{what}: a directory for each", sorted(at) == sorted(want) and len(set(at.values())) == len(at), at)
    aged(f"{place}/{db}")
    for n in want: ice.tried(f"CALL lake.system.remove_orphan_files(table => 's.{n}')")
    got = {n: ice.tried(f"SELECT who FROM lake.s.{n}") for n in want}
    check(f"{what}: both are whole after remove_orphan_files", all(r[0] == 0 and r[1].split("\n")[1] == want[n] for n, r in got.items()), got)


def made_at_once():
    ice = fresh("at_once")
    a = Session(ice)
    a("BEGIN")
    a("CREATE TABLE lake.s.t AS SELECT 'a' AS who")
    ice("CREATE TABLE lake.s.t AS SELECT 'b' AS who; ALTER TABLE lake.s.t RENAME TO u")
    out = a("COMMIT")
    a.end()
    check("a table whose name was taken and free again by COMMIT is made", out == "", out)
    whole("made at once", ice, "at_once", {"t": "a", "u": "b"})


def one_after_the_other():
    ice = fresh("after")
    ice("CREATE TABLE lake.s.t AS SELECT 'b' AS who; ALTER TABLE lake.s.t RENAME TO u; CREATE TABLE lake.s.t AS SELECT 'a' AS who")
    whole("one after the other", ice, "after", {"t": "a", "u": "b"})


def dropped_before():
    ice = fresh("dropped")
    ice("CREATE TABLE lake.s.t AS SELECT 'old' AS who")
    file = pg.sql("SELECT metadata_location FROM iceberg_tables", "dropped")[0][0]
    ice("DROP TABLE lake.s.t; CREATE TABLE lake.s.t AS SELECT 'new' AS who")
    aged(f"{place}/dropped")
    ice("CALL lake.system.remove_orphan_files(table => 's.t')")
    r = ice.tried(f"CALL lake.system.register_table(table => 's.back', metadata_file => '{file}'); SELECT who FROM lake.s.back")
    check("a dropped table can be registered again after a new one of its name was cleaned up", r[0] == 0 and "old" in r[1], r)


def shared_by_others():
    """Other clients and older versions put tables in one directory."""
    ice = fresh("shared")
    at = f"{place}/shared/s/one"
    ice(f"CREATE TABLE lake.s.t WITH (location = '{at}') AS SELECT 'a' AS who; CREATE TABLE lake.s.u WITH (location = '{at}') AS SELECT 'b' AS who")
    check("two tables are in one directory", len(set(places("shared").values())) == 1, places("shared"))
    aged(f"{place}/shared")
    for more in ("", ", dry_run => true", f", location => '{at}/data'"):
        r = ice.tried(f"CALL lake.system.remove_orphan_files(table => 's.t'{more})")
        check(f"remove_orphan_files{more} refuses a directory with another table, which it names", r[0] != 0 and "s.u" in r[2], r)
    got = [ice.tried(f"SELECT who FROM lake.s.{n}") for n in ("t", "u")]
    check("both tables are whole", [r[0] for r in got] == [0, 0], got)
    # Another catalog in the same database counts, too.
    pg.sql("UPDATE iceberg_tables SET catalog_name = 'other' WHERE table_name = 'u'", "shared")
    r = ice.tried("CALL lake.system.remove_orphan_files(table => 's.t')")
    check("so it does when that is another catalog's", r[0] != 0 and "other.s.u" in r[2], r)
    # What a dropped table left is garbage, in the directory of this one as elsewhere.
    pg.sql("DELETE FROM iceberg_tables WHERE table_name = 'u'", "shared")
    r = ice.tried("CALL lake.system.remove_orphan_files(table => 's.t')")
    check("the files of a table that was dropped are orphans", r[0] == 0 and r[1].count("/s/one/") > 2, r)
    check("the table is whole after that", ice("SELECT who FROM lake.s.t") == [("a",)])


def ordinary():
    """What tables go through doesn't stop remove_orphan_files."""
    ice = fresh("ordinary")
    ice("CREATE TABLE lake.s.t AS SELECT 'a' AS who; CREATE TABLE lake.s.t2 AS SELECT 'x' AS who; CREATE OR REPLACE TABLE lake.s.t AS SELECT 'b' AS who; ALTER TABLE lake.s.t RENAME TO r; INSERT INTO lake.s.r VALUES ('c')")
    at = places("ordinary")["r"]
    with open(f"{at}/data/left.parquet", "w") as f: f.write("left")
    aged(f"{place}/ordinary")
    got = ice("CALL lake.system.remove_orphan_files(table => 's.r')")
    check("remove_orphan_files on a table that was replaced and renamed", [r[0].rsplit("/", 1)[1] for r in got] == ["left.parquet"], got)
    check("it is whole", ice("SELECT who FROM lake.s.r ORDER BY 1") == [("b",), ("c",)])


BIN = os.path.abspath(sys.argv[1])
pg = Postgres()
place = tempfile.mkdtemp(prefix="iceblood-places-")
for part in [made_at_once, one_after_the_other, dropped_before, shared_by_others, ordinary]:
    if len(sys.argv) < 3 or part.__name__ in sys.argv[2:]: part()
print(bad, "wrong")
sys.exit(bad > 0)
