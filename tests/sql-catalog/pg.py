"""A PostgreSQL server of its own for the scripts here, with SCRAM logins and TLS, and iceblood attached to a catalog in it.

Takes initdb and the like from PG_BIN, or from where Debian puts them. As root the server runs as the user postgres."""
import atexit, csv, glob, io, os, shutil, socket, subprocess, sys, tempfile

PASSWORD = "s3cr3t/p@ss:w%rd"
QUOTED = "s3cr3t%2Fp%40ss%3Aw%25rd"
BIN = os.environ.get("PG_BIN") or (sorted(glob.glob("/usr/lib/postgresql/*/bin"), key=lambda p: int(p.split("/")[4])) or [""])[-1]


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Postgres:
    def __init__(self, conf=""):
        self.dir = tempfile.mkdtemp(prefix="iceblood-pg-")
        self.port = free_port()
        self.data = f"{self.dir}/data"
        self.root = hasattr(os, "geteuid") and os.geteuid() == 0
        with open(f"{self.dir}/pw", "w") as f: f.write(PASSWORD)
        ssl = lambda *a: subprocess.run(["openssl", *a], check=True, capture_output=True, cwd=self.dir)
        ssl("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", "ca.key", "-out", "ca.pem", "-days", "2", "-subj", "/CN=iceblood tests")
        ssl("req", "-newkey", "rsa:2048", "-nodes", "-keyout", "key.pem", "-out", "cert.csr", "-subj", "/CN=localhost")
        with open(f"{self.dir}/ext", "w") as f: f.write("subjectAltName=DNS:localhost\nbasicConstraints=critical,CA:FALSE\nextendedKeyUsage=serverAuth\n")
        ssl("x509", "-req", "-in", "cert.csr", "-CA", "ca.pem", "-CAkey", "ca.key", "-CAcreateserial", "-days", "2", "-extfile", "ext", "-out", "cert.pem")
        os.chmod(f"{self.dir}/key.pem", 0o600)
        if self.root:
            for root, dirs, files in os.walk(self.dir):
                for x in [root, *(f"{root}/{n}" for n in dirs + files)]: shutil.chown(x, "postgres")
            os.chmod(self.dir, 0o755)
        self.tool("initdb", "-D", self.data, "-U", "lake", f"--pwfile={self.dir}/pw", "-A", "scram-sha-256", "--no-sync")
        with open(f"{self.data}/postgresql.conf", "a") as f:
            f.write(f"\nport={self.port}\nlisten_addresses='localhost'\nunix_socket_directories=''\nfsync=off\nssl=on\nssl_cert_file='{self.dir}/cert.pem'\n"
                    f"ssl_key_file='{self.dir}/key.pem'\nlog_statement=all\nlog_connections=on\nlog_line_prefix='%m [%p] '\n{conf}\n")
        self.start()
        atexit.register(self.end)

    def tool(self, name, *args):
        who = ["runuser", "-u", "postgres", "--"] if self.root else []
        r = subprocess.run([*who, f"{BIN}/{name}", *args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, cwd="/")
        if r.returncode: sys.exit(f"{name}: {r.stdout}")

    def start(self): self.tool("pg_ctl", "-D", self.data, "-l", f"{self.dir}/log", "-w", "start")
    def stop(self): self.tool("pg_ctl", "-D", self.data, "-m", "immediate", "-w", "stop")

    def end(self):
        try: self.stop()
        except SystemExit: pass
        shutil.rmtree(self.dir, ignore_errors=True)

    def log(self):
        with open(f"{self.dir}/log") as f: return f.read()

    def connect(self, db="postgres"):
        import psycopg2
        c = psycopg2.connect(host="localhost", port=self.port, user="lake", password=PASSWORD, dbname=db)
        c.autocommit = True
        return c

    def sql(self, q, db="postgres"):
        c = self.connect(db)
        try:
            k = c.cursor()
            k.execute(q)
            return k.fetchall() if k.description else None
        finally: c.close()

    def uri(self, db="postgres", more=""): return f"postgresql://lake:{QUOTED}@localhost:{self.port}/{db}{more}"

    def alchemy(self, db="postgres"): return f"postgresql+psycopg2://lake:{QUOTED}@localhost:{self.port}/{db}"


class Ice:
    """iceblood with a catalog attached as `lake`."""
    def __init__(self, bin, uri, place, more="", env={}):
        self.bin, self.env = os.path.abspath(bin), env
        self.attach = f"ATTACH '{place}' AS lake (TYPE iceberg, URI '{uri}'{more}); "

    def start(self, q): return subprocess.Popen([self.bin, "--no-init", self.attach + q], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env={**os.environ, **self.env})

    def tried(self, q):
        p = self.start(q)
        out, err = p.communicate()
        return p.returncode, out, err

    def __call__(self, q):
        code, out, err = self.tried(q)
        if code: raise RuntimeError(f"{q}\n{err.strip()}")
        return [tuple(r) for r in csv.reader(io.StringIO(out)) if r and not r[0].startswith("time_us")][1:]
