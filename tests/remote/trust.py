"""Which servers iceblood trusts, by the certificates in AWS_CA_BUNDLE, over real TLS to a simulated store.

    trust.py S3SIM ICEBLOOD [ICEBLOOD2 ..]

The bundles have the right authority, others, expired ones and forged ones of the same name in different orders, with and without the system's
certificates, a pinned certificate of the server, and an authority in the middle of a chain. S3SIM is `blood build s3sim_app.main`. Needs
`cryptography` and `pyarrow`.
"""

import datetime
import os
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time

import pyarrow as pa
import pyarrow.parquet as pq
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

SIM, BUILDS = os.path.abspath(sys.argv[1]), [os.path.abspath(b) for b in sys.argv[2:]]
SYSTEM = "/etc/ssl/certs/ca-certificates.crt"
NOW = datetime.datetime.now(datetime.timezone.utc)
YEAR = datetime.timedelta(days=365)
os.chdir(tempfile.mkdtemp(prefix="trust-"))
KEYS, CERTS = {}, {}


def certificate(name, subject, by=None, host=None, expired=False, key=None):
    """Makes certificate `name`, signed by `by` or by itself. Without a host it is an authority's."""
    KEYS[name] = KEYS[key] if key else ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, subject)])
    end = NOW - YEAR if expired else NOW + YEAR
    b = x509.CertificateBuilder().subject_name(subject).issuer_name(CERTS[by].subject if by else subject).public_key(KEYS[name].public_key())
    b = b.serial_number(x509.random_serial_number()).not_valid_before(end - 2 * YEAR).not_valid_after(end)
    b = b.add_extension(x509.BasicConstraints(host is None, None), True)
    if host: b = b.add_extension(x509.SubjectAlternativeName([x509.DNSName(host)]), False)
    CERTS[name] = b.sign(KEYS[by or name], hashes.SHA256())


def pem(*names): return "".join(open(SYSTEM).read() if n == "system" else CERTS[n].public_bytes(serialization.Encoding.PEM).decode() for n in names)


def serve(to, key, *chain):
    """Takes TLS with `chain` on a port of its own, and hands what it gets to port `to`. Returns the port."""
    open("chain.pem", "w").write(pem(*chain) + KEYS[key].private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode())
    c = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    c.load_cert_chain("chain.pem")
    s = socket.create_server(("127.0.0.1", 0), backlog=512)

    def pump(a, b):
        try:
            while d := a.recv(262144): b.sendall(d)
        except OSError: pass
        for x in (a, b):
            try: x.shutdown(socket.SHUT_RDWR)
            except OSError: pass

    def one(k):
        try: t = c.wrap_socket(k, server_side=True)
        except OSError: return k.close()
        with t, socket.create_connection(("127.0.0.1", to)) as u:
            back = threading.Thread(target=pump, args=(t, u), daemon=True)
            back.start()
            pump(u, t)
            back.join()

    def accept():
        while True: threading.Thread(target=one, args=(s.accept()[0],), daemon=True).start()

    threading.Thread(target=accept, daemon=True).start()
    return s.getsockname()[1]


certificate("right", "Same CA")
certificate("forged", "Same CA")
certificate("forged too", "Same CA")
certificate("other", "Other CA")
certificate("expired", "Same CA", expired=True, key="right")
certificate("middle", "Middle CA", by="right")
certificate("server", "localhost", by="right", host="localhost")
certificate("elsewhere", "localhost", by="right", host="example.org")
certificate("deep", "localhost", by="middle", host="localhost")

os.makedirs("store/b")
pq.write_table(pa.table({"n": range(1234)}), "store/b/t.parquet")
with socket.create_server(("127.0.0.1", 0)) as free: STORE = free.getsockname()[1]
sim = subprocess.Popen([SIM, "--port", str(STORE), "store"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(0.5)
PLAIN, CHAIN, ELSEWHERE = serve(STORE, "server", "server"), serve(STORE, "deep", "deep", "middle"), serve(STORE, "elsewhere", "elsewhere")

CASES = [  # what is tried, the server, the bundle, and whether it is to be trusted
    ("right authority", PLAIN, ["right"], True),
    ("another one", PLAIN, ["other"], False),
    ("forged, of the same name", PLAIN, ["forged"], False),
    ("two forged ones", PLAIN, ["forged", "forged too"], False),
    ("forged, then right", PLAIN, ["forged", "right"], True),
    ("right, then forged", PLAIN, ["right", "forged"], True),
    ("two forged, another, right", PLAIN, ["forged", "forged too", "other", "right"], True),
    ("expired", PLAIN, ["expired"], False),
    ("expired, then right", PLAIN, ["expired", "right"], True),
    ("right, then expired", PLAIN, ["right", "expired"], True),
    ("system's only", PLAIN, ["system"], False),
    ("system's, then right", PLAIN, ["system", "right"], True),
    ("right, then system's", PLAIN, ["right", "system"], True),
    ("system's, then forged", PLAIN, ["system", "forged"], False),
    ("the server's own", PLAIN, ["server"], True),
    ("another, then the server's own", PLAIN, ["other", "server"], True),
    ("root of a chain", CHAIN, ["other", "right"], True),
    ("middle of a chain", CHAIN, ["middle"], True),
    ("forged root of a chain", CHAIN, ["forged"], False),
    ("forged root and the middle", CHAIN, ["forged", "middle"], True),
    ("another host's name", ELSEWHERE, ["right"], False),
]
bad = 0
try:
    for name, port, bundle, wanted in CASES:
        open("bundle.pem", "w").write(pem(*bundle))
        env = {k: v for k, v in os.environ.items() if "proxy" not in k.lower()}
        env |= dict(AWS_ENDPOINT_URL=f"https://localhost:{port}", AWS_ACCESS_KEY_ID="test", AWS_SECRET_ACCESS_KEY="test", AWS_REGION="us-east-1", AWS_CA_BUNDLE="bundle.pem")
        for build in BUILDS:
            p = subprocess.run([build, "--no-init", "select count(*) from 's3://b/t.parquet'"], capture_output=True, text=True, env=env, timeout=60)
            trusted = p.returncode == 0 and "1234" in p.stdout
            # A refusal has to come from the certificate, not from a broken test.
            why = "no secure connection" in p.stderr
            ok = trusted == wanted and (trusted or why)
            bad += not ok
            print("ok  " if ok else "BAD ", name, "trusted" if trusted else p.stderr.strip()[-160:], flush=True)
finally:
    sim.terminate()
print(f"{len(CASES)} bundles, {bad} wrong")
sys.exit(bad > 0)
