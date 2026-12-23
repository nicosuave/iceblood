"""The same statements on simulated S3 behind a REST catalog that validates every commit with PyIceberg.
rest.py ICEBLOOD CATALOG_SCRIPT, where the script is tests/writes/rest_catalog.py."""
import os, socket, subprocess, sys, time

import boto3
from pyiceberg.table import StaticTable

BIN, CATALOG = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_for(port):
    for _ in range(100):
        try:
            socket.create_connection(("127.0.0.1", port), 1).close()
            return
        except OSError:
            time.sleep(0.1)
    raise SystemExit(f"nothing listens on port {port}")


S3_PORT, CATALOG_PORT = free_port(), free_port()
S3 = f"http://127.0.0.1:{S3_PORT}"
ENV = dict(os.environ, AWS_ACCESS_KEY_ID="test", AWS_SECRET_ACCESS_KEY="test", NO_PROXY="127.0.0.1", no_proxy="127.0.0.1",
           ICEBERG_CATALOG_URI=f"http://127.0.0.1:{CATALOG_PORT}")


def ice(q):
    r = subprocess.run([BIN, q], capture_output=True, text=True, env=ENV)
    if r.returncode:
        raise SystemExit(f"FAILED {q}\n{r.stderr}{r.stdout}")
    return [line for line in r.stdout.split("\n") if line][1:]


def count():
    return ice("select count(*) from t")[0]


def main(s3):
    ice("create table t (a int, b varchar) partitioned by (b)")
    for i in range(4):
        ice(f"insert into t values ({i}, 'x'), ({i + 10}, 'y')")
    second = ice("call ancestors_of('t')")[2].split(",")[0]
    ice(f"alter table t create tag keep as of version {second} retain 5 days")
    ice("alter table t create branch dev")
    ice("alter table t write ordered by a desc")
    ice("call rewrite_manifests('t')")
    assert count() == "8"
    ice(f"call rollback_to_snapshot('t', {second})")
    assert count() == "4"
    ice("call fast_forward('t', 'main', 'dev')")
    assert count() == "8"

    def names():
        return {o["Key"] for o in s3.list_objects_v2(Bucket="bucket")["Contents"]}

    before = names()
    ice("call expire_snapshots(table => 't', older_than => timestamp '2099-01-01', retain_last => 1)")
    gone = before - names()
    assert gone and all("/metadata/" in k for k in gone), gone
    assert count() == "8"
    junk = next(k for k in names() if "/data/" in k).rsplit("/data/", 1)[0] + "/data/junk.parquet"
    s3.put_object(Bucket="bucket", Key=junk, Body=b"x")
    assert ice("call remove_orphan_files(table => 't', dry_run => true, older_than => timestamp '2099-01-01')")[0].endswith("junk.parquet")
    # It is too new to be removed.
    ice("call remove_orphan_files(table => 't')")
    assert junk in names()
    newest = max(k for k in names() if k.endswith("metadata.json"))
    t = StaticTable.from_metadata(f"s3://bucket/{newest}", {"s3.endpoint": S3, "s3.access-key-id": "test", "s3.secret-access-key": "test", "s3.region": "us-east-1"})
    assert t.scan().to_arrow().num_rows == 8
    assert t.scan(snapshot_id=int(second)).to_arrow().num_rows == 4
    # Earlier states, metadata, and changes to a branch.
    ice("alter table t create branch side")
    ice("insert into t.branch_side values (99, 'z')")
    ice("call rewrite_data_files('t.branch_side', options => map('rewrite-all', 'true'))")
    assert count() == "8" and ice("select count(*) from t.branch_side")[0] == "9"
    assert ice("select sum(record_count) from t.data_files version as of 'side'")[0] == "9"
    ice("delete from t.branch_side")
    assert count() == "8" and ice("select count(*) from t.branch_side")[0] == "0"
    assert ice(f"select count(*) from t version as of {second}")[0] == "4"
    assert ice("select name from t.refs order by name") == ["dev", "keep", "main", "side"]
    # Those that no branch or tag names have to be asked for.
    ice("alter table t drop branch side")
    ids = ice("select snapshot_id from t.snapshots where operation = 'delete'")
    assert ids and ice(f"select count(*) from t version as of {ids[-1]}")[0] == "0"
    print("rest: all as expected")


started = []
try:
    started.append(subprocess.Popen([os.path.join(os.path.dirname(sys.executable), "moto_server"), "-p", str(S3_PORT)], env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
    wait_for(S3_PORT)
    client = boto3.client("s3", endpoint_url=S3, aws_access_key_id="test", aws_secret_access_key="test", region_name="us-east-1")
    client.create_bucket(Bucket="bucket")
    started.append(subprocess.Popen([sys.executable, "-P", CATALOG, str(CATALOG_PORT), S3, "bucket"], env=ENV))
    wait_for(CATALOG_PORT)
    main(client)
finally:
    for p in started:
        p.terminate()
