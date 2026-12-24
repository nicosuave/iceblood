"""`COUNT(*)` from the manifest list. listed_counts.py ICEBLOOD

A copy of each table without its manifests shows which queries read them: those that do fail."""
import csv, glob, io, os, shutil, subprocess, sys, tempfile

BIN = os.path.abspath(sys.argv[1])
ROOT = tempfile.mkdtemp(prefix="iceblood-counts-")
bad = 0


def ask(q, root=ROOT):
    r = subprocess.run([BIN, "--folder", root, q], capture_output=True, text=True)
    return "failed" if r.returncode else [tuple(x) for x in csv.reader(io.StringIO(r.stdout))][1:]


def do(q):
    if ask(q) == "failed":
        raise SystemExit(f"FAILED {q}")


def check(name, got, want):
    global bad
    bad += got != want
    print("ok  " if got == want else "BAD ", name, "" if got == want else f"{got}, not {want}", flush=True)


def without_manifests():
    bare = tempfile.mkdtemp(prefix="iceblood-bare-")
    # Paths in the metadata are absolute, so the manifests are moved away and back instead of copied.
    gone = [p for p in glob.glob(f"{ROOT}/**/metadata/*.avro", recursive=True) if not os.path.basename(p).startswith("snap-")]
    for i, p in enumerate(gone):
        shutil.move(p, f"{bare}/{i}")
    return lambda: [shutil.move(f"{bare}/{i}", p) for i, p in enumerate(gone)] and shutil.rmtree(bare)


for v in (2, 3):
    with_ = f"with ('format-version' = {v}, 'write.delete.mode' = 'merge-on-read')"
    do(f"create table plain{v} (a int, b text) {with_}")
    for k in range(3):
        do(f"insert into plain{v} select i, 'x' from range({k * 100}, {k * 100 + 100}) t(i)")
    do(f"create table parts{v} (a int, b text) partitioned by (bucket(3, a)) {with_}")
    do(f"insert into parts{v} select i, 'x' from range(50) t(i)")
    do(f"create table cut{v} (a int, b text) {with_}")
    do(f"insert into cut{v} select i, 'x' from range(100) t(i)")
    do(f"delete from cut{v} where a % 10 = 3")
    do(f"create table none{v} (a int) {with_}")
    # From the list alone, and what the same queries give where they read manifests.
    alone = {
        f"select count(*) from plain{v}": [("300",)],
        f"select count(*), count(*) + 1 from plain{v}": [("300", "301")],
        f"select count(1) from parts{v}": [("50",)],
        f"select (select count(*) from plain{v}) - (select count(*) from parts{v})": [("250",)],
        f"select count(*) from plain{v} union all select count(*) from parts{v} order by 1": [("50",), ("300",)],
        f"with c as (select count(*) n from plain{v}) select a.n + b.n from c a, c b": [("600",)],
        f"select count(*) from plain{v} having count(*) > 300": [],
        f"select count(*) from none{v}": [("0",)],
    }
    reads = {
        f"select count(*) from cut{v}": [("90",)],
        f"select count(*) from plain{v} where a < 150": [("150",)],
        f"select count(*), sum(a) from plain{v}": [("300", "44850")],
        f"select count(a) from plain{v}": [("300",)],
        f"select (select count(*) from plain{v}), (select max(a) from plain{v})": [("300", "299")],
        f"select b, count(*) from plain{v} group by b": [("x", "300")],
        f"select count(distinct b) from plain{v}": [("1",)],
        f"select count(*) filter (where a < 7) from plain{v}": [("7",)],
        f"select count(*) from (select * from plain{v} limit 30)": [("30",)],
    }
    for q, want in (alone | reads).items():
        check(q, ask(q), want)
    back = without_manifests()
    for q, want in alone.items():
        check(f"without manifests: {q}", ask(q), want)
    check(f"without manifests: a count after deletes, v{v}", ask(f"select count(*) from cut{v}"), "failed")
    back()
    # In a transaction that has rows of its own.
    check(f"in a transaction, v{v}", ("301",) in ask(f"begin; insert into plain{v} values (1, 'y'); select count(*) from plain{v}; rollback"), True)
    check(f"after it, v{v}", ask(f"select count(*) from plain{v}"), [("300",)])
shutil.rmtree(ROOT)
sys.exit(bad > 0)
