"""s3_tables_probe.py ARN NAMESPACE TABLE [ROUNDS [PAUSE]]: how long S3 Tables takes to say what a table's current metadata is, by each way to ask:

refs     loadTable with snapshots=refs, as iceblood asks
all      loadTable with snapshots=all
gzip     loadTable with snapshots=refs and Accept-Encoding: gzip
same     loadTable with the ETag of the last answer, which is a 304 unless the table has changed
place    GetTableMetadataLocation, https://docs.aws.amazon.com/AmazonS3/latest/API/API_s3Buckets_GetTableMetadataLocation.html
file     the metadata file at that place, read from the table's bucket
split    place and then file, one after the other

It only reads, takes ROUNDS (20) rounds with PAUSE (5) seconds between them, and prints milliseconds and sizes but no names, so its output can be shared.
Rounds in which the table has changed since the last one are given apart, since a service may keep answers. Keys come from AWS_ACCESS_KEY_ID,
AWS_SECRET_ACCESS_KEY and AWS_SESSION_TOKEN. They need s3tables:GetTableMetadataLocation and s3tables:GetTableData, as loadTable does.
S3TABLES_ENDPOINT and S3_ENDPOINT name other servers, for a test of this script."""
import datetime
import hashlib
import hmac
import http.client
import json
import os
import statistics
import sys
import time
import urllib.parse

if len(sys.argv) < 4:
    sys.exit(__doc__)
ARN, NAMESPACE, TABLE = sys.argv[1:4]
ROUNDS, PAUSE = int(sys.argv[4]) if len(sys.argv) > 4 else 20, float(sys.argv[5]) if len(sys.argv) > 5 else 5
REGION = ARN.split(":")[3]
quoted = lambda x, safe="": urllib.parse.quote(x, safe=safe + "-_.~")
CONNECTIONS = {}


def ask(endpoint, service, path, query="", headers=None):
    """Milliseconds to the first and the last byte, and the answer. Connections stay open."""
    url = urllib.parse.urlparse(endpoint)
    key, secret, token = (os.environ.get(f"AWS_{x}", "") for x in ("ACCESS_KEY_ID", "SECRET_ACCESS_KEY", "SESSION_TOKEN"))
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    body = hashlib.sha256(b"").hexdigest()
    signed = {"host": url.netloc, "x-amz-content-sha256": body, "x-amz-date": now} | ({"x-amz-security-token": token} if token else {})
    names = ";".join(sorted(signed))
    # Every service but S3 wants the path encoded once more.
    canonical = "\n".join(["GET", path if service == "s3" else quoted(path, "/"), query, *(f"{k}:{signed[k]}" for k in sorted(signed)), "", names, body])
    scope = f"{now[:8]}/{REGION}/{service}/aws4_request"
    k = f"AWS4{secret}".encode()
    for part in (*scope.split("/"), "\n".join(["AWS4-HMAC-SHA256", now, scope, hashlib.sha256(canonical.encode()).hexdigest()])):
        k = hmac.new(k, part.encode(), hashlib.sha256).digest()
    signed["Authorization"] = f"AWS4-HMAC-SHA256 Credential={key}/{scope}, SignedHeaders={names}, Signature={k.hex()}"
    if endpoint not in CONNECTIONS:
        kind = http.client.HTTPSConnection if url.scheme == "https" else http.client.HTTPConnection
        CONNECTIONS[endpoint] = kind(url.netloc, timeout=30)
        CONNECTIONS[endpoint].connect()
    c = CONNECTIONS[endpoint]
    start = time.perf_counter()
    try:
        c.request("GET", path + (f"?{query}" if query else ""), headers=signed | (headers or {}))
        r = c.getresponse()
        first = time.perf_counter()
        data = r.read()
    except (http.client.HTTPException, OSError):
        # The server closed the connection during the pause: this round doesn't count.
        CONNECTIONS.pop(endpoint).close()
        return None
    return (first - start) * 1e3, (time.perf_counter() - start) * 1e3, r.status, r.headers, data


tables = os.environ.get("S3TABLES_ENDPOINT", f"https://s3tables.{REGION}.amazonaws.com")
load = f"/iceberg/v1/{quoted(ARN)}/namespaces/{quoted(NAMESPACE)}/tables/{quoted(TABLE)}"
place = f"/tables/{quoted(ARN)}/{quoted(NAMESPACE)}/{quoted(TABLE)}/metadata-location"


def metadata_at(url):
    bucket, _, key = url.removeprefix("s3://").partition("/")
    return os.environ.get("S3_ENDPOINT", f"https://{bucket}.s3.{REGION}.amazonaws.com"), "s3", "/" + quoted(key, "/")


seen, tag, times, notes = None, None, {}, {}
for i in range(ROUNDS + 1):
    # The first one to ask after a commit may pay for the others, so each way goes first in turn.
    ways = ["place", "refs", "all", "gzip", "same"]
    ways = ways[i % len(ways):] + ways[:i % len(ways)]
    got, at = {}, None
    for w in ways:
        if w == "place":
            r = got[w] = ask(tables, "s3tables", place)
            if r and r[2] == 200:
                at = json.loads(r[4])["metadataLocation"]
                f = got["file"] = ask(*metadata_at(at))
                if f and f[2] == 200:
                    got["split"] = (r[1] + f[0], r[1] + f[1], 200, f[3], f[4])
        elif w == "same":
            if tag:
                got[w] = ask(tables, "s3tables", load, "snapshots=refs", {"If-None-Match": tag})
        else:
            got[w] = ask(tables, "s3tables", load, "snapshots=all" if w == "all" else "snapshots=refs", {"Accept-Encoding": "gzip"} if w == "gzip" else None)
    if got.get("refs"):
        tag = got["refs"][3].get("ETag") or tag
    # The first round opens the connections.
    if i > 0:
        state = "changed" if at != seen else "unchanged"
        for w, r in got.items():
            if r:
                times.setdefault((state, w), []).append(r[:2])
                notes.setdefault((state, w), set()).add((r[2], r[3].get("Content-Encoding", "plain")))
                notes[state, w, "size"] = len(r[4])
        notes[state, "first"] = notes.get((state, "first"), []) + [ways[0]]
    seen = at
    if i < ROUNDS:
        time.sleep(PAUSE)
for state in ("changed", "unchanged"):
    if (state, "first") not in notes:
        print(f"the table was never {state} between two rounds")
        continue
    print(f"{state} since the round before, asked first: {' '.join(notes[state, 'first'])}")
    for w in ("refs", "all", "gzip", "same", "place", "file", "split"):
        if (state, w) in times:
            first, last = zip(*times[state, w])
            answers = ", ".join(f"{status} {coding}" for status, coding in sorted(notes[state, w]))
            print(f"  {w:6} first byte {statistics.median(first):6.1f} ms, last {statistics.median(last):6.1f} (up to {max(last):.1f}), {notes[state, w, 'size']:,} bytes, {answers}, {len(last)} times")
