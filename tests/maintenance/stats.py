"""Statistics files, compared with what other libraries make of the same rows. stats.py ICEBLOOD

The hashes in each sketch are worked out again here, from the values as PyIceberg serializes them, and Apache
DataSketches reads the sketch. Partition statistics are compared with what PyIceberg finds in the manifests."""
import glob, json, os, subprocess, sys, tempfile

import datasketches
import mmh3
import pyarrow.parquet as pq
from pyiceberg.conversions import to_bytes
from pyiceberg.table import StaticTable
from pyiceberg.table.puffin import PuffinFile

BIN = os.path.abspath(sys.argv[1])
WAREHOUSE = tempfile.mkdtemp(prefix="iceblood-stats-")
DIGITS = "(select unnest([0, 1, 2, 3, 4, 5, 6, 7, 8, 9]) d)"
ROWS = f"(select a.d + 10 * b.d + 100 * c.d + 1000 * e.d + 10000 * f.d n from {DIGITS} a, {DIGITS} b, {DIGITS} c, {DIGITS} e, {DIGITS} f)"


def ice(q, ok=True, memory=None):
    r = subprocess.run([BIN, "--warehouse", WAREHOUSE] + (["--memory", str(memory)] if memory else []) + [q], capture_output=True, text=True)
    if (r.returncode == 0) != ok:
        raise SystemExit(f"{'FAILED' if ok else 'DID NOT FAIL'} {q}\n{r.stderr}{r.stdout}")
    return r.stdout if ok else r.stderr


def metadata(t):
    return max(glob.glob(f"{WAREHOUSE}/{t}/metadata/v*.metadata.json"), key=lambda p: int(os.path.basename(p)[1:].split(".")[0]))


def local(url):
    return url.removeprefix("file://")


def check_sketches(t, snapshot, columns=None):
    """The table's statistics entry of `snapshot` against its rows."""
    doc = json.load(open(metadata(t)))
    entry = [s for s in doc["statistics"] if s["snapshot-id"] == snapshot]
    assert len(entry) == 1, doc["statistics"]
    path = local(entry[0]["statistics-path"])
    data = open(path, "rb").read()
    assert len(data) == entry[0]["file-size-in-bytes"]
    table = StaticTable.from_metadata(metadata(t))
    puffin, schema = PuffinFile(data), table.schema()
    rows = table.scan(snapshot_id=snapshot).to_arrow()
    seen = {}
    for blob, listed in zip(puffin.footer.blobs, entry[0]["blob-metadata"], strict=True):
        if blob.type != "apache-datasketches-theta-v1":
            continue
        assert (listed["type"], listed["fields"], listed["snapshot-id"]) == (blob.type, blob.fields, blob.snapshot_id)
        assert listed["properties"]["ndv"] == blob.properties["ndv"] and blob.snapshot_id == snapshot
        f = schema.find_field(blob.fields[0])
        assert f.name not in seen, f"two sketches of {f.name}"
        got = datasketches.compact_theta_sketch.deserialize(puffin.get_blob_payload(blob))
        values = [to_bytes(f.field_type, v) for v in set(rows[f.name].to_pylist()) - {None}]
        want = sorted(h for h in {mmh3.hash64(v, 9001, signed=False)[0] >> 1 for v in values if v} if h < got.theta64)
        assert list(got) == want, f"{t}.{f.name}: {len(list(got))} hashes, not {len(want)}"
        assert int(blob.properties["ndv"]) == int(got.get_estimate()), (f.name, blob.properties, got.get_estimate())
        assert len(values) <= 4096 or 4096 <= len(want), f.name
        seen[f.name] = len(values)
    assert columns is None or sorted(seen) == sorted(columns), seen
    return seen


def check_partitions(t, version):
    doc = json.load(open(metadata(t)))
    now = doc["current-snapshot-id"]
    entry = [s for s in doc["partition-statistics"] if s["snapshot-id"] == now]
    assert len(entry) == 1
    path = local(entry[0]["statistics-path"])
    assert os.path.getsize(path) == entry[0]["file-size-in-bytes"]
    ids = {c.name: int(c.metadata[b"PARQUET:field_id"]) for c in pq.read_schema(path)}
    assert ids == dict(zip(["partition", "spec_id", "data_record_count", "data_file_count", "total_data_file_size_in_bytes", "position_delete_record_count", "position_delete_file_count", "equality_delete_record_count",
                            "equality_delete_file_count", "total_record_count", "last_updated_at", "last_updated_snapshot_id"] + (["dv_count"] if version == 3 else []), range(1, 14)))
    times = {s["snapshot-id"]: s["timestamp-ms"] for s in doc["snapshots"]}
    table = StaticTable.from_metadata(metadata(t))
    want = {}
    for m in table.current_snapshot().manifests(table.io):
        spec = table.specs()[m.partition_spec_id]
        for e in m.fetch_manifest_entry(table.io, discard_deleted=True):
            f = e.data_file
            part = {p.name: v for p, v in zip(spec.fields, [f.partition[i] for i in range(len(spec.fields))]) if str(p.transform) != "void"}
            k = (m.partition_spec_id, json.dumps(part, default=str, sort_keys=True))
            w = want.setdefault(k, dict.fromkeys(["data_record_count", "data_file_count", "total_data_file_size_in_bytes", "position_delete_record_count", "position_delete_file_count", "dv_count"], 0) | {"last": (-1, -1)})
            if f.content.value == 0:
                w["data_record_count"] += f.record_count
                w["data_file_count"] += 1
                w["total_data_file_size_in_bytes"] += f.file_size_in_bytes
            else:
                w["position_delete_record_count"] += f.record_count
                w["dv_count" if f.file_format.value == "PUFFIN" else "position_delete_file_count"] += 1
            w["last"] = max(w["last"], (times[e.snapshot_id], e.snapshot_id))
    got, rows = {}, pq.read_table(path).to_pylist()
    for r in rows:
        spec = {p.name for p in table.specs()[r["spec_id"]].fields if str(p.transform) != "void"}
        assert all(v is None for k, v in r["partition"].items() if k not in spec)
        k = (r["spec_id"], json.dumps({k: v for k, v in r["partition"].items() if k in spec}, default=str, sort_keys=True))
        got[k] = {c: r.get(c, 0) for c in ["data_record_count", "data_file_count", "total_data_file_size_in_bytes", "position_delete_record_count", "position_delete_file_count", "dv_count"]} | {"last": (r["last_updated_at"], r["last_updated_snapshot_id"])}
    assert got == want, f"{t}\n{got}\n{want}"
    order = [tuple((v is not None, v) for v in r["partition"].values()) for r in rows]
    assert order == sorted(order)
    if all(r["total_record_count"] is not None for r in rows):
        assert sum(r["total_record_count"] for r in rows) == table.scan().to_arrow().num_rows
    else:
        assert version == 2
    return len(rows)


for version in (2, 3):
    t = f"t{version}"
    columns = "a int, b bigint, x real, y double, s varchar, k boolean, m decimal(9, 2), w decimal(30, 4), d date, ts timestamp, tz timestamptz, u uuid, bin blob, few varchar"
    ice(f"create table {t} ({columns}) partitioned by (bucket(3, a), truncate(1, s), few) with ('format-version' = {version})")
    ice(f"call compute_table_stats('{t}')")
    assert "statistics" not in json.load(open(metadata(t))) or not json.load(open(metadata(t)))["statistics"]
    pick = """select n % 30000, n * 1234567, n / 8.0, n / 3.0, case when n % 7 = 0 then '' else concat('é', n % 9000) end, n % 2 = 0, n / 100.0, cast(n as decimal(30, 4)) * 1000000000000000000,
        date '2020-01-01' + cast(n % 5000 as int), cast(concat('2024-01-0', 1 + n % 9, ' 10:', 10 + n % 50, ':', 10 + n % 47) as timestamp), null, cast(concat('00000000-0000-0000-0000-0000000', 10000 + n % 90000) as uuid), encode(concat('b', n)), concat('p', n % 3)"""
    ice(f"insert into {t} {pick} from {ROWS} where n < 60000")
    first = json.load(open(metadata(t)))["current-snapshot-id"]
    ice(f"insert into {t} {pick} from {ROWS} where n < 90000 and n >= 60000")
    ice(f"insert into {t} (a) values (null), (1)")
    ice(f"delete from {t} where a % 10 = 3")
    now = json.load(open(metadata(t)))["current-snapshot-id"]
    every = [c.split()[0] for c in columns.replace("(9, 2)", "").replace("(30, 4)", "").split(", ")]
    print(ice(f"call compute_table_stats('{t}')", memory=64).strip())
    print(version, check_sketches(t, now, every))
    # Of some columns, which take the place of theirs alone. Then of a snapshot in the past.
    ice(f"call compute_table_stats('{t}', columns => array('s', 'b'))")
    check_sketches(t, now, every)
    ice(f"call compute_table_stats('{t}', {first}, array('a'))")
    check_sketches(t, first, ["a"])
    check_sketches(t, now, every)
    assert "no column" in ice(f"call compute_table_stats('{t}', columns => array('zz'))", ok=False)
    ice(f"call compute_partition_stats('{t}')")
    ice(f"call compute_partition_stats(table => '{t}')")
    print(version, check_partitions(t, version), "partitions")
    # Later changes and expiry leave a table that can be read.
    ice(f"call rewrite_data_files('{t}', options => map('rewrite-all', 'true'))")
    ice(f"call compute_partition_stats('{t}')")
    check_partitions(t, version)
    ice(f"call expire_snapshots('{t}', older_than => timestamp '2100-01-01', retain_last => 1)")
    doc = json.load(open(metadata(t)))
    kept = {s["snapshot-id"] for s in doc["snapshots"]}
    assert all(s["snapshot-id"] in kept and os.path.exists(local(s["statistics-path"])) for k in ("statistics", "partition-statistics") for s in doc.get(k, []))
ice("create table plain (a int)")
assert "isn't partitioned" in ice("call compute_partition_stats('plain')", ok=False)
print("statistics agree with DataSketches and PyIceberg")
