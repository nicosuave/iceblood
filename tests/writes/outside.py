"""Statements of one server about tables of hundreds of files that other processes change in between, against DuckDB: what planning
found in the files of a manifest is kept for the next statement, and mustn't outlive a change of the table, its columns or their types.

    outside.py ICEBLOOD SEED ROUNDS     needs duckdb and pyarrow
"""
import http.client, os, random, re, socket, subprocess, sys, tempfile
import duckdb, pyarrow as pa

ICE, SEED, ROUNDS = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R, W, db, bad = random.Random(SEED), tempfile.mkdtemp(prefix="outside-"), duckdb.connect(), 0
with socket.socket() as s:
    s.bind(("127.0.0.1", 0)); PORT = s.getsockname()[1]


def ice(sql):
    r = subprocess.run([ICE, "--no-init", "--folder", W, sql], capture_output=True, text=True)
    return r.stderr if r.returncode else ""


def served(sql):
    c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=120)
    c.request("POST", "/v1/query", sql)
    r = c.getresponse(); body = r.read()
    if r.status != 200: return None, body.decode()
    t = pa.ipc.open_stream(body).read_all()
    return list(zip(*(c.to_pylist() for c in t.columns))), ""


text = lambda rows: sorted(["NULL" if v is None else str(v) for v in x] for x in rows)
UUID = "md5((x % {})::varchar)::uuid::varchar"
cols = {t: {"id": "int", "p": "int", "n": "int", "m": "decimal(9, 2)", "f": "float", "d": "date", "u": "varchar", "s": "varchar"} for t in "tu"}
fresh = 0


def value(c, typ, add):
    if c.startswith("u"): return UUID.format(R.choice([9000, 70000])) if R.random() < .8 else "upper(" + UUID.format(9000) + ")"
    return {"int": f"(x + {add})::int", "bigint": f"x::bigint * {R.choice([1, 3000000000])}", "float": f"(x % 97 + {add % 7})::float", "double": "x * 1.25::double", "date": f"date '2024-01-01' + ((x + {add}) % 900)::int",
            "varchar": f"'s' || (x + {add}) % 77"}.get(typ, f"((x + {add}) % 5000 / 4)::{typ}")


def rows(t, lo, hi):
    add = R.randrange(1000)
    return ", ".join(f"(x % {parts[t]})::{y} p" if c == "p" else f"x::{y} id" if c == "id" else f"{value(c, y, add)} {c}" for c, y in cols[t].items()) + f" from range({lo}, {hi}) r(x)"


parts = {"t": R.choice([260, 330]), "u": R.choice([257, 300])}
for t in "tu":
    size = R.choice([130000, 60000])
    q = "select " + rows(t, 0, size).replace("upper(", "(")
    if e := ice(f"create table {t} partitioned by (p) as {q}"): sys.exit(e)
    db.execute(f"create table {t} as {q}")
server = subprocess.Popen([ICE, "serve", "--no-init", "--folder", W, "--allow-writes", "--listen", f"127.0.0.1:{PORT}", "--queries", "1"], stderr=subprocess.PIPE)
server.stderr.readline()


def change(t):
    """A statement for iceblood and the same for DuckDB."""
    global fresh
    c, a, p = cols[t], R.randrange(150000), R.randrange(parts[t])
    kind = R.choice(["insert"] * 4 + ["overall", "delete", "delete", "update", "add", "drop", "rename", "widen", "widen", "swap", "replace"])
    if kind == "insert": q = f"insert into {t} select " + rows(t, a, a + R.choice([1, 40, 3000]))
    elif kind == "overall": q = f"insert into {t} select " + rows(t, 200000 + a, 200000 + a + 700)
    elif kind == "delete": q = f"delete from {t} where " + R.choice([f"p = {p}", f"p between {p} and {p + 40}", f"id % 100 = {p % 100}", f"id > {a + 60000}"])
    elif kind == "update": q = f"update {t} set " + R.choice([f"u = 'x' || u where id % 5000 = {p}", f"id = id + 1 where p = {p}", f"u = null where p = {p}"]) if "u" in c else None
    elif kind == "add":
        fresh += 1; n, y = f"n{fresh}", R.choice(["int", "varchar", "date"])
        c[n] = y; q = f"alter table {t} add column {n} {y}"
    elif kind in ("drop", "swap", "rename"):
        n = R.choice([x for x in c if x not in ("id", "p")])
        if len(c) < 5 or kind == "drop" and n == "u" and R.random() < .7: return None
        if kind == "drop": del c[n]; q = f"alter table {t} drop column {n}"
        elif kind == "rename":
            fresh += 1; m = f"{n[0]}{fresh}"; cols[t] = {m if k == n else k: v for k, v in c.items()}; q = f"alter table {t} rename column {n} to {m}"
        else:  # another column under the old name
            y = c.pop(n); c[n] = R.choice(["int", "varchar", "date"]); return [f"alter table {t} drop column {n}", f"alter table {t} add column {n} {c[n]}", f"update {t} set {n} = null"[:0] or f"insert into {t} select " + rows(t, a, a + 500)]
    elif kind == "widen":
        some = [x for x, y in c.items() if y in ("int", "float", "decimal(9, 2)")]
        if not some: return None
        n = R.choice(some); c[n] = {"int": "bigint", "float": "double"}.get(c[n], "decimal(30, 2)"); q = f"alter table {t} alter column {n} type {c[n]}"
    else:
        q = f"create or replace table {t} partitioned by (p) as select " + rows(t, a, a + R.choice([110000, 20000]))
    return [q] if q else None


def question():
    a, b = R.choice(["tu", "ut", "tt"])
    x, y = R.choice(list(cols[a])), R.choice(list(cols[a]))
    p, i = R.randrange(300), R.randrange(150000)
    some = R.choice(["", "", f" where a.p = {p}", f" where a.id < {i}", f" where a.id between {i} and {i + 5000}", f" where a.p between {p} and {p + 30}", f" where a.{y} is not null"])
    more = R.choice(["count(*)", f"count(a.{y})", f"min(a.{y})", f"max(a.{y})", f"count(distinct a.{y})"])
    same = [c for c in cols[a] if c in cols[b] and cols[a][c].split("(")[0] in ("int", "bigint", "date", "varchar") and cols[a][c] == cols[b][c] and c != "p"]
    j = R.choice(same or ["id"])
    return R.choice([
        f"select a.{x}, {more} from {a} a{some} group by a.{x}", f"select {more}, count(distinct a.{x}), min(a.{x}), max(a.{x}) from {a} a{some}",
        f"select count(*) c, count(distinct a.id), min(b.id), max(a.p) from {a} a join (select distinct {j}, min(id) id from {b} group by {j}) b on a.{j} = b.{j}{some}",
        f"select b.p, count(*) from {a} a left join (select {j}, min(p) p from {b} where p < 9 group by {j}) b on a.{j} = b.{j}{some} group by b.p",
        f"select count(*), min(a.id) from {a} a where a.{j} in (select {j} from {b} where id < {i // 50})", f"select a.id, a.{x} from {a} a{some} order by a.id, a.{x}::varchar limit 9",
        f"select count(*), max(a.id) from {a} a where not exists (select 1 from {b} b where b.{j} = a.{j} and b.p = {p})"])


asked = made = refused = 0
again = []
for _ in range(ROUNDS):
    t, was = R.choice("tu"), {k: dict(v) for k, v in cols.items()}
    qs = change(t)
    for q in qs or []:
        e = ice(q) if R.random() < .75 else served(q)[1]
        if e: refused += 1; print("refused:", q[:200], e[:200]); cols = was; break
        db.execute(q.replace(f"partitioned by (p) ", "")); made += 1
    again = again[-6:] + [question() for _ in range(2)]
    for q in again:
        try: want = db.execute(q).fetchall()
        except duckdb.Error: continue
        # A question from before a column got another type: DuckDB casts a column of numbers to dates and only fails once it has a row, we refuse at once.
        joined = re.search(r"a\.(\w+) = b\.\1\b|b\.(\w+) = a\.\2\b|in \(select (\w+) from", q)
        if joined and len({cols[t].get(joined[joined.lastindex]) == "date" for t in "tu"}) > 1 and not re.search(r"from (\w) a\b.* from \1 ", q): continue
        got, why = served(q); asked += 1
        if got is None or text(got) != text(want):
            bad += 1; g, w = text(got or []), text(want)
            print("BAD", q, "\n  after", (qs or ["nothing"])[-1][:300], "\n  got ", why or [x for x in g if x not in w][:3], "\n  want", [x for x in w if x not in g][:3], len(g), len(w), flush=True)
server.kill()
print(f"seed {SEED}: {asked} queries, {made} changes, {refused} refused, {bad} wrong")
sys.exit(bad > 0)
