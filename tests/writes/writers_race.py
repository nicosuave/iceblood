"""Many writers add one to the same row at once; none of the additions may be lost.

    writers_race.py ICEBLOOD WRITERS [ICEBLOOD OPTIONS..]

Without options the table is in a directory of its own. For a REST catalog set ICEBERG_CATALOG_URI and the
storage variables as for iceblood itself, and pass `--catalog`. With rest_catalog.py under FLAKY=5, which loses
every fifth answer after the commit was made, a writer may be told that the outcome is unknown; the script
then counts it as either.
"""
import subprocess, sys, tempfile, uuid

ice, writers, more = sys.argv[1], int(sys.argv[2]), sys.argv[3:]
where = [] if "--catalog" in more else ["--warehouse", tempfile.mkdtemp(prefix="iceblood-concurrent-")]
more = [m for m in more if m != "--catalog"]


def start(sql):
    return subprocess.Popen([ice, *where, *more, sql], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def run(sql):
    p = start(sql)
    out, err = p.communicate()
    if p.returncode:
        sys.exit(f"{sql}\n{err}")
    return [x for x in out.splitlines() if "time_us" not in x]


# PyIceberg, which rest_catalog.py is made of, writes no metadata of version 3.
for version in (2, 3) if where else (2,):
    t = f"n{uuid.uuid4().hex[:8]}"
    run(f"create table {t} (id int, n int) with ('format-version' = '{version}')")
    run(f"insert into {t} values (1, 0), (2, 0)")
    done = [p.communicate() + (p.returncode,) for p in [start(f"update {t} set n = n + 1 where id = 1") for _ in range(writers)]]
    ok = sum(code == 0 for _, _, code in done)
    failed = sorted({err.strip() for _, err, code in done if code})
    rows = run(f"select id, n from {t} order by id")[1:]
    n = int(rows[0].split(",")[1])
    print(f"version {version}: {ok} of {writers} updates succeeded, n = {n}", *failed, sep="\n  ")
    if not ok <= n <= writers or rows[1] != "2,0" or len(rows) != 2:
        sys.exit("an update was lost or made twice")
