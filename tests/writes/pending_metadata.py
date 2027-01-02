"""Pending snapshot metadata inside open transactions (issue #2284).

    pending_metadata.py ICEBLOOD

Exercises reading pending `iceberg_snapshots`, metadata tables, `table_changes`, and time travel inside an
open transaction, writing the pending snapshot id to a table property in the same commit, and checking the
committed table with PyIceberg across:
1. `--folder` via Python child-server sessions and via `iceblood serve --allow-writes` HTTP transactions.
2. `tests/writes/rest_catalog.py` (standard REST and `S3TABLES=yes` where `snapshots=refs` omits older snapshots)
   with a second session committing in between (conflict 40001 on fixed tables, rebase on unfixed tables,
   immediate 40001 on late tables, and isolation of concurrent commits from hydrated pending snapshots).
"""

import glob
import io
import json
import os
import pathlib
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

import pyarrow.ipc as ipc
from pyiceberg.catalog.rest import RestCatalog
from pyiceberg.table import StaticTable

BIN = os.path.abspath(sys.argv[1])
ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "python" / "src"))
os.environ["ICEBLOOD_BINARY"] = BIN
import iceblood  # noqa: E402


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_port(port, proc, label):
    for _ in range(300):
        if proc.poll() is not None:
            out, err = proc.communicate()
            raise RuntimeError(f"{label} exited early ({proc.returncode}):\n{out}\n{err}")
        try:
            socket.create_connection(("127.0.0.1", port), 0.5).close()
            return
        except OSError:
            time.sleep(0.05)
    raise RuntimeError(f"{label} did not listen on {port}")


class HttpClient:
    def __init__(self, base):
        self.base = base

    def req(self, method, path, body=None, headers=None):
        data = body.encode() if isinstance(body, str) else body
        r = urllib.request.Request(f"{self.base}{path}", data=data, method=method, headers=headers or {})
        try:
            with urllib.request.urlopen(r, timeout=30) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def begin(self):
        code, raw = self.req("POST", "/v1/transaction")
        assert code == 200, (code, raw)
        return json.loads(raw)["id"]

    def query(self, sql, tx=None):
        headers = {"Iceblood-Transaction": tx} if tx else {}
        code, raw = self.req("POST", "/v1/query", body=sql, headers=headers)
        if code != 200:
            return code, json.loads(raw)
        if not raw:
            return 200, []
        table = ipc.open_stream(io.BytesIO(raw)).read_all()
        return 200, table.to_pylist()

    def commit(self, tx):
        code, raw = self.req("POST", "/v1/transaction/commit", headers={"Iceblood-Transaction": tx})
        return code, json.loads(raw) if raw else {}

    def rollback(self, tx):
        code, raw = self.req("POST", "/v1/transaction/rollback", headers={"Iceblood-Transaction": tx})
        return code, json.loads(raw) if raw else {}


def start_server(args, env=None):
    port = free_port()
    proc = subprocess.Popen(
        [BIN, "serve", "--no-init", "--allow-writes", "--listen", f"127.0.0.1:{port}", *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
    )
    wait_port(port, proc, "iceblood serve")
    return proc, HttpClient(f"http://127.0.0.1:{port}")


def start_rest(wh, extra_env=None):
    port = free_port()
    env = os.environ.copy()
    if extra_env:
        env.update(extra_env)
    proc = subprocess.Popen(
        [sys.executable, str(ROOT / "tests" / "writes" / "rest_catalog.py"), str(port), wh, "lake"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
    )
    wait_port(port, proc, "rest_catalog.py")
    return proc, f"http://127.0.0.1:{port}"


def latest_folder_table(table_dir):
    meta = max(
        glob.glob(f"{table_dir}/metadata/v*.metadata.json"),
        key=lambda p: int(os.path.basename(p)[1:].split(".")[0]),
    )
    return StaticTable.from_metadata(meta)


def check_committed_pyiceberg(tbl, expected_snap_id, expected_schema_id, expected_prop_val):
    cur = tbl.current_snapshot()
    assert cur is not None, "committed table has no current snapshot"
    assert cur.snapshot_id == expected_snap_id, (cur.snapshot_id, expected_snap_id)
    assert cur.schema_id == expected_schema_id, (cur.schema_id, expected_schema_id)
    assert tbl.snapshot_by_id(expected_snap_id) is not None, expected_snap_id
    assert tbl.properties.get("job.last-snapshot-id") == str(expected_prop_val), (
        tbl.properties.get("job.last-snapshot-id"),
        expected_prop_val,
    )


def test_folder_direct_and_http(tmp):
    folder = os.path.join(tmp, "folder_lake")
    os.makedirs(folder)

    # 1a. Direct folder sessions (two sessions via child server / SQL BEGIN..COMMIT).
    s1 = iceblood.connect(folder=folder, init=False, workers=2)
    s2 = iceblood.connect(folder=folder, init=False, workers=2)
    try:
        s1.execute("CREATE TABLE t (id INT, v VARCHAR)")
        s1.execute("INSERT INTO t VALUES (1, 'a')")

        # Happy path: INSERT, read pending snapshot_id & schema_id, store property, COMMIT.
        s1.execute("BEGIN")
        s1.execute("INSERT INTO t VALUES (2, 'b')")
        rows = s1.execute(
            "SELECT snapshot_id, schema_id FROM iceberg_snapshots('t') ORDER BY sequence_number DESC LIMIT 1"
        ).fetchall()
        assert len(rows) == 1, rows
        snap_id, schema_id = rows[0]
        assert schema_id == 0, schema_id
        # Second session does not see the pending snapshot.
        other_snaps = [r[0] for r in s2.execute("SELECT snapshot_id FROM iceberg_snapshots('t')").fetchall()]
        assert snap_id not in other_snaps and len(other_snaps) == 1, other_snaps

        s1.execute(f"ALTER TABLE t SET ('job.last-snapshot-id' = '{snap_id}')")
        s1.execute("COMMIT")

        check_committed_pyiceberg(latest_folder_table(os.path.join(folder, "t")), snap_id, schema_id, snap_id)

        # Conflict path: second session commits in between -> fixed table conflicts instead of rebasing.
        s1.execute("BEGIN")
        s1.execute("INSERT INTO t VALUES (3, 'c')")
        bad_snap = s1.execute(
            "SELECT snapshot_id FROM iceberg_snapshots('t') ORDER BY sequence_number DESC LIMIT 1"
        ).fetchall()[0][0]
        s2.execute("INSERT INTO t VALUES (100, 'other')")
        s1.execute(f"ALTER TABLE t SET ('job.last-snapshot-id' = '{bad_snap}')")
        try:
            s1.execute("COMMIT")
            raise AssertionError("expected conflict on fixed folder table")
        except Exception as e:
            assert "another writer changed" in str(e).lower() or "40001" in str(e), e

        tbl = latest_folder_table(os.path.join(folder, "t"))
        assert tbl.snapshot_by_id(bad_snap) is None
        assert tbl.properties.get("job.last-snapshot-id") == str(snap_id)
        assert s2.execute("SELECT id FROM t ORDER BY id").fetchall() == [(1,), (2,), (100,)]
    finally:
        s1.close()
        s2.close()

    # 1b. HTTP transactions over `iceblood serve --folder`.
    srv, http = start_server(["--folder", folder])
    try:
        code, _ = http.query("CREATE TABLE ht (id INT, v VARCHAR)")
        assert code == 200
        code, _ = http.query("INSERT INTO ht VALUES (1, 'init')")
        assert code == 200

        tx = http.begin()
        assert http.query("INSERT INTO ht VALUES (2, 'pending')", tx=tx)[0] == 200
        assert http.query("ALTER TABLE ht ADD COLUMN extra INT", tx=tx)[0] == 200
        assert http.query("INSERT INTO ht VALUES (3, 'evolved', 9)", tx=tx)[0] == 200
        code, rows = http.query(
            "SELECT snapshot_id, schema_id FROM iceberg_snapshots('ht') ORDER BY sequence_number DESC LIMIT 1",
            tx=tx,
        )
        assert code == 200 and len(rows) == 1, (code, rows)
        snap_id = rows[0]["snapshot_id"]
        schema_id = rows[0]["schema_id"]
        assert schema_id == 1, rows
        assert http.query(f"ALTER TABLE ht SET ('job.last-snapshot-id' = '{snap_id}')", tx=tx)[0] == 200
        code, err = http.commit(tx)
        assert code == 200, (code, err)

        check_committed_pyiceberg(latest_folder_table(os.path.join(folder, "ht")), snap_id, schema_id, snap_id)

        # HTTP conflict returns 409 with SQLSTATE 40001.
        tx2 = http.begin()
        assert http.query("INSERT INTO ht VALUES (4, 'lose', 1)", tx=tx2)[0] == 200
        code, rows2 = http.query(
            "SELECT snapshot_id FROM iceberg_snapshots('ht') ORDER BY sequence_number DESC LIMIT 1",
            tx=tx2,
        )
        assert code == 200
        lost_snap = rows2[0]["snapshot_id"]
        # Concurrent write outside tx2.
        assert http.query("INSERT INTO ht VALUES (50, 'winner', 2)")[0] == 200
        assert http.query(f"ALTER TABLE ht SET ('job.last-snapshot-id' = '{lost_snap}')", tx=tx2)[0] == 200
        code, err = http.commit(tx2)
        assert code == 409 and err["error"]["sqlstate"] == "40001", (code, err)

        tbl = latest_folder_table(os.path.join(folder, "ht"))
        assert tbl.snapshot_by_id(lost_snap) is None
        assert tbl.properties.get("job.last-snapshot-id") == str(snap_id)

        # Table made inside HTTP transaction.
        tx3 = http.begin()
        assert http.query("CREATE TABLE made_ht (id INT)", tx=tx3)[0] == 200
        assert http.query("INSERT INTO made_ht VALUES (11)", tx=tx3)[0] == 200
        code, logs = http.query("SELECT count(*) AS n FROM made_ht.metadata_log_entries", tx=tx3)
        assert code == 200 and logs == [{"n": 0}], (code, logs)
        code, mrows = http.query(
            "SELECT snapshot_id, schema_id FROM iceberg_snapshots('made_ht') ORDER BY sequence_number DESC LIMIT 1",
            tx=tx3,
        )
        assert code == 200 and len(mrows) == 1
        made_snap = mrows[0]["snapshot_id"]
        assert http.query(f"ALTER TABLE made_ht SET ('job.last-snapshot-id' = '{made_snap}')", tx=tx3)[0] == 200
        assert http.commit(tx3)[0] == 200
        check_committed_pyiceberg(latest_folder_table(os.path.join(folder, "made_ht")), made_snap, 0, made_snap)

        # ROLLBACK over HTTP leaves committed metadata unchanged.
        tx4 = http.begin()
        assert http.query("INSERT INTO made_ht VALUES (12)", tx=tx4)[0] == 200
        code, rrows = http.query("SELECT count(*) AS n FROM iceberg_snapshots('made_ht')", tx=tx4)
        assert code == 200 and rrows == [{"n": 2}]
        assert http.rollback(tx4)[0] == 200
        code, after_rb = http.query("SELECT count(*) AS n FROM iceberg_snapshots('made_ht')")
        assert code == 200 and after_rb == [{"n": 1}]
    finally:
        srv.terminate()
        srv.wait()


def test_rest_catalog(tmp, s3tables=False):
    label = "s3tables-refs" if s3tables else "rest"
    wh = os.path.join(tmp, f"wh_{label}")
    os.makedirs(wh)
    extra = {"S3TABLES": "yes", "AWS_ACCESS_KEY_ID": "test", "AWS_SECRET_ACCESS_KEY": "test", "AWS_REGION": "us-east-1"} if s3tables else None
    cat_proc, cat_uri = start_rest(wh, extra_env=extra)
    srv = None
    try:
        env = os.environ.copy()
        if s3tables:
            env.update({
                "ICEBERG_CATALOG_URI": f"{cat_uri}/iceberg",
                "ICEBERG_CATALOG_WAREHOUSE": "arn:aws:s3tables:us-east-1:123456789012:bucket/lake",
                "ICEBERG_CATALOG_SIGV4": "true",
                "ICEBERG_CATALOG_SIGNING_NAME": "s3tables",
                "AWS_ACCESS_KEY_ID": "test",
                "AWS_SECRET_ACCESS_KEY": "test",
                "AWS_REGION": "us-east-1",
            })
        else:
            env["ICEBERG_CATALOG_URI"] = cat_uri
        srv, http = start_server([], env=env)

        assert http.query("CREATE TABLE default.t (id INT, v VARCHAR)")[0] == 200
        # Three initial inserts so snapshots 1 and 2 are unreferenced by any ref (tests Open.whole == false under S3TABLES=yes).
        assert http.query("INSERT INTO default.t VALUES (1, 's1')")[0] == 200
        assert http.query("INSERT INTO default.t VALUES (2, 's2')")[0] == 200
        assert http.query("INSERT INTO default.t VALUES (3, 's3')")[0] == 200
        code, init_snaps = http.query("SELECT sequence_number, snapshot_id FROM iceberg_snapshots('default.t') ORDER BY sequence_number")
        assert code == 200 and len(init_snaps) == 3, (code, init_snaps)
        base_ids = [r["snapshot_id"] for r in init_snaps]

        # 2a. Happy path: INSERT, read pending snapshot_id & schema_id, ALTER TABLE SET property, COMMIT.
        tx = http.begin()
        assert http.query("INSERT INTO default.t VALUES (4, 's4')", tx=tx)[0] == 200
        # Read all snapshots twice in a row: must hydrate older snapshots 1 & 2, include pending 4, and repeat identically.
        code, all1 = http.query(
            "SELECT sequence_number, snapshot_id, schema_id FROM iceberg_snapshots('default.t') ORDER BY sequence_number",
            tx=tx,
        )
        code2, all2 = http.query(
            "SELECT sequence_number, snapshot_id, schema_id FROM iceberg_snapshots('default.t') ORDER BY sequence_number",
            tx=tx,
        )
        assert code == 200 and code2 == 200 and all1 == all2 and len(all1) == 4, (all1, all2)
        assert [r["snapshot_id"] for r in all1[:3]] == base_ids
        snap_id = all1[-1]["snapshot_id"]
        schema_id = all1[-1]["schema_id"]
        assert schema_id == 0

        # Time travel to an older unreferenced snapshot (snapshot 1) inside the same transaction works too.
        code, old_rows = http.query(f"SELECT id FROM default.t VERSION AS OF {base_ids[0]} ORDER BY id", tx=tx)
        assert code == 200 and old_rows == [{"id": 1}], (code, old_rows)

        # Other session sees only 3 committed snapshots.
        code, ext = http.query("SELECT count(*) AS n FROM iceberg_snapshots('default.t')")
        assert code == 200 and ext == [{"n": 3}], (code, ext)

        assert http.query(f"ALTER TABLE default.t SET ('job.last-snapshot-id' = '{snap_id}')", tx=tx)[0] == 200
        code, err = http.commit(tx)
        assert code == 200, (label, code, err)

        if not s3tables:
            pycat = RestCatalog("test", uri=cat_uri)
            tbl = pycat.load_table("default.t")
            check_committed_pyiceberg(tbl, snap_id, schema_id, snap_id)
        else:
            # Verify via iceblood and StaticTable on the stored metadata file on local disk.
            code, meta_rows = http.query("SELECT file FROM default.t.metadata_log_entries ORDER BY timestamp DESC LIMIT 1")
            assert code == 200 and len(meta_rows) == 1
            check_committed_pyiceberg(StaticTable.from_metadata(meta_rows[0]["file"]), snap_id, schema_id, snap_id)

        # 2b. Second session commits in between -> pending metadata read must exclude the other session's newer snapshot,
        #     two reads in a row must give the exact same rows, and COMMIT must fail with 40001.
        tx_c = http.begin()
        assert http.query("INSERT INTO default.t VALUES (5, 'tx_c')", tx=tx_c)[0] == 200
        # Other session commits concurrently BEFORE tx_c reads pending metadata!
        assert http.query("INSERT INTO default.t VALUES (500, 'other')")[0] == 200
        code, other_cur = http.query("SELECT snapshot_id FROM iceberg_snapshots('default.t') ORDER BY sequence_number DESC LIMIT 1")
        assert code == 200
        other_snap = other_cur[0]["snapshot_id"]

        code, seen1 = http.query(
            "SELECT sequence_number, snapshot_id FROM iceberg_snapshots('default.t') ORDER BY sequence_number",
            tx=tx_c,
        )
        code2, seen2 = http.query(
            "SELECT sequence_number, snapshot_id FROM iceberg_snapshots('default.t') ORDER BY sequence_number",
            tx=tx_c,
        )
        assert code == 200 and code2 == 200 and seen1 == seen2, (label, seen1, seen2)
        seen_ids = [r["snapshot_id"] for r in seen1]
        assert len(seen_ids) == 5, (label, seen_ids)
        assert other_snap not in seen_ids, (label, other_snap, seen_ids)
        pending_c = seen_ids[-1]
        assert http.query(f"ALTER TABLE default.t SET ('job.last-snapshot-id' = '{pending_c}')", tx=tx_c)[0] == 200
        code, err = http.commit(tx_c)
        assert code == 409 and err["error"]["sqlstate"] == "40001", (label, code, err)

        # Verify nothing from tx_c was committed.
        if not s3tables:
            tbl = RestCatalog("test", uri=cat_uri).load_table("default.t")
            assert tbl.snapshot_by_id(pending_c) is None
            assert tbl.properties.get("job.last-snapshot-id") == str(snap_id)

        # 2c. Late table: tx reads first, another session commits, tx writes -> reading pending metadata fails at once with 40001.
        tx_late = http.begin()
        assert http.query("SELECT count(*) FROM default.t", tx=tx_late)[0] == 200
        assert http.query("INSERT INTO default.t VALUES (501, 'ahead')")[0] == 200
        assert http.query("INSERT INTO default.t VALUES (6, 'behind')", tx=tx_late)[0] == 200
        code, err = http.query("SELECT * FROM iceberg_snapshots('default.t')", tx=tx_late)
        assert code == 409 and err["error"]["sqlstate"] == "40001", (label, code, err)
        assert http.rollback(tx_late)[0] == 200

        # 2d. Without reading pending metadata, INSERT still rebases onto another writer's commit.
        tx_reb = http.begin()
        assert http.query("INSERT INTO default.t VALUES (7, 'rebased')", tx=tx_reb)[0] == 200
        assert http.query("INSERT INTO default.t VALUES (502, 'other2')")[0] == 200
        code, err = http.commit(tx_reb)
        assert code == 200, (label, code, err)
        code, ids = http.query("SELECT id FROM default.t WHERE id IN (7, 502) ORDER BY id")
        assert code == 200 and ids == [{"id": 7}, {"id": 502}], (label, ids)

        # 2e. Table created inside transaction in REST catalog.
        tx_new = http.begin()
        assert http.query("CREATE TABLE default.fresh (id INT)", tx=tx_new)[0] == 200
        assert http.query("INSERT INTO default.fresh VALUES (42)", tx=tx_new)[0] == 200
        code, fsnaps = http.query(
            "SELECT snapshot_id, schema_id FROM iceberg_snapshots('default.fresh') ORDER BY sequence_number DESC LIMIT 1",
            tx=tx_new,
        )
        assert code == 200 and len(fsnaps) == 1
        fresh_snap = fsnaps[0]["snapshot_id"]
        code, flogs = http.query("SELECT count(*) AS n FROM default.fresh.metadata_log_entries", tx=tx_new)
        assert code == 200 and flogs == [{"n": 0}], (label, flogs)
        assert http.query(f"ALTER TABLE default.fresh SET ('job.last-snapshot-id' = '{fresh_snap}')", tx=tx_new)[0] == 200
        code, err = http.commit(tx_new)
        assert code == 200, (label, code, err)
        if not s3tables:
            check_committed_pyiceberg(RestCatalog("test", uri=cat_uri).load_table("default.fresh"), fresh_snap, 0, fresh_snap)
    finally:
        if srv is not None:
            srv.terminate()
            srv.wait()
        cat_proc.terminate()
        cat_proc.wait()


def main():
    with tempfile.TemporaryDirectory(prefix="iceblood-pending-meta-") as tmp:
        test_folder_direct_and_http(tmp)
        test_rest_catalog(tmp, s3tables=False)
        test_rest_catalog(tmp, s3tables=True)
    print("pending_metadata: all passed")


if __name__ == "__main__":
    main()
