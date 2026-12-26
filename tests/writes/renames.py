#!/usr/bin/env python3
"""ALTER TABLE .. RENAME TO for tables in a directory: random changes and renames against a model, all snapshots included,
renames that were stopped between their two steps, renames killed at any moment, renames beside
another writer, and several writers and renames at once.

    python3 tests/writes/renames.py BIN [SEED [ROUNDS]]
"""
import json, os, random, shutil, signal, subprocess, sys, tempfile, time

BIN = sys.argv[1]
SEED = int(sys.argv[2]) if len(sys.argv) > 2 else 1
ROUNDS = int(sys.argv[3]) if len(sys.argv) > 3 else 12
wrong = 0


def ask(root, sql, ok=True):
    p = subprocess.run([BIN, "--no-init", "--folder", root, "--mode", "jsonlines", sql], capture_output=True, text=True)
    if ok and p.returncode:
        raise RuntimeError(f"{sql}\n{p.stderr.strip()[:600]}")
    return p


def rows(root, sql):
    return [tuple(r.values()) for r in map(json.loads, ask(root, sql).stdout.splitlines()) if r]


def check(what, got, want):
    global wrong
    if got != want:
        wrong += 1
        print(f"WRONG {what}: {str(got)[:300]} instead of {str(want)[:300]}")


def snapshots(root, t):
    return [r[0] for r in rows(root, f"select snapshot_id from {t}.snapshots order by committed_at")]


def content(root, t, at=""):
    return rows(root, f"select i, s from {t} {at} order by i, s")


def random_changes(r):
    root = tempfile.mkdtemp()
    v, by = r.choice([2, 3]), r.choice(["", " partitioned by (bucket(3, i))"])
    ask(root, f"create table t0(i int, s varchar){by} with ('format-version'={v})")
    now, then, name, n = [], {}, "t0", 0
    for step in range(r.randint(6, 16)):
        k = r.choice(["insert", "insert", "delete", "update", "rename", "rename", "compact"])
        if k == "insert":
            a, m = r.randint(0, 50), r.randint(1, 40)
            ask(root, f"insert into {name} select range::int, 'v{step}' from range({a}, {a + m})")
            now += [(i, f"v{step}") for i in range(a, a + m)]
        elif k == "delete":
            m, x = r.randint(2, 5), r.randint(0, 1)
            ask(root, f"delete from {name} where i % {m} = {x}")
            now = [y for y in now if y[0] % m != x]
        elif k == "update":
            m = r.randint(2, 6)
            ask(root, f"update {name} set s = 'u{step}' where i % {m} = 1")
            now = [(i, f"u{step}") if i % m == 1 else (i, s) for i, s in now]
        elif k == "compact":
            ask(root, f"call system.rewrite_data_files('{name}')")
        else:
            n += 1
            ask(root, f"alter table {name} rename to t{n}")
            if r.random() < 0.3:  # Another table where it was, whose files must not be taken for its own.
                ask(root, f"create table {name}(z int)")
                ask(root, f"insert into {name} values (1)")
            name = f"t{n}"
        now.sort()
        check(f"seed {SEED} {root} step {step} {k}", content(root, name), now)
        for s in snapshots(root, name):
            then.setdefault(s, list(now))
    left = snapshots(root, name)
    check(f"{root} snapshots", set(left), set(then))
    for s in left:
        check(f"{root} snapshot {s}", content(root, name, f"at (version => {s})"), then[s])
    shutil.rmtree(root)


def stopped_between(r):
    """The state after the directory moved and before its metadata is a version."""
    root = tempfile.mkdtemp()
    v = r.choice([2, 3])
    ask(root, f"create table a(i int, s varchar) with ('format-version'={v})")
    ask(root, "insert into a select range, 'x' from range(100)")
    ask(root, "delete from a where i < 10")
    want = content(root, "a")
    shutil.copytree(f"{root}/a", f"{root}/old")
    ask(root, "alter table a rename to b")
    m = f"{root}/b/metadata"
    last = max((f for f in os.listdir(m) if f.startswith("v") and f.endswith(".metadata.json")), key=lambda f: int(f[1:].split(".")[0]))
    text = open(f"{m}/{last}").read()
    os.remove(f"{m}/{last}")
    os.remove(f"{m}/version-hint.text")
    shutil.copytree(f"{root}/old", f"{root}/b", dirs_exist_ok=True)
    shutil.rmtree(f"{root}/old")
    open(f"{m}/.renamed", "w").write(f"{last[1:].split('.')[0]}\n{json.loads(text)['location']}\n{text}")
    if r.random() < 0.5:
        ask(root, "insert into b values (-1, 'y')")
        want = [(-1, "y")] + want
    check(f"{root} stopped between", content(root, "b"), want)
    check(f"{root} note", os.path.exists(f"{m}/.renamed"), False)
    shutil.rmtree(root)


def killed(r):
    root = tempfile.mkdtemp()
    ask(root, "create table a(i int, s varchar)")
    for k in range(6):
        ask(root, f"insert into a select range, 'x{k}' from range(50)")
    ask(root, "delete from a where i < 5")
    want, name = content(root, "a"), "a"
    for k in range(25):
        to = f"a{k}"
        p = subprocess.Popen([BIN, "--no-init", "--folder", root, f"alter table {name} rename to {to}"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(r.random() * 0.05)
        p.send_signal(signal.SIGKILL)
        p.wait()
        there = [d for d in (name, to) if os.path.isdir(f"{root}/{d}/metadata")]
        check(f"{root} places after kill {k}", len(there), 1)
        name = there[0]
        check(f"{root} rows after kill {k}", content(root, name), want)
    shutil.rmtree(root)


def beside_a_writer(r):
    """What a writer was told is there has to be in the table, wherever that is."""
    root = tempfile.mkdtemp()
    ask(root, "create table a(i int, s varchar)")
    script = "for i in $(seq 1 60); do for t in a b; do if %s --no-init --folder %s \"insert into $t values ($i, '$t')\" >/dev/null 2>&1; then echo $i $t; fi; done; done" % (BIN, root)
    p = subprocess.Popen(["bash", "-c", script], stdout=subprocess.PIPE, text=True)
    name, moved = "a", 0
    while p.poll() is None:
        to = "b" if name == "a" else "a"
        q = ask(root, f"alter table {name} rename to {to}", ok=False)
        if q.returncode == 0:
            name, moved = to, moved + 1
        elif "at the same time" not in q.stderr and "changed" not in q.stderr:
            check(f"{root} rename", q.stderr.strip(), "")
        time.sleep(r.random() * 0.03)
    said = sorted((int(a), b) for a, b in (x.split() for x in p.stdout.read().splitlines()))
    check(f"{root} beside a writer, {moved} renames", content(root, name), said)
    shutil.rmtree(root)


def crowded(r):
    """Several writers and several who rename, some of them killed: one table is left, with every row that a writer was told is there."""
    root = tempfile.mkdtemp()
    ask(root, "create table a(i int, s varchar)")
    write = "for i in $(seq 1 25); do for t in a b c; do if %s --no-init --folder %s \"insert into $t values ($i, '%s$t')\" >/dev/null 2>&1; then echo $i %s$t; fi; done; done"
    ws = [subprocess.Popen(["bash", "-c", write % (BIN, root, w, w)], stdout=subprocess.PIPE, text=True) for w in "xy"]
    moved = 0
    while any(w.poll() is None for w in ws):
        ps = [subprocess.Popen([BIN, "--no-init", "--folder", root, "alter table %s rename to %s" % tuple(r.sample("abc", 2))], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True) for _ in range(2)]
        if r.random() < 0.3:
            time.sleep(r.random() * 0.03)
            ps[0].send_signal(signal.SIGKILL)
        for q in ps:
            err = q.communicate()[1].strip()
            moved += q.returncode == 0
            if any(x in err for x in ("can't read", "its metadata says", "lost", "panic")): check(f"{root} rename", err, "")
    there = [t for t in "abc" if ask(root, f"select 1 from {t}", ok=False).returncode == 0]
    check(f"{root} crowded, tables", len(there), 1)
    said = sorted((int(a), b) for w in ws for a, b in (x.split() for x in w.stdout.read().splitlines()))
    for t in there: check(f"{root} crowded, {moved} renames", content(root, t), said)
    if not wrong: shutil.rmtree(root)


for k in range(ROUNDS):
    r = random.Random(SEED * 1000 + k)
    random_changes(r)
    stopped_between(r)
    if k % 4 == 0:
        killed(r)
        beside_a_writer(r)
        crowded(r)
print(f"{ROUNDS} rounds from seed {SEED}, {wrong} wrong")
sys.exit(wrong > 0)
