"""Spark's JdbcCatalog and iceblood on the same catalog in PostgreSQL: who makes the tables of the catalog, namespaces with properties, both writing at once.
tests/spark/turns.py with LAB_CATALOG=postgres has the random changes.

    spark.py ICEBLOOD        needs what tests/spark needs, and PostgreSQL's server"""
import os, sys, threading
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "spark"))
from lab import Lab

L = Lab(sys.argv[1], "postgres")
bad = 0


def same(what, got, want):
    global bad
    bad += got != want
    print("ok  " if got == want else "FAIL", what, "" if got == want else f"\n  got  {got}\n  want {want}", flush=True)


ints = lambda rows: sorted(tuple(int(v) for v in r) for r in rows)
L.spark(f"CREATE NAMESPACE s LOCATION 'file://{L.W}/elsewhere' COMMENT 'made by Spark'")
same("a namespace of Spark's", ["s"] in L.ice("SELECT schema_name FROM duckdb_schemas()"), True)
L.ice("CREATE TABLE s.t AS SELECT i AS id, 0::BIGINT AS n FROM range(10) r(i)")
same("a new table goes to the place of its namespace", all(r[0].replace("file:///", "file:/").startswith(f"file:{L.W}/elsewhere/t/") for r in L.db.sql("SELECT metadata_location FROM iceberg_tables WHERE table_name = 't'")), True)
same("Spark reads it", ints(L.spark("SELECT id, n FROM s.t")), [(i, 0) for i in range(10)])
L.spark("ALTER TABLE s.t SET TBLPROPERTIES ('write.metadata.delete-after-commit.enabled'='true', 'write.metadata.previous-versions-max'='3')")
for i in range(5): L.ice(f"INSERT INTO s.t VALUES ({100 + i}, 1)")
files = [f for f in os.listdir(f"{L.W}/elsewhere/t/metadata") if f.endswith(".metadata.json")]
same("old metadata files go where the table says so", len(files) <= 5, True)
L.spark("DELETE FROM s.t WHERE id >= 100")
L.spark("ALTER TABLE s.t RENAME TO s.r")
L.ice("ALTER TABLE s.r RENAME TO t")
L.spark("CREATE TABLE s.c USING iceberg AS SELECT 5 AS x")
L.ice("CREATE OR REPLACE TABLE s.c AS SELECT 6 AS y")
same("replaced by iceblood", [tuple(r) for r in L.spark("SELECT y FROM s.c")], [(6,)])
L.spark("CREATE OR REPLACE TABLE s.c USING iceberg AS SELECT 7 AS z")
same("replaced by Spark", ints(L.ice("SELECT z FROM s.c")), [(7,)])
L.ice("CREATE VIEW s.v AS SELECT count(*) AS c FROM s.t")
same("a view isn't among Spark's tables", sorted(r[1] for r in L.spark("SHOW TABLES IN s")), ["c", "t"])

L.spark("ALTER TABLE s.t UNSET TBLPROPERTIES ('write.metadata.delete-after-commit.enabled')")
made = []


def write(run, k, sql):
    for i in range(4):
        try: run(sql.format(id=k * 100 + i)); made.append(1)
        except RuntimeError as e: print("  told:", str(e)[:200])


ADD = "UPDATE s.t SET n = n + 1 WHERE id = 0"
PUT = "INSERT INTO s.t VALUES ({id}, 1)"
ts = [threading.Thread(target=write, args=a) for a in [(L.ice, 1, ADD), (L.ice, 2, PUT), (L.spark, 3, PUT), (L.ice, 4, ADD), (L.spark, 5, PUT)]]
for t in ts: t.start()
for t in ts: t.join()
a, b = ints(L.ice("SELECT id, n FROM s.t")), ints(L.spark("SELECT id, n FROM s.t"))
same("both see the same after writing at once", a, b)
same(f"{len(made)} changes at once, none lost and none twice", sum(n for _, n in a), len(made))
L.spark("DROP TABLE s.t PURGE")
same("dropped by Spark", ints(L.ice("SELECT count(*) FROM duckdb_tables() WHERE schema_name = 's'")), [(1,)])
L.bad += bad
L.end("iceblood and Spark:")
