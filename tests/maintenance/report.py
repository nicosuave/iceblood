"""What maintenance_report says is due gets done with the calls it gives, until nothing is due. report.py ICEBLOOD"""
import csv, io, os, subprocess, sys, tempfile

BIN = os.path.abspath(sys.argv[1])
ROOT = tempfile.mkdtemp(prefix="iceblood-report-")


def ice(q):
    r = subprocess.run([BIN, "--folder", ROOT, q], capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(f"FAILED {q}\n{r.stderr}{r.stdout}")
    return list(csv.DictReader(io.StringIO(r.stdout)))


def report(t):
    return ice(f"call maintenance_report('{t}')")


for version in (2, 3):
    t = f"t{version}"
    ice(f"create table {t} (a int, at timestamp, p varchar) partitioned by (day(at), p) with ('format-version' = {version})")
    assert report(t) == []
    for i in range(6):
        ice(f"insert into {t} values ({i}, timestamp '2026-12-01 10:00:00', 'x'), (100, timestamp '2026-12-01 11:00:00', 'x'), ({i}, timestamp '2026-12-02 10:00:00', 'y''z')")
    ice(f"insert into {t} values (9, timestamp '2026-12-01 10:00:00', 'x')")
    for i in range(5):
        ice(f"delete from {t} where a = {i} and p = 'x'")
    first = report(t)
    steps = [(r["step"], r["partition"]) for r in first]
    # Seven files saved come before six.
    data = [r for r in first if r["step"] == "rewrite_data_files" and r["partition"]]
    assert {r["partition"] for r in data} == {"day(at)=2026-12-01/p=x", "day(at)=2026-12-02/p=y'z"}, steps
    assert [float(r["score"]) for r in first] == sorted((float(r["score"]) for r in first), reverse=True)
    assert any(s == "rewrite_manifests" for s, _ in steps) and any(s == "compute_table_stats" for s, _ in steps)
    rows = ice(f"select a, \"at\", p from {t} order by 1, 2, 3")
    for turn in range(6):
        due = report(t)
        if not due:
            break
        ice(due[0]["call"])
        assert ice(f"select a, \"at\", p from {t} order by 1, 2, 3") == rows
    assert report(t) == [], report(t)
print("what was due got done")
