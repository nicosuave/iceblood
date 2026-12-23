"""Files of other engines added to tables, tables registered, and wrong entries repaired. adopt.py ICEBLOOD"""
import datetime as dt, decimal, glob, os, shutil, subprocess, sys, tempfile, uuid

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
from pyiceberg.conversions import from_bytes
from pyiceberg.table import StaticTable

BIN = os.path.abspath(sys.argv[1])
WAREHOUSE = tempfile.mkdtemp(prefix="iceblood-adopt-")
FILES = tempfile.mkdtemp(prefix="iceblood-files-")


def ice(q, ok=True):
    r = subprocess.run([BIN, "--warehouse", WAREHOUSE, q], capture_output=True, text=True)
    if (r.returncode == 0) != ok:
        raise SystemExit(f"{'FAILED' if ok else 'DID NOT FAIL'} {q}\n{r.stderr}{r.stdout}")
    return [line for line in r.stdout.split("\n") if line][1:] if ok else r.stderr


def metadata(t):
    return max(glob.glob(f"{WAREHOUSE}/{t}/metadata/v*.metadata.json"), key=lambda p: int(os.path.basename(p)[1:].split(".")[0]))


def load(t):
    return StaticTable.from_metadata(metadata(t))


def rows(table):
    return sorted((tuple(r.values()) for r in table.to_pylist()), key=lambda r: [(v is not None, str(v)) for v in r])


def bounds(t):
    """The entries' counts and bounds have to hold for what the files have."""
    table = load(t)
    schema = table.schema()
    for task in table.scan().plan_files():
        f, data = task.file, pq.read_table(task.file.file_path.removeprefix("file://"))
        assert (f.record_count, f.file_size_in_bytes) == (data.num_rows, os.path.getsize(f.file_path.removeprefix("file://")))
        for i in f.value_counts:
            c = schema.find_field(i)
            if c.name not in data.column_names:
                continue
            col = data[c.name]
            assert f.value_counts[i] == data.num_rows and (f.null_value_counts or {}).get(i, col.null_count) == col.null_count
            values = [v for v in col.to_pylist() if v is not None and v == v]
            if i in (f.lower_bounds or {}) and values and not isinstance(values[0], (bytes, uuid.UUID)):
                lo, hi = (from_bytes(c.field_type, b[i]) for b in (f.lower_bounds, f.upper_bounds))
                got = [min(values), max(values)]
                if isinstance(got[0], dt.datetime):
                    got = [round((v.replace(tzinfo=dt.timezone.utc) - dt.datetime(1970, 1, 1, tzinfo=dt.timezone.utc)) / dt.timedelta(microseconds=1)) for v in got]
                elif isinstance(got[0], dt.date):
                    got = [(v - dt.date(1970, 1, 1)).days for v in got]
                assert lo <= got[0] and got[1] <= hi, (c.name, lo, got, hi)
                assert isinstance(got[0], str) or (lo, hi) == (got[0], got[1]), (c.name, lo, got, hi)


def sample(n, seed):
    pick = lambda k, v: None if (k * 7 + seed) % 11 == 0 else v
    return pa.table({
        "a": pa.array([pick(i, i * 3 - 40) for i in range(n)], pa.int32()), "b": pa.array([pick(i + 1, i << 33) for i in range(n)], pa.int64()),
        "x": pa.array([pick(i + 2, i / 8 - 5) for i in range(n)], pa.float32()), "y": pa.array([pick(i + 3, i / 3) for i in range(n)], pa.float64()),
        "s": pa.array([pick(i + 4, "wörter und noch viel mehr %d" % (i % 13)) for i in range(n)]), "m": pa.array([pick(i + 5, decimal.Decimal(i * 37 - 900) / 100) for i in range(n)], pa.decimal128(9, 2)),
        "w": pa.array([pick(i + 6, decimal.Decimal(i - 50) * 10**20) for i in range(n)], pa.decimal128(30, 4)), "d": pa.array([pick(i + 7, dt.date(2024, 1, 1) + dt.timedelta(i)) for i in range(n)]),
        "ts": pa.array([pick(i + 8, dt.datetime(2024, 5, 1, 3) + dt.timedelta(seconds=i * 977)) for i in range(n)], pa.timestamp("us")), "k": pa.array([pick(i + 9, i % 2 == 0) for i in range(n)]),
    })


COLUMNS = "a int, b bigint, x real, y double, s varchar, m decimal(9, 2), w decimal(30, 4), d date, ts timestamp, k boolean"

# A plain directory, with files that differ in how they store times and decimals.
os.makedirs(f"{FILES}/plain/deeper/_temporary")
every = []
for i, options in enumerate([{}, {"coerce_timestamps": "ms"}, {"version": "2.6", "store_decimal_as_integer": True}, {"write_statistics": False}, {"row_group_size": 17}]):
    part = sample(90 + i, i)
    pq.write_table(part, f"{FILES}/plain/{'deeper/' if i % 2 else ''}f{i}.parquet", **options)
    every.append(part)
open(f"{FILES}/plain/_SUCCESS", "w").close()
open(f"{FILES}/plain/deeper/_temporary/junk", "w").write("junk")
want = pa.concat_tables(every)
for version in (2, 3):
    ice(f"create table p{version} ({COLUMNS}) with ('format-version' = {version})")
    ice(f"insert into p{version} (a) values (12345)")
    assert ice(f"call add_files('p{version}', '`parquet`.`{FILES}/plain`')") == ["5,1"]
    assert "in the table already" in ice(f"call add_files('p{version}', '{FILES}/plain/f0.parquet')", ok=False)
    got = load(f"p{version}").scan(row_filter="a != 12345 or a is null").to_arrow()
    assert rows(got) == rows(want.cast(got.schema))
    bounds(f"p{version}")
    assert ice(f"select count(*), sum(a), sum(b), sum(m), max(ts), min(s) from p{version} where a <> 12345 or a is null") == \
        [",".join(str(v) for v in duckdb.sql("select count(*), sum(a), sum(b), sum(m), max(ts), min(s) from want").fetchall()[0])]
    assert ice(f"select count(*) from p{version} where ts >= timestamp '2024-05-01 20:00:00'") == [str(duckdb.sql("select count(*) from want where ts >= timestamp '2024-05-01 20:00:00'").fetchall()[0][0])]
    ice(f"call add_files(table => 'p{version}', source_table => '{FILES}/plain/f0.parquet', check_duplicate_files => false)")
    assert ice(f"select count(*) from p{version}") == [str(want.num_rows + 1 + 90)]

# Directories named after partitions, whose values are in the path alone.
duckdb.sql("create table h as select i a, i % 5 b, case when i % 3 = 0 then null else 'v/' || (i % 3) end p, date '2024-01-30' + (i % 4)::int q from range(400) t(i)")
duckdb.sql(f"copy h to '{FILES}/hive' (format parquet, partition_by (p, q))")
ice("create table h (a bigint, b bigint, p varchar, q date) partitioned by (p, q)")
assert ice(f"call add_files('h', 'parquet.`{FILES}/hive/`', map('q', '2024-01-31'))") == ["3,3"]
assert ice("select count(*), min(q), max(q) from h") == ["100,2024-01-31,2024-01-31"]
ice("truncate table h")
assert ice(f"call add_files('h', '{FILES}/hive')") == ["12,12"]
assert rows(load("h").scan().to_arrow()) == rows(duckdb.sql("from h").to_arrow_table())
assert ice("select count(*), sum(a) from h where p = 'v/1' and q > date '2024-01-31'") == [",".join(map(str, duckdb.sql("select count(*), sum(a) from h where p = 'v/1' and q > date '2024-01-31'").fetchall()[0]))]
ice("create table lost (a bigint, b bigint, p varchar, q date) partitioned by (p)")
assert "would get lost" in ice(f"call add_files('lost', '{FILES}/hive')", ok=False)

# Partitions told from the footers.
ice(f"create table m ({COLUMNS}) partitioned by (month(d), truncate(1000, a))")
os.makedirs(f"{FILES}/months")
for month in (1, 2):
    pq.write_table(pa.table({"a": pa.array([1000 * month + i for i in range(20)], pa.int32()), "d": [dt.date(2024, month, 1 + i) for i in range(20)]}), f"{FILES}/months/{month}.parquet")
assert ice(f"call add_files('m', '{FILES}/months')") == ["2,2"]
assert ice("select count(*) from m where d < date '2024-02-01'") == ["20"] and load("m").scan(row_filter="d >= '2024-02-01'").to_arrow().num_rows == 20
assert "several partitions" in ice(f"call add_files('m', '{FILES}/plain/f0.parquet')", ok=False)

# The same table by another name.
assert ice(f"call register_table('again', '{metadata('h')}')")[0].split(",")[1:] == ["400", "12"]
assert ice("select count(*) from again") == ["400"]
assert "exists already" in ice(f"call register_table('again', '{metadata('h')}')", ok=False)
assert "may be a copy" in ice("call expire_snapshots('again')", ok=False)

# Files that aren't what the table says.
for version in (2, 3):
    t = f"r{version}"
    ice(f"create table {t} (a bigint, s varchar) with ('format-version' = {version})")
    for i in range(3):
        ice(f"insert into {t} values ({i}, 'x{i}'), ({i + 10}, null)")
    assert ice(f"call repair_table(table => '{t}', repair_column_metrics => true)") == ["0,0"], "nothing is wrong yet"
    victim = sorted(f.file.file_path for f in load(t).scan().plan_files())[0].removeprefix("file://")
    schema = pq.read_schema(victim)
    pq.write_table(pa.table({"a": [500, 600, 700], "s": ["q", "r", None]}, schema=schema), victim)
    shutil.copy(victim, f"{FILES}/copy.parquet")
    os.remove(victim)
    unreadable = ice(f"call repair_table('{t}')")
    assert unreadable == ["0,0"], "a file that is gone is left alone"
    shutil.copy(f"{FILES}/copy.parquet", victim)
    assert ice(f"call repair_table('{t}', true)") == ["1,1"] and ice(f"call repair_table('{t}', true)") == ["1,1"]
    assert ice(f"call repair_table('{t}')") == ["1,1"] and ice(f"call repair_table('{t}')") == ["0,0"]
    assert ice(f"select count(*) from {t}") == ["7"]
    assert ice(f"call repair_table(table => '{t}', repair_column_metrics => true)") == ["1,1"]
    assert ice(f"select a from {t} where a = 600") == ["600"]
    bounds(t)
    assert load(t).current_snapshot().summary["total-records"] == "7"
    if version == 3:
        ids = [r for r in ice(f"select a from {t} order by a")]
        assert len(ids) == 7
print("added, registered and repaired as expected")
