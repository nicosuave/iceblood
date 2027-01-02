#!/usr/bin/env python3
"""Read direct S3 writer results with PyIceberg against an independent Moto endpoint.

    python3 tests/benchmark/distributed_direct_moto.py ./iceblood

Requires moto[server], boto3, pyiceberg and pyarrow. All services use loopback.
"""
import argparse
from contextlib import closing, ExitStack
import json
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
from threading import Lock

from distributed import invoke, reap_engines, server
from distributed_object_recovery import storage
from distributed_stream import gateway, MARKER


BUCKET = "bucket"
ROOT = "s3://bucket/warehouse"
JOURNAL = "s3://bucket/recovery"


def objects(s3, url):
    prefix = url.removeprefix("s3://bucket/") + "/"
    return {r["Key"]: r for r in s3.list_objects_v2(Bucket=BUCKET, Prefix=prefix).get("Contents", [])}


def fixture(args, env, source, large):
    n = 600_000 if large else 3000
    columns = ("i,(hash(i)%9223372036854775807)::BIGINT,(hash(i+2000000)%9223372036854775807)::BIGINT"
               if large else "i,CASE WHEN i%5<>0 THEN i%5 END,i*2")
    ddl = ["CREATE TABLE t(id BIGINT,k BIGINT,v BIGINT)"]
    for start in (0, n):
        ddl.append(f"INSERT INTO t SELECT {columns} FROM range({start},{start+n}) r(i)")
    invoke(args.binary, env, ";".join(ddl), args.workers, folder=source)
    return f"{source}/t/metadata/v3.metadata.json", 2 * n


def check(args, env, s3, tmp):
    from pyiceberg.table import StaticTable
    opts = {"s3.endpoint": env["AWS_ENDPOINT_URL"], "s3.region": "us-east-1",
            "s3.access-key-id": "test", "s3.secret-access-key": "test"}
    token = secrets.token_hex(24)
    client = dict(env, ICEBLOOD_WORKER_TOKEN=token)
    host = dict(env, ICEBLOOD_TOKEN=token)
    lock = Lock()
    changed = []
    abandoned = []
    replay = []

    def corrupt_before_receipt(worker, path, body, headers):
        # After the worker's own HEAD, before the coordinator's first HEAD,
        # change exactly one byte while preserving size, key and receipt.
        if path != "/v1/query" or not body.startswith(MARKER):
            return False
        plan = json.loads(body[len(MARKER):])
        data = plan.get("table_sink", {}).get("data_root")
        if data == ROOT + "/orphan/t/data":
            with lock:
                if not abandoned:
                    attempt = headers["Iceblood-Query-Id"]
                    abandoned.append(next(k for k in objects(s3, data) if attempt in k))
                    return True  # Drop the response after the worker's final PUT.
        if data != ROOT + "/conflict/t/data":
            return False
        with lock:
            if not changed:
                attempt = headers["Iceblood-Query-Id"]
                key = next(k for k in objects(s3, data) if attempt in k)
                with closing(s3.get_object(Bucket=BUCKET, Key=key)["Body"]) as stream:
                    old = stream.read()
                s3.put_object(Bucket=BUCKET, Key=key, Body=bytes([old[0] ^ 1]) + old[1:])
                changed.append(key)
        return False

    def run(command, rows, fail=False):
        with tempfile.TemporaryDirectory(dir=tmp) as scratch:
            got = subprocess.run([*command[:-1], "--temp", scratch, command[-1]], env=client,
                                 capture_output=True, timeout=150, text=True)
        if fail:
            if got.returncode <= 0 or got.stdout or not changed:
                raise RuntimeError(f"expected rejection of modified object, got {got}")
        elif got.returncode or got.stdout.splitlines() != ["Count", str(rows)]:
            raise RuntimeError(f"wrong result {got}")

    source, n = fixture(args, env, "s3://bucket/small", False)
    with ExitStack() as stack:
        urls = []
        for i in range(2):
            root = tmp / str(i)
            root.mkdir(mode=0o700)
            url, _ = stack.enter_context(server(args, host, extra=[
                "--temp", root, "--recovery-store", JOURNAL, "--write-root", ROOT]))
            urls.append(stack.enter_context(gateway(url.removeprefix("http://"), i, root, cut=corrupt_before_receipt)))

        for case in ("small", "partitioned", "conflict", "orphan", "multipart"):
            if case == "multipart":
                source, n = fixture(args, env, "s3://bucket/large", True)
            folder = f"{ROOT}/{case}"
            version = 1
            stmt = "CREATE TABLE t AS"
            if case == "partitioned":
                version = 2
                invoke(args.binary, env, "CREATE TABLE t(id BIGINT,k BIGINT,v BIGINT) PARTITIONED BY (k)",
                       args.workers, folder=folder)
                stmt = "INSERT INTO t"
            uid = secrets.token_hex(16)
            command = [args.binary, "--no-init", "--workers", "4", "--memory", "512",
                       "--distributed", ",".join(urls), "--recovery-store", JOURNAL, "--lease-ms", "3000",
                       "--durable-id", uid, "--distributed-writes", "--typed-fragments", "--native-fragments",
                       "--folder", folder, f"{stmt} SELECT id,k,v FROM '{source}'"]
            if case == "conflict":
                run(command, n, fail=True)
                if any(k.endswith(".metadata.json") for k in objects(s3, folder + "/t/metadata")):
                    raise RuntimeError("changed data published")
            run(command, n)
            table = StaticTable.from_metadata(f"{folder}/t/metadata/v{version}.metadata.json", opts)
            snapshot = table.current_snapshot()
            if len(table.snapshots()) != 1 or snapshot.summary.get("iceblood.exchange-id") != uid:
                raise RuntimeError(f"wrong snapshot for {uid}")
            files = [task.file for task in table.scan().plan_files()]
            data = objects(s3, folder + "/t/data")
            if case == "orphan" and (len(abandoned) != 1 or abandoned[0] in data):
                raise RuntimeError("lost worker reply did not result in safe orphan cleanup")
            if case == "conflict" and (len(changed) != 1 or changed[0] not in data):
                raise RuntimeError("cleanup deleted a replacement owned by another writer")
            tags = []
            for f in files:
                key = f.file_path.removeprefix("s3://bucket/")
                if (key not in data or f"/data/iceblood-{uid}-" not in key or key in changed
                        or data[key]["Size"] != f.file_size_in_bytes):
                    raise RuntimeError(f"wrong manifest entry {f}")
                if not s3.head_object(Bucket=BUCKET, Key=key)["Metadata"].get("iceblood-owner"):
                    raise RuntimeError(f"missing worker ownership metadata on {key}")
                tags.append(data[key]["ETag"])
            extras = set(data) - {f.file_path.removeprefix("s3://bucket/") for f in files}
            if extras != (set(changed) if case == "conflict" else set()):
                raise RuntimeError(f"unexpected extra files in {case}")
            if case == "multipart" and (len(tags) < 2 or any(not tag.endswith('-2"') for tag in tags)):
                raise RuntimeError(f"expected two-part S3 objects, got {tags}")
            if case == "partitioned" and {f.partition[0] for f in files} != {None, 1, 2, 3, 4}:
                raise RuntimeError("partition mismatch")
            expected = StaticTable.from_metadata(source, opts).scan().to_arrow().sort_by("id")
            rows = table.scan().to_arrow().sort_by("id")
            if len(rows) != n or not rows.equals(expected):
                raise RuntimeError(f"PyIceberg readback differs in {case}")
            replay.append((command, n, folder, objects(s3, folder + "/t")))
            print("ok", case, n, "PyIceberg rows,", len(files), "committed data files,",
                  len(extras), "foreign objects preserved")
    for command, n, folder, before in replay:
        run(command, n)
        if objects(s3, folder + "/t") != before:
            raise RuntimeError("replay changed table data or metadata")
    print("ok offline replay of", len(replay), "writes")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    args.binary = args.binary.resolve(strict=True)
    args.workers = 4
    # Avoid shadowing concurrent.futures with the local benchmark concurrent.py.
    if Path(sys.path[0]).resolve() == Path(__file__).resolve().parent:
        sys.path.pop(0)
    import boto3
    with reap_engines(), storage(True) as (env, _), tempfile.TemporaryDirectory() as tmp:
        with closing(boto3.client("s3", endpoint_url=env["AWS_ENDPOINT_URL"], region_name="us-east-1",
                                  aws_access_key_id="test", aws_secret_access_key="test")) as s3:
            check(args, env, s3, Path(tmp))
