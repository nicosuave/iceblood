"""Metadata tables, against PyIceberg's `inspect`. metadata.py ICEBLOOD

PyIceberg's answers go through DuckDB, whose way of printing nested values is iceblood's."""
import csv, glob, io, os, subprocess, sys, tempfile

import duckdb
from pyiceberg.table import StaticTable

BIN = os.path.abspath(sys.argv[1])
ROOT = tempfile.mkdtemp(prefix="iceblood-metadata-")


def ice(q):
    r = subprocess.run([BIN, "--warehouse", ROOT, q], capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(f"FAILED {q}\n{r.stderr}{r.stdout}")
    return list(csv.reader(io.StringIO(r.stdout)))


def table(t):
    return StaticTable.from_metadata(max(glob.glob(f"{ROOT}/{t}/metadata/v*.metadata.json"), key=lambda p: int(os.path.basename(p)[1:].split(".")[0])))


def tidy(v):
    # Statistics that a file lacks are null for us and Iceberg's Java, and an empty map for PyIceberg.
    return "" if v in ("NULL", "{}", None) else v


def compare(name, want, q):
    """`want`, an Arrow table, and what `q` gives, by the columns that both have."""
    con = duckdb.connect()
    con.execute("set timezone = 'UTC'")
    con.register("w", want)
    mine = {r[0] for r in ice(f"describe select * from {q}")[1:]}
    cols = [c for c in want.column_names if c in mine]
    assert set(want.column_names) <= mine, (name, set(want.column_names) - mine)
    # What an entry says of its file is compared one by one, as we have more of it, and so are the columns of `readable_metrics`, which Java sorts.
    cols = [k for c in cols for k in ([f'"{c}"."{f.name}"' for f in want.schema.field(c).type] if c in ("data_file", "readable_metrics") else [f'"{c}"'])]
    # Times are in UTC, whether their type says so or not.
    left = con.execute(f"select {', '.join(f'{c}::varchar' for c in cols)} from w").fetchall()
    got = ice(f"select {', '.join(cols)} from {q}")[1:]
    a, b = sorted([[tidy(v) for v in r] for r in left]), sorted([[tidy(v.removesuffix("+00") if v[:2] == "20" else v) for v in r] for r in got])
    if a != b:
        for x, y in zip(a, b):
            for c, i, j in zip(cols, x, y):
                assert i == j, f"{name}.{c}:\n  PyIceberg {i}\n  iceblood  {j}"
        raise AssertionError((name, len(a), len(b)))
    return len(a) * len(cols)


cells = 0
for version in (2, 3):
    t = f"t{version}"
    ice(f"create table {t} (a int, d date, s text, x decimal(20, 2), at timestamptz, f double, b blob) partitioned by (month(d), truncate(2, s), bucket(4, a)) with ('format-version' = {version}, 'write.delete.mode' = 'merge-on-read', 'write.update.mode' = 'merge-on-read')")
    for i in range(5):
        ice(f"insert into {t} values ({i}, '202{i}-01-05', 'abc{i}', {i}.5, '2024-05-0{i + 1} 01:02:03.5', {i} / 3, 'x'::blob), ({i + 5}, '1960-11-05', null, null, null, 'nan', null)")
    ice(f"alter table {t} create tag two")
    ice(f"alter table {t} create branch dev retain 7 days with snapshot retention 3 snapshots 2 days")
    ice(f"delete from {t} where a = 3")
    ice(f"update {t} set x = -99999999999999999.25 where a = 1")
    ice(f"alter table {t} rename column s to s2")
    ice(f"insert into {t} values (77, '2030-01-01', 'é', 1, now(), 0, null)")
    p = table(t)
    i = p.inspect
    for name in ("snapshots", "history", "refs", "manifests", "partitions", "entries", "files", "data_files", "delete_files", "metadata_log_entries", "all_manifests", "all_files", "all_data_files", "all_delete_files", "all_entries"):
        if not hasattr(i, name):
            print(f"PyIceberg has no {name}")
            continue
        cells += compare(name, getattr(i, name)(), f"{t}.{name}")
    for e in p.metadata.snapshot_log[::2]:
        for name in ("entries", "files", "partitions"):
            cells += compare(name, getattr(i, name)(snapshot_id=e.snapshot_id), f"{t}.{name} version as of {e.snapshot_id}")
    # PyIceberg has no `position_deletes`: rows of the files without those it names have to be the table's.
    u = f"u{version}"
    ice(f"create table {u} (a int, x decimal(20, 2), s text) partitioned by (truncate(5, x), s) with ('format-version' = {version}, 'write.delete.mode' = 'merge-on-read')")
    ice(f"insert into {u} select a.a * 10 + b.a, b.a % 2 * 7.5, case when b.a > 2 then 'it''s' end from {t} a, {t} b where a.a < 10 and b.a < 10")
    for k in (3, 5):
        ice(f"delete from {u} where a % {k} = 1")
        con = duckdb.connect()
        gone = ice(f"select file_path, pos, spec_id, partition.x_trunc, partition.s, delete_file_path from {u}.position_deletes")[1:]
        assert len(gone) == len({(f, n) for f, n, *_ in gone}) > 5 and {r[2] for r in gone} == {"0"} and {r[5] for r in gone} == {r[0] for r in ice(f"select file_path from {u}.delete_files")[1:]}
        left = []
        for f, trunc, part in ice(f"select file_path, partition.x_trunc, partition.s from {u}.data_files")[1:]:
            mine = [r for r in gone if r[0] == f]
            assert all(r[3:5] == [trunc, part] for r in mine), (trunc, part, mine)
            rows = con.execute("select a from read_parquet(?) order by file_row_number", [f]).fetchall()
            left += [str(a) for n, (a,) in enumerate(rows) if str(n) not in {r[1] for r in mine}]
        assert sorted(left) == sorted(r[0] for r in ice(f"select a from {u}")[1:])
        cells += 6 * len(gone)
    assert ice(f"select count(*) from {u}.position_deletes p join {u}.position_deletes q using (file_path, pos)")[1] == [str(len(gone))]
    assert int(ice(f"select count(*) from {u}.position_deletes version as of (select min_by(snapshot_id, committed_at) from {u}.snapshots)")[1][0]) == 0
    # Other ways to write it, and in the middle of a statement.
    n = ice(f"select count(*) from {t}.files")
    assert ice(f'select count(*) from "{t}$files"') == n
    assert ice(f"select count(*) from {t}.FILES f where f.record_count > 0") == n
    assert ice(f"select count(*) from {t}.branch_dev.files") == ice(f"select count(*) from {t}.files version as of 'dev'")
    assert ice(f"select count(*) from {t}.files f join {t}.manifests m on f.spec_id = m.partition_spec_id where m.content = 9")[1] == ["0"]
    first = p.metadata.snapshot_log[0].snapshot_id
    assert ice(f"select count(*) from {t} version as of (select snapshot_id from {t}.history order by made_current_at limit 1)") == ice(f"select count(*) from {t} version as of {first}")
print(f"{cells} cells of metadata tables agree with PyIceberg")
