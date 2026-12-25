"""A strict stand-in for S3, STS, SSO, a container's credentials, EC2's metadata service and a catalog like Glue's.

    aws_stores.py PORT WORK

Every request's SigV4 signature is checked, keys end, and each key is known by how it was got: `static A`'s role is
`staticA>role`. /who?k=KEY tells. Reads come from WORK/lake/s3, or from what was written to the bucket `new`.
Settings from the environment: LIFE, the seconds keys last; SLOW, the seconds a read takes; SLOW_KEYS, the seconds
that keys take to come; FAIL, every nth request for keys is answered 500; GLUE_STATUS, how the catalog refuses keys."""
import datetime
import hashlib
import hmac
import json
import os
import re
import secrets
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, parse_qsl, quote, unquote, urlsplit

from common import Uploads, cut

PORT, WORK = int(sys.argv[1]), sys.argv[2]
SETTING = lambda name: float(os.environ.get(name, 0))
LIFE, SLOW, SLOW_KEYS, FAIL = SETTING("LIFE") or 3600, SETTING("SLOW"), SETTING("SLOW_KEYS"), int(SETTING("FAIL"))
REGION = "eu-west-1"
LOCK = threading.Lock()
COUNTS, SEEN, UPLOADS = {}, [0], Uploads()
# Key to secret, session token, end and whose it is.
KEYS = {f"AKSTATIC{n}": (f"secret/{n}+x", "", float("inf"), f"static{n}") for n in "ABCDE"}
MACHINE_TOKENS, SSO_TOKENS, REFRESH_TOKENS = set(), {"live-token": float("inf")}, {"refresh-1"}


def count(what):
    with LOCK:
        COUNTS[what] = COUNTS.get(what, 0) + 1


def utc(seconds):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(seconds))


def issue(whose):
    """New keys: the key, its secret, its session token and its end."""
    key = f"ASIA{secrets.token_hex(8).upper()}"
    KEYS[key] = (f"{secrets.token_urlsafe(24)}/+=", f"{secrets.token_urlsafe(40)}==", time.time() + LIFE, whose)
    count(f"issue {whose}")
    return (key, *KEYS[key][:3])


def digest(key, text):
    return hmac.new(key, text.encode(), hashlib.sha256).digest()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_):
        pass

    def answer(self, status, body=b"", tag=None):
        if not isinstance(body, bytes):
            body = (body if isinstance(body, str) else json.dumps(body)).encode()
        if status >= 400:
            count(str(status))
            print(status, self.command, self.path[:200], body[:300], flush=True)
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        if tag:
            self.send_header("ETag", tag)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def signer(self, service, body=b""):
        """Whether the signature holds, and whose key made it or else what is wrong."""
        m = re.fullmatch(r"AWS4-HMAC-SHA256 Credential=([^/]+)/(\d{8})/([^/]+)/([^/]+)/aws4_request, SignedHeaders=([^,]+), Signature=(\w+)", self.headers.get("Authorization", ""))
        if not m:
            return False, "MissingAuthenticationToken"
        key, day, region, signed_for, names, signature = m.groups()
        if key not in KEYS:
            return False, "InvalidAccessKeyId"
        secret, token, end, whose = KEYS[key]
        if self.headers.get("x-amz-security-token", "") != token:
            return False, "InvalidToken"
        if end < time.time():
            return False, "ExpiredToken"
        if (signed_for, region) != (service, REGION):
            return False, f"CredentialScope {signed_for} {region}"
        u = urlsplit(self.path)
        # All services but S3 encode the path twice.
        path = u.path if service == "s3" else quote(u.path, safe="/~")
        own = hashlib.sha256(body).hexdigest()
        given = self.headers.get("x-amz-content-sha256") or own
        if given not in (own, "UNSIGNED-PAYLOAD"):
            return False, "XAmzContentSHA256Mismatch"
        headers = names.split(";")
        assert "host" in headers and "x-amz-date" in headers and (not token or "x-amz-security-token" in headers)
        date = self.headers["x-amz-date"]
        assert abs(datetime.datetime.strptime(date + "+0000", "%Y%m%dT%H%M%SZ%z").timestamp() - time.time()) < 300
        request = "\n".join([self.command, path, "&".join(sorted(u.query.split("&"))), *(f"{n}:{self.headers[n].strip()}" for n in headers), "", names, given])
        text = "\n".join(["AWS4-HMAC-SHA256", date, f"{day}/{region}/{service}/aws4_request", hashlib.sha256(request.encode()).hexdigest()])
        k = f"AWS4{secret}".encode()
        for part in (day, region, service, "aws4_request"):
            k = digest(k, part)
        return (True, whose) if digest(k, text).hex() == signature else (False, "SignatureDoesNotMatch")

    def is_down(self):
        """Whether this request for keys was answered with a failure."""
        time.sleep(SLOW_KEYS)
        with LOCK:
            SEEN[0] += 1
            n = SEEN[0]
        if FAIL and n % FAIL == 0:
            self.answer(500, b"oops")
            return True
        return False

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        path = urlsplit(self.path).path
        if path.startswith("/s3/"):
            return self.write(body)
        if path.startswith("/sts"):
            return self.sts(body)
        if path == "/oidc/token":
            return self.refresh_sso(json.loads(body))
        self.answer(404)

    def sts(self, body):
        if self.is_down():
            return
        ask = {k: v[0] for k, v in parse_qs(body.decode(), strict_parsing=True).items()}
        refuse = lambda status, code, why="Not authorized": self.answer(status, f"<ErrorResponse><Error><Type>Sender</Type><Code>{code}</Code><Message>{why}</Message></Error></ErrorResponse>")
        assert ask["Version"] == "2011-06-15" and re.fullmatch(r"[\w+=,.@-]{2,64}", ask["RoleSessionName"]) and "json" not in self.headers.get("Accept", "")
        role = ask["RoleArn"].split("/")[-1]
        if ask["Action"] == "AssumeRoleWithWebIdentity":
            if ask["WebIdentityToken"] != "web.id+tok/en=":
                return refuse(400, "InvalidIdentityToken")
            whose = f"web>{role}"
        else:
            fine, whose = self.signer("sts", body)
            if not fine:
                return refuse(403, whose)
            if role == "denied":
                return refuse(403, "AccessDenied", "User isn&apos;t authorized")
            if role == "ext" and ask.get("ExternalId") != "ex&t=1":
                return refuse(403, "AccessDenied")
            seconds = f"({ask['DurationSeconds']})" if "DurationSeconds" in ask else ""
            whose = f"{whose}{seconds}>{role}"
        key, secret, token, end = issue(whose)
        keys = f"<AccessKeyId>{key}</AccessKeyId><SecretAccessKey>{secret}</SecretAccessKey><SessionToken>{token}</SessionToken><Expiration>{utc(end)}</Expiration>"
        # The role's own names come first, and look like a key's.
        user = f"<AssumedRoleUser><AssumedRoleId>A:b</AssumedRoleId><Arn>{ask['RoleArn']}/x</Arn></AssumedRoleUser>"
        a = ask["Action"]
        self.answer(200, f'<{a}Response xmlns="https://sts.amazonaws.com/doc/2011-06-15/"><{a}Result>{user}<Credentials>{keys}</Credentials></{a}Result></{a}Response>')

    def refresh_sso(self, ask):
        if self.is_down():
            return
        old = ask.get("refreshToken")
        if (ask.get("grantType"), ask.get("clientId"), ask.get("clientSecret")) != ("refresh_token", "cid", 'cs"x') or old not in REFRESH_TOKENS:
            count("BAD REFRESH")
            return self.answer(400, {"error": "invalid_grant", "error_description": "used"})
        # Each works once.
        REFRESH_TOKENS.discard(old)
        new, token = f"refresh-{secrets.token_hex(3)}", f"sso-{secrets.token_hex(4)}"
        REFRESH_TOKENS.add(new)
        SSO_TOKENS[token] = time.time() + LIFE
        count("sso refresh")
        self.answer(200, {"accessToken": token, "expiresIn": int(LIFE), "refreshToken": new, "tokenType": "Bearer"})

    def do_PUT(self):
        if self.path.startswith("/s3/"):
            return self.write(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path != "/imds/latest/api/token":
            return self.answer(404)
        if self.is_down():
            return
        if self.headers.get("X-aws-ec2-metadata-token-ttl-seconds") != "21600":
            return self.answer(400)
        token = secrets.token_hex(8)
        MACHINE_TOKENS.add(token)
        self.answer(200, token)

    def do_DELETE(self):
        self.write(b"")

    def write(self, body):
        fine, whose = self.signer("s3", body)
        count(f"s3 {self.command} {whose}")
        if not fine:
            return self.answer(400 if whose == "ExpiredToken" else 403, f"<Error><Code>{whose}</Code></Error>")
        u = urlsplit(self.path)
        file, query, said, tag = self.file_of(unquote(u.path)), dict(parse_qsl(u.query, keep_blank_values=True)), b"", None
        if query:
            count("s3 parts")
        with LOCK:
            there = os.path.exists(file)
            if query:
                (status, said, tag), made = UPLOADS.ask(self.command, file, query, body)
                if made is not None:
                    self.keep(file, made)
            elif self.command == "DELETE":
                if there:
                    os.remove(file)
                status = 204
            elif there and self.headers.get("If-None-Match") == "*":
                status = 412
            else:
                self.keep(file, body)
                status = 200
        self.answer(status, said, tag)

    def keep(self, file, body):
        os.makedirs(os.path.dirname(file), exist_ok=True)
        with open(f"{file}~", "wb") as f:
            f.write(body)
        os.rename(f"{file}~", file)

    def file_of(self, path):
        assert ".." not in path
        return f"{WORK}/written/s3/{path[len('/s3/'):]}" if path.startswith("/s3/new/") else f"{WORK}/lake/s3/{path[len('/s3/'):]}"

    def do_GET(self):
        u = urlsplit(self.path)
        path, query = unquote(u.path), dict(parse_qsl(u.query))
        if path == "/counts":
            return self.answer(200, COUNTS | {"uploads left": UPLOADS.left()} if UPLOADS.left() else COUNTS)
        if path == "/who":
            return self.answer(200, KEYS[query["k"]][3])
        for prefix, serve in (("/imds/", self.machine), ("/glue/", self.catalog), ("/s3/", self.read)):
            if path.startswith(prefix):
                return serve(path, query)
        if path == "/process":
            key, secret, token, end = issue("process")
            return self.answer(200, {"Version": 1, "AccessKeyId": key, "SecretAccessKey": secret, "SessionToken": token, "Expiration": utc(end)})
        if path == "/box":
            if self.is_down():
                return
            if self.headers.get("Authorization") != "box-token":
                return self.answer(403, {"code": "AccessDenied", "message": "bad token"})
            key, secret, token, end = issue("container")
            return self.answer(200, {"AccessKeyId": key, "SecretAccessKey": secret, "Token": token, "Expiration": utc(end), "RoleArn": "x"})
        if path == "/sso/federation/credentials":
            if self.is_down():
                return
            if SSO_TOKENS.get(self.headers.get("x-amz-sso_bearer_token"), 0) < time.time():
                return self.answer(401, {"message": "Session token not found or invalid", "__type": "UnauthorizedException"})
            key, secret, token, end = issue(f"sso {query['account_id']} {query['role_name']}")
            return self.answer(200, {"roleCredentials": {"accessKeyId": key, "secretAccessKey": secret, "sessionToken": token, "expiration": int(end * 1000)}})
        self.answer(404)

    do_HEAD = do_GET

    def machine(self, path, _):
        if self.is_down():
            return
        if self.headers.get("x-aws-ec2-metadata-token") not in MACHINE_TOKENS:
            return self.answer(401)
        if path == "/imds/latest/meta-data/placement/region":
            count("machine's region")
            return self.answer(200, REGION)
        if path == "/imds/latest/meta-data/iam/security-credentials/":
            return self.answer(200, "machine-role")
        if path != "/imds/latest/meta-data/iam/security-credentials/machine-role":
            return self.answer(404)
        key, secret, token, end = issue("machine")
        self.answer(200, {"Code": "Success", "LastUpdated": utc(time.time()), "Type": "AWS-HMAC", "AccessKeyId": key, "SecretAccessKey": secret, "Token": token, "Expiration": utc(end)})

    def catalog(self, path, _):
        fine, whose = self.signer("glue")
        count(f"glue {whose}")
        if not fine:
            return self.answer(int(os.environ.get("GLUE_STATUS", 403)), {"error": {"message": whose, "type": whose, "code": 403}})
        if path == "/glue/v1/config":
            return self.answer(200, {"defaults": {"prefix": "catalogs/123"}, "overrides": {}})
        if path != "/glue/v1/catalogs/123/namespaces/n/tables/t x":
            return self.answer(404, {"error": {"message": "none", "type": "NoSuchTableException", "code": 404}})
        with open(f"{WORK}/lake/s3/lake/wh/t x/metadata/v3.metadata.json") as f:
            self.answer(200, {"metadata-location": "s3://lake/wh/t x/metadata/v3.metadata.json", "metadata": json.load(f), "config": {}})

    def read(self, path, query):
        fine, whose = self.signer("s3")
        count(f"s3 {whose}")
        if not fine:
            return self.answer(400 if whose == "ExpiredToken" else 403, f"<Error><Code>{whose}</Code></Error>")
        file = self.file_of(path)
        if "list-type" in query:
            top = file.rstrip("/") + "/"
            names = [os.path.join(d, n)[len(top):] for d, _, ns in os.walk(top) for n in ns]
            names = sorted(n for n in names if n.startswith(query.get("prefix", "")))
            dirs, start = set(), len(query.get("prefix", ""))
            if "delimiter" in query:
                dirs = {n[:start] + n[start:].split("/")[0] + "/" for n in names if "/" in n[start:]}
                names = [n for n in names if "/" not in n[start:]]
            text = lambda n: n.replace("&", "&amp;")
            keys = "".join(f"<Contents><Key>{text(n)}</Key><Size>{os.path.getsize(top + n)}</Size></Contents>" for n in names) + "".join(f"<CommonPrefixes><Prefix>{text(n)}</Prefix></CommonPrefixes>" for n in sorted(dirs))
            return self.answer(200, f"<ListBucketResult><IsTruncated>false</IsTruncated>{keys}</ListBucketResult>")
        if not os.path.isfile(file):
            return self.answer(404)
        time.sleep(SLOW)
        with open(file, "rb") as f:
            body = f.read()
        asked = self.headers.get("Range")
        if asked:
            body, place = cut(body, asked)
        self.send_response(206 if asked else 200)
        if asked:
            self.send_header("Content-Range", place)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)


class Server(ThreadingHTTPServer):
    request_queue_size = 256
    daemon_threads = True

    def handle_error(self, *_):
        # A client may leave before the answer is out, as with the slower of two reads.
        if not isinstance(sys.exception(), ConnectionError):
            super().handle_error(*_)


Server(("127.0.0.1", PORT), Handler).serve_forever()
