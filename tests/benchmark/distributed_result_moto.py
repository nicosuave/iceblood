#!/usr/bin/env python3
"""Verify real-time result expiry on Moto and bounded discovery on loopback."""
import argparse
import json
from pathlib import Path
import sys
import tempfile
import time
from urllib.parse import parse_qs

from distributed import invoke, reap_engines
from distributed_results import Result, storage


def query(args, directory, env, store):
    invoke(args.binary, env, """CREATE TABLE t(k BIGINT);
        INSERT INTO t SELECT i%6000 FROM range(0,12000) t(i);
        INSERT INTO t SELECT i%6000 FROM range(12000,24000) t(i)""", args.workers,
           folder="s3://bucket/input")
    sql = "SELECT k,count(*) n FROM 's3://bucket/input/t/metadata/v3.metadata.json' GROUP BY k ORDER BY k"
    return Result(args, directory, store, env, "s3://bucket/recovery", sql)


def timed(args, directory):
    with storage(True) as (env, store):
        import boto3
        client = boto3.client("s3", endpoint_url=env["AWS_ENDPOINT_URL"], region_name="us-east-1",
                              aws_access_key_id="test", aws_secret_access_key="test")
        q = query(args, directory, env, store)
        prefix = q.root.removeprefix("s3://bucket/") + "/"

        def objects():
            return {x["Key"][len(prefix):] for x in
                    client.list_objects_v2(Bucket="bucket", Prefix=prefix)["Contents"]}

        def head():
            return json.loads(client.get_object(Bucket="bucket", Key=prefix + "head")["Body"].read())

        q.complete(5000)
        state = head()
        refs = {r["name"]: r["digest"] for r in state["records"]}
        if objects() != {"head", "answer-" + state["generation"] + ".csv", "records/" + refs["result"]}:
            raise RuntimeError(f"unexpected objects after completion: {objects()}")
        client.put_object(Bucket="bucket", Key=prefix + "unrelated", Body=b"keep")
        q.replay()
        time.sleep(6.2)
        q.sweep()
        if objects() != {"head", "unrelated"} or not head()["identity"].startswith("expired/result/"):
            raise RuntimeError(f"unexpected remaining objects: {objects()}")
        with q.coordinator() as proc:
            if "expired" not in q.finish(proc, fail=True).lower():
                raise RuntimeError("expired result could be replayed")
        print("ok Moto replay without workers, real-time retirement and preservation of unrelated objects")


def bounded(args, directory):
    with storage(False) as (env, store):
        q = query(args, directory, env, store)
        ids = [f"{i:032x}" for i in range(25)]
        for uid in ids:
            store.put(f"{q.prefix}/completed/{uid}", uid.encode(), None, "*")
        store.page_size = 5
        foreign = {f"{q.prefix}/iceblood-exchange-{uid}/head" for uid in ids}

        def probes():
            return [op.key for op in store.audit if op.method == "GET" and op.key in foreign]

        q.complete()
        pages = [parse_qs(op.query) for op in store.audit if op.method == "GET"]
        pages = [p for p in pages if p.get("prefix") == ["recovery/completed/"]]
        if not 1 <= len(pages) <= 2 or "start-after" not in pages[0] or not 3 <= len(probes()) <= 4:
            raise RuntimeError(f"unexpected foreground requests: {pages}, {probes()}")
        store.audit.clear()
        q.sweep()
        if set(probes()) != foreign:
            raise RuntimeError("scheduled cleanup skipped markers")
        q.retained()
        print("ok bounded foreground scan and full scheduled scan across paginated completed IDs")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    args.binary = args.binary.resolve(strict=True)
    if Path(sys.path[0]).resolve() == Path(__file__).resolve().parent:
        sys.path.pop(0)
    args.workers, args.lease_ms, args.temp_only = 4, 1000, True
    with reap_engines(), tempfile.TemporaryDirectory() as folder:
        bounded(args, Path(folder).resolve())
        timed(args, Path(folder).resolve())
