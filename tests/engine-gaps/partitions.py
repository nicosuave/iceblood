"""Compares the bytes a day filter reads when a day-partitioned Iceberg table has column bounds and when it has none.

usage: partitions.py ICEBLOOD PORT BUCKET      with s3sim running on PORT and serving BUCKET

Iceberg writers keep bounds of the first 100 columns only unless told otherwise, so a wide table may have none for its partition source.
"""
import json, os, subprocess, sys, tempfile, urllib.request
import numpy as np, pyarrow as pa
from pyiceberg.catalog.sql import SqlCatalog
from pyiceberg.partitioning import PartitionField, PartitionSpec
from pyiceberg.schema import Schema
from pyiceberg.transforms import DayTransform
from pyiceberg.types import LongType, NestedField, TimestampType

exe, port, bucket = os.path.abspath(sys.argv[1]), sys.argv[2], sys.argv[3]
root, home = f"http://127.0.0.1:{port}", f"s3://{bucket}/days"
os.environ.update(AWS_ENDPOINT_URL=root, AWS_ACCESS_KEY_ID="x", AWS_SECRET_ACCESS_KEY="y", AWS_REGION="us-east-1", NO_PROXY="127.0.0.1")
web = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def sim(path):
    return web.open(urllib.request.Request(f"{root}/_sim/{path}", method="POST" if path == "reset" else "GET")).read()


with tempfile.TemporaryDirectory() as tmp:
    cat = SqlCatalog("c", uri=f"sqlite:///{tmp}/c.db", warehouse=home, **{"s3.endpoint": root, "s3.access-key-id": "x", "s3.secret-access-key": "y", "s3.region": "us-east-1", "py-io-impl": "pyiceberg.io.fsspec.FsspecFileIO"})
    cat.create_namespace("w")
    schema = Schema(NestedField(1, "ts", TimestampType(), required=False), NestedField(2, "v", LongType(), required=False))
    spec = PartitionSpec(PartitionField(source_id=1, field_id=1000, transform=DayTransform(), name="day"))
    n = 10_000_000
    at = np.random.default_rng(1).integers(0, 10 * 86400 * 1_000_000, n)
    t = pa.table({"ts": pa.array(np.datetime64("2026-01-01", "us") + at), "v": pa.array(np.random.default_rng(2).permutation(n))})
    for name, mode in [("bounded", "truncate(16)"), ("counted", "counts"), ("bare", "none")]:
        cat.create_table(f"w.{name}", schema, partition_spec=spec, properties={"write.metadata.metrics.default": mode}, location=f"{home}/{os.getpid()}/{name}").append(t)
WHERE = "ts >= TIMESTAMP '2026-01-03' AND ts < TIMESTAMP '2026-01-06'"
for sql in ["SELECT count(*) FROM {}", "SELECT sum(v) FROM {}"]:
    for name in ["bounded", "counted", "bare"]:
        q = sql.format(f"\"{home}/{os.getpid()}/{name}\"") + " WHERE " + WHERE
        sim("reset")
        r = subprocess.run([exe, "--no-init", q], capture_output=True, text=True)
        got = json.loads(sim("stats"))
        print(f"{sql.format(name):<34}{r.stdout.split()[1] if r.returncode == 0 else r.stderr[:200]:<16}{got}")
