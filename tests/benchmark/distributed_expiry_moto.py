#!/usr/bin/env python3
"""Exercise abandoned exchange cleanup on Moto's HTTP implementation of S3."""
import argparse
import json
from pathlib import Path
import signal
import sys
import tempfile
import time

from distributed import invoke, reap_engines
from distributed_coordinator_loss import wait_for
from distributed_object_recovery import Query, names, storage


def check(a, directory):
    with storage(True) as (env, _):
        import boto3
        client = boto3.client("s3", endpoint_url=env["AWS_ENDPOINT_URL"], region_name="us-east-1",
                              aws_access_key_id="test", aws_secret_access_key="test")
        invoke(a.binary, env, """CREATE TABLE t(k BIGINT);
            INSERT INTO t SELECT i%6000 FROM range(0,12000) t(i);
            INSERT INTO t SELECT i%6000 FROM range(12000,24000) t(i)""", a.workers,
               folder="s3://bucket/input")
        sql = "SELECT k,count(*) n FROM 's3://bucket/input/t/metadata/v3.metadata.json' GROUP BY k ORDER BY k"
        q = Query(a, directory, None, env, "s3://bucket/recovery", sql)
        prefix = q.root.removeprefix("s3://bucket/") + "/"

        def objects():
            return {x["Key"][len(prefix):] for x in
                    client.list_objects_v2(Bucket="bucket", Prefix=prefix)["Contents"]}

        def head():
            return client.get_object(Bucket="bucket", Key=prefix + "head")["Body"].read()

        q.pause = "owner", 2
        with q.workers(), q.coordinator(extra=["--abandon-after-ms", "1000"]) as leader:
            wait_for(leader, q.held.is_set, "second owner response")
            wait_for(leader, lambda: any(k.startswith("owner-") for k in names(head())), "first owner")
            leader.kill()
            out, _ = leader.communicate(timeout=10)
            if out or leader.returncode != -signal.SIGKILL:
                raise RuntimeError("unexpected coordinator output")
        before = objects()
        if not any(k.endswith(".parquet") for k in before) or not any(k.endswith(".arrow") for k in before):
            raise RuntimeError(f"missing persisted work: {before}")
        client.put_object(Bucket="bucket", Key=prefix + "unrelated", Body=b"keep")
        trigger = Query(a, directory, None, env, q.prefix, sql)
        time.sleep(2.1)
        with trigger.workers(), trigger.coordinator() as proc:
            log = trigger.finish(proc)
        trigger.replay()
        if objects() != {"head", "unrelated"} or not json.loads(head())["identity"].startswith("expired/"):
            raise RuntimeError(f"unexpected remaining objects: {objects()} {log}")
        print("ok Moto verified expired head, collected", len(before) - 1,
              "exchange objects, preserved unrelated object and replayed completed query")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    args.binary = args.binary.resolve(strict=True)
    if Path(sys.path[0]).resolve() == Path(__file__).resolve().parent:
        sys.path.pop(0)
    args.workers, args.lease_ms, args.temp_only = 4, 1000, True
    with reap_engines(), tempfile.TemporaryDirectory() as folder:
        check(args, Path(folder).resolve())
