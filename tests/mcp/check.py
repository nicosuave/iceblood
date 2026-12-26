"""Talks to `iceblood mcp` and to /mcp of `iceblood serve` as clients of each generation do. See README.md."""
import base64, http.client, json, os, queue, socket, subprocess, sys, tempfile, threading, time

BIN = os.path.abspath(sys.argv[1])
META, NOW = "io.modelcontextprotocol/", "2026-07-28"
TASKS, SKILLS = META + "tasks", META + "skills"
LONG = "SELECT count(*) FROM range(100000000000) t(a) WHERE (a * 7 + 3) % 11 = 4"
failed = 0


def check(what, ok, got=""):
    global failed
    if not ok: failed += 1
    print(("ok    " if ok else "WRONG ") + what + ("" if ok else f": {str(got)[:600]}"), flush=True)


def described(params, tasks=False, version=NOW, **meta):
    caps = {"extensions": {TASKS: {}}} if tasks else {}
    return {**(params or {}), "_meta": {META + "protocolVersion": version, META + "clientCapabilities": caps, **meta}}


class Stdio:
    def __init__(self, *args, **env):
        self.p = subprocess.Popen([BIN, "mcp", "--no-init", *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env={**os.environ, **env})
        self.got, self.other, self.n = queue.Queue(), [], 0
        threading.Thread(target=self.read, daemon=True).start()

    def read(self):
        for line in self.p.stdout: self.got.put(json.loads(line))
        self.got.put(None)

    def send(self, m): self.p.stdin.write((m if isinstance(m, str) else json.dumps(m)) + "\n"); self.p.stdin.flush()

    def begin(self, method, params=None):
        self.n += 1
        self.send({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params or {}})
        return self.n

    def wait(self, n, seconds=30):
        for m in self.other:
            if m.get("id") == n: self.other.remove(m); return m
        end = time.time() + seconds
        while (left := end - time.time()) > 0:
            try: m = self.got.get(timeout=left)
            except queue.Empty: break
            if m is None: break
            if m.get("id") == n: return m
            self.other.append(m)
        return {}

    def call(self, method, params=None, tasks=False): return self.wait(self.begin(method, described(params, tasks)))
    def tool(self, name, tasks=False, **a): return self.call("tools/call", {"name": name, "arguments": a}, tasks).get("result", {})

    def close(self):
        self.p.stdin.close()
        return self.p.wait(10)


def data(r): return r.get("structuredContent") or {}
def said(r): return " ".join(c.get("text", "") for c in r.get("content", []))


def fits(v, s):
    """Whether a value fits a schema, as far as the server's schemas go."""
    if "enum" in s: return v in s["enum"]
    kind = {"object": dict, "array": list, "string": str, "integer": int, "boolean": bool}[s["type"]]
    if not isinstance(v, kind) or kind is int and isinstance(v, bool): return False
    if kind is dict: return all(k in v for k in s.get("required", [])) and all(fits(x, s["properties"][k]) for k, x in v.items() if k in s.get("properties", {}))
    return kind is not list or "items" not in s or all(fits(x, s["items"]) for x in v)


def together(folder, books):
    """Several servers with one directory of notebooks, as each client starts its own."""
    all = [Stdio("--folder", folder, "--notebooks", books) for _ in range(3)]
    at, won, made = os.path.join(books, "shared.sql"), [], []
    open(at, "w").write("SELECT 0;\n")

    def ask(name, args): return [r["result"] for r in [c.wait(n) for c, n in [(c, c.begin("tools/call", described({"name": name, "arguments": args(i)}))) for i, c in enumerate(all)]]]
    for k in range(20):
        v = data(all[0].tool("read_notebook", notebook="shared.sql"))["version"]
        r = ask("edit_notebook", lambda i: {"notebook": "shared.sql", "version": v, "edits": [{"op": "insert", "kind": "sql", "text": f"SELECT {k * 10 + i}"}]})
        won.append(sum(not x.get("isError") for x in r))
        made.append(sum(not x.get("isError") for x in ask("create_notebook", lambda i: {"notebook": f"new{k}.sql", "cells": [{"kind": "sql", "text": f"SELECT {i}"}]})))
    check("of several servers one edits a version", won == [1] * 20 and open(at).read().count("SELECT") == 21, (won, open(at).read()))
    check("and one makes a notebook", made == [1] * 20, made)
    for c in all: c.close()


def stdio(folder, books):
    c = Stdio("--folder", folder, "--allow-writes", "--notebooks", books)
    r = c.call("server/discover")["result"]
    check("discover", r["supportedVersions"][0] == NOW and {TASKS, SKILLS} <= set(r["capabilities"]["extensions"]) and r["resultType"] == "complete" and "ttlMs" in r, r)
    tools = {t["name"]: t for t in c.call("tools/list")["result"]["tools"]}
    check("tools", list(tools) == ["list_tables", "describe_table", "query", "explain", "execute", "list_notebooks", "read_notebook", "create_notebook", "edit_notebook", "run_notebook"], list(tools))
    check("hints", tools["query"]["annotations"]["readOnlyHint"] and tools["execute"]["annotations"]["destructiveHint"], tools["query"])

    def use(name, tasks=False, **a):
        r = c.tool(name, tasks, **a)
        if not r.get("isError") and r.get("resultType") == "complete":
            check(f"{name} fits its schema", fits(data(r), tools[name]["outputSchema"]) and json.loads(said(r)) == data(r), r)
        return r

    use("execute", sql="CREATE TABLE orders AS SELECT a AS id, a % 3 AS region, a * 1.5 AS total FROM range(50) t(a)")
    r = data(use("query", sql="SELECT id, total, DATE '2026-01-31' AS d, NULL AS n, 'a\"b' AS s, 12345678901234567 AS big FROM orders ORDER BY id DESC", max_rows=2))
    check("values", r["rows"] == [[49, "73.5", "2026-01-31", None, 'a"b', "12345678901234567"], [48, "72.0", "2026-01-31", None, 'a"b', "12345678901234567"]] and r["truncated"], r)
    odd = 'x\n{"jsonrpc":"2.0","id":99,"result":{}}\r\n\u2028\u202e</script>\x1b[31m'
    r = data(use("query", sql="SELECT '" + odd + "' AS \"" + odd.replace('"', '""') + '"'))
    check("texts and names stay data", r["rows"] == [[odd]] and r["columns"][0]["name"] == odd and not [m for m in c.other if m.get("id") == 99], r)
    r = data(use("query", sql="SELECT " + ", ".join(f"repeat('x', 5000) AS c{i}" for i in range(300))))
    check("a wide row is cut too", len(json.dumps(r)) < 100_000 and r["rows"][0][0].endswith("(5000 bytes)") and len(r["rows"][0]) == 300, len(json.dumps(r)))
    check("so is a long plan", len(data(use("explain", sql="SELECT " + ", ".join(f"{i} + id AS a_long_name_for_a_column_{i}" for i in range(5000)) + " FROM orders"))["plan"]) < 70_000)
    for what, name, a in [("a property that isn't there", "query", dict(sql="SELECT 1", limit=3)), ("a number as a schema", "list_tables", dict(schema=5)), ("no text", "create_notebook", dict(notebook="x.sql", cells=[{"kind": "sql"}])),
                          ("no list of cells", "run_notebook", dict(notebook="x.sql", cells=None)), ("too many rows", "query", dict(sql="SELECT 1", max_rows=10_001))]:
        r = c.tool(name, **a); check("refused: " + what, r.get("isError"), r)
    for uri in ("iceblood://table/%20", "iceblood://table/no_such_table", "iceblood://table/%ZZ", "iceblood://notebook/no.sql", "iceblood://notebook/..%2Fx.sql", "nothing://x"):
        e = c.call("resources/read", {"uri": uri}).get("error", {}); check("no resource " + uri, e.get("code") == -32602 and e.get("data", {}).get("uri") == uri, e)
    r = c.tool("explain", sql="ANALYZE SELECT 1"); check("explain runs nothing unless told to", r.get("isError"), r)
    r = c.tool("create_notebook", notebook="/".join("abcdefghij") + ".sql", cells=[]); check("too many directories", r.get("isError"), r)
    r = data(use("query", sql="SELECT id FROM orders LIMIT 100")); check("100 rows by default", r["row_count"] == 50 and not r["truncated"], r)
    r = data(use("query", sql="SELECT repeat('x', 3000) AS s FROM orders")); check("long texts and results are cut", r["truncated"] and len(json.dumps(r)) < 80_000 and len(r["rows"][0][0]) < 2100, r)
    r = data(use("list_tables")); check("tables", r["tables"] == ["orders"], r)
    r = data(use("describe_table", table="orders")); check("columns", [x["name"] for x in r["columns"]] == ["id", "region", "total"] and "CREATE TABLE" in r["definition"], r)
    r = data(use("explain", sql="SELECT * FROM orders WHERE id > 3")); check("plan", "scan" in r["plan"], r)
    r = data(use("explain", sql="SELECT * FROM orders WHERE id > 3", analyze=True)); check("analyzed plan", "orders" in r["plan"] and "rows" in r["plan"], r)
    for name, a, want in [("query", {"sql": "SELECT\n x FROM orders"}, "line 2"), ("explain", {"sql": "SELECT x FROM orders"}, "line 1, column 8"), ("query", {"sql": "DROP TABLE orders"}, "execute"),
                          ("explain", {"sql": "DROP TABLE orders", "analyze": True}, "changes"), ("explain", {"sql": "ANALYZE DROP TABLE orders"}, "leave ANALYZE out"), ("explain", {"sql": "ANALYZE DROP TABLE orders", "analyze": True}, ""), ("query", {"sql": "EXPLAIN ANALYZE DROP TABLE orders"}, "execute"), ("query", {"sql": "WITH a AS (SELECT 1 AS id, 2 AS region, 3 AS total) INSERT INTO orders SELECT * FROM a"}, "execute"), ("query", {"sql": "SELECT 1", "max_rows": 0}, "max_rows"), ("query", {}, "sql is missing"),
                          ("describe_table", {"table": "nope"}, "42P01"), ("query", {"sql": "SELECT 1; SELECT 2"}, ""), ("query", {"sql": "SELECT * FROM '/etc/passwd.csv'"}, "")]:
        r = use(name, **a); check(f"refused: {name} {a}", r.get("isError") and want in said(r), r)

    r = c.call("resources/read", {"uri": "iceblood://table/orders"}); check("a table as a resource", "region" in r["result"]["contents"][0]["text"], r)
    for method, params, code in [("resources/read", {"uri": "iceblood://table/nope"}, -32602), ("resources/read", {"uri": "file:///etc/passwd"}, -32602), ("tools/call", {"name": "nope", "arguments": {}}, -32602),
                                 ("nope", {}, -32601), ("tasks/get", {"taskId": "nope"}, -32602), ("tasks/list", {}, -32601)]:
        r = c.wait(c.begin(method, described(params, True))); check(f"error {code}: {method} {params}", r.get("error", {}).get("code") == code, r)
    c.send("not json"); r = c.wait(None); check("error -32700", r.get("error", {}).get("code") == -32700, r)
    r = c.wait(c.begin("tools/list", described({}, version="1999-01-01"))); check("error -32022", r["error"]["code"] == -32022 and NOW in r["error"]["data"]["supported"], r)

    import hashlib
    for s in c.call("skills/list")["result"]["skills"]:
        for f in s["resources"]:
            text = c.call("resources/read", {"uri": f["uri"]})["result"]["contents"][0]["text"].encode()
            check(f"{f['uri']} has its digest", f["digest"] == "sha256:" + hashlib.sha256(text).hexdigest() and f["size"] == len(text), f)
        check("skills/get", c.call("skills/get", {"uri": s["uri"]})["result"]["skill"] == s, s["uri"])

    # Tasks, progress, cancelling.
    r = c.tool("query", True, sql=LONG); check("a long call becomes a task", r.get("resultType") == "task" and r["status"] == "working", r)
    t = r.get("taskId"); r = c.call("tasks/get", {"taskId": t})
    check("only for who knows tasks", r.get("error", {}).get("code") == -32021 and TASKS in r["error"]["data"]["requiredCapabilities"]["extensions"], r)
    c.other.clear()
    l = c.begin("subscriptions/listen", described({"notifications": {"taskIds": [t, "nope"]}}, True)); time.sleep(.3)
    c.call("tasks/cancel", {"taskId": t}, True); r = c.wait(l, 5)
    check("a cancelled task", c.call("tasks/get", {"taskId": t}, True)["result"]["status"] == "cancelled")
    notes = [m["method"] for m in c.other]; check("its subscriber hears of it", notes[:1] == ["notifications/subscriptions/acknowledged"] and "notifications/tasks" in notes and "result" in r, (c.other, r))
    r = c.tool("query", True, sql="SELECT count(*) AS n FROM range(1300000000) t(a) WHERE a % 7 = 1"); t = r.get("taskId"); end = time.time() + 60
    while t and r["status"] == "working" and time.time() < end: time.sleep(.5); r = c.call("tasks/get", {"taskId": t}, True)["result"]
    if t: check("a task's result", r["status"] == "completed" and data(r["result"])["rows"] == [[len(range(1, 1300000000, 7))]], r)
    else: print("      (too fast for a task here)")
    c.other.clear(); n = c.begin("tools/call", described({"name": "query", "arguments": {"sql": LONG}}, progressToken="p")); r = c.wait(n, 7)
    steps = [m["params"]["progress"] for m in c.other if m["method"] == "notifications/progress" and m["params"]["progressToken"] == "p"]
    check("progress", not r and len(steps) > 1 and steps == sorted(set(steps)), c.other)
    c.send({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": n}}); check("no answer to a cancelled call", not c.wait(n, 1))
    begun = time.time(); c.tool("query", sql="SELECT 1"); check("and its place is free", time.time() - begun < 2)

    # Notebooks.
    r = data(use("create_notebook", notebook="reports/sales.sql", cells=[{"kind": "markdown", "text": "# Sales"}, {"text": "SELECT region, sum(total) AS total FROM orders GROUP BY ALL", "title": "By region", "settings": 'bar { x: "region", y: "total" }'}, {"text": "SELECT count(*) AS n FROM by_region"}]))
    first = r["version"]; check("a new notebook", [x["kind"] for x in r["cells"]] == ["markdown", "sql", "sql"] and r["cells"][1]["name"] == "by_region", r)
    check("not twice", use("create_notebook", notebook="reports/sales.sql", cells=[{"text": "SELECT 1"}]).get("isError"))
    r = data(use("edit_notebook", notebook="reports/sales.sql", version=first, edits=[{"op": "insert", "after": 1, "kind": "input", "text": "/* input\nname: least\ntype: number\ndefault: 10\n*/"}, {"op": "replace", "cell": 3, "text": "SELECT count(*) AS n FROM by_region WHERE total > {{least}}"}]))
    check("edits by the old numbers", [x["kind"] for x in r["cells"]] == ["markdown", "input", "sql", "sql"] and "{{least}}" in r["cells"][3]["text"] and "bar" in r["cells"][2]["settings"], r)
    r = use("edit_notebook", notebook="reports/sales.sql", version=first, edits=[{"op": "delete", "cell": 1}]); check("an outdated version", r.get("isError") and "changed" in said(r), r)
    r = data(use("run_notebook", notebook="reports/sales.sql")); check("a run", r["complete"] and r["cells"][-1]["rows"] == [[3]], r)
    r = data(use("run_notebook", notebook="reports/sales.sql", cells=[4], inputs={"least": 620})); check("a run with other inputs", len(r["cells"]) == 1 and r["cells"][0]["rows"] == [[1]], r)
    check("listed", data(use("list_notebooks"))["notebooks"] == ["reports/sales.sql"])
    r = c.call("resources/read", {"uri": "iceblood://notebook/reports/sales.sql"}); check("as a resource", "# Sales" in r["result"]["contents"][0]["text"], r)
    os.symlink("/etc", os.path.join(books, "out"))
    for bad in ["../x.sql", "/tmp/x.sql", "out/x.sql", ".x.sql", "x.txt"]: check(f"no way out: {bad}", use("create_notebook", notebook=bad, cells=[{"text": "SELECT 1"}]).get("isError"))
    c.begin("tools/call", described({"name": "query", "arguments": {"sql": LONG}})); begun = time.time(); check("ends with its input", c.close() == 0 and time.time() - begun < 3, time.time() - begun)

    # A server that only reads, and a client of an earlier generation.
    c = Stdio("--folder", folder)
    r = c.wait(c.begin("initialize", {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}))["result"]; check("initialize", r["protocolVersion"] == "2025-11-25" and "tasks" not in r["capabilities"], r)
    c.send({"jsonrpc": "2.0", "method": "notifications/initialized"}); check("ping", c.wait(c.begin("ping")).get("result") == {})
    names = [t["name"] for t in c.wait(c.begin("tools/list"))["result"]["tools"]]; check("fewer rights, fewer tools", names == ["list_tables", "describe_table", "query", "explain"], names)
    for name, a in [("query", {"sql": "DROP TABLE orders"}), ("explain", {"sql": "DROP TABLE orders", "analyze": True})]:
        r = c.wait(c.begin("tools/call", {"name": name, "arguments": a}))["result"]; check(f"{name} changes nothing", r["isError"], r)
    r = c.wait(c.begin("tools/call", {"name": "execute", "arguments": {"sql": "DROP TABLE orders"}})); check("no execute", "error" in r, r)
    r = c.wait(c.begin("tools/call", {"name": "query", "arguments": {"sql": "SELECT count(*) FROM orders"}}))["result"]; check("the table is still there", data(r)["rows"] == [[50]] and "resultType" not in r, r)
    c.close()


def reading(folder, books):
    """Without --allow-writes a notebook's cells change nothing, and what ran before a bad one is there."""
    c = Stdio("--folder", folder, "--notebooks", books)
    c.tool("create_notebook", notebook="mixed.sql", cells=[{"text": "SELECT 1 AS a"}, {"text": "CREATE TABLE sneaky AS SELECT 1 AS a"}, {"text": "SELECT 3 AS a"}])
    r = data(c.tool("run_notebook", notebook="mixed.sql"))
    check("a run stops at a cell that would write", len(r["cells"]) == 2 and r["cells"][0]["rows"] == [[1]] and "only reads" in r["cells"][1]["error"] and not r["complete"], r)
    check("and it wrote nothing", c.tool("query", sql="SELECT * FROM sneaky").get("isError"))
    c.close()


def crowded(folder, books):
    """What doesn't fit waits no longer than it may, and does nothing once it was refused."""
    c = Stdio("--folder", folder, "--notebooks", books, "--queries", "1", "--trials", "0", "--max-waiting", "1", "--wait-timeout", "3")
    long = c.begin("tools/call", described({"name": "query", "arguments": {"sql": LONG}}))
    time.sleep(.5)
    begun = time.time()
    two = [c.begin("tools/call", described({"name": "query", "arguments": {"sql": "SELECT 1"}})) for _ in range(2)]
    late = [c.wait(n, 10).get("result", {}) for n in two]
    took = time.time() - begun
    check("one of two waits, and neither for too long", sorted("--wait-timeout" in said(r) for r in late) == [False, True] and all(r.get("isError") for r in late) and 2 < took < 6, (late, took))
    waits = c.begin("tools/call", described({"name": "query", "arguments": {"sql": "SELECT 1"}}))
    begun = time.time(); r = c.tool("list_notebooks"); check("quick tools don't wait for statements", not r.get("isError") and time.time() - begun < 1, r)
    c.wait(waits, 10)
    many = [c.begin("tools/call", described({"name": "create_notebook", "arguments": {"notebook": f"crowd{i}.sql", "cells": []}})) for i in range(200)]
    got = [c.wait(n) for n in many]
    refused = [i for i, r in enumerate(got) if "error" in r]
    check("refused calls have done nothing", all("too many calls" in got[i]["error"]["message"] for i in refused) and not any(os.path.exists(os.path.join(books, f"crowd{i}.sql")) for i in refused), got[:3])
    c.send({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": long}})
    check("a crowd leaves a server that works", data(c.tool("query", sql="SELECT 7"))["rows"] == [[7]])
    c.close()


def http_part(folder):
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
    p = subprocess.Popen([BIN, "serve", "--no-init", "--folder", folder, "--listen", f"127.0.0.1:{port}", "--queries", "1"], stdout=subprocess.DEVNULL, env={**os.environ, "ICEBLOOD_TOKEN": "sesame"})

    def post(method, params=None, tasks=False, old=False, note=False, body=None, version=NOW, **headers):
        params = params or {}
        m = {"jsonrpc": "2.0", "method": method, "params": params if old else described(params, tasks, version)}
        if not note: m["id"] = 1
        h = {"Authorization": "Bearer sesame", "Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
        if old: h["MCP-Protocol-Version"] = "2025-11-25"
        else:
            h.update({"MCP-Protocol-Version": version, "Mcp-Method": method})
            if (n := params.get("name") or params.get("uri") or params.get("taskId")): h["Mcp-Name"] = n
        h.update({k.replace("_", "-"): v for k, v in headers.items()})
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
        c.request("POST", "/mcp", body if body is not None else json.dumps(m), {k: v for k, v in h.items() if v is not None})
        r = c.getresponse(); text = r.read().decode(); c.close()
        events = [json.loads(x[6:]) for x in text.splitlines() if x.startswith("data: ")]
        return r.status, (events[-1] if events else json.loads(text) if text.startswith("{") else text), events

    try:
        for _ in range(100):
            try: socket.create_connection(("127.0.0.1", port)).close(); break
            except OSError: time.sleep(.05)
        q = {"name": "query", "arguments": {"sql": "SELECT count(*) FROM orders"}}
        st, r, _ = post("tools/call", q); check("a call over HTTP", st == 200 and data(r["result"])["rows"] == [[50]], (st, r))
        st, r, _ = post("tools/call", q, old=True); check("and of an earlier generation", st == 200 and data(r["result"])["rows"] == [[50]], (st, r))
        st, r, _ = post("initialize", {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}, old=True); check("initialize over HTTP", st == 200 and r["result"]["protocolVersion"] == "2025-11-25", (st, r))
        coded = "=?base64?" + base64.b64encode(b"query").decode() + "?="
        for what, want, code, a in [("no token", 401, None, dict(Authorization=None)), ("another token", 401, None, dict(Authorization="Bearer no")), ("a foreign origin", 403, None, dict(Origin="https://evil.example")),
                                    ("a header for another method", 400, -32020, dict(Mcp_Method="tools/list")), ("a header for another tool", 400, -32020, dict(Mcp_Name="explain")), ("no header for the method", 400, -32020, dict(Mcp_Method=None)),
                                    ("a header of another version", 400, -32020, dict(MCP_Protocol_Version="2025-11-25")), ("no JSON", 400, -32700, dict(body="{")), ("an encoded header", 200, None, dict(Mcp_Name=coded))]:
            st, r, _ = post("tools/call", q, **a); check(what, st == want and (code is None or r["error"]["code"] == code), (st, r))
        st, r, _ = post("nope"); check("an unknown method", st == 404 and r["error"]["code"] == -32601, (st, r))
        st, r, _ = post("tools/list", version="1999-01-01"); check("an unknown version", st == 400 and r["error"]["code"] == -32022, (st, r))
        st, r, _ = post("notifications/cancelled", {"requestId": 9}, note=True); check("a notification", st == 202 and r == "", (st, r))
        for m in ("GET", "DELETE"):
            c = http.client.HTTPConnection("127.0.0.1", port); c.request(m, "/mcp", headers={"Authorization": "Bearer sesame"}); check(f"{m} is refused", c.getresponse().status == 405)
        st, r, _ = post("tools/call", {"name": "query", "arguments": {"sql": LONG}}, True); r = r.get("result", r); check("a task over HTTP", r.get("resultType") == "task", r)
        st, r, _ = post("tasks/cancel", {"taskId": r.get("taskId")}, True); check("cancelled over HTTP", st == 200, r)

        def listen(ids, accept="application/json, text/event-stream"):
            begun = time.time()
            st, r, events = post("subscriptions/listen", {"notifications": {"taskIds": ids} if ids is not None else {}}, True, Accept=accept)
            return st, r, len(events), time.time() - begun
        st, r, _, took = listen([], "application/json"); check("listening takes events", st == 406 and took < 2, (st, r))
        for what, ids in [("no tasks", []), ("tasks that aren't there", ["x", "y"]), ("nothing", None)]:
            st, r, n, took = listen(ids); check("listening to " + what + " ends", st == 200 and n == 2 and took < 2, (st, r, n, took))
        st, r, _, _ = listen(["x"] * 300); check("too many tasks to listen to", r.get("error", {}).get("code") == -32602, (st, r))
        st, r, _ = post("tools/call", {"name": "query", "arguments": {"sql": LONG}}, True); task = r["result"]["taskId"]
        threading.Timer(1, lambda: post("tasks/cancel", {"taskId": task}, True)).start()
        st, r, n, took = listen([task] * 50); check("a task that is named often is told of once", st == 200 and n == 4 and took < 5, (st, r, n, took))
        st, r, _ = post("tasks/update", {"taskId": task, "inputResponses": {"none": {}}}, True); check("answers that nobody asked for are ignored", st == 200 and "result" in r, r)
        st, r, _ = post("tasks/update", {"taskId": "x", "inputResponses": {}}, True); check("but not for a task that isn't there", r["error"]["code"] == -32602, r)
        for name in ("Host", "Mcp-Method", "Mcp-Name", "MCP-Protocol-Version", "Authorization"):
            h = {"Host": f"127.0.0.1:{port}", "Authorization": "Bearer sesame", "Content-Type": "application/json", "Accept": "application/json, text/event-stream", "MCP-Protocol-Version": NOW, "Mcp-Method": "tools/call", "Mcp-Name": "query"}
            body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": described(q)})
            with socket.create_connection(("127.0.0.1", port), 10) as x:
                x.sendall(("POST /mcp HTTP/1.1\r\n" + "".join(f"{k}: {v}\r\n" for k, v in [(name, h[name]), *h.items()]) + f"Content-Length: {len(body)}\r\n\r\n{body}").encode())
                check(f"two {name} headers", x.recv(99).startswith(b"HTTP/1.1 400"))

        # A client that leaves gives its place back.
        c = http.client.HTTPConnection("127.0.0.1", port)
        c.request("POST", "/mcp", json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": described({"name": "query", "arguments": {"sql": LONG}}, progressToken=1)}),
                  {"Authorization": "Bearer sesame", "Content-Type": "application/json", "Accept": "application/json, text/event-stream", "MCP-Protocol-Version": NOW, "Mcp-Method": "tools/call", "Mcp-Name": "query"})
        r = c.getresponse(); line = r.readline(); check("progress as events", r.getheader("Content-Type").startswith("text/event-stream"), (r.status, line))
        r.close(); c.close(); begun = time.time(); st, r, _ = post("tools/call", q); check("a client that leaves cancels", st == 200 and time.time() - begun < 5, (st, r))
    finally:
        p.kill(); p.wait()


def without_token(folder):
    """Web pages can reach a server on their user's machine, by other names for it too, and mustn't get anything from it."""
    with socket.socket() as x: x.bind(("127.0.0.1", 0)); port = x.getsockname()[1]
    p = subprocess.Popen([BIN, "serve", "--no-init", "--folder", folder, "--listen", f"127.0.0.1:{port}"], env={**os.environ, "ICEBLOOD_TOKEN": ""})

    def status(**h):
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
        c.request("POST", "/mcp", json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}), {"Content-Type": "application/json", "Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2025-11-25", **{k.replace("_", "-"): v for k, v in h.items()}})
        try: return c.getresponse().status
        finally: c.close()

    try:
        for _ in range(100):
            try: socket.create_connection(("127.0.0.1", port)).close(); break
            except OSError: time.sleep(.05)
        for what, want, h in [("without a token", 200, {}), ("another name for this machine", 403, dict(Host=f"evil.example:{port}")), ("a page of another site", 403, dict(Origin="https://evil.example")), ("a page without an origin", 403, dict(Origin="null")),
                              ("a page of another port", 403, dict(Origin=f"http://127.0.0.1:{port + 1}")), ("a cross-site request", 403, dict(Sec_Fetch_Site="cross-site")), ("localhost", 200, dict(Host=f"localhost:{port}"))]:
            st = status(**h); check(f"{what}: {want}", st == want, st)
    finally:
        p.kill(); p.wait()


with tempfile.TemporaryDirectory() as d:
    folder, books = os.path.join(d, "tables"), os.path.join(d, "books")
    os.mkdir(folder); os.mkdir(books)
    stdio(folder, books); together(folder, books); reading(folder, books); crowded(folder, books); http_part(folder); without_token(folder)
print(f"{failed} wrong" if failed else "all right")
sys.exit(1 if failed else 0)
