"""lost.py BIN: DROP and RENAME when the answer of a REST catalog is lost and another client gets in before the next try.

A catalog in this process keeps names in memory. It answers the first change with 503, after it was made or without making it, and then does
what another client would have asked for. What iceblood says has to be true: that it was made, that it wasn't, or that nobody knows."""
import glob, json, os, shutil, subprocess, sys, tempfile, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

BIN = os.path.abspath(sys.argv[1])
top = tempfile.mkdtemp(prefix="iceblood-lost-")
bad = 0


def ice(*args): return subprocess.run([BIN, "--no-init", *args], capture_output=True, text=True, stdin=subprocess.DEVNULL)


META = {}
for who in ("ours", "theirs"):
    r = ice("--folder", f"{top}/{who}", f"CREATE TABLE t AS SELECT '{who}' AS who")
    if r.returncode: sys.exit(r.stderr)
    META[who] = max(glob.glob(f"{top}/{who}/t/metadata/v*.metadata.json"))


def view(who):
    return {"view-uuid": f"00000000-0000-4000-8000-00000000000{1 + (who == 'theirs')}", "format-version": 1, "location": f"{top}/v-{who}", "current-version-id": 1, "properties": {}, "version-log": [{"timestamp-ms": 1, "version-id": 1}],
            "versions": [{"version-id": 1, "timestamp-ms": 1, "schema-id": 0, "summary": {}, "default-namespace": ["s"], "representations": [{"type": "sql", "sql": f"SELECT '{who}' AS who", "dialect": "iceblood"}]}],
            "schemas": [{"schema-id": 0, "type": "struct", "fields": [{"id": 1, "name": "who", "type": "string", "required": False}]}]}


class Catalog(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    kind, names, made, meanwhile, lose, asked, broken = "tables", {}, True, None, True, [], False

    def log_message(self, *a): pass

    def out(self, code, obj=None):
        b = b"" if obj is None else json.dumps(obj).encode()
        self.send_response(code); self.send_header("Content-Length", str(len(b))); self.send_header("Content-Type", "application/json"); self.end_headers()
        if self.command != "HEAD": self.wfile.write(b)

    def no(self, code): self.out(code, {"error": {"message": "no", "type": {404: "NoSuchTableException", 409: "AlreadyExistsException"}.get(code, "ServiceUnavailableException"), "code": code}})

    def do_GET(self):
        p = urlsplit(self.path).path.split("/")[2:]
        if p == ["config"]: return self.out(200, {"defaults": {}, "overrides": {}})
        if p == ["namespaces"]: return self.out(200, {"namespaces": [["s"]]})
        if p == ["namespaces", "s"]: return self.out(200, {"namespace": ["s"], "properties": {}})
        if p[:2] == ["namespaces", "s"] and len(p) == 3: return self.out(200, {"identifiers": [{"namespace": ["s"], "name": n} for n in Catalog.names] if p[2] == Catalog.kind else []})
        Catalog.asked.append(f"GET {p[-1]}")
        if Catalog.broken and not Catalog.lose: return self.no(503)
        if p[2] != Catalog.kind or p[3] not in Catalog.names: return self.no(404)
        who = Catalog.names[p[3]]
        if p[2] == "views": return self.out(200, {"metadata-location": f"{top}/v-{who}/1.json", "metadata": view(who), "config": {}})
        with open(META[who]) as f: self.out(200, {"metadata-location": META[who], "metadata": json.load(f), "config": {}})
    do_HEAD = do_GET

    def change(self, do):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        first, Catalog.lose = Catalog.lose, False
        r = do() if not first or Catalog.made else 503
        Catalog.asked.append(self.command)
        if first and Catalog.meanwhile:
            Catalog.meanwhile(Catalog.names)
            r = 503
        self.out(204) if r == 204 else self.no(r)

    def do_DELETE(self): self.change(lambda: 204 if Catalog.names.pop(urlsplit(self.path).path.split("/")[-1], None) else 404)

    def do_POST(self):
        def rename():
            if "t" not in Catalog.names: return 404
            if "u" in Catalog.names: return 409
            Catalog.names["u"] = Catalog.names.pop("t")
            return 204
        self.change(rename)


server = ThreadingHTTPServer(("127.0.0.1", 0), Catalog)
threading.Thread(target=server.serve_forever, daemon=True).start()


def case(what, q, made, meanwhile, says, left, start={"t": "ours"}, asked=None, broken=False):
    """`says` is made, unknown, or a part of the error. `left` are the names in the catalog after that."""
    global bad
    for kind in ("tables", "views"):
        Catalog.kind, Catalog.names, Catalog.made, Catalog.meanwhile, Catalog.lose, Catalog.asked, Catalog.broken = kind, dict(start), made, meanwhile, True, [], broken
        r = ice(f"ATTACH 'w' AS lake (TYPE iceberg, URI 'http://127.0.0.1:{server.server_address[1]}', TOKEN 'x', ALLOW_LOCAL_FILES true); {q.replace('TABLE', 'VIEW') if kind == 'views' else q}")
        ok = (r.returncode == 0 if says == "made" else r.returncode != 0 and says.replace("unknown", "may or may not") in r.stderr) and Catalog.names == left
        if asked and kind == "tables": ok = ok and Catalog.asked == asked
        bad += not ok
        print("ok  " if ok else "FAIL", f"{kind}: {what}: {r.stderr.strip() if r.returncode else 'made'}", "" if ok else f"\n  wanted {says} {left} {asked or ''}, got {Catalog.names} {Catalog.asked}", flush=True)


def nobody(names): pass
def theirs(names): names["t"] = "theirs"
def gone(names): names.pop("t", None)
def moved(names): names["v"] = names.pop("t")


DROP, RENAME = "DROP TABLE lake.s.t", "ALTER TABLE lake.s.t RENAME TO u"
case("DROP", DROP, True, None, "made", {}, asked=["GET t", "DELETE"])
case("DROP made, answer lost", DROP, True, nobody, "made", {})
case("DROP not made, answer lost", DROP, False, nobody, "made", {})
case("DROP made, answer lost, another client makes a new one", DROP, True, theirs, "made", {"t": "theirs"})
case("DROP, answer lost, and nobody can look", DROP, False, nobody, "unknown", {"t": "ours"}, broken=True)
case("RENAME", RENAME, True, None, "made", {"u": "ours"})
case("RENAME made, answer lost", RENAME, True, nobody, "made", {"u": "ours"})
case("RENAME not made, answer lost", RENAME, False, nobody, "made", {"u": "ours"})
case("RENAME made, answer lost, another client makes a new one", RENAME, True, theirs, "made", {"t": "theirs", "u": "ours"})
case("RENAME made, answer lost, another client makes a new one and drops ours", RENAME, True, lambda n: (theirs(n), n.pop("u")), "unknown", {"t": "theirs"})
case("RENAME not made, answer lost, another client drops it", RENAME, False, gone, "unknown", {})
case("RENAME not made, answer lost, another client renames it", RENAME, False, moved, "unknown", {"v": "ours"})
case("RENAME to a name that is taken", RENAME, True, None, "exists", {"t": "ours", "u": "theirs"}, start={"t": "ours", "u": "theirs"})
shutil.rmtree(top)
print(bad, "wrong")
sys.exit(bad > 0)
