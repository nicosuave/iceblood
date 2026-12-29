"""A strict stand-in for Google Cloud Storage, Azure Blob Storage, their token servers, a REST catalog that hands out
their temporary credentials, and a web server that redirects.

    stores.py PORT WORK

Reads come from WORK/lake, or from WORK/written with WRITE=1. More settings from the environment: LIFE, the seconds
a token lasts; SLOW, the seconds a request takes; FAIL, every nth request is answered 503; HANG, every nth read
hangs; CUT, every nth answer breaks off, for a write after it was done; FOLDERS=1, directories are objects without bytes
in Azure, listed among the blobs, as in OneLake and with a hierarchical namespace."""
import base64
import glob
import hashlib
import hmac
import json
import os
import re
import secrets
import sys
import threading
import time
from email.utils import parsedate_to_datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, parse_qsl, quote, unquote, urlsplit

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding

from common import AZURE_ACCOUNT, AZURE_KEY, GOOGLE_KEY, GOOGLE_SECRET, LOCATIONS, Uploads, cut

PORT, WORK = int(sys.argv[1]), sys.argv[2]
SETTING = lambda name: float(os.environ.get(name, 0))
LIFE, SLOW = SETTING("LIFE") or 3600, SETTING("SLOW")
FAIL, HANG, CUT = int(SETTING("FAIL")), int(SETTING("HANG")), int(SETTING("CUT"))
FOLDERS = "FOLDERS" in os.environ
ROOT = f"{WORK}/written" if "WRITE" in os.environ else f"{WORK}/lake"
ACCOUNT_KEY = serialization.load_pem_public_key(open(f"{WORK}/account.pub", "rb").read())
BASE = f"http://127.0.0.1:{PORT}"
LOCK = threading.Lock()
TOKENS, COUNTS, SEEN, UPLOADS = {}, {}, [0], Uploads()


def count(what):
    with LOCK:
        COUNTS[what] = COUNTS.get(what, 0) + 1


def new_token(kind, prefix=""):
    token = f"{kind}.{secrets.token_hex(8)}"
    TOKENS[token] = (time.time() + LIFE, kind, prefix)
    count(f"new {kind}")
    return token


def holds(token, kind, path=""):
    """Whether this token is of that kind, still good, and for that path."""
    t = TOKENS.get(token)
    return bool(t) and t[1] == kind and t[0] > time.time() and path.startswith(t[2])


def utc(seconds):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(seconds))


def unbase64(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def account_token_fits(token):
    """Whether a service account signed this token itself, and with what Google asks for."""
    head, claims, signature = token.split(".")
    try:
        ACCOUNT_KEY.verify(unbase64(signature), f"{head}.{claims}".encode(), padding.PKCS1v15(), hashes.SHA256())
    except Exception:
        return False
    h, c, now = json.loads(unbase64(head)), json.loads(unbase64(claims)), time.time()
    return (
        h == {"alg": "RS256", "typ": "JWT", "kid": "kid1"}
        and c["iss"] == c["sub"] == "sa@x.iam.gserviceaccount.com"
        and "devstorage.read_write" in c["scope"]
        and abs(c["iat"] - now) < 3600
        and c["exp"] - c["iat"] <= 3600
        and c["exp"] > now
    )


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_):
        pass

    def answer(self, status, body=b"", headers={}):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        if status >= 400:
            count(str(status))
            print(status, self.command, self.path[:200], body[:200], flush=True)
        self.send_response(status)
        for k, v in headers.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def hang_up(self):
        self.close_connection = True
        self.connection.shutdown(2)

    def do_POST(self):
        if self.path.startswith("/gs/"):
            return self.do_PUT()
        form = {k: v[0] for k, v in parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode(), strict_parsing=True).items()}
        if self.path != "/te%20n/oauth2/v2.0/token":
            return self.answer(404)
        if (form.get("scope"), form.get("client_id"), form.get("grant_type")) != ("https://storage.azure.com/.default", "cl/1", "client_credentials"):
            return self.answer(400, {"error": "bad"})
        federated = form.get("client_assertion") == open(f"{WORK}/federated").read() and form["client_assertion_type"] == "urn:ietf:params:oauth:client-assertion-type:jwt-bearer"
        if form.get("client_secret") != "s&c=" and not federated:
            return self.answer(401, {"error": "invalid_client"})
        self.answer(200, {"token_type": "Bearer", "expires_in": int(LIFE), "access_token": new_token("azure")})

    def do_PUT(self):
        self.sent = self.rfile.read(int(self.headers["Content-Length"]))
        u = urlsplit(self.path)
        return self.google(u) if u.path.startswith("/gs/") else self.azure(u)

    do_DELETE = do_PUT

    def do_GET(self):
        u = urlsplit(self.path)
        query = dict(parse_qsl(u.query))
        if u.path == "/counts":
            return self.answer(200, COUNTS | {"uploads left": UPLOADS.left()} if UPLOADS.left() else COUNTS)
        if u.path == "/computeMetadata/v1/instance/service-accounts/default/token":
            if self.headers.get("Metadata-Flavor") != "Google":
                return self.answer(403)
            return self.answer(200, {"access_token": new_token("google"), "expires_in": int(LIFE), "token_type": "Bearer"})
        if u.path == "/msi":
            if self.headers.get("X-IDENTITY-HEADER") != "hh" or query != {"api-version": "2019-08-01", "resource": "https://storage.azure.com/"}:
                return self.answer(400)
            return self.answer(200, {"access_token": new_token("azure"), "expires_on": str(int(time.time() + LIFE)), "token_type": "Bearer"})
        for prefix, serve in (("/cat/", self.catalog), ("/web/", self.web), ("/cdn/", self.web), ("/gs/", self.google), ("/az/", self.azure)):
            if u.path.startswith(prefix):
                return serve(u)
        self.answer(404)

    do_HEAD = do_GET

    def google(self, u):
        given = self.headers.get("Authorization", "")
        token = given[len("Bearer "):]
        path = unquote(u.path)[len("/gs/"):]
        if given.startswith("GOOG4-HMAC-SHA256 "):
            if not self.hmac_fits(given, u):
                return self.answer(403, b"<Error><Code>SignatureDoesNotMatch</Code></Error>")
            count("hmac")
        elif not (account_token_fits(token) if token.count(".") == 2 else holds(token, "google", path)):
            return self.answer(401, b"<Error>expired</Error>")
        self.serve("gs", path, u)

    def hmac_fits(self, given, u):
        """Whether an HMAC key signed this, by Google's rules: all its own headers are signed, and none are Amazon's."""
        m = re.fullmatch(r"GOOG4-HMAC-SHA256 Credential=([^/]+)/(\d{8})/auto/storage/goog4_request, SignedHeaders=([^,]+), Signature=(\w+)", given)
        assert m and not any(k.lower().startswith("x-amz-") for k in self.headers)
        key, day, names, signature = m.groups()
        headers = names.split(";")
        assert headers == sorted({"host"} | {k.lower() for k in self.headers if k.lower().startswith("x-goog-")})
        date, sent = self.headers["x-goog-date"], self.headers["x-goog-content-sha256"]
        assert date[:8] == day and sent in ("UNSIGNED-PAYLOAD", hashlib.sha256(getattr(self, "sent", b"")).hexdigest())
        request = "\n".join([self.command, u.path, "&".join(sorted(u.query.split("&"))), *(f"{n}:{self.headers[n].strip()}" for n in headers), "", names, sent])
        text = "\n".join(["GOOG4-HMAC-SHA256", date, f"{day}/auto/storage/goog4_request", hashlib.sha256(request.encode()).hexdigest()])
        k = f"GOOG4{GOOGLE_SECRET}".encode()
        for part in (day, "auto", "storage", "goog4_request", text):
            k = hmac.new(k, part.encode(), hashlib.sha256).digest()
        return key == GOOGLE_KEY and k.hex() == signature

    def azure(self, u):
        query = dict(parse_qsl(u.query, keep_blank_values=True))
        path = unquote(u.path)[len("/az/"):]
        given = self.headers.get("Authorization", "")
        if self.headers.get("x-ms-version") != "2023-11-03" and "sv" not in query:
            return self.answer(400, b"version")
        if given.startswith("Bearer "):
            fine = holds(given[len("Bearer "):], "azure")
        elif given.startswith("SharedKey "):
            fine = given == self.shared_key(u, query)
        else:
            # A shared access signature, whose own end is part of it.
            t = query.get("sig", "")
            fine = holds(t, "sas", path) and query["se"] == utc(TOKENS[t][0])
        if not fine:
            return self.answer(403, b"AuthenticationFailed")
        self.serve("az", path, u)

    def shared_key(self, u, query):
        assert abs(parsedate_to_datetime(self.headers["x-ms-date"]).timestamp() - time.time()) < 900
        names = ["Content-Encoding", "Content-Language", "Content-Length", "Content-MD5", "Content-Type", "Date", "If-Modified-Since", "If-Match", "If-None-Match", "If-Unmodified-Since", "Range"]
        plain = [self.headers.get(n, "") for n in names]
        if plain[2] == "0":
            plain[2] = ""
        ours = "".join(f"{k}:{self.headers[k]}\n" for k in sorted(k.lower() for k in self.headers if k.lower().startswith("x-ms-")))
        text = "\n".join([self.command, *plain]) + "\n" + ours + f"/{AZURE_ACCOUNT}{u.path}" + "".join(f"\n{k.lower()}:{query[k]}" for k in sorted(query))
        return f"SharedKey {AZURE_ACCOUNT}:" + base64.b64encode(hmac.new(base64.b64decode(AZURE_KEY), text.encode(), hashlib.sha256).digest()).decode()

    def web(self, u):
        path, query = unquote(u.path)[len("/web/"):], dict(parse_qsl(u.query))
        if self.headers.get("Authorization") or "x-amz-date" in self.headers:
            count("LEAK")
        if u.path.startswith("/web/"):
            count("redirect")
            hop = int(query.get("hop", 0))
            if hop < 2:
                return self.answer(302, b"moved", {"Location": f"?hop={hop + 1}"})
            return self.answer([301, 302, 303, 307, 308][SEEN[0] % 5], b"moved", {"location": f"/cdn/{quote(path)}?t={new_token('cdn')}#x"})
        if not holds(query.get("t"), "cdn"):
            return self.answer(403, b"late")
        self.serve("web", path, u)

    def next(self):
        with LOCK:
            SEEN[0] += 1
            return SEEN[0]

    def serve(self, store, path, u):
        query = dict(parse_qsl(u.query))
        if self.command in ("PUT", "POST", "DELETE"):
            return self.write(store, path, dict(parse_qsl(u.query, keep_blank_values=True)))
        if query.get("comp") == "list" or query.get("list-type") == "2":
            return self.list(store, query)
        file = f"{ROOT}/{store}/{path}"
        folder = FOLDERS and store == "az" and os.path.isdir(file)
        if not os.path.isfile(file) and not folder:
            return self.answer(404, b"none")
        n = self.next()
        count("read")
        time.sleep(SLOW)
        if FAIL and n % FAIL == 0:
            return self.answer(503, b"busy")
        if HANG and n % HANG == 0:
            count("hang")
            time.sleep(6)
        body = b""
        if not folder:
            with open(file, "rb") as f:
                body = f.read()
        tag = f'"{hashlib.md5(file.encode()).hexdigest()}"'
        if self.headers.get("If-Match") not in (None, tag):
            return self.answer(412)
        if self.headers.get("If-Match"):
            count("resume")
        asked = self.headers.get("Range")
        if asked:
            # Azure doesn't know ranges that count from the end.
            assert store != "az" or not asked.startswith("bytes=-")
            body, place = cut(body, asked)
        self.send_response(206 if asked else 200)
        if asked:
            self.send_header("Content-Range", place)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("ETag", tag)
        self.end_headers()
        if self.command == "HEAD":
            return
        if CUT and n % CUT == 0 and len(body) > 100_000:
            count("cut read")
            self.wfile.write(body[:len(body) // 2])
            self.wfile.flush()
            return self.hang_up()
        self.wfile.write(body)

    def list(self, store, query):
        """Three names a page, or fewer if asked, so that every listing has several. With a delimiter, what is in a directory
        is one name that ends in a slash."""
        top = f"{ROOT}/{store}/lake/"
        names = sorted(f[len(top):] for f in glob.glob(f"{top}**", recursive=True) if os.path.isfile(f))
        folders = {os.path.relpath(f, top) for f in glob.glob(f"{top}**", recursive=True) if os.path.isdir(f)} - {"."} if FOLDERS and store == "az" else set()
        if "delimiter" not in query:
            names = sorted({*names, *folders})
        after = query.get("marker") or query.get("continuation-token") or ""
        start = len(query.get("prefix", ""))
        names = [n for n in names if n.startswith(query.get("prefix", ""))]
        if "delimiter" in query:
            assert query["delimiter"] == "/"
            names = sorted({n[:start] + n[start:].split("/")[0] + "/" * ("/" in n[start:]) for n in names})
        names = [n for n in names if n > after]
        most = min(3, int(query.get("maxresults" if store == "az" else "max-keys", 3)))
        page, more = names[:most], len(names) > most
        dirs, page_end = [n for n in page if n.endswith("/")], page[-1] if page else ""
        page = [n for n in page if not n.endswith("/")]
        count("list")
        text = lambda n: n.replace("&", "&amp;")
        if store == "az":
            assert query["restype"] == "container"
            size = lambda n: 0 if n in folders else os.path.getsize(top + n)
            kind = lambda n: f"<ResourceType>{'directory' if n in folders else 'file'}</ResourceType>" if FOLDERS else ""
            blobs = "".join(f"<Blob><Name>{text(n)}</Name><Properties><Content-Length>{size(n)}</Content-Length>{kind(n)}</Properties></Blob>" for n in page) + "".join(f"<BlobPrefix><Name>{text(n)}</Name></BlobPrefix>" for n in dirs)
            end = f"<NextMarker>{text(page_end)}</NextMarker>" if more else "<NextMarker />"
            return self.answer(200, f'<?xml version="1.0"?><EnumerationResults><Blobs>{blobs}</Blobs>{end}</EnumerationResults>'.encode())
        keys = "".join(f"<Contents><Key>{text(n)}</Key><Size>{os.path.getsize(top + n)}</Size></Contents>" for n in page) + "".join(f"<CommonPrefixes><Prefix>{text(n)}</Prefix></CommonPrefixes>" for n in dirs)
        end = f"<IsTruncated>true</IsTruncated><NextContinuationToken>{text(page_end)}</NextContinuationToken>" if more else "<IsTruncated>false</IsTruncated>"
        self.answer(200, f"<ListBucketResult>{end}{keys}</ListBucketResult>".encode())

    def write(self, store, path, query):
        """Each store's rules for an object sent in one request or in parts. The other's headers are a mistake."""
        google, h, file = store == "gs", self.headers, f"{ROOT}/{store}/{path}"
        assert path.startswith("lake/") and ".." not in path
        ours, others = ("x-goog-if-generation-match", "If-None-Match") if google else ("If-None-Match", "x-goog-if-generation-match")
        assert h.get(ours) in (None, "0" if google else "*") and h.get(others) is None and not any(k.lower().startswith("x-amz") for k in h)
        in_parts = query.keys() & {"uploads", "uploadId", "blockid", "comp"}
        if in_parts:
            assert h.get("x-ms-blob-type") is None and h.get("x-ms-delete-snapshots") is None and h.get(ours) is None
        elif not google:
            assert h["x-ms-delete-snapshots"] == "include" if self.command == "DELETE" else h["x-ms-blob-type"] == "BlockBlob"
        n = self.next()
        count(f"part {self.command}" if in_parts else self.command)
        time.sleep(SLOW)
        if FAIL and n % FAIL == 0:
            return self.answer(503, b"busy")
        body, headers = b"", {}
        with LOCK:
            there = os.path.exists(file)
            if in_parts:
                if google:
                    (status, body, tag), made = UPLOADS.ask(self.command, path, query, self.sent)
                    headers = {"ETag": tag} if tag else {}
                else:
                    (status, body), made = UPLOADS.ask_azure(path, query, self.sent)
                body = body.encode()
                if made is not None:
                    self.keep(file, made)
            elif self.command == "DELETE":
                if there:
                    os.remove(file)
                status = (204 if google else 202) if there else 404
            elif h.get(ours) and there:
                status, body = (412, b"<Error><Code>PreconditionFailed</Code></Error>") if google else (409, b"<Error><Code>BlobAlreadyExists</Code></Error>")
            else:
                self.keep(file, self.sent)
                status = 200 if google else 201
        if CUT and n % CUT == 0:
            count("cut write")
            return self.hang_up()
        self.answer(status, body, headers)

    def keep(self, file, body):
        os.makedirs(os.path.dirname(file), exist_ok=True)
        with open(f"{file}~", "wb") as f:
            f.write(body)
        os.rename(f"{file}~", file)

    def catalog(self, u):
        parts = u.path[len("/cat/v1/"):].split("/")
        if parts == ["config"]:
            return self.answer(200, {"defaults": {}, "overrides": {}})
        store = parts[1]
        location = LOCATIONS[store]
        if store == "gs":
            token = new_token("google", "lake/wh/t x/")
            config = {
                "gcs.oauth2.token": token,
                "gcs.oauth2.token-expires-at": str(int(TOKENS[token][0] * 1000)),
                "gcs.service.host": f"{BASE}/gs",
                "gcs.oauth2.refresh-credentials-endpoint": "v1/namespaces/gs/tables/t/credentials",
            }
        else:
            token, host = new_token("sas", "lake/wh/t x/"), f"{AZURE_ACCOUNT}.dfs.core.windows.net"
            config = {
                f"adls.sas-token.{host}": f"sv=2023-11-03&sr=d&se={quote(utc(TOKENS[token][0]), safe='')}&sp=rl&sig={quote(token)}",
                f"adls.connection-string.{host}": f"{BASE}/az",
                "adls.refresh-credentials-endpoint": "v1/namespaces/az/tables/t/credentials",
            }
            if "NO_END" not in os.environ:
                config[f"adls.sas-token-expires-at-ms.{host}"] = str(int(TOKENS[token][0] * 1000))
        given = [{"prefix": location, "config": config}]
        if parts[-1] == "credentials":
            count("refresh")
            return self.answer(200, {"storage-credentials": given})
        assert self.headers.get("X-Iceberg-Access-Delegation") == "vended-credentials"
        with open(f"{WORK}/lake/{store}/lake/wh/t x/metadata/v3.metadata.json") as f:
            metadata = json.load(f)
        # Older catalogs put them among the table's settings.
        old = "IN_CONFIG" in os.environ
        self.answer(200, {"metadata-location": f"{location}/metadata/v3.metadata.json", "metadata": metadata, "config": config if old else {}, "storage-credentials": given})


class Server(ThreadingHTTPServer):
    request_queue_size = 256
    daemon_threads = True

    def handle_error(self, *_):
        # A client may leave before the answer is out, as with the slower of two reads.
        if not isinstance(sys.exception(), ConnectionError):
            super().handle_error(*_)


Server(("127.0.0.1", PORT), Handler).serve_forever()
