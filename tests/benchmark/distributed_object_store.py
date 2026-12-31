"""S3 loopback test double for durable exchange. No shared filesystem or external account."""
from contextlib import contextmanager
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import re
import secrets
from threading import RLock, Thread
import time
from typing import NamedTuple
from urllib.parse import parse_qs, unquote, urlsplit
from xml.etree import ElementTree
from xml.sax.saxutils import escape


def etag(data):
    return '"' + hashlib.sha256(data).hexdigest() + '"'


class Operation(NamedTuple):
    actor: str
    method: str
    key: str
    query: str
    create: str | None
    copy: str | None
    status: int
    payload: int
    match: str | None
    owner: str | None


class Store(ThreadingHTTPServer):
    request_queue_size = 64

    def __init__(self):
        super().__init__(("127.0.0.1", 0), S3)
        self.lock = RLock()
        self.objects = {}
        self.modified = {}
        self.owners = {}
        self.uploads = {}
        self.upload_owners = {}
        self.audit = []
        self.deny = None
        self.calls = []
        self.heads = []
        self.dropped = []
        self.drop = None  # Lose one response after the next matching PUT is durable.
        self.before_put = None  # Suspend a writer before checking its precondition.
        self.after_put = None
        self.before_get = None
        self.omit_date = None
        self.before_delete = None
        self.after_part = None
        self.drop_delete = None
        self.ignore_delete_match = False
        self.attempt_page_size = 1000
        self.page_size = 1000
        self.bad_etag = False
        self.ignore_match = False
        self.ignore_create = False
        self.head_conflicts = 0

    def env(self, base):
        return dict({k: v for k, v in base.items() if not k.startswith("AWS_")},
                    AWS_REGION="us-east-1", AWS_ACCESS_KEY_ID="test", AWS_SECRET_ACCESS_KEY="test",
                    AWS_ENDPOINT_URL=f"http://127.0.0.1:{self.server_port}")

    def listing(self, root, params):
        # Force continuation on attempt inventories without slowing catalog reads.
        prefix = params.get("prefix", [""])[0]
        delimiter = params.get("delimiter", [""])[0]
        after = params.get("start-after", [""])[0]
        limit = self.attempt_page_size if prefix.endswith("/attempts/") else self.page_size
        first = int(params.get("continuation-token", ["0"])[0])
        common, rows = set(), []
        for path in sorted(self.objects):
            if not path.startswith(root + prefix):
                continue
            name = path[len(root):]
            if name <= after:
                continue
            if delimiter and delimiter in name[len(prefix):]:
                common.add(prefix + name[len(prefix):].partition(delimiter)[0] + delimiter)
            else:
                rows.append(f"<Contents><Key>{escape(name)}</Key><Size>{len(self.objects[path])}</Size></Contents>")
        rows.extend(f"<CommonPrefixes><Prefix>{escape(c)}</Prefix></CommonPrefixes>" for c in sorted(common))
        stop = first + limit
        more = stop < len(rows)
        token = f"<NextContinuationToken>{stop}</NextContinuationToken>" if more else ""
        return (f"<ListBucketResult><IsTruncated>{str(more).lower()}</IsTruncated>{token}"
                + "".join(rows[first:stop]) + "</ListBucketResult>").encode()

    def put(self, key, body, match, create, owner=None):
        if key.endswith("/head") and self.head_conflicts:
            self.head_conflicts -= 1
            return 409
        if match and not self.ignore_match:
            if key not in self.objects or match != etag(self.objects[key]):
                return 412
        if create and not self.ignore_create and (create != "*" or key in self.objects):
            return 412
        self.objects[key] = body
        self.modified[key] = time.time()
        self.owners[key] = owner
        if key.endswith("/head"):
            self.heads.append((key, body))
        return 200

    def multipart(self, method, params, key, body, match, create, owner):
        if method == "POST" and "uploads" in params:
            name = secrets.token_hex(12)
            self.uploads[key, name] = {}
            self.upload_owners[key, name] = owner
            xml = f"<InitiateMultipartUploadResult><UploadId>{name}</UploadId></InitiateMultipartUploadResult>"
            return 200, xml.encode(), None
        upload = key, params["uploadId"][0]
        parts = self.uploads.get(upload)
        if parts is None:
            return 404, b"<Error><Code>NoSuchUpload</Code></Error>", None
        if method == "DELETE":
            del self.uploads[upload]
            self.upload_owners.pop(upload, None)
            return 204, b"", None
        if method == "PUT":
            parts[int(params["partNumber"][0])] = body
            return 200, b"", etag(body)
        # A valid completion must identify every part in order with its ETag.
        doc = ElementTree.fromstring(body)
        sent = [(int(p.findtext("PartNumber")), p.findtext("ETag")) for p in doc.findall("Part")]
        expected = [(i, etag(parts[i])) for i in sorted(parts)]
        if not parts or sent != expected or sorted(parts) != list(range(1, len(parts) + 1)):
            return 400, b"", None
        data = b"".join(parts[i] for i in sorted(parts))
        code = self.put(key, data, match, create, self.upload_owners.get(upload))
        if code != 200:
            return code, b"", None
        del self.uploads[upload]
        self.upload_owners.pop(upload, None)
        xml = f"<CompleteMultipartUploadResult><ETag>{etag(data)}</ETag></CompleteMultipartUploadResult>"
        return 200, xml.encode(), None


class S3(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True

    def log_message(self, *args):
        pass

    def handle(self):
        try:
            super().handle()
        except (ConnectionResetError, BrokenPipeError):
            pass  # SIGKILL or cancellation during a reply.

    def request_object(self):
        store = self.server
        method = self.command
        url = urlsplit(self.path)
        key = "s3://" + unquote(url.path.lstrip("/"))
        body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
        match = self.headers.get("If-Match")
        create = self.headers.get("If-None-Match")
        metadata = "x-amz-meta-iceblood-owner"
        owner = self.headers.get(metadata)
        authorization = self.headers.get("Authorization", "")
        auth = re.match(r"AWS4-HMAC-SHA256\s+Credential=([^/]+)/", authorization)
        signed = re.search(r"SignedHeaders=([^,\s]+)", authorization)
        names = signed[1].split(";") if signed else []
        actor = auth[1] if auth else ""
        params = parse_qs(url.query, keep_blank_values=True)
        publish = (method == "PUT" and not url.query) or (method == "POST" and "uploadId" in params)
        if method == "GET" and store.before_get:
            store.before_get(key)
        if publish and store.before_put:
            store.before_put(key, body)
        if method == "DELETE" and store.before_delete:
            store.before_delete(actor, key, params)
        code, data, tag, span = 200, b"", None, None
        with store.lock:
            old = store.objects.get(key)
            modified = store.modified.get(key)
            if (not auth or (owner and metadata not in names)
                    or (method == "DELETE" and match and "if-match" not in names)):
                code = 403
            elif store.deny and store.deny(actor, method, key):
                code = 403
            elif method == "GET" and params.get("list-type") == ["2"]:
                data = store.listing(key.rstrip("/") + "/", params)
            elif "uploads" in params or "uploadId" in params:
                code, data, tag = store.multipart(method, params, key, body, match, create, owner)
            elif url.query:
                code = 501
            elif method == "PUT":
                code = store.put(key, body, match, create, owner)
                if code == 200:
                    tag = etag(body)
            elif method == "DELETE":
                if match and not store.ignore_delete_match and old is not None and match != etag(old):
                    code = 412
                else:
                    store.objects.pop(key, None)
                    store.modified.pop(key, None)
                    store.owners.pop(key, None)
                    code = 204
            elif old is None:
                code = 404
            elif match and match != etag(old):
                code = 412
            else:
                data, tag = old, etag(old)
                owner = store.owners.get(key)
                if "Range" in self.headers:
                    r = re.fullmatch(r"bytes=(\d+)-(\d*)", self.headers["Range"])
                    suffix = re.fullmatch(r"bytes=-(\d+)", self.headers["Range"])
                    if suffix:
                        start, end = max(0, len(data) - int(suffix[1])), len(data) - 1
                    elif r:
                        start, end = int(r[1]), min(int(r[2]) if r[2] else len(data), len(data) - 1)
                    else:
                        start, end = 0, -1
                    if start > end:
                        code, data = 416, b""
                    else:
                        span = f"bytes {start}-{end}/{len(data)}"
                        code, data = 206, data[start:end + 1]
            store.calls.append((method, key, code, match, create))
            payload = len(body) if method == "PUT" else len(data) if method == "GET" else 0
            store.audit.append(Operation(actor, method, key, url.query, create,
                                         self.headers.get("x-amz-copy-source"), code, payload, match, owner))
            if method == "DELETE" and code == 204 and store.drop_delete and store.drop_delete(key):
                store.dropped.append(key)
                store.drop_delete = None
                self.close_connection = True
                return
            if publish and code == 200 and store.drop and store.drop(key, body):
                store.dropped.append(key)
                store.drop = None
                self.close_connection = True
                return
        if publish and code == 200 and store.after_put:
            store.after_put(key, body)
        if method == "PUT" and "partNumber" in params and code == 200 and store.after_part:
            store.after_part(actor, key, params["uploadId"][0], int(params["partNumber"][0]))
        if method == "HEAD" and key == store.omit_date:
            self.send_response_only(code)
        else:
            self.send_response(code)
        self.send_header("Content-Length", str(len(data)))
        if tag:
            self.send_header("ETag", tag.strip('"') if store.bad_etag else tag)
        if tag and modified is not None and method in {"GET", "HEAD"}:
            self.send_header("Last-Modified", self.date_time_string(modified))
        if owner and method in {"HEAD", "GET"}:
            self.send_header(metadata, owner)
        if span:
            self.send_header("Content-Range", span)
        self.end_headers()
        if method != "HEAD":
            self.wfile.write(data)

    do_GET = do_HEAD = do_PUT = do_POST = do_DELETE = request_object


@contextmanager
def object_store():
    with Store() as store:
        thread = Thread(target=store.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        thread.start()
        try:
            yield store
        finally:
            store.shutdown()
            thread.join()
