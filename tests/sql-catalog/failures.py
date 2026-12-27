"""A catalog in PostgreSQL when things go wrong: answers that get lost, servers that aren't there, logins that fail, users who may only read.
And what is never to be seen: a password, or a connection that no query needed.

    failures.py ICEBLOOD        needs psycopg2-binary, openssl and PostgreSQL's server"""
import os, re, socket, subprocess, sys, tempfile, threading, time
from pg import PASSWORD, QUOTED, Ice, Postgres, free_port

bad = 0
said = []


def check(what, ok, more=""):
    global bad
    bad += not ok
    print("ok  " if ok else "FAIL", what, "" if ok else f"\n  {more}", flush=True)


class Between:
    """Passes bytes on to the server. The first message to it that matches `cut` ends the connection: before the server has it, or `after` it
    has answered. Then `next` more connections are refused."""
    def __init__(self, port, cut=None, after=True, next=0):
        self.port, self.cut, self.after, self.next, self.count, self.cuts = port, cut, after, next, 0, 0
        self.s = socket.create_server(("127.0.0.1", 0))
        self.at = self.s.getsockname()[1]
        threading.Thread(target=self.take, daemon=True).start()

    def take(self):
        while True:
            try: c, _ = self.s.accept()
            except OSError: return
            self.count += 1
            if self.cuts and self.next > 0:
                self.next -= 1
                c.close()
                continue
            threading.Thread(target=self.serve, args=(c,), daemon=True).start()

    def serve(self, c):
        up = socket.create_connection(("127.0.0.1", self.port))
        dead = threading.Event()

        def back():
            try:
                while b := up.recv(65536):
                    if dead.is_set(): break
                    c.sendall(b)
            except OSError: pass
            for x in (c, up):
                try: x.shutdown(socket.SHUT_RDWR)
                except OSError: pass
        threading.Thread(target=back, daemon=True).start()
        try:
            while b := c.recv(65536):
                if self.cut and re.search(self.cut, b) and not self.cuts:
                    self.cuts += 1
                    dead.set()
                    if self.after:
                        up.sendall(b)
                        time.sleep(0.3)
                    break
                up.sendall(b)
        except OSError: pass
        for x in (c, up):
            try: x.shutdown(socket.SHUT_RDWR)
            except OSError: pass


def tried(ice, q):
    r = ice.tried(q)
    said.append(r[1] + r[2])
    return r


def lost_answers():
    n = 0
    for i, (what, q, look, cut, want) in enumerate([
        ("INSERT", "INSERT INTO lake.l.t VALUES (2)", "SELECT count(*) FROM lake.l.t", rb"UPDATE iceberg_tables", "2"),
        ("UPDATE", "UPDATE lake.l.t SET id = id + 1", "SELECT sum(id) FROM lake.l.t", rb"UPDATE iceberg_tables", "2"),
        ("CREATE TABLE AS", "CREATE TABLE lake.l.u AS SELECT 5 AS x", "SELECT x FROM lake.l.u", rb"INSERT INTO iceberg_tables", "5"),
        ("CREATE VIEW", "CREATE VIEW lake.l.v AS SELECT 6 AS x", "SELECT x FROM lake.l.v", rb"INSERT INTO iceberg_tables", "6"),
        ("CREATE SCHEMA", "CREATE SCHEMA IF NOT EXISTS lake.l2", "SELECT count(*) FROM duckdb_schemas() WHERE schema_name = 'l2'", rb"INSERT INTO iceberg_namespace", "1"),
        ("DROP TABLE", "DROP TABLE lake.l.t", "SELECT count(*) FROM duckdb_tables() WHERE schema_name = 'l'", rb"DELETE FROM iceberg_tables", "0"),
        ("RENAME", "ALTER TABLE lake.l.t RENAME TO r", "SELECT count(*) FROM lake.l.r", rb"SET table_namespace", "1"),
        ("COMMIT of two tables", "BEGIN; INSERT INTO lake.l.t VALUES (2); INSERT INTO lake.l.w VALUES (2); COMMIT", "SELECT count(*) FROM lake.l.t, lake.l.w", rb"COMMIT", "4"),
        ("BEGIN of two tables", "BEGIN; INSERT INTO lake.l.t VALUES (2); INSERT INTO lake.l.w VALUES (2); COMMIT", "SELECT count(*) FROM lake.l.t, lake.l.w", rb"BEGIN", "4"),
    ]):
        for after in (True, False):
            for refused in (0, 2):
                n += 1
                db = f"lost{n}"
                pg.sql(f"CREATE DATABASE {db}")
                direct = Ice(BIN, pg.uri(db), place + "/" + db)
                direct("CREATE SCHEMA lake.l; CREATE TABLE lake.l.t AS SELECT 1::BIGINT AS id" + ("; CREATE TABLE lake.l.w AS SELECT 1::BIGINT AS id" if "two" in what else ""))
                b = Between(pg.port, cut, after, refused)
                code, _, err = tried(Ice(BIN, pg.uri(db, "?sslmode=disable").replace(str(pg.port), str(b.at)).replace("localhost", "127.0.0.1"), place + "/" + db), q)
                got = direct.tried(look)
                now = got[1].split("\n")[1] if got[0] == 0 else "none"
                # Told that it was made, it was. Told that nobody knows, either. Told that it failed, it wasn't.
                ok = b.cuts == 1 and (now == want if code == 0 else "may have" in err or "know" in err or "unknown" in err or now != want)
                check(f"{what}, connection lost {'after' if after else 'before'} the server had it, {refused} refused after that: {'made' if code == 0 else err.strip()[:150]}", ok, f"cuts {b.cuts}, code {code}, now {now}, wanted {want}; {err} {got[2]}")
                b.s.close()


def only_when_needed():
    b = Between(pg.port)
    uri = pg.uri("postgres").replace(str(pg.port), str(b.at)).replace("localhost", "127.0.0.1")
    ice = Ice(BIN, uri, place)
    ice("SELECT 1; SELECT name FROM duckdb_secrets(); CREATE TEMP TABLE x AS SELECT 1 AS y; SELECT * FROM x")
    check("ATTACH and queries without its tables contact nobody", b.count == 0, f"{b.count} connections")
    ice("SELECT 1; SELECT count(*) FROM duckdb_tables() WHERE schema_name = 'q'; SELECT 2; SELECT count(*) FROM duckdb_schemas()")
    check("queries that need it share one connection", b.count == 1, f"{b.count} connections")


def logins():
    pg.sql("CREATE DATABASE logins")
    uri = pg.uri("logins")
    ice = Ice(BIN, uri, place + "/logins")
    ice("CREATE SCHEMA lake.s; CREATE TABLE lake.s.t AS SELECT 1 AS x")
    q = "SELECT x FROM lake.s.t"
    good = lambda r: r[0] == 0 and r[1].split("\n")[1] == "1"
    ca = f"{pg.dir}/ca.pem"
    at = f"localhost:{pg.port}/logins"
    for what, u in [("postgres://", uri.replace("postgresql:", "postgres:")), ("PyIceberg's URI", uri.replace("postgresql:", "postgresql+psycopg2:")), ("JDBC's URI", f"jdbc:postgresql://{at}?user=lake&password={QUOTED}"),
                    ("TLS required", uri + "?sslmode=require"), ("TLS verified", f"{uri}?sslmode=verify-full&sslrootcert={ca}"), ("no TLS", uri + "?sslmode=disable")]:
        r = tried(Ice(BIN, u, ""), q)
        check(f"login: {what}", good(r), r)
    r = tried(Ice(BIN, uri + "?sslmode=verify-full", ""), q)
    check("login: a certificate that nobody vouches for", r[0] != 0 and "certificate" in r[2], r)
    r = tried(Ice(BIN, uri.replace(QUOTED, "wrong" + QUOTED), ""), q)
    check("login: a wrong password", r[0] != 0 and "28P01" in r[2], r)
    r = tried(Ice(BIN, uri.replace(f":{pg.port}", f":{free_port()}"), ""), q)
    check("login: no server", r[0] != 0, r)
    for u in [uri.replace("%2F", "/"), uri + "?what=1", uri.replace(f":{pg.port}", ":port"), uri + "?sslmode=maybe"]:
        r = tried(Ice(BIN, u, ""), q)
        check("login: a URI that can't be read", r[0] != 0, r)
    parts = f"HOST 'localhost', PORT {pg.port}, DATABASE 'logins', USER 'lake', PASSWORD '{PASSWORD}'"

    def plain(text, env={}):
        r = subprocess.run([BIN, "--no-init", text], capture_output=True, text=True, env={**os.environ, **env})
        said.append(r.stdout + r.stderr)
        return r.returncode, r.stdout, r.stderr
    secret = f"CREATE SECRET pg (TYPE postgres, {parts}); "
    for what, text, env in [
        ("a secret that is named", f"{secret}ATTACH '' AS lake (TYPE iceberg, SECRET pg); {q}", {}),
        ("a secret for a URI without a login", f"{secret}ATTACH '' AS lake (TYPE iceberg, URI 'postgresql://{at}'); {q}", {}),
        ("a secret beside one for a REST catalog", f"CREATE SECRET (TYPE iceberg, TOKEN 'rest-token'); {secret}ATTACH '' AS lake (TYPE iceberg, URI 'postgresql://{at}'); {q}", {}),
        ("a password from getenv", f"ATTACH '' AS lake (TYPE iceberg, SECRET pg); {q}", None),
        ("libpq's variables", f"ATTACH '' AS lake (TYPE iceberg, URI 'postgresql://'); {q}", {"PGHOST": "localhost", "PGPORT": str(pg.port), "PGUSER": "lake", "PGPASSWORD": PASSWORD, "PGDATABASE": "logins"}),
        ("ICEBERG_CATALOG_URI", "SELECT x FROM lake.s.t", {"ICEBERG_CATALOG_URI": uri, "ICEBERG_CATALOG_NAME": "lake"}),
    ]:
        if env is None:
            env = {"LAKE_PW": PASSWORD}
            text = secret.replace(f"'{PASSWORD}'", "getenv('LAKE_PW')") + text
        if what.startswith("ICEBERG"): text = "SELECT x FROM s.t"
        r = plain(text, env)
        check(f"login: {what}", good(r), r)
    r = plain(f"{secret}ATTACH '' AS lake (TYPE iceberg, URI 'postgresql://127.0.0.1:{pg.port}/logins'); {q}", {"PGUSER": "lake"})
    check("login: a secret of another host isn't used", r[0] != 0, r)
    r = plain(f"{secret}ATTACH '' AS lake (TYPE iceberg, URI 'https://localhost:1'); SELECT 1")
    check("login: a REST catalog doesn't take a secret of TYPE postgres", r[0] == 0, r)
    r = plain(f"{secret}ATTACH '' AS lake (TYPE iceberg, SECRET pg); FROM duckdb_secrets(); FROM duckdb_databases(); EXPLAIN {q}; EXPLAIN ANALYZE {q}; SHOW ALL TABLES")
    check("secrets and plans are shown", r[0] == 0 and "redacted" in r[1], r)
    for more in ["TOKEN 'x'", "AUTHORIZATION_TYPE 'none'", "PURGE_REQUESTED true", "CATALOG_NAME ''", "NOPE 1"]:
        r = tried(Ice(BIN, uri, "", ", " + more), "SELECT 1")
        check(f"refused: {more}", r[0] != 0, r)
    for where in ["relative/path", uri]:
        r = tried(Ice(BIN, uri, where), "SELECT 1")
        check("refused: a place that is no place", r[0] != 0, r)


def who_may_what():
    pg.sql("CREATE DATABASE rights")
    ice = Ice(BIN, pg.uri("rights"), place + "/rights")
    ro = Ice(BIN, pg.uri("rights"), place + "/rights", ", READ_ONLY")
    r = tried(ro, "SELECT count(*) FROM duckdb_tables()")
    check("READ_ONLY on a database without the tables: empty, and none are made", r[0] == 0 and pg.sql("SELECT to_regclass('iceberg_tables')", "rights") == [(None,)], r)
    ice("CREATE SCHEMA lake.s; CREATE TABLE lake.s.t AS SELECT 1 AS x")
    for q in ["INSERT INTO lake.s.t VALUES (2)", "CREATE TABLE lake.s.u (x INT)", "DROP TABLE lake.s.t", "CREATE SCHEMA lake.z", "CREATE VIEW lake.s.v AS SELECT 1", "ALTER TABLE lake.s.t RENAME TO q", "DROP SCHEMA lake.s"]:
        r = tried(ro, q)
        check(f"READ_ONLY: {q}", r[0] != 0 and "READ_ONLY" in r[2], r)
    pg.sql(f"CREATE ROLE reader LOGIN PASSWORD 'other-pw'; GRANT SELECT ON iceberg_tables, iceberg_namespace_properties TO reader", "rights")
    u = pg.uri("rights").replace(f"lake:{QUOTED}", "reader:other-pw")
    r = tried(Ice(BIN, u, place + "/rights"), "SELECT x FROM lake.s.t")
    check("a user who may only read: reads", r[0] == 0, r)
    r = tried(Ice(BIN, u, place + "/rights"), "INSERT INTO lake.s.t VALUES (2)")
    files = [f for d, _, fs in os.walk(place + "/rights/s/t") for f in fs]
    check("a user who may only read: the database's own words, and no file is left", r[0] != 0 and "permission denied" in r[2] and len([f for f in files if f.endswith(".json")]) == 1, (r, files))
    odd = "it''s \\ \"odd\""
    ice(f"CREATE SCHEMA lake.\"o'b\\\"; CREATE TABLE lake.\"o'b\\\".\"t';--\" AS SELECT 3 AS x")
    r = tried(ice, "SELECT x FROM lake.\"o'b\\\".\"t';--\"")
    check("quotes and backslashes in names", r[0] == 0 and r[1].split("\n")[1] == "3", r)
    # Somebody holds the row for a moment.
    k = pg.connect("rights")
    k.autocommit = False
    k.cursor().execute("SELECT * FROM iceberg_tables FOR UPDATE")
    p = ice.start("INSERT INTO lake.s.t VALUES (2)")
    time.sleep(1)
    waits = p.poll() is None
    k.rollback()
    k.close()
    out, err = p.communicate()
    check("a commit waits for a row that is locked", waits and p.returncode == 0, err)
    # The server starts again between two statements of a session.
    s = subprocess.Popen([BIN, "--no-init"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    s.stdin.write(ice.attach + "\nSELECT count(*) AS c1 FROM lake.s.t;\n"); s.stdin.flush()
    time.sleep(1)
    pg.stop(); pg.start()
    s.stdin.write("INSERT INTO lake.s.t VALUES (3);\nSELECT count(*) AS c2 FROM lake.s.t;\n"); s.stdin.close()
    out = s.stdout.read(); s.wait()
    check("a session goes on after the server started again", "3" in out.split("c2")[-1] and "rror" not in out, out)


BIN = os.path.abspath(sys.argv[1])
pg = Postgres()
place = tempfile.mkdtemp(prefix="iceblood-failures-")
for part in [only_when_needed, logins, who_may_what, lost_answers]:
    if len(sys.argv) < 3 or part.__name__ in sys.argv[2:]: part()
everything = "\n".join(said)
check(f"no password in {len(everything)} characters of output", not any(p in everything for p in (PASSWORD, QUOTED, "s3cr3t", "other-pw", "w%rd", "w%25rd")), [l for l in everything.split("\n") if "s3cr3t" in l or "rd@" in l][:5])
print(bad, "wrong")
sys.exit(bad > 0)
