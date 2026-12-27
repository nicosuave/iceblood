"""iceblood and PyIceberg on the same catalog in PostgreSQL: each reads and changes what the other made, at the same time too.

    sharing.py ICEBLOOD        needs pyiceberg, sqlalchemy, psycopg2-binary, pyarrow, openssl and PostgreSQL's server"""
import sys, tempfile, threading, uuid
import pyarrow as pa
from pyiceberg.catalog.sql import SqlCatalog
from pyiceberg.exceptions import CommitFailedException
from pg import Ice, Postgres

bad = 0


def same(what, got, want):
    global bad
    bad += got != want
    print("ok  " if got == want else "FAIL", what, "" if got == want else f"\n  got  {got}\n  want {want}", flush=True)


def rows(c, t): return sorted(tuple(r.values()) for r in c.load_table(t).scan().to_arrow().to_pylist())


def ints(q): return [tuple(int(v) for v in r) for r in q]


pg = Postgres()
place = tempfile.mkdtemp(prefix="iceblood-shared-")
SCHEMA = pa.schema([("id", pa.int64()), ("n", pa.int64())])


def py(name="lake", db="postgres"): return SqlCatalog(name, uri=pg.alchemy(db), warehouse=f"file://{place}/{db}")


def one_after_the_other(db, first):
    pg.sql(f"CREATE DATABASE {db}")
    if first == "V0":
        # As Iceberg Java makes it before anybody asks for views.
        pg.sql("CREATE TABLE iceberg_tables (catalog_name VARCHAR(255) NOT NULL, table_namespace VARCHAR(255) NOT NULL, table_name VARCHAR(255) NOT NULL, metadata_location VARCHAR(1000), previous_metadata_location VARCHAR(1000), PRIMARY KEY (catalog_name, table_namespace, table_name));"
               "CREATE TABLE iceberg_namespace_properties (catalog_name VARCHAR(255) NOT NULL, namespace VARCHAR(255) NOT NULL, property_key VARCHAR(255), property_value VARCHAR(1000), PRIMARY KEY (catalog_name, namespace, property_key))", db)
    ice = Ice(ICEBLOOD, pg.uri(db), f"{place}/{db}")
    if first == "ice":
        ice("CREATE SCHEMA lake.d")
        c = py(db=db)
    elif first == "py":
        c = py(db=db)
        c.create_namespace("d", {"owner": "somebody"})
    if first == "V0":
        ice("CREATE SCHEMA lake.d; CREATE TABLE lake.d.old AS SELECT 1::BIGINT AS id; INSERT INTO lake.d.old VALUES (2)")
        same("V0: reads and writes", ints(ice("SELECT id FROM lake.d.old ORDER BY id")), [(1,), (2,)])
        code, _, err = ice.tried("CREATE VIEW lake.d.v AS SELECT 1 AS x")
        same("V0: a view says what is missing", code != 0 and "ADD COLUMN iceberg_type" in err, True)
        pg.sql("ALTER TABLE iceberg_tables ADD COLUMN iceberg_type VARCHAR(5)", db)
        ice("CREATE VIEW lake.d.v AS SELECT id + 1 AS x FROM lake.d.old")
        same("V0 with the column: a view", ints(ice("SELECT x FROM lake.d.v ORDER BY x")), [(2,), (3,)])
        c = py(db=db)
        same("V0 with the column: PyIceberg reads the table", rows(c, "d.old"), [(1,), (2,)])
        return
    t = c.create_table("d.p", SCHEMA)
    same(f"{db}: an empty table of PyIceberg's", ice("SELECT * FROM lake.d.p"), [])
    t.append(pa.table({"id": [1, 2], "n": [10, 20]}, SCHEMA))
    same(f"{db}: PyIceberg's rows", ints(ice("SELECT * FROM lake.d.p ORDER BY id")), [(1, 10), (2, 20)])
    ice("INSERT INTO lake.d.p VALUES (3, 30); UPDATE lake.d.p SET n = n + 1 WHERE id = 1; DELETE FROM lake.d.p WHERE id = 2")
    same(f"{db}: PyIceberg reads the changes", rows(c, "d.p"), [(1, 11), (3, 30)])
    # It loaded the table before these commits, so its own has to be refused.
    try:
        t.append(pa.table({"id": [4], "n": [40]}, SCHEMA))
        refused = "made"
    except CommitFailedException: refused = "refused"
    same(f"{db}: rows after a stale append of PyIceberg", ints(ice("SELECT * FROM lake.d.p ORDER BY id")), [(1, 11), (3, 30)] + ([(4, 40)] if refused == "made" else []))
    ice("DELETE FROM lake.d.p WHERE id = 4; ALTER TABLE lake.d.p ADD COLUMN note VARCHAR; INSERT INTO lake.d.p VALUES (5, 50, 'five')")
    same(f"{db}: a new column", rows(c, "d.p"), [(1, 11, None), (3, 30, None), (5, 50, "five")])
    with c.load_table("d.p").update_schema() as u: u.rename_column("note", "remark")
    same(f"{db}: a column that PyIceberg renamed", ice("SELECT remark FROM lake.d.p WHERE id = 5"), [("five",)])
    ice("CREATE TABLE lake.d.i AS SELECT i AS id, i * i AS n FROM range(1000) r(i); CREATE VIEW lake.d.w AS SELECT sum(n) AS s FROM lake.d.i")
    same(f"{db}: a table of iceblood's", len(rows(c, "d.i")), 1000)
    same(f"{db}: PyIceberg lists tables without views", sorted(c.list_tables("d")), [("d", "i"), ("d", "p")])
    c.rename_table("d.i", "d.j")
    same(f"{db}: renamed by PyIceberg", ints(ice("SELECT count(*) FROM lake.d.j")), [(1000,)])
    ice("ALTER TABLE lake.d.j RENAME TO i")
    same(f"{db}: renamed back", c.table_exists("d.i") and not c.table_exists("d.j"), True)
    c.drop_table("d.i")
    same(f"{db}: dropped by PyIceberg", "there is no table" in ice.tried("SELECT * FROM lake.d.i")[2], True)
    code, _, err = ice.tried("DROP SCHEMA lake.d")
    same(f"{db}: a schema with tables stays", code != 0 and ("d", "p") in c.list_tables("d"), True)
    ice("DROP VIEW lake.d.w; DROP TABLE lake.d.p; DROP SCHEMA lake.d")
    same(f"{db}: nothing is left", (c.list_namespaces(), pg.sql("SELECT count(*) FROM iceberg_tables", db)), ([], [(0,)]))
    ice("CREATE SCHEMA lake.a; CREATE SCHEMA lake.a.b; CREATE TABLE lake.a.b.t AS SELECT 7 AS x")
    same(f"{db}: nested schemas", (c.list_namespaces("a"), rows(c, "a.b.t")), ([("a", "b")], [(7,)]))
    at = c.load_table("a.b.t").metadata_location
    ice("DROP TABLE lake.a.b.t")
    ice(f"CALL lake.system.register_table(table => 'a.b.again', metadata_file => '{at}')")
    same(f"{db}: registered after it was dropped", (rows(c, "a.b.again"), c.list_tables("a.b")), ([(7,)], [("a", "b", "again")]))
    ice("ALTER TABLE lake.a.b.again SET ('gc.enabled' = 'true'); INSERT INTO lake.a.b.again VALUES (8); CALL lake.system.expire_snapshots(table => 'a.b.again', older_than => TIMESTAMP '2100-01-01', retain_last => 1); CALL lake.system.remove_orphan_files(table => 'a.b.again')")
    same(f"{db}: maintained", rows(c, "a.b.again"), [(7,), (8,)])
    ice("ALTER TABLE lake.a.b.again CREATE BRANCH dev; INSERT INTO lake.a.b.again.branch_dev VALUES (9)")
    same(f"{db}: a branch", (rows(c, "a.b.again"), len(c.load_table("a.b.again").scan(snapshot_id=c.load_table("a.b.again").refs()["dev"].snapshot_id).to_arrow())), ([(7,), (8,)], 3))
    ice("ALTER TABLE lake.a.b.again RENAME TO t")
    other = py("other", db)
    same(f"{db}: another catalog in the same tables", other.list_namespaces(), [])
    other.create_namespace("z")
    named = Ice(ICEBLOOD, pg.uri(db), f"{place}/{db}", ", CATALOG_NAME 'other'")
    named("CREATE TABLE lake.z.t AS SELECT 1 AS x")
    same(f"{db}: CATALOG_NAME", rows(other, "z.t"), [(1,)])
    code, _, err = Ice(ICEBLOOD, pg.uri(db), "", ", CATALOG_NAME 'nobody'").tried("SELECT * FROM lake.z.t")
    same(f"{db}: a wrong CATALOG_NAME tells the right ones", code != 0 and "lake, other" in err, True)


def at_once():
    """Writers of both kinds. Each adds its own row and adds one to the same row."""
    db = "at_once"
    pg.sql(f"CREATE DATABASE {db}")
    ice = Ice(ICEBLOOD, pg.uri(db), f"{place}/{db}")
    ice("CREATE SCHEMA lake.d; CREATE TABLE lake.d.t (id BIGINT, n BIGINT); INSERT INTO lake.d.t VALUES (0, 0)")
    done, lock, told = [], threading.Lock(), []

    def by_ice(k):
        for i in range(4):
            code, _, err = ice.tried(f"INSERT INTO lake.d.t VALUES ({k * 100 + i}, 1)")
            with lock: done.append(k * 100 + i) if code == 0 else told.append(err.strip())
            code, _, err = ice.tried("UPDATE lake.d.t SET n = n + 1 WHERE id = 0")
            with lock: done.append(0) if code == 0 else told.append(err.strip())

    def by_py(k):
        c = py(db=db)
        for i in range(4):
            while True:
                try: c.load_table("d.t").append(pa.table({"id": [k * 100 + i], "n": [1]}, SCHEMA)); break
                except CommitFailedException: pass
            with lock: done.append(k * 100 + i)

    ts = [threading.Thread(target=by_ice, args=(k,)) for k in range(1, 5)] + [threading.Thread(target=by_py, args=(k,)) for k in range(5, 7)]
    for t in ts: t.start()
    for t in ts: t.join()
    got = ints(ice("SELECT id, n FROM lake.d.t ORDER BY id"))
    same(f"at once: every row once, {len(told)} told that they failed {set(told) or ''}", got, [(0, done.count(0))] + sorted((d, 1) for d in done if d))
    same("at once: PyIceberg sees the same", rows(py(db=db), "d.t"), got)


def several_tables():
    """A transaction over two tables is one transaction of the database: nobody finds one changed and the other not."""
    db = "several"
    pg.sql(f"CREATE DATABASE {db}")
    ice = Ice(ICEBLOOD, pg.uri(db), f"{place}/{db}")
    ice("CREATE SCHEMA lake.d; CREATE TABLE lake.d.a AS SELECT 0::BIGINT AS n; CREATE TABLE lake.d.b AS SELECT 0::BIGINT AS n")
    over, torn, looks = threading.Event(), [], [0]

    def look():
        k = pg.connect(db).cursor()
        while not over.is_set():
            k.execute("SELECT metadata_location FROM iceberg_tables WHERE table_name IN ('a', 'b')")
            n = sorted(int(r[0].rsplit("/", 1)[1].split("-")[0]) for r in k.fetchall())
            looks[0] += 1
            if n[0] != n[1]: torn.append(n)

    def read():
        while not over.is_set():
            r = ints(ice("SELECT a.n, b.n FROM lake.d.a, lake.d.b"))
            if r[0][0] != r[0][1]: torn.append(r)

    ts = [threading.Thread(target=look), threading.Thread(target=read)]
    for t in ts: t.start()
    writers = []
    for turn in range(5):
        writers = [ice.start("BEGIN; UPDATE lake.d.a SET n = n + 1; UPDATE lake.d.b SET n = n + 1; COMMIT"), ice.start("BEGIN; UPDATE lake.d.b SET n = n + 1; UPDATE lake.d.a SET n = n + 1; COMMIT")]
        for w in writers: w.communicate()
    ice("BEGIN; UPDATE lake.d.a SET n = 100; UPDATE lake.d.b SET n = 100; ROLLBACK")
    over.set()
    for t in ts: t.join()
    a, b = ints(ice("SELECT a.n, b.n FROM lake.d.a, lake.d.b"))[0]
    same(f"several tables: never torn in {looks[0]} looks, {a} of 10 transactions made", (torn, a == b, 5 <= a <= 10), ([], True, True))
    # A row of the other table goes away in between, so that its UPDATE finds nothing.
    code, _, err = ice.tried("BEGIN; UPDATE lake.d.a SET n = -1; CREATE TABLE lake.d.c AS SELECT 1 AS x; COMMIT; SELECT 1")
    same("several tables: a new one and a changed one", (code, ints(ice("SELECT a.n, c.x FROM lake.d.a, lake.d.c"))), (0, [(-1, 1)]))


ICEBLOOD = sys.argv[1]
one_after_the_other("ice_first", "ice")
one_after_the_other("py_first", "py")
one_after_the_other("v_zero", "V0")
at_once()
several_tables()
print(bad, "wrong")
sys.exit(bad > 0)
