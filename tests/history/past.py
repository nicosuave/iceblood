"""Tables read as they were: every snapshot, branch, tag and time, against PyIceberg. past.py ICEBLOOD"""
import csv, glob, io, os, subprocess, sys, tempfile, time

from pyiceberg.table import StaticTable

BIN = os.path.abspath(sys.argv[1])
ROOT = tempfile.mkdtemp(prefix="iceblood-past-")


def ice(q, ok=True):
    r = subprocess.run([BIN, "--folder", ROOT, q], capture_output=True, text=True)
    if (r.returncode == 0) != ok:
        raise SystemExit(f"{'FAILED' if ok else 'DID NOT FAIL'} {q}\n{r.stderr}{r.stdout}")
    return list(csv.reader(io.StringIO(r.stdout))) if ok else r.stderr


def table(t):
    return StaticTable.from_metadata(max(glob.glob(f"{ROOT}/{t.replace('.', '/')}/metadata/v*.metadata.json"), key=lambda p: int(os.path.basename(p)[1:].split(".")[0])))


def rows(scan):
    """With the names of the columns first, as the CLI prints them."""
    a = scan.to_arrow()
    return [a.column_names] + sorted([["" if v is None else str(v) for v in r.values()] for r in a.to_pylist()])


def same(got, want, what):
    got = [got[0]] + sorted([["" if v == "NULL" else v for v in r] for r in got[1:]])
    assert got == want, (what, got[:5], want[:5])


checked = 0
for version in (2, 3):
    t = f"s.t{version}"
    ice(f"create table {t} (a int, b varchar) with ('format-version' = {version})")
    for i in range(4):
        ice(f"insert into {t} values ({i}, 'x'), ({i + 10}, null)")
        if i == 1:
            ice(f"alter table {t} create tag two")
            ice(f"alter table {t} create branch dev")
        ice(f"delete from {t} where a = {i + 9}")
        time.sleep(0.02)
    p = table(t)
    for e in p.metadata.snapshot_log:
        want = rows(p.scan(snapshot_id=e.snapshot_id))
        moment = f"{e.timestamp_ms // 1000}.{e.timestamp_ms % 1000:03}"
        for q in (f"{t} version as of {e.snapshot_id}", f"{t} for version as of '{e.snapshot_id}' as x", f"{t} at (version => {e.snapshot_id}) x", f"{t} as x at (version => {e.snapshot_id})",
                  f"{t}.snapshot_id_{e.snapshot_id}", f"{t} timestamp as of {moment}", f"{t}.at_timestamp_{e.timestamp_ms}",
                  f"{t} for system_time as of epoch_ms({e.timestamp_ms}) x", f"{t} at (timestamp => epoch_ms({e.timestamp_ms} + 1))"):
            same(ice(f"select * from {q}"), want, q)
            checked += 1
    two = rows(p.scan(snapshot_id=p.metadata.refs["two"].snapshot_id))
    for q in (f"{t} version as of 'two'", f"{t} at (tag => 'two')", f"{t}.tag_two", f"{t}.branch_dev", f"{t} at (branch => 'dev')"):
        same(ice(f"select * from {q}"), two, q)
    # Several states of one table in one statement, and one within a subquery.
    ids = [e.snapshot_id for e in p.metadata.snapshot_log]
    n = [len(rows(p.scan(snapshot_id=i))) - 1 for i in ids]
    q = f"select (select count(*) from {t} version as of {ids[0]}), count(*) from {t} version as of {ids[2]} x join {t} using (a)"
    assert ice(q)[1][0] == str(n[0])
    assert ice(f"with w as (select * from {t} version as of {ids[1]}) select count(*) from w")[1] == [str(n[1])]
    assert ice(f"select count(*) from {t} for timestamp as of current_timestamp")[1] == [str(n[-1])]
    for q, what in ((f"{t} version as of 5", "no snapshot, branch or tag 5"), (f"{t} timestamp as of '2001-01-01'", "no snapshot as old"), (f"{t} at (tag => 'dev')", "is a branch"),
                    (f"{t} at (branch => 'none')", "no branch none"), (f"{t} version as of null", "is null")):
        assert what in ice(f"select * from {q}", ok=False), q
    # A branch has the columns of now, everything else those of then.
    ice(f"alter table {t} add column c int")
    ice(f"alter table {t} rename column b to d")
    assert ice(f"select * from {t}.branch_dev")[0] == ["a", "d", "c"]
    for q in (f"{t}.tag_two", f"{t} version as of {ids[2]}", f"{t} for timestamp as of epoch_ms({p.metadata.snapshot_log[-1].timestamp_ms})"):
        assert ice(f"select * from {q}")[0] == ["a", "b"], q
    same(ice(f"select * from {t}.tag_two"), two, "tag_two after a change of columns")
    # A view keeps the moment that its query names.
    ice(f"create view s.v{version} as select count(*) n from {t} version as of {ids[0]}")
    ice(f"create view s.f{version} as select count(*) n from {t}.snapshots")
    assert ice(f"select * from s.v{version}, s.f{version}")[1] == [str(n[0]), str(len(ids))]
    # A table that is really called so comes first.
    ice(f"create table {t}.branch_dev (z int)")
    assert ice(f"select * from {t}.branch_dev")[0] == ["z"]
print(f"{checked} reads of earlier states agree with PyIceberg")
