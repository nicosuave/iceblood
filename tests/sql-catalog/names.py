"""DROP, RENAME and CREATE SCHEMA in a PostgreSQL catalog when the connection breaks at the change, and another client gets in before the next try.
What iceblood says has to be true: that the change was made, that it wasn't, or that nobody knows.

    names.py ICEBLOOD        needs psycopg2-binary, openssl and PostgreSQL's server"""
import os, re, socket, sys, tempfile, threading
from pg import Ice, Postgres

bad = 0


class Between:
    """Passes bytes on to the server. The message that makes the change `what` final ends the connection, before the server has it or after it has
    answered: the change itself, or the COMMIT of a transaction that it is in. Then `meanwhile` runs, before new connections go through. With `over`
    there are none."""
    def __init__(self, what, after, meanwhile, over):
        self.what, self.after, self.meanwhile, self.over, self.cuts = what, after, meanwhile, over, 0
        self.free = threading.Event()
        self.free.set()
        self.s = socket.create_server(("127.0.0.1", 0))
        self.at = self.s.getsockname()[1]
        threading.Thread(target=self.take, daemon=True).start()

    def take(self):
        while True:
            try: c, _ = self.s.accept()
            except OSError: return
            threading.Thread(target=self.serve, args=(c,), daemon=True).start()

    def serve(self, c):
        self.free.wait()
        if self.cuts and self.over: return c.close()
        up = socket.create_connection(("127.0.0.1", pg.port))
        dead, answered, seen = threading.Event(), threading.Event(), False

        def back():
            try:
                while b := up.recv(65536):
                    answered.set()
                    if not dead.is_set(): c.sendall(b)
            except OSError: pass
        threading.Thread(target=back, daemon=True).start()
        try:
            while b := c.recv(65536):
                seen = seen or bool(re.search(self.what, b))
                if seen and b"BEGIN" not in b and not self.cuts:
                    self.cuts = 1
                    self.free.clear()
                    dead.set()
                    answered.clear()
                    if self.after:
                        up.sendall(b)
                        answered.wait(5)
                    break
                up.sendall(b)
        except OSError: pass
        for x in (c, up):
            try: x.shutdown(socket.SHUT_RDWR)
            except OSError: pass
            x.close()
        if dead.is_set():
            if self.meanwhile: self.meanwhile()
            self.free.set()


DROP, RENAME, SPACE, UNSPACE = rb"DELETE FROM iceberg_tables", rb"SET table_namespace", rb"INSERT INTO iceberg_namespace", rb"DELETE FROM iceberg_namespace"
OURS, THEIRS = "CREATE TABLE lake.s.t AS SELECT 'ours' AS who", "CREATE TABLE lake.s.t AS SELECT 'theirs' AS who"
n = 0


def case(what, q, cut, after, other, says, left, start=OURS, over=False):
    """`says` is made, unknown, or a part of the error. `left` is what there is then: the rows of each table, and the names of other schemas."""
    global bad, n
    n += 1
    db = f"names{n}"
    pg.sql(f"CREATE DATABASE {db}")
    direct = Ice(BIN, pg.uri(db), f"{place}/{db}")
    direct("CREATE SCHEMA lake.s; " + start)
    b = Between(cut, after, (lambda: direct(other)) if other else None, over)
    code, _, err = Ice(BIN, pg.uri(db, "?sslmode=disable").replace(str(pg.port), str(b.at)).replace("localhost", "127.0.0.1"), f"{place}/{db}").tried(q)
    b.s.close()
    now = {r[0]: direct(f"SELECT who FROM lake.s.{r[0]}")[0][0] for r in pg.sql("SELECT table_name FROM iceberg_tables", db)}
    now |= {r[0]: "schema" for r in pg.sql("SELECT namespace FROM iceberg_namespace_properties", db) if r[0] != "s"}
    ok = b.cuts == 1 and now == left and (code == 0 if says == "made" else code != 0 and says.replace("unknown", "may or may not") in err)
    bad += not ok
    print("ok  " if ok else "FAIL", f"{what}: {err.strip() if code else 'made'}", "" if ok else f"\n  wanted {says} {left}, got {now}, {b.cuts} cut", flush=True)


BIN = os.path.abspath(sys.argv[1])
pg = Postgres()
place = tempfile.mkdtemp(prefix="iceblood-names-")
drop, rename, space = "DROP TABLE lake.s.t", "ALTER TABLE lake.s.t RENAME TO u", "CREATE SCHEMA lake.s2"
case("DROP made, answer lost", drop, DROP, True, None, "made", {})
case("DROP made, answer lost, another client makes a new one", drop, DROP, True, THEIRS, "made", {"t": "theirs"})
case("DROP not made, connection lost", drop, DROP, False, None, "made", {})
case("DROP not made, connection lost, another client renames it", drop, DROP, False, "ALTER TABLE lake.s.t RENAME TO v", "no table", {"v": "ours"})
case("DROP made, and the server is gone", drop, DROP, True, None, "unknown", {}, over=True)
case("DROP VIEW made, answer lost, another client makes a new one", "DROP VIEW lake.s.t", DROP, True, THEIRS.replace("TABLE", "VIEW"), "made", {"t": "theirs"}, OURS.replace("TABLE", "VIEW"))
case("RENAME made, answer lost", rename, RENAME, True, None, "made", {"u": "ours"})
case("RENAME made, answer lost, another client makes a new one", rename, RENAME, True, THEIRS, "made", {"t": "theirs", "u": "ours"})
case("RENAME made, answer lost, another client makes a new one and drops ours", rename, RENAME, True, THEIRS + "; DROP TABLE lake.s.u", "made", {"t": "theirs"})
case("RENAME not made, connection lost", rename, RENAME, False, None, "made", {"u": "ours"})
case("RENAME not made, connection lost, another client drops it", rename, RENAME, False, "DROP TABLE lake.s.t", "no table", {})
case("RENAME not made, connection lost, another client renames it", rename, RENAME, False, "ALTER TABLE lake.s.t RENAME TO v", "no table", {"v": "ours"})
case("RENAME not made, connection lost, another client takes the new name", rename, RENAME, False, THEIRS.replace("s.t", "s.u"), "exists", {"t": "ours", "u": "theirs"})
case("RENAME made, and the server is gone", rename, RENAME, True, None, "unknown", {"u": "ours"}, over=True)
case("ALTER VIEW RENAME made, answer lost, another client makes a new one", "ALTER VIEW lake.s.t RENAME TO u", RENAME, True, THEIRS.replace("TABLE", "VIEW"), "made", {"t": "theirs", "u": "ours"}, OURS.replace("TABLE", "VIEW"))
case("CREATE SCHEMA made, answer lost", space, SPACE, True, None, "made", {"t": "ours", "s2": "schema"})
case("CREATE SCHEMA not made, connection lost", space, SPACE, False, None, "made", {"t": "ours", "s2": "schema"})
case("CREATE SCHEMA not made, connection lost, another client makes it", space, SPACE, False, space, "already", {"t": "ours", "s2": "schema"})
case("CREATE SCHEMA IF NOT EXISTS made, answer lost", "CREATE SCHEMA IF NOT EXISTS lake.s2", SPACE, True, None, "made", {"t": "ours", "s2": "schema"})
case("CREATE SCHEMA made, and the server is gone", space, SPACE, True, None, "unknown", {"t": "ours", "s2": "schema"}, over=True)
case("DROP SCHEMA made, answer lost, another client makes a new one", "DROP SCHEMA lake.s2", UNSPACE, True, space, "made", {"t": "ours", "s2": "schema"}, OURS + "; " + space)
print(bad, "wrong")
sys.exit(bad > 0)
