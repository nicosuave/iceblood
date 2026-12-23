"""Tables moved to another path, whole and then step by step. relocate.py ICEBLOOD

The files are copied as the list says and the original is taken away. Then every snapshot has to read as before."""
import csv, glob, os, shutil, subprocess, sys, tempfile

import duckdb
import duckdb_core_ext_avro
import duckdb_core_ext_iceberg
from pyiceberg.table import StaticTable

BIN = os.path.abspath(sys.argv[1])
ROOT = tempfile.mkdtemp(prefix="iceblood-move-")


def ice(q, warehouse="old", ok=True):
    r = subprocess.run([BIN, "--warehouse", f"{ROOT}/{warehouse}", q], capture_output=True, text=True)
    if (r.returncode == 0) != ok:
        raise SystemExit(f"{'FAILED' if ok else 'DID NOT FAIL'} {q}\n{r.stderr}{r.stdout}")
    return [line for line in r.stdout.split("\n") if line][1:] if ok else r.stderr


def metadata(t, warehouse):
    return max(glob.glob(f"{ROOT}/{warehouse}/{t}/metadata/v*.metadata.json"), key=lambda p: int(os.path.basename(p)[1:].split(".")[0]))


def history(t, warehouse, only=None):
    """The rows of every snapshot, as PyIceberg reads them."""
    table = StaticTable.from_metadata(metadata(t, warehouse))
    ids = only or [s.snapshot_id for s in table.metadata.snapshots]
    return {i: sorted(map(str, table.scan(snapshot_id=i).to_arrow().to_pylist())) for i in ids}


def copy(file_list, again):
    with open(file_list) as f:
        pairs = list(csv.reader(f))
    assert len({b for _, b in pairs}) == len(pairs)
    for a, b in pairs:
        assert b.startswith(f"{ROOT}/new/"), b
        # Files with deletes may come again, as they were.
        if os.path.exists(b):
            assert again and open(a, "rb").read() == open(b, "rb").read(), b
        os.makedirs(os.path.dirname(b), exist_ok=True)
        shutil.copy(a, b)
    return pairs


def move(t, extra=""):
    line = ice(f"call rewrite_table_path('{t}', '{ROOT}/old', '{ROOT}/new'{extra})")[0].split(",")
    assert line[0] == os.path.basename(metadata(t, "old")), line
    return line[0], copy(line[1], bool(extra)), int(line[2]), int(line[3])


def sizes(t):
    """Manifests have to say how large files are in their new place."""
    table = StaticTable.from_metadata(metadata(t, "new"))
    for s in table.metadata.snapshots:
        for m in s.manifests(table.io):
            assert os.path.getsize(m.manifest_path) == m.manifest_length, m.manifest_path
            for e in m.fetch_manifest_entry(table.io):
                assert os.path.getsize(e.data_file.file_path) == e.data_file.file_size_in_bytes, e.data_file.file_path


def changes(t, k):
    ice(f"insert into {t} values ({k}, 'x', 1), ({k + 1}, 'y', 2), ({k + 2}, 'x', 3), ({k + 3}, null, 4)")
    ice(f"delete from {t} where a = {k + 1} or b = 'x' and c = 3")
    ice(f"update {t} set c = c + 10 where a = {k}")


for version in (2, 3):
    t = f"t{version}"
    ice(f"create table {t} (a int, b varchar, c int) partitioned by (b) with ('format-version' = {version})")
    changes(t, 0)
    changes(t, 100)
    ice(f"call compute_table_stats('{t}')")
    ice(f"call compute_partition_stats('{t}')")
    ice(f"alter table {t} create tag keep")
    assert "isn't under" in ice(f"call rewrite_table_path('{t}', '{ROOT}/elsewhere', '/x')", ok=False)
    before = history(t, "old")
    latest, pairs, manifests, deletes = move(t)
    assert manifests > 0 and deletes > 0, (manifests, deletes)
    os.rename(f"{ROOT}/old/{t}", f"{ROOT}/old/hidden")
    assert not any(f"{ROOT}/old".encode() in open(b, "rb").read() for _, b in pairs if b.endswith(".json"))
    assert history(t, "new") == before
    sizes(t)
    ask = f"select count(*), sum(a), sum(c), count(b) from {t}"
    first = ice(ask, "new")
    d = duckdb.connect()
    for e in (duckdb_core_ext_avro, duckdb_core_ext_iceberg):
        d.execute(f"load '{e.get_extension_load_path()}'")
    assert [",".join(map(str, d.execute(f"select count(*), sum(a), sum(c), count(b) from iceberg_scan('{metadata(t, 'new')}')").fetchall()[0]))] == first
    os.rename(f"{ROOT}/old/hidden", f"{ROOT}/old/{t}")
    # Only what is new since.
    for k in range(2):
        changes(t, 200 + 100 * k)
        ice(f"call rewrite_manifests('{t}')")
        before = history(t, "old")
        old, count = latest, len(pairs)
        latest, pairs, _, _ = move(t, f", start_version => '{old}'")
        assert len(pairs) < count + 20
        os.rename(f"{ROOT}/old/{t}", f"{ROOT}/old/hidden")
        assert history(t, "new") == before
        sizes(t)
        want = ice(ask, "new")
        os.rename(f"{ROOT}/old/hidden", f"{ROOT}/old/{t}")
        assert ice(ask) == want
    # The table in its new place is one like any other.
    ice(f"call rewrite_data_files('{t}', options => map('rewrite-all', 'true'))", "new")
    assert ice(ask, "new") == want
    ice(f"call expire_snapshots(table => '{t}', older_than => timestamp '2100-01-01')", "new")
    assert ice(ask, "new") == want
print("tables read the same in their new place")
