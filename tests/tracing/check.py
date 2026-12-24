"""Traces and profiles from outside, read back through a real OpenTelemetry Collector. See README.md."""
import collections, glob, http.client, json, os, re, signal, socket, subprocess, sys, tempfile, time

from sink import Sink

if len(sys.argv) != 4: sys.exit("usage: python check.py ICEBLOOD S3SIM OTELCOL")
binary, s3sim, collector = map(os.path.abspath, sys.argv[1:])
tmp = tempfile.mkdtemp()
base = {k: v for k, v in os.environ.items() if not k.startswith(("OTEL_", "TRACE", "ICEBLOOD_", "ICEBERG_"))}
SECRET, PRIVATE = "sEcReTtOkEn", "patient-4711"
failed = []


def check(what, ok, more=""):
    print(("ok      " if ok else "FAILED  ") + what + ("" if ok else f"  {more}"), flush=True)
    if not ok: failed.append(what)


def port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def spans_of(sink):
    """What the collector passed on, as its JSON has it."""
    out = []
    for _, _, body in sink.got:
        for r in json.loads(body)["resourceSpans"]:
            of = {a["key"]: a["value"] for a in r["resource"]["attributes"]}
            for scope in r["scopeSpans"]:
                for s in scope["spans"]:
                    s["at"] = {a["key"]: next(iter(a["value"].values())) for a in s.get("attributes", [])}
                    s["of"] = {k: next(iter(v.values())) for k, v in of.items()}
                    out.append(s)
    return out


def wait_for(what, seconds=8):
    until = time.time() + seconds
    while time.time() < until:
        if what(): return True
        time.sleep(.05)
    return False


def up(at):
    try: socket.create_connection(("127.0.0.1", at), .2).close()
    except OSError: return False
    return True


def run(sql, *options, **env):
    t = time.time()
    p = subprocess.run([binary, "--no-init", "--folder", f"{tmp}/lake", *options, sql], capture_output=True, text=True, env={**base, **env}, timeout=60)
    return p, time.time() - t


def tree_holds(spans):
    """Every span but the first has a parent among them, and lies within it."""
    known, wrong = {s["spanId"]: s for s in spans}, []
    for s in spans:
        up = known.get(s.get("parentSpanId"))
        # A step's time is measured by its workers, so it may be off by a little.
        if up and (int(s["startTimeUnixNano"]) < int(up["startTimeUnixNano"]) - 2e6 or int(s["endTimeUnixNano"]) > int(up["endTimeUnixNano"]) + 2e6): wrong.append((up["name"], s["name"]))
    return wrong, [s for s in spans if s.get("parentSpanId") not in known], len(known) == len(spans)


os.mkdir(f"{tmp}/lake")
made, _ = run(f"create table people as select x as id, '{PRIVATE}' as name, x % 7 as k from range(200000) t(x); create table kinds as select x as k, 'kind '||x as kind from range(7) t(x)")
check("the tables are made", made.returncode == 0, made.stderr)
QUERY = f"select kind, count(*) n from people join kinds using (k) where name = '{PRIVATE}' and id > 1234567 - 1234500 group by kind order by kind"

# ---- Nobody asked ----
p, _ = run(QUERY)
check("without variables nothing is said or sent", p.returncode == 0 and re.fullmatch(r"time_us=\d+\n", p.stderr), p.stderr)
answer = p.stdout

# ---- Profiles ----
p, _ = run(QUERY, "--profile", "--profile-output", f"{tmp}/p.json")
check("--profile prints the phases, the scan and the steps", p.stdout == answer and all(x in p.stderr for x in ("optimize", "scan", "people", "inner join", "decode", "peak")), p.stderr)
said = json.loads(open(f"{tmp}/p.json").read())
check("--profile-output writes JSON", said["spans"][0]["name"] == "SELECT" and said["spans"][0]["attributes"]["db.response.returned_rows"] == 7, said)
p, _ = run("select 1; select 2", "--profile-output", f"{tmp}/p.json")
check("a line for each statement, in place of what was there", p.returncode == 0 and len([json.loads(x) for x in open(f"{tmp}/p.json")]) == 2, p.stderr)
check("a profile's SQL has no values", PRIVATE not in said["spans"][0]["attributes"]["db.query.text"])
p, _ = run(f"select no_such_column, '{PRIVATE}' from people", "--profile")
check("a statement that fails has a profile too", p.returncode != 0 and "SELECT" in p.stderr, p.stderr)

# ---- Storage ----
os.makedirs(f"{tmp}/s3/lake")
store = port()
sim = subprocess.Popen([s3sim, "--port", str(store), f"{tmp}/s3"], stderr=subprocess.DEVNULL)
S3 = dict(AWS_ACCESS_KEY_ID="AKIA" + SECRET, AWS_SECRET_ACCESS_KEY=SECRET, AWS_REGION="us-east-1", AWS_ENDPOINT_URL=f"http://127.0.0.1:{store}")


def of_store(method, what):
    c = http.client.HTTPConnection("127.0.0.1", store)
    c.request(method, "/_sim/" + what)
    return c.getresponse().read()


wait_for(lambda: up(store))
p, _ = run(f'create table people as select * from "{glob.glob(tmp + "/lake/people/data/*.parquet")[0]}"', "--folder", "s3://lake", **S3)
check("a table is written to the store", p.returncode == 0, p.stderr)
of_store("POST", "reset")
p, _ = run("select k, count(*), max(name) from people group by k", "--folder", "s3://lake", "--profile-output", f"{tmp}/p.json", **S3)
said, stats, asked = json.load(open(f"{tmp}/p.json")), json.loads(of_store("GET", "stats")), collections.defaultdict(list)
opened = []


def requests_in(s):
    for x in s["spans"]:
        if "http.request.method" in x["attributes"]: asked[s["name"]].append(x["attributes"])
        if x["name"] == "connect": opened.append(x["attributes"])
        requests_in(x)


requests_in(said["spans"][0])
check("every request to the store is in the profile, under the phase that waited for it",
      sum(map(len, asked.values())) == stats["gets"] + stats["lists"] + stats["heads"] and set(asked) == {"open tables", "scan people"}, (stats, {k: len(v) for k, v in asked.items()}))
check("connections are in it, with the time of DNS and TCP", 0 < len(opened) <= stats["gets"] + stats["lists"] + stats["heads"] and all(x["iceblood.tcp_ns"] > 0 and "iceblood.dns_ns" in x and "iceblood.tls_ns" not in x for x in opened), opened)
check("and no key or signature", SECRET not in json.dumps(said) and "Signature" not in json.dumps(said))
sim.kill(); sim.wait()

# ---- A real collector ----
sink, own, health = Sink(), port(), port()
open(f"{tmp}/col.yaml", "w").write(f"""
receivers: {{otlp: {{protocols: {{http: {{endpoint: "127.0.0.1:{own}"}}}}}}}}
exporters: {{otlphttp: {{endpoint: "{sink.url}", encoding: json, compression: none, sending_queue: {{enabled: false}}}}}}
service: {{telemetry: {{metrics: {{level: none}}}}, pipelines: {{traces: {{receivers: [otlp], exporters: [otlphttp]}}}}}}
""")
col = subprocess.Popen([collector, "--config", f"{tmp}/col.yaml"], stderr=open(f"{tmp}/col.log", "w"), env=base)
check("the collector starts", wait_for(lambda: up(own), 20), open(f"{tmp}/col.log").read())
to = dict(OTEL_EXPORTER_OTLP_ENDPOINT=f"http://127.0.0.1:{own}", OTEL_EXPORTER_OTLP_HEADERS=f"authorization=Bearer%20{SECRET}", OTEL_RESOURCE_ATTRIBUTES="deployment.environment.name=test")

p, _ = run(QUERY, **to)
check("a traced query answers the same", p.stdout == answer and p.returncode == 0 and p.stderr.count("\n") == 1, p.stderr)
s = spans_of(sink)
wrong, tops, single = tree_holds(s)
names = collections.Counter(x["name"] for x in s)
check("the collector takes one whole tree", len(tops) == 1 and single and not wrong and len({x["traceId"] for x in s}) == 1, (wrong, tops))
check("with the phases and steps in it", all(names[x] for x in ("SELECT", "optimize", "run", "scan people", "scan kinds")), names)
top = tops[0]["at"]
check("the statement's span follows the conventions", top.get("db.system.name") == "iceblood" and top.get("db.operation.name") == "SELECT" and int(top["db.response.returned_rows"]) == 7, top)
check("the resource is said", s[0]["of"]["service.name"] == "iceblood" and s[0]["of"]["deployment.environment.name"] == "test", s[0]["of"])
whole = json.dumps(s)
check("no value of the SQL and no credential is in any span", PRIVATE not in whole and "1234567" not in whole and SECRET not in whole)
begun = int(tops[0]["startTimeUnixNano"]) / 1e9
check("the times are the wall clock's", abs(begun - time.time()) < 30, begun)

for how, there in (("off", False), ("full", True)):
    sink.got.clear()
    run(QUERY, ICEBLOOD_TRACE_SQL=how, OTEL_EXPORTER_OTLP_COMPRESSION="gzip", **to)
    s = spans_of(sink)
    check(f"ICEBLOOD_TRACE_SQL={how}, compressed", bool(s) and (PRIVATE in json.dumps(s)) == there and any("db.query.text" in x["at"] for x in s) == there)
sink.got.clear()
run(f"create secret (type s3, key_id 'AKIA{SECRET}', secret '{SECRET}')", ICEBLOOD_TRACE_SQL="full", **to)
check("a secret's statement never goes out, even in full", SECRET not in json.dumps([x["at"] for x in spans_of(sink)]))

for how in ("redacted", "full"):
    sink.got.clear()
    for q in (f'select * from "http://me:{SECRET}@127.0.0.1:9/x.parquet"', f"select * from read_parquet('http://127.0.0.1:9/x.parquet?X-Amz-Signature={SECRET}')"): run(q, ICEBLOOD_TRACE_SQL=how, **to)
    check(f"nor does a key in an address, with {how}", len(spans_of(sink)) > 1 and SECRET not in json.dumps(spans_of(sink)))
sink.got.clear()
outer = "00-0af7651916cd43dd8448eb211c80319c-b7ad6b7169203331-0"
run("select 1", TRACEPARENT=outer + "1", **to)
s = spans_of(sink)
check("TRACEPARENT is the parent", s and s[0]["traceId"] == outer[3:35] and any(x.get("parentSpanId") == outer[36:52] for x in s), s)
sink.got.clear()
run("select 1", TRACEPARENT=outer + "0", **to)
run("select 1", OTEL_TRACES_SAMPLER="always_off", **to)
run("select 1", OTEL_SDK_DISABLED="true", **to)
check("an unsampled parent, always_off and OTEL_SDK_DISABLED send nothing", not sink.got)

# ---- The server ----
sink.got.clear()
at = port()
server = subprocess.Popen([binary, "serve", "--no-init", "--folder", f"{tmp}/lake", "--listen", f"127.0.0.1:{at}", "--queries", "2"], stderr=open(f"{tmp}/serve.log", "w"),
                          env={**base, **to, "OTEL_BSP_SCHEDULE_DELAY": "200", "ICEBLOOD_TOKEN": SECRET})
wait_for(lambda: up(at), 20)

def ask(method, path, body=None, **headers):
    c = http.client.HTTPConnection("127.0.0.1", at, timeout=30)
    c.request(method, path, body, {"Authorization": f"Bearer {SECRET}", **{k.replace("_", "-"): v for k, v in headers.items()}})
    r = c.getresponse()
    return r.status, r.read()
status, _ = ask("POST", "/v1/query", QUERY, traceparent=outer + "1", tracestate="vendor=x", Iceblood_Query_Id="key-to-the-result", Iceblood_Profile="1")
check("the server answers", status == 200)
wait_for(lambda: any(x["name"] == "SELECT" for x in spans_of(sink)) and any(x["name"].startswith("POST") for x in spans_of(sink)))
s = spans_of(sink)
wrong, tops, single = tree_holds(s)
check("the server's and the engine's spans are one tree under the client's span", len(tops) == 1 and single and not wrong and tops[0].get("parentSpanId") == outer[36:52] and {x["traceId"] for x in s} == {outer[3:35]}, (wrong, tops))
top = tops[0]
check("the request's span follows the conventions", top["name"] == "POST /v1/query" and top["kind"] == 2 and top["at"]["http.route"] == "/v1/query" and int(top["at"]["http.response.status_code"]) == 200, top)
under = [x for x in s if x.get("parentSpanId") == top["spanId"]]
check("with the wait, the statement and the answer in it", {x["name"] for x in under} == {"wait for an engine", "SELECT", "send the answer"}, under)
check("tracestate is passed on", all(x.get("traceState") == "vendor=x" for x in s))
status, body = ask("GET", "/v1/query/key-to-the-result/profile")
check("the profile is there for who asked", status == 200 and json.loads(body)["spans"][0]["attributes"]["db.response.returned_rows"] == 7, body[:300])
ask("POST", "/v1/query", QUERY, Iceblood_Query_Id="another")
check("and for nobody else", ask("GET", "/v1/query/another/profile")[0] == 404 and ask("GET", "/v1/query/none/profile")[0] == 404)
ask("POST", "/v1/schema", QUERY); ask("GET", "/v1/tables"); ask("POST", "/v1/query", f"select nothing from people where name = '{PRIVATE}'")
wait_for(lambda: any(x["at"].get("http.response.status_code") in ("400", 400) for x in spans_of(sink)))
wait_for(lambda: any(x["at"].get("db.response.status_code") for x in spans_of(sink)))
s = spans_of(sink)
whole = json.dumps(s)
check("a wrong query fails its span and not the server's", any(x["at"].get("db.response.status_code") == "42000" and x["status"].get("code") == 2 for x in s) and all(x["status"].get("code") != 2 for x in s if x["kind"] == 2))
check("no value, credential or query id leaves the server", not any(x in whole for x in (PRIVATE, SECRET, "1234567", "key-to-the-result")))
sink.got.clear()
c = http.client.HTTPConnection("127.0.0.1", at)
c.request("GET", "/v1/server", headers={"Authorization": "Bearer wrong", "traceparent": outer + "1"})
check("who has no token gets no trace", c.getresponse().status == 401 and not wait_for(lambda: sink.got, 1))
status, _ = ask("POST", "/v1/query", QUERY, traceparent=outer + "0")
check("an unsampled request isn't traced, in either process", status == 200 and not wait_for(lambda: sink.got, 1))
server.kill(); server.wait(); col.send_signal(signal.SIGTERM); col.wait()

# ---- Collectors that misbehave ----
plain = min(run(QUERY)[1] for _ in range(3))
cases = [("a slow collector", Sink(wait=30).url, 1.6), ("one that refuses", Sink(400).url, .7), ("one that fails for good", Sink(500).url, .7),
         ("nobody there", f"http://127.0.0.1:{port()}", 1.6), ("an unknown host", "http://no-such-host.invalid:4318", 1.8)]
for what, url, most in cases:
    p, took = run(QUERY, OTEL_EXPORTER_OTLP_ENDPOINT=url)
    us = int(re.search(r"time_us=(\d+)", p.stderr)[1])
    check(f"{what}: the same answer, one complaint, {took - plain:.2f} s at the end", p.stdout == answer and p.returncode == 0 and took - plain < most and p.stderr.count("can't send traces") == 1 and us < 1e6, p.stderr)
again = Sink([503, 429, 200], headers=[("retry-after", "0")])
p, _ = run(QUERY, OTEL_EXPORTER_OTLP_ENDPOINT=again.url)
check("one that is busy is asked again", len(again.got) == 3 and "can't" not in p.stderr, (len(again.got), p.stderr))
p, _ = run(QUERY, OTEL_EXPORTER_OTLP_ENDPOINT="http://user:" + SECRET + "@127.0.0.1:9/?key=" + SECRET)
check("a complaint has no credentials", SECRET not in p.stderr and p.stdout == answer, p.stderr)

at, slow = port(), Sink(wait=30)
server = subprocess.Popen([binary, "serve", "--no-init", "--folder", f"{tmp}/lake", "--listen", f"127.0.0.1:{at}"], stderr=subprocess.DEVNULL,
                          env={**base, "OTEL_EXPORTER_OTLP_ENDPOINT": slow.url, "OTEL_BSP_SCHEDULE_DELAY": "10", "OTEL_BSP_MAX_QUEUE_SIZE": "64"})
time.sleep(1)
times = []
for _ in range(100):
    c = http.client.HTTPConnection("127.0.0.1", at, timeout=30)
    t = time.time()
    c.request("POST", "/v1/query", "select 1")
    r = c.getresponse(); r.read()
    times.append(time.time() - t)
    if r.status != 200: failed.append("a query failed")
check(f"100 queries go on while the collector hangs and the queue is full ({sorted(times)[50] * 1000:.1f} ms each, {max(times) * 1000:.0f} at most)", sorted(times)[50] < .1 and max(times) < 1)
server.kill(); server.wait()
print("failed: " + ", ".join(failed) if failed else "all passed")
sys.exit(1 if failed else 0)
