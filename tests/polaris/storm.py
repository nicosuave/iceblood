"""Many writers on one table while the catalog loses, delays and refuses commits.

    storm.py ICEBLOOD [WRITERS [STATEMENTS [SEED]]]

Needs a catalog `lake` behind lossy.py: LOSSY says where (http://127.0.0.1:8291/api/catalog), and STORE where its objects are
(http://127.0.0.1:9210, up.sh's). Each writer is a chain of processes that insert rows of their own, delete some of them
again and add one to a row that all share. One in seven is killed on the way. A statement that succeeds must have happened once, one that fails not at all,
and only one that says it doesn't know may be either. Afterwards every file that the table names must be there. With
STORE_DIR, the directory that the store serves, the files are made a week old, and then `remove_orphan_files` must
remove all others: it leaves files of the last day alone.

Then the writers move money between ten accounts, in transactions that change three tables: the accounts and two lists of what was
moved. The lists must agree with each other and with the accounts, whatever happened to a COMMIT.
"""
import json, os, random, re, subprocess, sys, tempfile, threading, time, urllib.request, uuid

ice, writers, steps, seed = os.path.abspath(sys.argv[1]), *[int(sys.argv[i]) if len(sys.argv) > i else d for i, d in ((2, 8), (3, 12), (4, 1))]
LOSSY, STORE = os.environ.get("LOSSY", "http://127.0.0.1:8291/api/catalog"), os.environ.get("STORE", "http://127.0.0.1:9210")
UNSURE = "may or may not"
init = tempfile.NamedTemporaryFile("w", suffix=".sql", delete=False)
init.write(f"""create secret (type iceberg, client_id 'root', client_secret 's3cr3t', oauth2_scope 'PRINCIPAL_ROLE:ALL');
attach 'lake' as c (type iceberg, uri '{LOSSY}', access_delegation_mode 'none');"""); init.close()
env = {**os.environ, "AWS_ENDPOINT_URL": STORE, "AWS_ACCESS_KEY_ID": "test", "AWS_SECRET_ACCESS_KEY": "test", "AWS_REGION": "us-east-1"}


def run(sql, killed_after=None):
    p = subprocess.Popen([ice, "--init", init.name, sql], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
    try: out, err = p.communicate(timeout=killed_after)
    except subprocess.TimeoutExpired:
        p.kill(); p.communicate()
        return -9, [], f"killed, {UNSURE}"
    return p.returncode, [x for x in out.splitlines()[1:] if "time_us" not in x], "\n".join(x for x in err.splitlines() if "time_us" not in x)


def must(sql):
    code, rows, err = run(sql)
    if code: sys.exit(f"{sql}\n{err}")
    return rows


def lossy(share=None):
    r = urllib.request.Request(LOSSY.split("/api")[0] + "/_lossy" + (f"/{share}" if share is not None else ""), method="POST" if share is not None else "GET")
    return json.load(urllib.request.urlopen(r))


def objects(prefix):
    # Both stand-ins for S3 list without a signature being checked.
    out, more = [], ""
    while True:
        page = urllib.request.urlopen(f"{STORE}/lake?list-type=2&prefix={prefix}{more}").read().decode()
        out += re.findall(r"<Key>([^<]*)</Key>", page)
        token = re.search(r"<NextContinuationToken>([^<]*)<", page)
        if not token: return out
        more = "&continuation-token=" + urllib.request.quote(token[1], safe="")


lossy(0)
space = "storm_" + uuid.uuid4().hex[:8]
must(f"create schema c.{space}")
bad, log, lock = [], [], threading.Lock()
for version in (2, 3):
    t = f"c.{space}.t{version}"
    must(f"create table {t} (id bigint, w int, n int) with ('format-version' = '{version}')")
    must(f"insert into {t} values (-1, -1, 0)")
    before = lossy(0.35)
    sure, maybe = {}, {}
    adds = [0, 0]
    counts = {"ok": 0, "failed": 0, "unsure": 0}

    def writer(w):
        rnd = random.Random(f"{seed} {version} {w}")
        for k in range(steps):
            key = w * 1000 + k
            kind = rnd.choice(["insert", "insert", "delete", "add"])
            mine = [x for x, there in list(sure.items()) if there and x // 1000 == w and x not in maybe]
            if kind == "delete" and not mine: kind = "insert"
            if kind == "insert": sql, at = f"insert into {t} select {key}, {w}, i::int from range(50) r(i)", (key, True)
            elif kind == "delete":
                gone = rnd.choice(mine); sql, at = f"delete from {t} where id = {gone}", (gone, False)
            else: sql, at = f"update {t} set n = n + 1 where id = -1", None
            code, _, err = run(sql, rnd.uniform(0.01, 0.6) if rnd.random() < 0.15 else None)
            with lock:
                how = "ok" if code == 0 else "unsure" if UNSURE in err else "failed"
                counts[how] += 1
                if how == "failed": log.append(f"{kind}: {err[-200:]}")
                if at is None: adds[0] += how == "ok"; adds[1] += how != "failed"
                elif how == "ok": sure[at[0]] = at[1]
                elif how == "unsure": maybe[at[0]] = True
                elif at[1]: sure[at[0]] = False

    ts = [threading.Thread(target=writer, args=(w,)) for w in range(writers)]
    [x.start() for x in ts]; [x.join() for x in ts]
    after = lossy(0)
    print(f"version {version}: {counts}, spoiled {sum(after.values()) - sum(before.values())}")
    code, rows, err = run(f"select id, count(*), count(distinct n) from {t} where id >= 0 group by id")
    if code: bad.append(f"the table can't be read: {err}"); print(*bad, sep="\n"); continue
    have = {int(a): (int(b), int(c)) for a, b, c in (r.split(",") for r in rows)}
    for k in set(sure) | set(maybe) | set(have):
        there = have.get(k, (0, 0))
        fine = [(50, 50), (0, 0)] if k in maybe else [(50, 50)] if sure.get(k) else [(0, 0)]
        if there not in fine: bad.append(f"version {version}, rows of {k}: {there}, not {fine}")
    n = int(must(f"select n from {t} where id = -1")[0])
    if not adds[0] <= n <= adds[1]: bad.append(f"version {version}: {n} after {adds[0]} to {adds[1]} additions")

    # Files: all that are named are there, and all others can be found.
    named = {r.split("/lake/")[1] for r in must(f"select file_path from {t}.all_files")}
    home = min(named).split("/data/")[0] + "/"
    there = set(objects(home))
    if not there: bad.append(f"nothing in {home}")
    if named - there: bad.append(f"version {version}: {len(named - there)} files are named and gone")
    unused = {x for x in there if x.endswith((".parquet", ".puffin"))} - named
    print(f"  {len(named)} data and delete files in use, {len(unused)} others")
    if "STORE_DIR" not in os.environ: continue
    for x in there: os.utime(f"{os.environ['STORE_DIR']}/lake/{x}", (time.time() - 7 * 86400,) * 2)
    must(f"call c.system.remove_orphan_files(table => '{space}.t{version}')")
    left = {x for x in objects(home) if x.endswith((".parquet", ".puffin"))} - named
    if left: bad.append(f"version {version}: {len(left)} files that nobody names stay")
    again = {int(a): (int(b), int(c)) for a, b, c in (r.split(",") for r in must(f"select id, count(*), count(distinct n) from {t} where id >= 0 group by id"))}
    if again != have: bad.append("removing orphans changed the table")
accounts, one, two = (f"c.{space}.{x}" for x in ("accounts", "one", "two"))
must(f"create table {accounts} as select i::int as id, 100 as n from range(10) r(i)")
for t in (one, two): must(f"create table {t} (id bigint, a int, b int, n int)")
before, sure, never, counts = lossy(0.35), set(), set(), {}


def mover(w):
    rnd = random.Random(f"{seed} moves {w}")
    for k in range(steps):
        key, (a, b), n = w * 1000 + k, rnd.sample(range(10), 2), rnd.randint(1, 9)
        kind = rnd.choice(["move", "list", "list", "rollback"])
        if kind == "list": n = 0  # Only adds rows, so it goes on top of whatever others did.
        rows = [f"insert into {t} values ({key}, {a}, {b}, {n})" for t in (one, two)]
        moves = [f"update {accounts} set n = n - {n} where id = {a}", f"update {accounts} set n = n + {n} where id = {b}"] if kind == "move" else []
        sql = "; ".join(["begin", *moves, *rows, "rollback" if kind == "rollback" else "commit"])
        code, _, err = run(sql, rnd.uniform(0.01, 1.0) if rnd.random() < 0.15 else None)
        how = "ok" if code == 0 else "unsure" if UNSURE in err else "failed"
        with lock:
            counts[f"{kind} {how}"] = counts.get(f"{kind} {how}", 0) + 1
            if how == "failed": log.append(f"{kind}: {err[-200:]}")
            if kind == "rollback" or how == "failed": never.add(key)
            elif how == "ok": sure.add(key)


ts = [threading.Thread(target=mover, args=(w,)) for w in range(writers)]
[x.start() for x in ts]; [x.join() for x in ts]
after = lossy(0)
print(f"transactions: {dict(sorted(counts.items()))}, spoiled {sum(after.values()) - sum(before.values())}")
lists = [sorted(must(f"select id, a, b, n from {t}")) for t in (one, two)]
if lists[0] != lists[1]: bad.append(f"the two lists differ: {set(lists[0]) ^ set(lists[1])}")
ids = [int(r.split(",")[0]) for r in lists[0]]
if len(ids) != len(set(ids)): bad.append("a transaction was made twice")
if sure - set(ids): bad.append(f"committed and gone: {sure - set(ids)}")
if never & set(ids): bad.append(f"not committed, but there: {never & set(ids)}")
want = {i: 100 for i in range(10)}
for r in lists[0]: _, a, b, n = map(int, r.split(",")); want[a] -= n; want[b] += n
have = {int(a): int(b) for a, b in (r.split(",") for r in must(f"select id, n from {accounts}"))}
if have != want: bad.append(f"accounts are {have}, not {want}")
for t in (accounts, one, two):
    named = {r.split("/lake/")[1] for r in must(f"select file_path from {t}.all_files")}
    gone = named - set(objects(min(named).split("/data/")[0] + "/"))
    if gone: bad.append(f"{t}: {len(gone)} files are named and gone")
for l in sorted(set(log))[:8]: print("  failed:", l)
for b in bad: print("WRONG", b)
sys.exit(len(bad) > 0)
