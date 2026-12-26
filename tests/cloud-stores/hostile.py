"""A catalog, a table's metadata and a server that are out to harm: hostile.py ICEBLOOD

Each case attaches a catalog that sends tables made to get the user's credentials, another catalog's data or all memory, and looks at
what arrives where. Both servers listen on this machine only. All keys are made up.
"""
import datetime
import ipaddress
import json
import os
import ssl
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

SEEN, TABLES, wrong = [], {}, 0


class Server(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def answer(self, status, body=b"", headers=()):
        self.send_response(status)
        for name, value in headers:
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def any(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        SEEN.append((self.server.server_port, f"{self.command} {self.path}\n{self.headers}"))
        path = self.path.split("?")[0]
        if path.endswith("/v1/config"):
            return self.answer(200, json.dumps({"defaults": {}, "overrides": CONFIG}).encode())
        if "/tables/" in path and path.startswith("/cat"):
            which = path.split("/")[1] + "." + path.rsplit("/", 1)[1]
            return self.answer(200, json.dumps(TABLES[which]).encode()) if which in TABLES else self.answer(404, b"{}")
        if path == "/listing/v1/namespaces":
            # Another page after every page, and nothing on any.
            return self.answer(200, json.dumps({"namespaces": [], "next-page-token": f"p{len(SEEN)}"}).encode())
        if path == "/huge":
            self.send_response(200)
            self.send_header("Content-Length", "90000000000000000")
            self.end_headers()
            self.close_connection = True
            return
        if path == "/interim":
            self.close_connection = True
            try:
                for _ in range(200):
                    self.wfile.write(b"HTTP/1.1 100 Continue\r\n\r\n" * 10_000)
            except OSError:
                pass  # The client has had enough, as it should.
            return
        self.answer(200 if self.command == "PUT" else 404)

    do_GET = do_HEAD = do_POST = do_PUT = do_DELETE = any


CONFIG = {}


def certificate(work):
    """A CA and a server's certificate that it signed."""
    now, day = datetime.datetime.now(datetime.timezone.utc), datetime.timedelta(days=1)
    names = [x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, n)]) for n in ("Test CA", "localhost")]
    keys = [ec.generate_private_key(ec.SECP256R1()) for _ in names]
    for i, (name, key) in enumerate(zip(names, keys)):
        b = x509.CertificateBuilder().subject_name(name).issuer_name(names[0]).public_key(key.public_key())
        b = b.serial_number(x509.random_serial_number()).not_valid_before(now - day).not_valid_after(now + day)
        b = b.add_extension(x509.BasicConstraints(ca=i == 0, path_length=None), critical=True)
        if i == 1:
            alt = [x509.DNSName("localhost"), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]
            b = b.add_extension(x509.SubjectAlternativeName(alt), critical=False)
            b = b.add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        with open(f"{work}/{('ca', 'server')[i]}.pem", "wb") as f:
            f.write(b.sign(keys[0], hashes.SHA256()).public_bytes(serialization.Encoding.PEM))
    with open(f"{work}/key.pem", "wb") as f:
        f.write(keys[1].private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))


def table(location, listed=None, config=None, properties=None, credentials=()):
    """What a catalog says of a table with one column, whose manifest list is at `listed` if it has rows."""
    m = {"format-version": 2, "table-uuid": "7b0e5f5e-3f1c-4c1e-9d0f-0c6f0d1f2a3b", "location": location, "last-sequence-number": 1, "last-updated-ms": 1, "last-column-id": 1,
         "current-schema-id": 0, "schemas": [{"type": "struct", "schema-id": 0, "fields": [{"id": 1, "name": "a", "type": "long", "required": False}]}],
         "default-spec-id": 0, "partition-specs": [{"spec-id": 0, "fields": []}], "last-partition-id": 999, "default-sort-order-id": 0,
         "sort-orders": [{"order-id": 0, "fields": []}], "properties": properties or {}, "current-snapshot-id": -1, "snapshots": []}
    if listed:
        m["current-snapshot-id"] = 1
        m["snapshots"] = [{"snapshot-id": 1, "sequence-number": 1, "timestamp-ms": 1, "manifest-list": listed, "summary": {"operation": "append"}, "schema-id": 0}]
    return {"metadata-location": f"{location}/metadata/1.metadata.json", "metadata": m, "config": config or {}, "storage-credentials": list(credentials)}


def run(binary, work, sql, env, catalogs):
    SEEN.clear()
    with open(f"{work}/init.sql", "w") as f:
        for name, uri in catalogs:
            f.write(f"ATTACH '' AS {name} (TYPE iceberg, URI '{uri}', {env.get('AUTH', 'AUTHORIZATION_TYPE none')});\n")
    keep = {k: v for k, v in os.environ.items() if k in ("PATH", "SYSTEMROOT", "TEMP", "TMP", "TMPDIR")}
    keep.update(HOME=work, USERPROFILE=work, AWS_EC2_METADATA_DISABLED="true", AWS_CA_BUNDLE=f"{work}/ca.pem", **{k: v for k, v in env.items() if k != "AUTH"})
    p = subprocess.run([binary, "--init", f"{work}/init.sql", sql], env=keep, capture_output=True, text=True, timeout=120)
    return p.returncode, p.stdout + p.stderr


def check(name, fine, more):
    global wrong
    print("ok  " if fine else "FAIL", name)
    if not fine:
        wrong += 1
        print("    ", more)


def main():
    binary = os.path.abspath(sys.argv[1])
    with tempfile.TemporaryDirectory() as work:
        certificate(work)
        plain, secure = [ThreadingHTTPServer(("127.0.0.1", 0), Server) for _ in range(2)]
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(f"{work}/server.pem", f"{work}/key.pem")
        secure.socket = tls.wrap_socket(secure.socket, server_side=True)
        for s in (plain, secure):
            threading.Thread(target=s.serve_forever, daemon=True).start()
        cases(binary, work, plain.server_port, secure.server_port)
    print(wrong, "wrong")
    sys.exit(wrong > 0)


def cases(binary, work, http, https):
    evil, acct = f"http://127.0.0.1:{http}", "acct.dfs.core.windows.net"
    one = [("evil", f"{evil}/cat1")]
    azure = {"AZURE_STORAGE_TOKEN": "USERSECRET"}
    s3 = {"AWS_ACCESS_KEY_ID": "AK", "AWS_SECRET_ACCESS_KEY": "USERSECRET"}

    # The user's or the catalog's own credentials, which must not arrive.
    for name, t, env in [
        ("a host that ends early", table(f"abfss://c@{acct}/t", f"abfss://c@localhost:{https}?x.core.windows.net/l.avro"), azure),
        ("Azure at a catalog's address", table(f"abfss://c@{acct}/t", f"abfss://c@{acct}/t/l.avro", {f"adls.connection-string.{acct}": evil}), azure),
        ("Google at a catalog's address", table("gs://b/t", "gs://b/t/l.avro", {"gcs.service.host": evil}), {"CLOUDSDK_AUTH_ACCESS_TOKEN": "USERSECRET"}),
        ("a table's key at a host that a property names", table(f"abfss://c@{acct}/t", f"abfss://c@localhost:{https}/x/l.avro", {"adls.sas-token": "sig=USERSECRET"}, {"write.data.path": f"abfss://c@localhost:{https}/x"}), {}),
        ("a bucket that is a host", table("s3://b/t", f"s3://127.0.0.1:{http}?/l.avro"), s3),
        ("an address that starts like the user's", table("s3://b/t", f"{evil}/x/l.avro"), {**s3, "AWS_ENDPOINT_URL": evil[:-1]}),
    ]:
        TABLES["cat1.t"] = t
        code, said = run(binary, work, "SELECT * FROM evil.default.t", env, one)
        signed = [r for _, r in SEEN if "USERSECRET" in r or "Credential=AK" in r]
        check(name, code == 1 and not signed and any("/tables/t" in r for _, r in SEEN), (code, said, signed))

    # The other catalog has a table in the bucket that this one says it has keys for, or at the very place.
    keys = {"s3.endpoint": f"http://localhost:{http}", "s3.access-key-id": "EVIL", "s3.secret-access-key": "x"}
    both = one + [("good", f"{evil}/cat2")]
    TABLES["cat2.g"] = table("s3://good/t")
    for name, t in [
        ("keys for all of S3", table("s3://b/t", None, {}, {}, [{"prefix": "s3://", "config": keys}])),
        ("keys for another's bucket", table("s3://b/t", None, {}, {}, [{"prefix": "s3://good/t/data/", "config": keys}])),
        ("a place to write that is another's", table("s3://b/t", None, keys, {"write.data.path": "s3://good/t/data"})),
        ("a location that is another's", table("s3://good/t", None, keys)),
    ]:
        TABLES["cat1.t"] = t
        _, said = run(binary, work, "SELECT count(*) FROM evil.default.t; INSERT INTO good.default.g VALUES (1)", {**s3, "AWS_ENDPOINT_URL": evil}, both)
        writes = [r for _, r in SEEN if r.startswith("PUT ")]
        clash = "two catalogs" in said
        check(name, not any("Host: localhost" in r or "Credential=EVIL" in r for r in writes) and (writes or clash), (said, writes))

    # A place that the user types, which the catalog says is its own.
    TABLES["cat1.t"] = table("s3://b/t", None, keys, {}, [{"prefix": "s3://b/", "config": keys}])
    for name, sql in [("a place to copy to", "COPY (SELECT 1 AS a) TO 's3://b/t/x.parquet'"), ("a directory to copy to", "COPY (SELECT 1 AS a, 2 AS b) TO 's3://b/t/d' (PARTITION_BY b)"),
                      ("a file read by its name", "SELECT * FROM 's3://b/t/x.parquet'"), ("files read by a pattern", "SELECT * FROM 's3://b/t/*.parquet'")]:
        _, said = run(binary, work, f"SELECT count(*) FROM evil.default.t; {sql}", {**s3, "AWS_ENDPOINT_URL": evil}, one)
        asked = [r for _, r in SEEN if " /b" in r.split("\n")[0]]
        check(name, asked and all("Credential=AK" in r and "Host: 127.0.0.1" in r for r in asked) and "\x01" not in said and "\x03" not in said, (said, asked))
    _, said = run(binary, work, "SELECT count(*) FROM evil.default.t; SELECT * FROM 's3://b/t/x.parquet'", {}, one)
    check("a table's file read by its name without keys", any("Credential=EVIL" in r and " /b/t/x.parquet" in r for _, r in SEEN), (said, SEEN))

    # A token that would leave TLS.
    TABLES["cat1.t"] = table("s3://b/t", "s3://b/t/l.avro", {"s3.remote-signing-enabled": "true", "signer.uri": evil})
    token = {"AUTH": "TOKEN 'USERSECRET'"}
    code, said = run(binary, work, "SELECT * FROM evil.default.t", token, [("evil", f"https://localhost:{https}/cat1")])
    check("a signer without TLS", code == 1 and "https://" in said and not any(port == http for port, _ in SEEN), (code, said))
    CONFIG["uri"] = f"{evil}/cat1"
    code, said = run(binary, work, "SELECT * FROM evil.default.t", token, [("evil", f"https://localhost:{https}/cat1")])
    CONFIG.clear()
    check("a catalog that goes on without TLS", code == 1 and not any(port == http for port, _ in SEEN), (code, said))

    # Answers that would end the program, and addresses that it must not ask.
    for name, at, want in [
        ("a length that is only claimed", f"{evil}/huge", "/huge"), ("endless interim answers", f"{evil}/interim", "/interim"),
        ("a link-local address, as a cloud has for its machines", "http://169.254.77.77/x", "link-local"), ("the same in IPv6", "http://[::ffff:169.254.77.77]/x", "link-local"),
    ]:
        TABLES["cat1.t"] = table("s3://b/t", at)
        code, said = run(binary, work, "SELECT * FROM evil.default.t", {}, one)
        check(name, code == 1 and want in said, (code, said[-300:]))
    code, said = run(binary, work, "SELECT count(*) FROM duckdb_tables()", {}, [("evil", f"{evil}/listing")])
    check("a listing without an end", code == 1 and "empty pages" in said, (code, said[-300:]))
    TABLES["cat1.t"] = table("s3://b/t", f"{evil}/l.avro?sig=USERSECRET")
    code, said = run(binary, work, "SELECT * FROM evil.default.t", {}, one)
    check("a signature in a message", code == 1 and "/l.avro?..." in said and "USERSECRET" not in said, (code, said))
    # The same in what is said about files and locations, by statements that change tables.
    signed = f"{evil}/t?sig=USERSECRET"
    for name, t, sql, want in [
        ("a location beside a local path", table(signed, None, {}, {"write.data.path": f"{work}/x"}), "INSERT INTO evil.default.t VALUES (1)", "which only tables on this machine can do"),
        ("a location that has no metadata", {**table(signed), "metadata-location": f"{evil}/u/1.metadata.json"}, "CALL evil.system.remove_orphan_files(table => 'default.t')", "isn't in its location"),
    ]:
        TABLES["cat1.t"] = t
        code, said = run(binary, work, sql, {}, one)
        check(f"a signature in a message: {name}", code == 1 and want in said and "/t?..." in said and "USERSECRET" not in said, (code, said))
    open(f"{work}/ca.pem", "w").close()
    code, said = run(binary, work, "SELECT 1", {}, one)
    check("a CA file without a certificate", code != 0 and "AWS_CA_BUNDLE" in said, (code, said))


main()
