"""Changes tables in a local directory with iceblood's maintenance statements, and reads them with PyIceberg
after each step and with DuckDB at the end. local.py ICEBLOOD"""
import glob, os, shutil, subprocess, sys, tempfile

import duckdb
import duckdb_core_ext_avro
import duckdb_core_ext_iceberg
from pyiceberg.table import StaticTable

BIN = os.path.abspath(sys.argv[1])
WAREHOUSE = tempfile.mkdtemp(prefix="iceblood-maintenance-")


def ice(q, warehouse=WAREHOUSE):
    r = subprocess.run([BIN, "--warehouse", warehouse, q], capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(f"FAILED {q}\n{r.stderr}{r.stdout}")
    return r.stdout


def metadata(t):
    return max(glob.glob(f"{WAREHOUSE}/{t}/metadata/v*.metadata.json"), key=lambda p: int(os.path.basename(p)[1:].split(".")[0]))


def check(t, rows):
    s = StaticTable.from_metadata(metadata(t))
    n = s.scan().to_arrow().num_rows
    assert n == rows, (t, n, rows)
    return s


def run(version):
    t = f"t{version}"
    ice(f"create table {t} (a int, b varchar) partitioned by (b) with ('format-version' = {version})")
    for i in range(4):
        ice(f"insert into {t} values ({i}, 'x'), ({i + 10}, 'y')")
    snaps = [s.snapshot_id for s in check(t, 8).metadata.snapshots]
    ice(f"alter table {t} create tag keep as of version {snaps[1]} retain 5 days")
    ice(f"alter table {t} create branch dev")
    ice(f"alter table {t} write ordered by a desc")
    ice(f"call rewrite_manifests('{t}')")
    s = check(t, 8)
    assert len(s.inspect.manifests()) == 1
    ice(f"call rollback_to_snapshot('{t}', {snaps[2]})")
    check(t, 6)
    ice(f"call fast_forward('{t}', 'main', 'dev')")
    check(t, 8)
    ice(f"call expire_snapshots(table => '{t}', older_than => timestamp '2099-01-01', retain_last => 1)")
    s = check(t, 8)
    assert {r for r in s.metadata.refs} == {"main", "keep", "dev"}
    # The tag's snapshot and its files outlive the expiry.
    assert s.scan(snapshot_id=snaps[1]).to_arrow().num_rows == 4
    junk, new = f"{WAREHOUSE}/{t}/data/junk.parquet", f"{WAREHOUSE}/{t}/data/new.parquet"
    for p in (junk, new):
        open(p, "w").write("x")
    os.utime(junk, (1, 1))
    ice(f"call remove_orphan_files(table => '{t}', dry_run => true)")
    assert os.path.exists(junk)
    ice(f"call remove_orphan_files(table => '{t}')")
    assert not os.path.exists(junk) and os.path.exists(new)
    check(t, 8)
    d = duckdb.connect()
    for e in (duckdb_core_ext_avro, duckdb_core_ext_iceberg):
        d.execute(f"load '{e.get_extension_load_path()}'")
    assert d.execute(f"select count(*), sum(a) from iceberg_scan('{metadata(t)}')").fetchall() == [(8, 52)]


def linked():
    """A table whose files are named through a symbolic link, looked after through the real path."""
    link = f"{WAREHOUSE}-link"
    os.symlink(WAREHOUSE, link)
    try:
        ice("create table far (a int)", link)
        for i in range(3):
            ice(f"insert into far values ({i})", link)
        files = [p for p in glob.glob(f"{WAREHOUSE}/far/**", recursive=True) if os.path.isfile(p)]
        for p in files:
            os.utime(p, (1, 1))
        ice("call remove_orphan_files(table => 'far')")
        assert all(os.path.exists(p) for p in files)
        ice("insert into far values (3)")
        ice("call expire_snapshots(table => 'far', older_than => timestamp '2099-01-01')")
        ice("call remove_orphan_files(table => 'far')", link)
        check("far", 4)
    finally:
        os.remove(link)


try:
    linked()
    for v in (2, 3):
        run(v)
    print("local: all as expected")
finally:
    shutil.rmtree(WAREHOUSE)
