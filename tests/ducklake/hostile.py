"""Attaches a DuckLake catalog from PostgreSQL servers that break the protocol, lie about lengths or never finish.

    python3 tests/ducklake/hostile.py ICEBLOOD

Each has to end in an error, soon, in little memory, and without the password or the server's control characters in it.
"""
import base64, socket, struct, subprocess, sys, threading, time
from concurrent.futures import ThreadPoolExecutor

# Seconds after which a server that says nothing has gone too far.
LONG = 12



def msg(kind, body=b""): return kind.encode() + struct.pack(">I", len(body) + 4) + body
def auth(kind, body=b""): return msg("R", struct.pack(">I", kind) + body)


READY = msg("Z", b"I")
LOGGED_IN = auth(0) + READY
ROW = lambda *values: msg("D", struct.pack(">H", len(values)) + b"".join(struct.pack(">I", len(x)) + x for x in values))
COLUMNS = msg("T", struct.pack(">H", 1) + b"a\0" + b"\0" * 18)
DONE = msg("C", b"SELECT 1\0")


def take(c, n):
    out = b""
    while len(out) < n:
        d = c.recv(n - len(out))
        if not d: raise EOFError
        out += d
    return out


def receive(c, startup=False):
    head = take(c, 4 if startup else 5)
    return take(c, struct.unpack(">I", head[-4:])[0] - 4)


def before(raw, hold=0):
    """Sends `raw` in place of a login."""
    def serve(c):
        receive(c, True)
        c.sendall(raw)
        time.sleep(hold)
    return serve


def after(raw, hold=0):
    """Sends `raw` in answer to the first statement."""
    def serve(c):
        receive(c, True)
        c.sendall(LOGGED_IN)
        receive(c)
        c.sendall(raw)
        time.sleep(hold)
    return serve


def endless(c):
    after(b"")(c)
    while True: c.sendall(msg("N", b"x" * 1000) * 50)


def scram(kind):
    def serve(c):
        receive(c, True)
        c.sendall(auth(10, b"SCRAM-SHA-256\0\0"))
        nonce = receive(c).split(b"r=")[1]
        if kind == "ok early": c.sendall(LOGGED_IN)
        elif kind == "final early": c.sendall(auth(12, b"v=") + LOGGED_IN)
        else:
            rounds = b"4000000000" if kind == "rounds" else b"4096"
            c.sendall(auth(11, b"r=" + nonce + b"x,s=" + base64.b64encode(b"salt") + b",i=" + rounds))
            receive(c)
            c.sendall({"wrong signature": auth(12, b"v=" + base64.b64encode(b"x" * 32)) + LOGGED_IN, "no signature": auth(12) + LOGGED_IN,
                       "skipped": LOGGED_IN, "again": auth(10, b"SCRAM-SHA-256\0\0")}.get(kind, b""))
        receive(c)
    return serve


SERVERS = {
    "huge length before the login": before(b"R\xff\xff\xff\xf0abc", 1),
    "huge length after it": after(b"D\xff\xff\xff\xf0abc", 1),
    "1 GB announced and not sent": after(COLUMNS + b"D\x3f\xff\xff\xf0abc", LONG),
    "length too short": after(b"T\0\0\0\1"),
    "row without columns": after(ROW(b"x") + DONE + READY),
    "row too wide": after(COLUMNS + ROW(b"x", b"y") + DONE + READY),
    "not UTF-8": after(COLUMNS + ROW(b"\xff") + DONE + READY),
    "no end": after(COLUMNS + ROW(b"x") + DONE),
    "too few answers": after(COLUMNS + ROW(b"x") + DONE + READY),
    "fatal error": after(msg("E", b"SFATAL\0VFATAL\0C57P01\0Mbye\x1b[2J\0\0")),
    "error without an end": after(msg("E", b"SERROR\0C42P01\0Mnope\0\0")),
    "hangs up": after(b""),
    "silent after the login": after(b"", LONG),
    "wants a COPY": after(msg("G", b"\0\0\0"), 1),
    "silent before the login": before(b"", LONG),
    "ready without a login": before(READY),
    "speaks HTTP": before(b"HTTP/1.1 400 Bad Request\r\n\r\n"),
    "GSSAPI": before(auth(7)),
    "endless notices": endless,
    **{"SCRAM " + k: scram(k) for k in ["ok early", "final early", "wrong signature", "no signature", "skipped", "rounds", "again"]},
}


def ask(iceblood, name):
    s = socket.create_server(("127.0.0.1", 0))

    def serve():
        c, _ = s.accept()
        try: SERVERS[name](c)
        except (OSError, EOFError): pass
        c.close()

    threading.Thread(target=serve, daemon=True).start()
    place = f"ducklake:postgres:host=127.0.0.1 port={s.getsockname()[1]} user=u password=TOPSECRET sslmode=disable connect_timeout=2"
    began = time.time()
    try: p = subprocess.run(["bash", "-c", 'ulimit -v 4000000; exec "$0" --no-init --memory 500 "$1"', iceblood, f"SET max_execution_time = 4000; ATTACH '{place}' AS lake (TYPE ducklake); SELECT * FROM lake.t"], capture_output=True, text=True, timeout=LONG)
    except subprocess.TimeoutExpired: return False, f"BAD  {name}: no end after {LONG} s"
    said, took = (p.stdout + p.stderr).strip(), time.time() - began
    ok = p.returncode == 1 and said.startswith("iceblood: ") and "TOPSECRET" not in said and "\x1b" not in said
    return ok, f"{'ok  ' if ok else 'BAD '} {took:4.1f} s, {name}: {said[:200]}"


def main():
    with ThreadPoolExecutor(8) as pool: all_ = list(pool.map(lambda name: ask(sys.argv[1], name), SERVERS))
    for _, line in all_: print(line)
    print(f"{len(all_)} servers, {sum(not ok for ok, _ in all_)} bad")
    raise SystemExit(any(not ok for ok, _ in all_))


if __name__ == "__main__":
    main()
