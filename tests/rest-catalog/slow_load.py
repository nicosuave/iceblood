"""slow_load.py ICEBLOOD: a catalog that answers in 20 ms but leaves one load of a table waiting for 2 s. The table is asked for once more
after 200 ms and the query goes on with that answer. A catalog that is slow throughout, or refuses the second request, gets no more."""
import glob, json, os, subprocess, sys, tempfile, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BIN = os.path.abspath(sys.argv[1])
ROOT = tempfile.mkdtemp(prefix="iceblood-slow-load-")
LOG, lock, plan = [], threading.Lock(), {}


class Catalog(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    log_message = lambda *a: None

    def do_GET(self):
        code, body, wait = 200, {"defaults": {}, "overrides": {}}, plan["config"]
        if "/tables/t" in self.path:
            with lock:
                LOG.append(self.path)
                code, wait = plan["loads"][min(len(LOG), len(plan["loads"])) - 1]
            path = max(glob.glob(f"{ROOT}/s/t/metadata/v*.metadata.json"), key=lambda p: int(p.rsplit("/v", 1)[1].split(".")[0]))
            body = {"metadata-location": path, "metadata": json.load(open(path))} if code == 200 else {"error": {"message": "slow down", "type": "TooManyRequestsException", "code": code}}
        time.sleep(wait)
        b = json.dumps(body).encode()
        try:
            self.send_response(code)
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)
        except OSError:
            pass  # The other answer came first.


def ice(q, *more):
    r = subprocess.run([BIN, *more, q], capture_output=True, text=True, env={**os.environ, "HOME": ROOT, "NO_PROXY": "127.0.0.1"})
    if r.returncode:
        sys.exit(f"FAILED {q}\n{r.stderr}{r.stdout}")
    return r.stdout.split()


ice("create table s.t (x int)", "--folder", ROOT)
ice("insert into s.t values (7)", "--folder", ROOT)
server = ThreadingHTTPServer(("127.0.0.1", 0), Catalog)
server.daemon_threads = True
threading.Thread(target=server.serve_forever, daemon=True).start()
open(ROOT + "/init.sql", "w").write(f"ATTACH '' AS k (TYPE iceberg, URI 'http://127.0.0.1:{server.server_port}', AUTHORIZATION_TYPE 'none');\nUSE k.s;\n")
bad = 0
# What it is, the time of /v1/config, the loads' status and time, how many loads there may be, and the least and most seconds.
for what, config, loads, most, least, longest in [
    ("one slow load", 0.02, [(200, 2), (200, 0.02)], 2, 0.2, 1.5),
    ("the second is refused", 0.02, [(200, 1), (429, 0.02)], 2, 1, 1.9),
    ("the second is slower", 0.02, [(200, 0.5), (200, 2)], 2, 0.5, 1.5),
    ("quick", 0.02, [(200, 0.05)], 1, 0, 1),
    ("slow throughout", 0.5, [(200, 0.5)], 1, 0.5, 2),
]:
    plan.update(config=config, loads=loads)
    LOG.clear()
    at = time.time()
    got = ice("select sum(x) as n from t", "--init", ROOT + "/init.sql")[1]
    took = time.time() - at
    ok = got == "7" and len(LOG) == most and least <= took <= longest
    bad += not ok
    print("ok " if ok else "BAD", what, f"{took:.2f} s, {len(LOG)} loads", "" if got == "7" else f"answer {got}")
sys.exit(bad > 0)
