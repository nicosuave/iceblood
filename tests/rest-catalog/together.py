"""together.py ICEBLOOD: a query's tables are loaded from the catalog in one round trip, each once, whether it reads them as they are,
at a snapshot, a time, a branch or a tag. Runs a catalog that answers late and notes how many requests overlap."""
import glob, json, os, re, subprocess, sys, tempfile, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BIN = os.path.abspath(sys.argv[1])
ROOT = tempfile.mkdtemp(prefix="iceblood-together-")
DELAY = .3
LOG, lock, now = [], threading.Lock(), [0]


def newest(t):
    return max(glob.glob(f"{ROOT}/s/{t}/metadata/v*.metadata.json"), key=lambda p: int(re.search(r"v(\d+)", os.path.basename(p))[1]))


class Catalog(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    log_message = lambda *a: None

    def do_GET(self):
        with lock:
            now[0] += 1
            LOG.append((self.path, now[0]))
        time.sleep(DELAY)
        m = re.fullmatch(r"/v1/namespaces/s/tables/(\w+)\?snapshots=(refs|all)", self.path)
        code, body = 200, {"defaults": {}, "overrides": {}}
        if m and os.path.isdir(f"{ROOT}/s/{m[1]}"):
            md = json.load(open(newest(m[1])))
            if m[2] == "refs":
                named = {r["snapshot-id"] for r in md["refs"].values()}
                md["snapshots"] = [s for s in md["snapshots"] if s["snapshot-id"] in named]
            body = {"metadata-location": newest(m[1]), "metadata": md}
        elif not self.path.startswith("/v1/config"):
            code, body = 404, {"error": {"message": "no such table", "type": "NoSuchTableException", "code": 404}}
        b = json.dumps(body).encode()
        with lock:
            now[0] -= 1
        self.send_response(code)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)


def ice(q, *more, ok=True):
    r = subprocess.run([BIN, *more, q], capture_output=True, text=True, env={**os.environ, "HOME": ROOT, "NO_PROXY": "127.0.0.1"})
    if (r.returncode == 0) != ok:
        sys.exit(f"{'FAILED' if ok else 'DID NOT FAIL'} {q}\n{r.stderr}{r.stdout}")
    return r.stdout.split() if ok else r.stderr


TABLES = ["a", "b", "c", "d"]
first = {}
for i, t in enumerate(TABLES):
    ice(f"create table s.{t} (x int)", "--folder", ROOT)
    ice(f"insert into s.{t} values ({i + 1})", "--folder", ROOT)
    first[t] = json.load(open(newest(t)))["current-snapshot-id"]
    ice(f"alter table s.{t} create tag old", "--folder", ROOT)
    ice(f"insert into s.{t} values (100)", "--folder", ROOT)

server = ThreadingHTTPServer(("127.0.0.1", 0), Catalog)
threading.Thread(target=server.serve_forever, daemon=True).start()
open(ROOT + "/init.sql", "w").write(f"ATTACH '' AS k (TYPE iceberg, URI 'http://127.0.0.1:{server.server_port}', AUTHORIZATION_TYPE 'none');\nUSE k.s;\n")
version = lambda t: f"{t} at (version => {first[t]})"
total = lambda froms: "select " + " + ".join(f"(select sum(x) from {f})" for f in froms) + " as n"
CASES = [
    ("as they are", total(TABLES), "410", 4),
    ("joined", "select count(*) as n from a, b, c, d", "16", 4),
    ("snapshots", total(map(version, TABLES)), "10", 4),
    ("snapshots in WITH", "with " + ", ".join(f"q{t} as (select * from {version(t)})" for t in TABLES) + " select count(*) as n from qa, qb, qc, qd", "1", 4),
    ("tags", total(f"{t} at (tag => 'old')" for t in TABLES), "10", 4),
    ("one table, three times", total([version("a"), version("a"), f"a at (version => 'main')"]), "103", 1),
    ("a tag and a snapshot", total(["a at (tag => 'old')", version("a"), version("b")]), "4", 3),
]
bad = 0
for what, q, want, loads in CASES:
    LOG.clear()
    got = ice(q, "--init", ROOT + "/init.sql")[1]
    asked = [n for p, n in LOG if "/tables/" in p]
    ok = got == want and len(asked) == loads and max(asked) == loads
    bad += not ok
    print("ok " if ok else "BAD", what, "" if ok else f"answer {got}, not {want}; {len(asked)} loads, not {loads}; {max(asked)} at once")
said = ice(total([version("a"), "nowhere at (version => 1)"]), "--init", ROOT + "/init.sql", ok=False)
if "nowhere" not in said:
    bad += 1
    print("BAD missing table:", said)
sys.exit(bad > 0)
