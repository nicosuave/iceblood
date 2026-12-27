"""Starts servers and runs every check in this directory. See README.md."""
import os, subprocess, sys, tempfile, time

here = os.path.dirname(os.path.abspath(__file__))
if len(sys.argv) < 2: sys.exit("usage: python run.py ICEBLOOD_BINARY [check ...]")
binary = os.path.abspath(sys.argv[1])
wanted = sys.argv[2:] or ["check", "wide", "intervals", "params", "many_queries", "cancel_joins", "crash", "hard", "stuck", "waiting", "trials", "equal", "equal_changes", "small_caches", "shared_memory", "clients", "alone", "crowded", "stalled", "full", "spool", "streaming", "greedy", "limit", "spill", "transactions", "chaos", "perf"]
tmp = tempfile.mkdtemp()
cert, key = f"{tmp}/cert.pem", f"{tmp}/key.pem"
subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-days", "1",
                "-keyout", key, "-out", cert, "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost",
                "-addext", "basicConstraints=critical,CA:FALSE"], check=True, capture_output=True)
warehouse = os.environ.setdefault("ICEBLOOD_TEST_WAREHOUSE", "/tmp/iceblood-test-warehouse")
os.environ.update(ICEBLOOD=binary, ICEBLOOD_TEST_CERT=cert)
os.environ.pop("ICEBLOOD_TOKEN", None)
if not os.path.exists(warehouse): subprocess.run([sys.executable, f"{here}/make_tables.py"], check=True)

failed = []
for name in wanted:
    print(f"== {name}", flush=True)
    servers = []
    if name not in ("stuck", "waiting", "trials", "equal", "equal_changes", "small_caches", "shared_memory", "clients", "alone", "crowded", "stalled", "full", "spool", "streaming", "greedy", "limit", "spill", "transactions", "chaos"):  # which start their own
        servers.append(subprocess.Popen([binary, "serve", "--folder", warehouse]))
    if name == "hard":
        servers.append(subprocess.Popen([binary, "serve", "--folder", warehouse, "--listen", "127.0.0.1:8443", "--cert", cert, "--key", key],
                                        env={**os.environ, "ICEBLOOD_TOKEN": "sesame"}))
    time.sleep(1.5)
    try:
        if subprocess.run([sys.executable, f"{here}/{name}.py"], timeout=300).returncode: failed.append(name)
    except subprocess.TimeoutExpired:
        failed.append(name)
    finally:
        for s in servers: s.kill()
        for s in servers: s.wait()
        time.sleep(.5)
print("failed: " + ", ".join(failed) if failed else "all passed")
sys.exit(1 if failed else 0)
