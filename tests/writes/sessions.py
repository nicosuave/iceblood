"""Long sessions whose tables and files change between queries, against DuckDB: what a process keeps (footers, open files, earlier table
versions, caches of pages) must never answer for something newer or older.

    sessions.py ICEBLOOD SEED ROUNDS     needs duckdb and pyarrow

Two tables live in a server with one or two engines, which writes to them while other processes do too. Queries read them as they are, at
random earlier snapshots, and both at once. Then sessions of the command line write Parquet files again and again under the same few
names, often with the same size, and read them in between.
"""
import csv, http.client, io, os, random, socket, subprocess, sys, tempfile, time
import duckdb, pyarrow as pa

ICE, SEED, ROUNDS = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R, W, db, bad = random.Random(SEED), tempfile.mkdtemp(prefix="sessions-"), duckdb.connect(), 0
with socket.socket() as s:
    s.bind(("127.0.0.1", 0)); PORT = s.getsockname()[1]


def wrong(what, got, want):
    global bad
    bad += 1
    print("BAD", what, "\n  got ", str(got)[:400], "\n  want", str(want)[:400], flush=True)


def text(rows): return sorted(["NULL" if v is None else str(v) for v in x] for x in rows)


def ice(sql, *options):
    r = subprocess.run([ICE, "--no-init", "--folder", W, *options, sql], capture_output=True, text=True)
    return r.returncode, r.stdout, r.stderr


def served(sql):
    c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=60)
    c.request("POST", "/v1/query", sql)
    r = c.getresponse()
    body = r.read()
    if r.status != 200: return None, body.decode()
    t = pa.ipc.open_stream(body).read_all()
    return list(zip(*(c.to_pylist() for c in t.columns))), ""


def change(t):
    a, b, k = R.randrange(3000), R.randrange(1, 900), R.randrange(9)
    return R.choice([f"insert into {t} select x, x % 9, x * {b}, 't' || x % {b} from range({a}, {a + b}) r(x)", f"delete from {t} where id between {a} and {a + b}", f"delete from {t} where k = {k} and id % 3 = {b % 3}",
                     f"update {t} set v = v + {b} where k = {k}", f"update {t} set s = 'u{b}', k = {k} where id < {a} and id % 11 = 0", f"insert into {t} values ({a}, {k}, {b}, null)",
                     f"merge into {t} using (select x id from range({a}, {a + 60}) r(x)) n on {t}.id = n.id when matched then update set v = {b} when not matched then insert values (n.id, {k}, {b}, 'm')"])


def question(places):
    a, b = R.choice(places), R.choice(places)
    k, n = R.randrange(9), R.randrange(3000)
    return R.choice(["select count(*), sum(v), min(id), max(s) from A a", "select k, count(*), sum(v), count(distinct s) from A a group by k", f"select id, k, v, s from A a where id between {n} and {n + 40}", f"select count(*), max(v) from A a where k = {k}",
                     "select count(*), sum(a.v), sum(b.v) from A a join B b on a.id = b.id", "select count(*) from A a where not exists (select 1 from B b where b.id = a.id and b.v = a.v)", "select a.k, count(b.id) from A a left join B b on a.id = b.id and a.s = b.s group by a.k",
                     "select id, v, s from A a except select id, v, s from B b"]), a, b


# ---- Tables ----
for t in "tu":
    first = f"create table {t} as select x::bigint id, (x % 9)::bigint k, (x * 7)::bigint v, 's' || x % 50 s from range(2000) r(x)"
    if (r := ice(first))[0]: sys.exit(r[2])
    db.execute(first)
server = subprocess.Popen([ICE, "serve", "--no-init", "--folder", W, "--allow-writes", "--listen", f"127.0.0.1:{PORT}", "--queries", str(R.choice([1, 2]))], stderr=subprocess.PIPE)
server.stderr.readline()
snaps, asked, changed, refused = {"t": [], "u": []}, 0, 0, 0


def keep(t):
    """Remembers the table's newest snapshot and what it holds."""
    got, why = served(f"select snapshot_id from {t}.refs where name = 'main'")
    if got is None: sys.exit(why)
    if snaps[t] and snaps[t][-1][0] == got[0][0]: return
    name = f"{t}_{len(snaps[t])}"
    db.execute(f"create table {name} as from {t}")
    snaps[t].append((got[0][0], name))


keep("t"); keep("u")
for _ in range(ROUNDS):
    for _ in range(R.randrange(3)):
        t = R.choice("tu")
        q = change(t)
        got = served(q)[1] if R.random() < .5 else (lambda r: r[2] if r[0] else "")(ice(q))
        if got: refused += 1; print("refused:", q, got[:200]); continue
        db.execute(q); keep(t); changed += 1
    if R.random() < .05:
        t = R.choice("tu")
        got = (served if R.random() < .5 else lambda x: (None, "" if ice(x)[0] == 0 else "failed"))(f"call system.rewrite_data_files('{t}')")
        if got[1]: print("maintenance:", got[1][:200])
        else: keep(t)
    places = [("t", "t"), ("u", "u")]
    for t in "tu":
        for id, name in R.sample(snaps[t], min(3, len(snaps[t]))) + snaps[t][-2:]: places.append((R.choice([f"{t} version as of {id}", f"{t} at (version => {id})"]), name))
    for _ in range(R.randrange(1, 5)):
        q, a, b = question(places)
        def at(i): return q.replace("A a", ("(select * from " + a[i] + ") a") if i == 0 else a[i] + " a").replace("B b", ("(select * from " + b[i] + ") b") if i == 0 else b[i] + " b")
        got, why = served(at(0)); asked += 1
        want = db.execute(at(1)).fetchall()
        if got is None: wrong(at(0), why, want)
        elif text(got) != text(want): wrong(at(0), text(got), text(want))
server.kill()
print(f"tables: {asked} queries over {sum(map(len, snaps.values()))} snapshots, {changed} changes, {refused} refused")

# ---- Files ----
seen = 0
for round in range(max(ROUNDS // 10, 1)):
    d = tempfile.mkdtemp(dir=W)
    names, now, parts, wants = [f"{d}/f{i}.parquet" for i in range(3)], {}, [], []
    for step in range(40):
        if not now or R.random() < .5:
            f, n, m = R.choice(names), R.choice([1000, 1000, 1000, 50000, 200000]), R.randrange(100, 999)
            q = f"select x::bigint id, (x * {m} % 1009)::bigint v, 'w' || (x * {m}) % 100 s from range({n}) r(x)"
            now[f] = q
            parts.append(f"copy ({q}) to '{f}' (row_group_size {R.choice([500, 20000, 200000])})")
        fs = R.sample(sorted(now), R.randrange(1, len(now) + 1))
        q, j = R.choice(["select count(*) n, sum(id) a, sum(v) b, max(s) c from A", "select count(*) n, sum(v) a, min(v) b, max(s) c from A where id < 700 and v > 300", "select count(*) n, sum(id) a, count(distinct v) b, min(s) c from A where s = 'w7'"]), len(wants)
        src = R.choice([f"read_parquet({fs})", f"'{fs[0]}'"]) if len(fs) > 1 else f"'{fs[0]}'"
        if not src.startswith("read"): fs = fs[:1]
        parts.append(q.replace("select", f"select {j} j,").replace("A", src, 1) if "A" in q else q)
        wants.append(tuple(map(str, db.execute(q.replace("A", "(" + " union all ".join(now[f] for f in fs) + ") q")).fetchall()[0])))
    code, out, err = ice("; ".join(parts), "--workers", R.choice(["1", "4"]))
    if code: wrong("a session with files", err, ""); continue
    got = {}
    for x in csv.reader(io.StringIO(out)):
        if len(x) == 5 and x[0].isdigit(): got[int(x[0])] = tuple(x[1:])
    for j, want in enumerate(wants):
        seen += 1
        if got.get(j) != tuple("NULL" if v == "None" else v for v in want): wrong([p for p in parts if f"select {j} j," in p], got.get(j), want)
print(f"files: {seen} queries; {bad} wrong" if bad else f"files: {seen} queries; nothing wrong")
sys.exit(bad > 0)
