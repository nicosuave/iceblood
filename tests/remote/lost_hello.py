"""lost_hello.py BIN.. FOLDER SQL: a query over HTTPS, up.sh's store at port 9443, when TLS handshakes get no answer: TCP connects, and the
server never says anything. Swallows the first handshake, then every third one, and prints the longest time of 5 runs without and with that. Ends with an error
if a query takes over half a second longer for it."""
import os, socket, subprocess, sys, tempfile, threading, time
from place import TESTS

*builds, folder, sql = sys.argv[1:]


def pump(a, b):
    try:
        while d := a.recv(1 << 16):
            b.sendall(d)
    except OSError:
        pass
    for s in (a, b):
        try:
            s.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass


def relay(swallows):
    door = socket.create_server(("127.0.0.1", 0), backlog=256)
    kept = []

    def accept():
        n = 0
        while True:
            try:
                near = door.accept()[0]
            except OSError:
                return
            kept.append(near)
            n += 1
            if swallows(n):
                continue
            far = socket.create_connection(("127.0.0.1", 9443))
            for a, b in ((near, far), (far, near)):
                threading.Thread(target=pump, args=(a, b), daemon=True).start()

    threading.Thread(target=accept, daemon=True).start()
    return door


def longest(binary, swallows):
    took, said = [], set()
    for _ in range(5):
        door = relay(swallows)
        env = dict(PATH=os.environ["PATH"], HOME=tempfile.gettempdir(), AWS_ENDPOINT_URL=f"https://localhost:{door.getsockname()[1]}", AWS_CA_BUNDLE=f"{TESTS}/tls/ca.pem", AWS_ACCESS_KEY_ID="x", AWS_SECRET_ACCESS_KEY="y", AWS_REGION="us-east-1")
        start = time.time()
        r = subprocess.run([binary, "--no-init", "--folder", folder, sql], env=env, capture_output=True, text=True, timeout=120)
        took.append(time.time() - start)
        if r.returncode:
            sys.exit(r.stderr)
        said.add("\n".join(l for l in r.stdout.splitlines() if "time_us=" not in l))
        door.close()
    return max(took), said


bad = 0
for b in builds:
    usual, answer = longest(b, lambda n: False)
    for what, swallows in (("the first", lambda n: n == 1), ("every third", lambda n: n % 3 == 1)):
        t, got = longest(b, swallows)
        ok = got == answer and t < usual + 0.5
        bad += not ok
        print(f"{'ok  ' if ok else 'FAIL'} {b}: {t * 1e3:.0f} ms with {what} handshake unanswered, {usual * 1e3:.0f} ms without")
sys.exit(bad > 0)
