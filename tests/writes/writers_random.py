"""Statements of several writers on one table at once, against the same statements one after another in DuckDB.

    writers_random.py ICEBLOOD SEED [WRITERS [STATEMENTS]]     every snapshot must be what the statements up to it give
    writers_random.py ICEBLOOD appends [SECONDS]               UPDATEs of one partition while another gets rows all the time

In the first form each statement writes its own number into the rows that it adds or changes, which tells the order of the
snapshots. Statements may fail for conflicts after their retries, but then they leave nothing. The second form prints how many
UPDATEs succeeded and how long they took, for comparing two builds.
"""
import csv, io, json, os, random, shutil, subprocess, sys, tempfile, threading, time
import duckdb

ICE, W = os.path.abspath(sys.argv[1]), tempfile.mkdtemp(prefix="concurrent-")


def ice(sql):
    r = subprocess.run([ICE, "--no-init", "--folder", W, "--workers", "2", sql], capture_output=True, text=True)
    return r.returncode, [x for x in csv.reader(io.StringIO(r.stdout)) if x and not x[0].startswith("time_us")][1:], r.stderr.strip()


def must(sql):
    code, rows, err = ice(sql)
    if code: sys.exit(f"{sql}\n{err}")
    return rows


def appends(seconds):
    must("create table t (id bigint, g int, x double) partitioned by (g)")
    must("insert into t select i, 1, i from range(3000000) r(i)")
    over, added = threading.Event(), [0]

    def add():
        while not over.is_set():
            must("insert into t values (1, 2, 1)"); added[0] += 1; time.sleep(random.uniform(.05, .3))

    writers = [threading.Thread(target=add) for _ in range(2)]
    for w in writers: w.start()
    took, failed, end = [], 0, time.time() + seconds
    while time.time() < end:
        at = time.time()
        code, _, err = ice("update t set x = x + 1 where g = 1")
        if code: failed += 1; print("failed after %.1f s: %s" % (time.time() - at, err.splitlines()[0]))
        else: took.append(time.time() - at)
    over.set()
    for w in writers: w.join()
    took.sort()
    print(f"{len(took)} UPDATEs succeeded, {failed} failed, beside {added[0]} INSERTs" + (f"; median {took[len(took) // 2]:.2f} s, slowest {took[-1]:.2f} s" if took else ""))
    x = must("select count(*), sum(x - id)::bigint from t where g = 1")[0]
    if x[0] != "3000000" or int(x[1]) != 3000000 * len(took): sys.exit(f"WRONG: {x}")


def race(seed, writers, steps):
    rnd = random.Random(seed)
    version, part = rnd.choice([2, 3]), rnd.choice(["", "partitioned by (g)", "partitioned by (bucket(3, i))"])
    first = "insert into t select i, i % 4, i * 10, 0 from range(40) r(i)"
    must(f"create table t (i int, g int, n int, tag int) {part} with ('format-version' = '{version}')"); must(first)

    def statement(tag):
        i, g, k = rnd.randrange(60), rnd.randrange(4), rnd.randrange(12)
        where = rnd.choice([f"g = {g}", f"i = {i}", f"i between {i} and {i + k}", f"g = {g} and i < {i}", f"i in ({i % 40}, {(i + 7) % 40}, {(i + 20) % 40})", f"n > {i * 10}", f"g = {g} and n < (select max(n) from t where g = {(g + 1) % 4})"])
        new = f"select r.i + {i} as i, {g} as g, r.i * 7 as n from range({k + 1}) r(i)"
        # Rows of the same files, mostly not the same ones.
        if rnd.random() < .4: return rnd.choice([f"delete from t where i in ({i % 40}, {(i + k + 1) % 40})", f"update t set n = n + 1, tag = {tag} where i in ({i % 40}, {(i + k + 1) % 40})",
            f"merge into t using (values ({i % 40}), ({(i + k + 1) % 40})) u(k) on t.i = u.k when matched then update set n = t.n * 2, tag = {tag}"])
        return rnd.choice([f"insert into t select i, g, n, {tag} from ({new})", f"update t set n = n + {k + 1}, tag = {tag} where {where}", f"update t set g = {g}, tag = {tag} where {where}",
            f"update t set n = u.n, tag = {tag} from ({new}) u where t.i = u.i", f"update t set n = -n, tag = {tag} where {where}",
            f"merge into t using ({new}) u on t.i = u.i when matched then update set n = t.n + u.n, tag = {tag} when not matched then insert values (u.i, u.g, u.n, {tag})",
            f"merge into t using ({new}) u on t.i = u.i and t.g = u.g when matched then delete when not matched then insert values (u.i, u.g, u.n, {tag})",
            f"begin; update t set n = n + 1, tag = {tag} where {where}; insert into t values ({i}, {g}, 1, {tag}); commit"])

    todo = {w: [(w * 1000 + k, statement(w * 1000 + k)) for k in range(1, steps + 1)] for w in range(1, writers + 1)}
    done, failed = {}, []

    def write(w):
        for tag, sql in todo[w]:
            code, _, err = ice(sql)
            if not code: done[tag] = sql
            elif "same time" in err or "since this transaction first read it" in err: failed.append(tag)
            else: failed.append(tag); wrong.append(f"{sql}: {err}")

    wrong = []
    ts = [threading.Thread(target=write, args=(w,)) for w in todo]
    for t in ts: t.start()
    for t in ts: t.join()
    if wrong: sys.exit("\n".join(wrong))
    # A transaction has a snapshot for each of its statements, of which the last counts.
    at = max(os.listdir(f"{W}/t/metadata"), key=lambda n: int(n[1:].split(".")[0]) if n.endswith(".metadata.json") else -1)
    snaps = json.load(open(f"{W}/t/metadata/{at}"))["snapshots"]
    line, appended = [s["snapshot-id"] for s in snaps], {s["snapshot-id"] for s in snaps if s["summary"]["operation"] == "append"}
    con = duckdb.connect(); con.execute("create table t (i int, g int, n int, tag int)"); con.execute(first)
    last, seen = {}, {"0"}
    for s in line[1:]:
        # Only the row that a statement changed last tells of it, so a snapshot is known by a number that is new in it.
        tags = {r[0] for r in must(f"select distinct tag from t at (version => {s})")}
        for x in tags - seen: last[s] = int(x)
        if len(tags - seen) > 1: sys.exit(f"WRONG: snapshot {s} has the rows of {tags - seen}")
        seen |= tags
    now = []
    for s in line[1:]:
        if s in last: now.append((s, last[s]))
        elif s in appended and now and done.get(now[-1][1], "").startswith("begin"): now[-1] = (s, now[-1][1])
        else: now.append((s, None))
    unknown = [d for d in done if d not in dict((t, s) for s, t in now)]
    for s, tag in now:
        # A DELETE leaves no number, nor does a MERGE that only deletes. It is one of those that nobody has seen.
        for guess in [tag] if tag else [u for u in unknown if "then delete" in done[u] or done[u].startswith("delete")]:
            con.execute("begin")
            qs = done[guess].replace("begin; ", "").replace("; commit", "").split("; ")
            # An UPDATE that finds no rows commits nothing and conflicts with nothing: transactions have snapshot isolation.
            for q in qs[-1:] if len(qs) > 1 and s in appended and s in last else qs: con.execute(q)
            want = sorted(map(list, con.execute("select i, g, n, tag from t").fetchall()))
            got = sorted([int(x) for x in r] for r in must(f"select i, g, n, tag from t at (version => {s})"))
            if got == want:
                con.execute("commit")
                if tag is None: unknown.remove(guess)
                break
            con.execute("rollback")
        else: sys.exit(f"WRONG at snapshot {s}, {tag}: {done.get(tag)}\nonly there: {[r for r in got if r not in want][:5]}\nmissing: {[r for r in want if r not in got][:5]}\n(table kept in {W})")
    print(f"seed {seed}: version {version} {part or 'unpartitioned'}: {len(done)} statements in {len(now)} commits, {len(failed)} gave up, every snapshot as in DuckDB")


if sys.argv[2] == "appends": appends(int(sys.argv[3]) if len(sys.argv) > 3 else 20)
else: race(int(sys.argv[2]), *[int(x) for x in (sys.argv[3:5] + ["6", "8"][len(sys.argv[3:5]):])])
shutil.rmtree(W)
