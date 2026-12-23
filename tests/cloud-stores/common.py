"""What the checks in this directory share: the test data, the stand-ins, and running iceblood."""
import argparse
import base64
import hashlib
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROWS = 3_000_000
# A web table's own metadata names the port.
WEB_PORT = 19999
AZURE_ACCOUNT = "devstoreaccount1"
AZURE_KEY = base64.b64encode(b"k" * 64).decode()
GOOGLE_KEY, GOOGLE_SECRET = "GOOG1EXAMPLE", "goog/secret+1"
QUERY = 'select count(*), sum(id), sum(k), min(s), max(s) from {}'
LOCATIONS = {
    "s3": "s3://lake/wh/t x",
    "gs": "gs://lake/wh/t x",
    "az": f"abfss://lake@{AZURE_ACCOUNT}.dfs.core.windows.net/wh/t x",
    "web": f"http://127.0.0.1:{WEB_PORT}/web/lake/wh/t x",
}


def arguments(about, *more):
    p = argparse.ArgumentParser(description=about)
    p.add_argument("iceblood", type=os.path.abspath, help="the binary to check")
    p.add_argument("--work", default=os.path.join(tempfile.gettempdir(), "iceblood-cloud-stores"), help="where data and logs go")
    for name, options in more:
        p.add_argument(name, **options)
    a = p.parse_args()
    a.work = os.path.abspath(a.work)
    os.makedirs(a.work, exist_ok=True)
    return a


def make_lake(work):
    """One table for each store, written by PyIceberg to WORK/lake/STORE/lake/wh/t x. Returns the answer to QUERY."""
    done = f"{work}/lake/answer.json"
    if os.path.exists(done):
        return json.load(open(done))
    import types

    import numpy as np
    import pyarrow as pa
    import pyarrow.compute as pc
    from pyiceberg.catalog.sql import SqlCatalog
    from pyiceberg.io.pyarrow import PyArrowFileIO

    here = {}

    class LocalFiles(PyArrowFileIO):
        """Keeps what a table calls gs://lake/x, say, in a local directory."""

        @staticmethod
        def parse_location(location, properties={}):
            return "file", "", location.replace(here["from"], here["to"])

    sys.modules["localfiles"] = types.ModuleType("localfiles")
    sys.modules["localfiles"].LocalFiles = LocalFiles
    r = np.random.default_rng(1)
    rows = pa.table({
        "id": np.arange(ROWS),
        "k": r.integers(0, 1000, ROWS),
        "v": r.random(ROWS),
        "s": pa.array([f"item number {i} " for i in r.integers(0, 10**9, ROWS)]),
    })
    shutil.rmtree(f"{work}/lake", ignore_errors=True)
    for store, location in LOCATIONS.items():
        there = f"{work}/lake/{store}/lake/wh/t x"
        os.makedirs(f"{there}/data")
        os.makedirs(f"{there}/metadata")
        here.update({"from": location, "to": there})
        c = SqlCatalog("c", uri=f"sqlite:///{work}/lake/{store}.db", **{"py-io-impl": "localfiles.LocalFiles"})
        c.create_namespace("d")
        t = c.create_table("d.t", rows.schema, location=location)
        for i in range(3):
            t.append(rows.slice(i * ROWS // 3, ROWS // 3))
        # Names as in a directory without a catalog.
        os.rename(f"{there}/metadata/{os.path.basename(t.metadata_location)}", f"{there}/metadata/v3.metadata.json")
        with open(f"{there}/metadata/version-hint.text", "w") as f:
            f.write("3")
    s = rows["s"]
    answer = {
        "line": f"{ROWS},{pc.sum(rows['id'])},{pc.sum(rows['k'])},{pc.min(s)},{pc.max(s)}",
        "ids": pc.sum(rows["id"]).as_py(),
        "texts": pc.count_distinct(s).as_py(),
    }
    json.dump(answer, open(done, "w"))
    return answer


def make_keys(work):
    """A service account's file as Google hands it out, with a key of its own, and a federated token."""
    if not os.path.exists(f"{work}/account.json"):
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import rsa

        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
        with open(f"{work}/account.pub", "wb") as f:
            f.write(key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))
        with open(f"{work}/federated", "w") as f:
            f.write("fed+tok/en=")
        with open(f"{work}/account.json", "w") as f:
            json.dump({"type": "service_account", "client_email": "sa@x.iam.gserviceaccount.com", "private_key_id": "kid1", "private_key": pem.decode()}, f)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Server:
    """One of the stand-ins, on its own port."""

    def __init__(self, script, work, port=0, **settings):
        self.port = port or free_port()
        self.log = f"{work}/{script}.{self.port}.log"
        settings = {k: str(v) for k, v in settings.items()}
        with open(self.log, "w") as log:
            self.process = subprocess.Popen([sys.executable, f"{HERE}/{script}", str(self.port), work], env=os.environ | settings, stdout=log, stderr=log)
        for _ in range(200):
            try:
                self.counts()
                return
            except OSError:
                time.sleep(0.05)
        raise SystemExit(f"{script} doesn't start: {self.log}")

    def ask(self, path):
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        return opener.open(f"http://127.0.0.1:{self.port}{path}", timeout=10).read().decode()

    def counts(self):
        return json.loads(self.ask("/counts"))

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.process.kill()
        self.process.wait()


def cut(body, asked):
    """The bytes that a Range header asks for, and the Content-Range to go with them."""
    a, b = asked[len("bytes="):].split("-")
    start = int(a) if a else max(len(body) - int(b), 0)
    part = body[start:int(b) + 1 if a and b else None]
    return part, f"bytes {start}-{start + len(part) - 1}/{len(body)}"


class Uploads:
    """Objects that come in parts, by the rules of S3, R2 and Google, and blobs that come in blocks, by Azure's.
    Each answer is a status, a body and an ETag."""

    def __init__(self):
        self.parts, self.blocks, self.joins = {}, {}, set()

    def left(self):
        return len(self.parts)

    def ask(self, method, path, query, body):
        """The answer, and the object if this made one."""
        key = query.get("uploadId")
        if method == "POST" and query == {"uploads": ""}:
            key = secrets.token_urlsafe(12) + "+/="
            self.parts[key] = (path, {})
            return (200, f"<InitiateMultipartUploadResult><Bucket>b</Bucket><UploadId>{key}</UploadId></InitiateMultipartUploadResult>", None), None
        if key not in self.parts or self.parts[key][0] != path:
            return (404, "<Error><Code>NoSuchUpload</Code></Error>", None), None
        have = self.parts[key][1]
        if method == "PUT":
            n, tag = int(query["partNumber"]), f'"{hashlib.md5(body).hexdigest()}"'
            if query["partNumber"] == os.environ.get("REFUSE_PART"):
                return (403, "<Error><Code>AccessDenied</Code></Error>", None), None
            assert 1 <= n <= 10_000
            have[n] = (tag, body)
            return (200, "", tag), None
        if method == "DELETE":
            del self.parts[key]
            return (204, "", None), None
        # S3 can find out that it fails when it has said 200 already.
        if key not in self.joins:
            self.joins.add(key)
            return (200, "<?xml version='1.0'?>\n  <Error><Code>InternalError</Code></Error>", None), None
        asked = re.findall(r"<Part><PartNumber>(\d+)</PartNumber><ETag>([^<]+)</ETag></Part>", body.decode())
        sizes = [len(have[int(n)][1]) for n, _ in asked]
        if [int(n) for n, _ in asked] != list(range(1, len(have) + 1)) or any(have[int(n)][0] != t for n, t in asked):
            return (400, "<Error><Code>InvalidPart</Code></Error>", None), None
        if len(set(sizes[:-1])) > 1 or min(sizes[:-1], default=5 << 20) < 5 << 20 or sizes[-1] > max(sizes):
            return (400, "<Error><Code>EntityTooSmall</Code></Error>", None), None
        del self.parts[key]
        return (200, "<CompleteMultipartUploadResult/>", None), b"".join(have[int(n)][1] for n, _ in asked)

    def ask_azure(self, path, query, body):
        have = self.blocks.setdefault(path, {})
        if query["comp"] == "block":
            name = base64.b64decode(query["blockid"], validate=True)
            if any(len(name) != len(n) for n in have):
                return (400, "InvalidBlobOrBlock"), None
            have[name] = body
            return (201, ""), None
        names = [base64.b64decode(n) for n in re.findall(r"<Latest>([^<]+)</Latest>", body.decode())]
        if not names or any(n not in have for n in names):
            return (400, "InvalidBlockList"), None
        return (201, ""), b"".join(have[n] for n in names)


def run(iceblood, env, *args):
    """What iceblood prints, with nothing in its environment but `env`."""
    base = {"PATH": os.environ["PATH"], "HOME": "/nonexistent", "NO_PROXY": "127.0.0.1"}
    r = subprocess.run([iceblood, *args], env=base | env, capture_output=True, text=True, timeout=120)
    return (r.stdout + r.stderr).strip()


def one_line(text, length=250):
    return " ".join(text.split("\n"))[:length]


def settings_of(words):
    """`LIFE=7 SLOW=2` as a dictionary."""
    return dict(w.split("=", 1) for w in words)
