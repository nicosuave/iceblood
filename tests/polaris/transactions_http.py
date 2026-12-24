"""A transaction over HTTP that changes two tables of the catalog, which others see both of at once.

    python3 transactions_http.py ICEBLOOD

The catalog is that of ICEBERG_CATALOG_URI and what goes with it, or of the file in ICEBLOOD_INIT. Makes and drops a schema of its own. Needs pyarrow."""
import http.client, json, os, socket, subprocess, sys, time
import pyarrow as pa

PORT, S = 8134, f"transactions_http_{os.getpid()}"


def ask(path, body=b"", turn=None):
    c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=100)
    c.request("POST", path, body, {"Iceblood-Transaction": turn} if turn else {})
    r = c.getresponse()
    return r.status, r.read()


def sql(text, turn=None):
    status, data = ask("/v1/query", text.encode(), turn)
    assert status == 200, (text, data)
    return [tuple(r.values()) for r in pa.ipc.open_stream(data).read_all().to_pylist()]


p = subprocess.Popen([sys.argv[1], "serve", "--allow-writes", "--listen", f"127.0.0.1:{PORT}"])
try:
    for _ in range(100):
        if p.poll() is not None: sys.exit("the server didn't start")
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", PORT)) == 0: break
        time.sleep(.1)
    counts = f"select (select count(*) from {S}.a), (select count(*) from {S}.b)"
    sql(f"create schema {S}")
    for t in "ab": sql(f"create table {S}.{t} (k bigint)")
    for commit in (False, True):
        x = json.loads(ask("/v1/transaction")[1])["id"]
        for t in "ab": sql(f"insert into {S}.{t} values (1), (2)", x)
        assert sql(counts, x) == [(2, 2)] and sql(counts) == [(0, 0)]
        for _ in range(2): assert ask("/v1/transaction/" + ("commit" if commit else "rollback"), b"", x)[0] == 200
        assert sql(counts) == [(2, 2) if commit else (0, 0)]
    for t in "ab": sql(f"drop table {S}.{t}")
    sql(f"drop schema {S}")
    print("two tables in one transaction over HTTP: ok")
finally:
    p.kill()
    p.wait()
