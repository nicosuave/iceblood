"""make.py BUCKETS [SCALE]: synthetic tables for run.py, in the bucket `shapes` of the directory that s3sim serves.

| Table | Partitions | Layout |
|---|---|---|
| events | day(ts), 400 | 8 files of about 500 MB (one a day, sorted by event, ts unordered), 10,000 small files on the other days; one manifest of about 10 MB |
| payments | day(created_at), 120 | one file a day, 150,000 rows |
| users | month(created_at), 24 | one file a month, 100,000 rows, a wide JSON column |
| visits | none | 100M rows in 10 files, 74M position deletes in 10 delete files |
| settings | none | 1,000 rows in one file |

Every table has 5,200 snapshots in its metadata file. SCALE divides rows, files and snapshots. The small files of a day are hard links to one
valid file, so that a scan that fails to prune them still returns correct results. Tables are resolved through static REST catalog responses at
s3://shapes/cat. Requires about 6 GB of disk at SCALE 1."""
import json, os, random, shutil, struct, sys, uuid

import fastavro
import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
from pyiceberg.io.pyarrow import PyArrowFileIO, schema_to_pyarrow
from pyiceberg.manifest import (DataFile, DataFileContent, FileFormat, ManifestContent, ManifestEntry, ManifestEntryStatus, ManifestFile,
                                PartitionFieldSummary, write_manifest, write_manifest_list)
from pyiceberg.partitioning import PartitionField, PartitionSpec
from pyiceberg.schema import Schema
from pyiceberg.transforms import DayTransform, MonthTransform
from pyiceberg.typedef import Record
from pyiceberg.types import DecimalType, LongType, NestedField, StringType, TimestamptzType

ROOT = os.path.abspath(sys.argv[1])
SCALE = int(sys.argv[2]) if len(sys.argv) > 2 else 1
HOME, URL = f"{ROOT}/shapes", "s3://shapes"
SNAPSHOTS = max(5200 // SCALE, 2)
DAY = 86_400_000_000
LAST = 20_400  # The last day of data: 2025-11-08.
PATHS, POSITIONS = 2147483546, 2147483545  # Field ids of position delete files.
R = random.Random(1)
HEX = np.array([list(f"{b:02x}".encode()) for b in range(256)], np.uint8)
TRANSFORMS = {"day": DayTransform(), "month": MonthTransform()}


class Local(PyArrowFileIO):
    """Maps the bucket's URLs to its directory."""

    def new_input(self, at):
        return super().new_input(at.replace("s3://", ROOT + "/"))

    def new_output(self, at):
        return super().new_output(at.replace("s3://", ROOT + "/"))


def hexes(rng, n, width):
    """`n` random strings of `width` hexadecimal digits."""
    data = HEX[rng.integers(0, 256, n * width // 2, dtype=np.uint8)].tobytes()
    return pa.StringArray.from_buffers(n, pa.py_buffer(np.arange(0, n * width + 1, width, dtype=np.int32).tobytes()), pa.py_buffer(data))


def pick(rng, values, n):
    return pa.array(values).take(pa.array(rng.integers(0, len(values), n)))


def text(x):
    return pa.array(x).cast(pa.string())


def join(*parts):
    return pc.binary_join_element_wise(*parts, "")


def times(x):
    return pa.array(x, pa.timestamp("us", "UTC"))


class Table:
    def __init__(self, name, fields, by=None):
        """`fields` are (name, type) pairs. `by` is (column, 'day' or 'month')."""
        self.name, self.at = name, f"{URL}/{name}"
        self.schema = Schema(*[NestedField(i + 1, n, t, required=False) for i, (n, t) in enumerate(fields)])
        self.arrow = schema_to_pyarrow(self.schema)
        self.spec = PartitionSpec(PartitionField(self.schema.find_field(by[0]).field_id, 1000, TRANSFORMS[by[1]], f"{by[0]}_{by[1]}"), spec_id=0) if by else PartitionSpec(spec_id=0)
        self.manifests, self.snapshot = [], 7 * 10**18
        shutil.rmtree(f"{HOME}/{name}", ignore_errors=True)
        for d in ("data", "metadata"):
            os.makedirs(f"{HOME}/{name}/{d}")

    def write(self, file, columns, partition=None, **options):
        """Writes a data file and returns its entry."""
        path = f"{HOME}/{self.name}/data/{file}.parquet"
        table = pa.table([columns[f.name].cast(f.type) for f in self.arrow], schema=self.arrow)
        pq.write_table(table, path, compression="zstd", write_page_index=True, **options)
        return self.entry(file, partition, self.metrics(table))

    def metrics(self, table):
        """Bounds of the columns, with strings cut to 16 characters as writers do."""
        low, high = {}, {}
        for f, column in zip(self.schema.fields, table.columns):
            got = pc.min_max(column)
            a, b = got["min"], got["max"]
            if isinstance(f.field_type, StringType):
                a, b = a.as_py()[:16].encode(), b.as_py()[:16].encode()
                b = b[:-1] + bytes([b[-1] + 1])
            elif isinstance(f.field_type, DecimalType):
                a, b = (int(x.as_py().scaleb(2)).to_bytes(8, "big", signed=True) for x in (a, b))
            else:
                a, b = (struct.pack("<q", x.value) if isinstance(f.field_type, TimestamptzType) else struct.pack("<q", x.as_py()) for x in (a, b))
            low[f.field_id], high[f.field_id] = a, b
        return len(table), low, high

    def entry(self, file, partition, metrics, content=DataFileContent.DATA):
        rows, low, high = metrics
        size = os.path.getsize(f"{HOME}/{self.name}/data/{file}.parquet")
        ids = list(low)
        return DataFile.from_args(content=content, file_path=f"{self.at}/data/{file}.parquet", file_format=FileFormat.PARQUET, partition=Record(*([] if partition is None else [partition])),
                                  record_count=rows, file_size_in_bytes=size, column_sizes={i: size // len(ids) + R.randrange(size // len(ids) + 1) for i in ids}, value_counts={i: rows for i in ids},
                                  null_value_counts={i: 0 for i in ids}, nan_value_counts={}, lower_bounds=low, upper_bounds=high, split_offsets=[4], sort_order_id=None)

    def manifest(self, files, deletes=False):
        """Header and schema come from PyIceberg, rows from fastavro in blocks of 64 KB, as Iceberg's Java library writes them."""
        at = f"{self.at}/metadata/m{len(self.manifests)}.avro"
        path = at.replace("s3://", ROOT + "/")
        with write_manifest(2, self.spec, self.schema, Local().new_output(at), self.snapshot, "deflate") as w:
            w.add_entry(ManifestEntry.from_args(status=ManifestEntryStatus.ADDED, snapshot_id=self.snapshot, data_file=files[0]))
        with open(path, "rb") as f:
            r = fastavro.reader(f)
            one, schema = next(r), r.writer_schema
            meta = {k: v for k, v in r.metadata.items() if not k.startswith("avro.")} | {"content": "deletes" if deletes else "data"}

        def row(d):
            x = dict(one["data_file"])
            x.update(file_path=d.file_path, partition={p.name: v for p, v in zip(self.spec.fields, [d.partition[0]] if self.spec.fields else [])},
                     record_count=d.record_count, file_size_in_bytes=d.file_size_in_bytes)
            for k in ("column_sizes", "value_counts", "null_value_counts", "lower_bounds", "upper_bounds"):
                x[k] = [{"key": i, "value": v} for i, v in getattr(d, k).items()]
            return one | {"data_file": x}

        with open(path, "wb") as f:
            fastavro.writer(f, schema, (row(d) for d in files), codec="deflate", sync_interval=64000, metadata=meta)
        rows = sum(d.record_count for d in files)
        parts = [d.partition[0] for d in files] if self.spec.fields else []
        summary = [PartitionFieldSummary(False, False, struct.pack("<i", min(parts)), struct.pack("<i", max(parts)))] if parts else []
        self.manifests.append(ManifestFile.from_args(
            manifest_path=at, manifest_length=os.path.getsize(path), partition_spec_id=0, content=ManifestContent.DELETES if deletes else ManifestContent.DATA,
            sequence_number=len(self.manifests) + 1, min_sequence_number=1, added_snapshot_id=self.snapshot, added_files_count=len(files), existing_files_count=0,
            deleted_files_count=0, added_rows_count=rows, existing_rows_count=0, deleted_rows_count=0, partitions=summary))

    def commit(self):
        """The manifest list, the metadata file with its history, and the catalog's response."""
        listed = f"{self.at}/metadata/snap-{self.snapshot}.avro"
        with write_manifest_list(2, Local().new_output(listed), self.snapshot, None, len(self.manifests), "deflate") as w:
            w.add_manifests(self.manifests)
        now = 1_762_600_000_000
        ids = [self.snapshot - R.randrange(1, 10**17) for _ in range(SNAPSHOTS - 1)] + [self.snapshot]
        number = lambda n: str(R.randrange(n))
        history = [{
            "sequence-number": i + 1, "snapshot-id": x, **({"parent-snapshot-id": ids[i - 1]} if i else {}), "timestamp-ms": now + i * 60_000, "schema-id": 0,
            "manifest-list": listed if x == self.snapshot else f"{self.at}/metadata/snap-{x}-{uuid.UUID(int=R.getrandbits(128))}.avro",
            "summary": {"operation": "append", "added-data-files": number(99), "added-records": number(10**7), "added-files-size": number(10**10), "changed-partition-count": "2",
                        "total-records": number(10**10), "total-files-size": number(10**13), "total-data-files": number(10**5), "total-delete-files": number(100),
                        "manifests-created": "2", "manifests-kept": number(200), "commit-message": f"batch {R.getrandbits(100):032x}", "engine-name": "spark", "engine-version": "3.5.6",
                        "iceberg-version": "Apache Iceberg 1.10.0", "app-id": f"application_{R.getrandbits(40)}"}} for i, x in enumerate(ids)]
        doc = {"format-version": 2, "table-uuid": str(uuid.UUID(int=R.getrandbits(128))), "location": self.at, "last-sequence-number": SNAPSHOTS, "last-updated-ms": history[-1]["timestamp-ms"],
               "last-column-id": len(self.schema.fields), "current-schema-id": 0, "schemas": [json.loads(self.schema.model_dump_json()) | {"schema-id": 0}], "default-spec-id": 0,
               "partition-specs": [json.loads(self.spec.model_dump_json())], "last-partition-id": 1000, "default-sort-order-id": 0, "sort-orders": [{"order-id": 0, "fields": []}],
               "properties": {}, "current-snapshot-id": self.snapshot, "refs": {"main": {"snapshot-id": self.snapshot, "type": "branch"}}, "snapshots": history, "statistics": [],
               "partition-statistics": [], "snapshot-log": [{"timestamp-ms": s["timestamp-ms"], "snapshot-id": s["snapshot-id"]} for s in history], "metadata-log": []}
        at = f"{self.at}/metadata/{SNAPSHOTS:05}-{uuid.UUID(int=3)}.metadata.json"
        body = json.dumps(doc, separators=(",", ":"))
        with open(at.replace("s3://", ROOT + "/"), "w") as f:
            f.write(body)
        with open(f"{HOME}/cat/v1/namespaces/d/tables/{self.name}", "w") as f:
            f.write(json.dumps({"metadata-location": at, "metadata": doc, "config": {}}, separators=(",", ":")))
        size = max(m.manifest_length for m in self.manifests)
        print(f"{self.name}: metadata {len(body) / 1e6:.1f} MB, largest manifest {size / 1e6:.1f} MB", flush=True)


def events():
    names = [f"{a}_{b}" for a in ("page", "button", "offer", "survey", "session", "reward", "push", "account")
             for b in ("viewed", "clicked", "started", "completed", "failed", "dismissed", "loaded", "shared")]
    share = 1 / np.arange(1, 65) ** 1.1
    agents = [f"Mozilla/5.0 ({p}) AppleWebKit/{k}.36 Version/{v}" for p in ("iPhone; CPU iPhone OS 18", "Linux; Android 15", "Macintosh", "Windows NT 10.0") for k in range(530, 540) for v in range(9)]
    extra = [f"attribute_{k}" for k in range(80)]
    t = Table("events", [("event_id", StringType()), ("ts", TimestamptzType()), ("event", StringType()), ("user_id", LongType()), ("session_id", StringType()), ("url", StringType()),
                         ("agent", StringType()), ("properties", StringType()), ("trace", StringType())] + [(n, StringType()) for n in extra], ("ts", "day"))

    def rows(rng, day, n):
        code = np.sort(rng.choice(64, n, p=share / share.sum()))
        number = lambda k: text(rng.integers(0, k, n))
        c = {"event_id": hexes(rng, n, 48), "ts": times(day * DAY + rng.integers(0, DAY, n)), "event": pa.array(names).take(pa.array(code)), "user_id": pa.array(rng.zipf(1.3, n) % 2_400_000),
             "session_id": hexes(rng, n, 32), "agent": pick(rng, agents, n), "trace": hexes(rng, n, 96),
             "url": join("https://www.example.com/", pick(rng, ["Home", "offers", "Survey", "rewards", "account", "help"], n), "/", number(5000), "?ref=", pick(rng, ["mail", "push", "ad", "none"], n)),
             "properties": join('{"offer_id":"off_', number(9000), '","screen":"scr_', number(40), '","variant":"', pick(rng, list("ABC"), n), '","position":', number(20), ',"amount":', number(10000), "}")}
        c["url"] = pc.if_else(pa.array(rng.random(n) < 0.05), pa.scalar(None, pa.string()), c["url"])
        for k, name in enumerate(extra):
            c[name] = pick(rng, [f"{name}={v}" for v in range(3 + k * 5)], n)
        return c

    size, small, days = 2_300_000 // SCALE, 200, 400
    entries = []
    for day in range(LAST - days + 1, LAST - 7):
        rng = np.random.default_rng(day)
        first = t.write(f"{day}-0", rows(rng, day, small), day)
        path = f"{HOME}/events/data/{day}-"
        for k in range(max(25 // SCALE, 1)):
            if k:
                os.link(f"{path}0.parquet", f"{path}{k}.parquet")
            # Upper bounds may exceed the largest value. Random suffixes keep the manifest from compressing to nothing.
            high = {i: v + rng.bytes(4).hex().encode() if i > 9 else v for i, v in first.upper_bounds.items()}
            entries.append(t.entry(f"{day}-{k}", day, (small, first.lower_bounds, high)))
    for day in range(LAST - 7, LAST + 1):
        entries.append(t.write(str(day), rows(np.random.default_rng(day), day, size), day, row_group_size=440_000, data_page_size=1 << 20, max_rows_per_page=20_000))
        print(f"events {day}: {entries[-1].file_size_in_bytes / 1e6:.0f} MB", flush=True)
    t.manifest(entries)
    t.commit()


def payments():
    t = Table("payments", [("id", LongType()), ("user_ref", StringType()), ("kind", StringType()), ("status", StringType()), ("amount", DecimalType(12, 2)), ("created_at", TimestamptzType())], ("created_at", "day"))
    entries, n = [], 150_000 // SCALE
    for k, day in enumerate(range(LAST - 119, LAST + 1)):
        rng = np.random.default_rng(day)
        entries.append(t.write(str(day), {
            "id": pa.array(np.arange(n) + k * n), "user_ref": text(rng.integers(0, 2_400_000 // SCALE, n)), "kind": pick(rng, ["deposit", "withdrawal", "reward", "fee"], n),
            "status": pick(rng, ["settled", "settled", "settled", "pending", "failed"], n), "amount": pa.array(rng.integers(1, 500_000, n)).cast(pa.decimal128(38, 2)),
            "created_at": times(np.sort(rng.integers(0, DAY, n)) + day * DAY)}, day))
    t.manifest(entries)
    t.commit()


def users():
    t = Table("users", [("id", LongType()), ("email", StringType()), ("country", StringType()), ("created_at", TimestamptzType()), ("profile", StringType())], ("created_at", "month"))
    entries, n = [], 100_000 // SCALE
    first = np.datetime64("2023-12", "M")
    for k in range(24):
        rng = np.random.default_rng(k)
        month = first + np.timedelta64(k, "M")
        low, high = (int(m.astype("datetime64[us]").astype(np.int64)) for m in (month, month + np.timedelta64(1, "M")))
        ids = np.arange(n) + k * n
        entries.append(t.write(str(month), {
            "id": pa.array(ids), "email": join("user", text(ids), "@example.com"), "country": pick(rng, ["US", "CA", "MX", "GB", "DE"], n), "created_at": times(np.sort(rng.integers(low, high, n))),
            "profile": join('{"plan":"', pick(rng, ["free", "plus", "pro"], n), '","score":', text(rng.integers(0, 1000, n)), ',"notes":"', hexes(rng, n, 400), '"}')}, int(month.astype(int))))
    t.manifest(entries)
    t.commit()


def visits():
    t = Table("visits", [("id", LongType()), ("page", LongType())])
    data, deletes, n = [], [], 10_000_000 // SCALE
    fields = [pa.field(name, kind, False, {"PARQUET:field_id": str(i)}) for name, kind, i in (("file_path", pa.string(), PATHS), ("pos", pa.int64(), POSITIONS))]
    for k in range(10):
        rng = np.random.default_rng(k)
        data.append(t.write(str(k), {"id": pa.array(np.arange(n) + k * n), "page": pa.array(rng.integers(0, 1000, n))}, row_group_size=1_000_000))
        gone = np.flatnonzero(rng.random(n) < 0.74)
        at = f"{t.at}/data/{k}.parquet"
        paths = pa.DictionaryArray.from_arrays(pa.array(np.zeros(len(gone), np.int32)), pa.array([at])).cast(pa.string())
        pq.write_table(pa.table([paths, pa.array(gone)], schema=pa.schema(fields)), f"{HOME}/visits/data/{k}-deletes.parquet", compression="zstd", use_dictionary=["file_path"],
                       column_encoding={"pos": "DELTA_BINARY_PACKED"}, row_group_size=1_000_000)
        bound = {PATHS: at.encode()}
        deletes.append(t.entry(f"{k}-deletes", None, (len(gone), bound, bound), DataFileContent.POSITION_DELETES))
    t.manifest(data)
    t.manifest(deletes, True)
    t.commit()


def settings():
    t = Table("settings", [("id", LongType()), ("name", StringType()), ("value", StringType())])
    n = 1000
    t.manifest([t.write("0", {"id": pa.array(np.arange(n)), "name": join("setting_", text(np.arange(n))), "value": hexes(np.random.default_rng(0), n, 16)})])
    t.commit()


if __name__ == "__main__":
    shutil.rmtree(f"{HOME}/cat", ignore_errors=True)
    os.makedirs(f"{HOME}/cat/v1/namespaces/d/tables")
    with open(f"{HOME}/cat/v1/config", "w") as f:
        f.write('{"defaults":{},"overrides":{}}')
    for make in (settings, users, payments, visits, events):
        make()
