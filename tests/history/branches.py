"""Random changes to a table and two branches of it, each beside a table of its own in DuckDB, with compactions in
between, and PyIceberg reading all at the end. branches.py ICEBLOOD [SEED [STEPS]]"""
import csv, glob, io, os, random, subprocess, sys, tempfile, threading

import duckdb
from pyiceberg.table import StaticTable

BIN = os.path.abspath(sys.argv[1])
SEED = int(sys.argv[2]) if len(sys.argv) > 2 else 1
STEPS = int(sys.argv[3]) if len(sys.argv) > 3 else 60
ROOT = tempfile.mkdtemp(prefix="iceblood-branches-")
R = random.Random(SEED)
D = duckdb.connect()


def ice(q, ok=True):
    r = subprocess.run([BIN, "--warehouse", ROOT, q], capture_output=True, text=True)
    if (r.returncode == 0) != ok:
        raise SystemExit(f"seed {SEED} {'FAILED' if ok else 'DID NOT FAIL'} {q}\n{r.stderr}{r.stdout}")
    return list(csv.reader(io.StringIO(r.stdout))) if ok else r.stderr


def tables(t):
    return {"": f"{t}", "dev": f"{t}.branch_dev", "try": f"{t}.branch_try"}


def check(t, after):
    for b, name in tables(t).items():
        want = [[str(x) if x is not None else "NULL" for x in r] for r in D.execute(f"select a, b from {t}_{b} order by all").fetchall()]
        got = ice(f"select a, b from {name} order by a, b")[1:]
        assert got == want, (SEED, after, name, len(got), len(want))


def table(t):
    return StaticTable.from_metadata(max(glob.glob(f"{ROOT}/{t}/metadata/v*.metadata.json"), key=lambda p: int(os.path.basename(p)[1:].split(".")[0])))


changes = 0
for version in (2, 3):
    t = f"t{version}"
    ice(f"create table {t} (a int, b text) partitioned by (bucket(2, a)) with ('format-version' = {version}, 'write.delete.mode' = '{R.choice(['merge-on-read', 'copy-on-write'])}')")
    ice(f"insert into {t} select 1, 'one'")
    for b in ("", "dev", "try"):
        D.execute(f"create table {t}_{b} as select 1 a, 'one' b")
        if b:
            ice(f"alter table {t} create branch {b}")
    for step in range(STEPS):
        b = R.choice(["", "dev", "dev", "try"])
        name, k, n = tables(t)[b], R.random(), R.randint(0, 60)
        if k < 0.4:
            q = "insert into {} values " + ", ".join(f"({R.randint(0, 60)}, '{R.choice('xyz')}')" for _ in range(R.randint(1, 5)))
        elif k < 0.55:
            q = f"delete from {{}} where a % 7 = {n % 7}"
        elif k < 0.7:
            q = f"update {{}} set b = b || '+' where a < {n}"
        elif k < 0.75:
            # From one branch into another.
            c = R.choice([x for x in tables(t) if x != b])
            q = f"insert into {name} select a + 1, b from {tables(t)[c]} where a < 20"
            ice(q)
            D.execute(f"insert into {t}_{b} select a + 1, b from {t}_{c} where a < 20")
            check(t, q)
            changes += 1
            continue
        elif k < 0.78:
            q = "truncate {}"
        else:
            what = R.choice(["rewrite_data_files", "rewrite_data_files", "rewrite_position_delete_files", "rewrite_manifests"])
            options = "" if what == "rewrite_manifests" else ", options => map('rewrite-all', 'true')"
            q = f"call {what}('{name}'{options})" if R.random() < 0.5 or not b else f"call {what}(table => '{t}', branch => '{b}'{options})"
            ice(q)
            check(t, q)
            changes += 1
            continue
        ice(q.format(name))
        D.execute(q.format(f"{t}_{b}"))
        check(t, q.format(name))
        changes += 1
    p = table(t)
    for b in tables(t):
        got = sorted((r["a"], r["b"]) for r in p.scan(snapshot_id=p.metadata.refs[b or "main"].snapshot_id).to_arrow().to_pylist())
        assert got == sorted(D.execute(f"select a, b from {t}_{b}").fetchall()), (SEED, t, b)
    # Writers on all branches at once: nothing gets lost.
    before = {b: int(ice(f"select count(*) from {n}")[1][0]) for b, n in tables(t).items()}
    many = [threading.Thread(target=ice, args=(f"insert into {n} values ({i}, 'w')",)) for n in tables(t).values() for i in range(5)]
    [x.start() for x in many], [x.join() for x in many]
    for b, n in tables(t).items():
        assert int(ice(f"select count(*) from {n}")[1][0]) == before[b] + 5, (t, b)
    # What only the whole table has, and what doesn't change.
    ice(f"alter table {t} create tag fixed")
    assert "only branches" in ice(f"insert into {t}.tag_fixed values (1, 'x')", ok=False)
    assert "no branch none" in ice(f"delete from {t}.branch_none", ok=False)
    assert "whole table" in ice(f"call expire_snapshots('{t}.branch_dev')", ok=False)
    # Publishing: the branch's rows become the table's.
    ice(f"alter table {t} create or replace branch next")
    ice(f"insert into {t}.branch_next values (1000, 'published')")
    ice(f"call fast_forward('{t}', 'main', 'next')")
    assert ice(f"select count(*) from {t} where a = 1000")[1] == ["1"]
    # A spec that isn't the table's own.
    ice(f"alter table {t} set partitioned by (truncate(1, b))")
    rows = ice(f"select a, b from {t} order by a, b")
    for spec in (0, 1):
        ice(f"call rewrite_data_files('{t}', options => map('rewrite-all', 'true', 'output-spec-id', '{spec}'))")
        assert ice(f"select distinct spec_id from {t}.data_files")[1:] == [[str(spec)]]
        assert ice(f"select a, b from {t} order by a, b") == rows
    assert "no partition spec 7" in ice(f"call rewrite_data_files('{t}', options => map('output-spec-id', '7'))", ok=False)
print(f"{changes} changes to tables and their branches agree with DuckDB")
