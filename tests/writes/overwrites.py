"""Random INSERT OVERWRITE (static and dynamic) over REST catalog and --folder, compared with a Python model and PyIceberg.
overwrites.py ICEBLOOD SEED ROUNDS. Covers unpartitioned, identity, day, bucket, truncate partitions (with nulls),
format v2 and v3, position and equality deletes, time travel to the snapshot before, self-reading queries,
two concurrent writers, transactions with rollback, empty queries in both modes, and every refusal."""
import atexit, concurrent.futures, csv, datetime as dt, io, json, os, random, re, shutil, subprocess, sys, tempfile, time, uuid
import boto3, pyarrow as pa, pyarrow.parquet as pq
from pyiceberg.catalog.rest import RestCatalog
from pyiceberg.manifest import DataFile, DataFileContent, FileFormat, ManifestContent, ManifestEntry, ManifestEntryStatus, ManifestWriterV2, write_manifest_list
from pyiceberg.partitioning import PartitionSpec
from pyiceberg.table import StaticTable
from pyiceberg.transforms import BucketTransform, TruncateTransform
from pyiceberg.typedef import Record
from pyiceberg.types import LongType, StringType

BIN, SEED, ROUNDS = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(SEED)
W = tempfile.mkdtemp(prefix=f"overwrites{SEED}-")
GOOD = False
SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "rest_catalog.py")


def serving(name, *command, **options):
    """Starts a server on port 0 and returns it with the address it prints: a port picked here could be another test's by then."""
    log = os.path.join(W, name + ".log")
    with open(log, "w") as f:
        server = subprocess.Popen([sys.executable, *command], stdout=f, stderr=subprocess.STDOUT, **options)
    atexit.register(server.kill)
    for _ in range(600):
        with open(log) as f:
            at = re.search(r"Running on (http://127\.0\.0\.1:\d+)", f.read())
        if at:
            return at[1]
        if server.poll() is not None:
            break
        time.sleep(0.05)
    with open(log) as f:
        raise SystemExit(f"{name} didn't start: {f.read()[-2000:]}")


BASE_ENV = dict(
    os.environ,
    AWS_ACCESS_KEY_ID="test",
    AWS_SECRET_ACCESS_KEY="test",
    AWS_REGION="us-east-1",
    NO_PROXY="127.0.0.1",
    no_proxy="127.0.0.1",
)
S3 = serving("moto", "-m", "moto.server", "-p", "0")
boto3.client("s3", endpoint_url=S3, aws_access_key_id="test", aws_secret_access_key="test", region_name="us-east-1").create_bucket(Bucket="bucket")
URI = serving("catalog", SCRIPT, "0", S3, "bucket", env=BASE_ENV)
CAT_ENV = dict(BASE_ENV, ICEBERG_CATALOG_URI=URI)
CATALOG = RestCatalog("c", uri=URI, **{"s3.endpoint": S3, "s3.access-key-id": "test", "s3.secret-access-key": "test", "s3.region": "us-east-1"})
try:
    CATALOG.create_namespace("default")
except Exception:
    pass


def cleanup():
    if GOOD:
        shutil.rmtree(W, ignore_errors=True)
    else:
        print("tables kept in", W)


atexit.register(cleanup)

BUCKET4 = BucketTransform(4).transform(LongType())
TRUNC2 = TruncateTransform(2).transform(StringType())
DAYS = [dt.date(2026, 1, d) for d in range(1, 6)]
STRS = ["aa1", "ab2", "ba1", "bb2", "ca1", None]


def run_ice(sql, catalog=False, folder=None, expect_err=False):
    args = [BIN]
    env = CAT_ENV if catalog else BASE_ENV
    if not catalog:
        args += ["--folder", folder or W]
    args.append(sql)
    r = subprocess.run(args, capture_output=True, text=True, env=env)
    if expect_err:
        assert r.returncode != 0, f"expected error, got ok for: {sql}\nstdout: {r.stdout}"
        return (r.stderr or r.stdout).strip()
    assert r.returncode == 0, f"failed ({r.returncode}): {sql}\nstderr: {r.stderr}\nstdout: {r.stdout}"
    lines = [row for row in csv.reader(io.StringIO(r.stdout)) if row]
    return lines[1:] if lines else []


def load_pyiceberg(name, catalog=False, folder=None):
    if catalog:
        return CATALOG.load_table(("default", name))
    root = os.path.join(folder or W, name)
    v = int(open(f"{root}/metadata/version-hint.text").read().strip())
    return StaticTable.from_metadata(f"{root}/metadata/v{v}.metadata.json")


def has_equality_deletes(tbl, snapshot_id=None):
    snap = tbl.snapshot_by_id(snapshot_id) if snapshot_id is not None else tbl.current_snapshot()
    if snap is None:
        return False
    for m in snap.manifests(tbl.io):
        if m.content.value == 1 and (m.added_files_count or 0) + (m.existing_files_count or 0) > 0:
            for e in m.fetch_manifest_entry(tbl.io):
                if e.status.value != 2 and e.data_file.content.value == 2:
                    return True
    return False


def py_rows(tbl, snapshot_id=None):
    scan = tbl.scan(snapshot_id=snapshot_id) if snapshot_id is not None else tbl.scan()
    out = []
    for r in scan.to_arrow().to_pylist():
        out.append((r["id"], r["g"], r["d"], r["s"], r["v"]))
    return sorted(out, key=sort_key)


def ice_rows(name, catalog=False, folder=None, version=None):
    suffix = f" VERSION AS OF {version}" if version is not None else ""
    raw = run_ice(f"SELECT id, g, d, s, v FROM {name}{suffix}", catalog=catalog, folder=folder)
    out = []
    for r in raw:
        rid = None if r[0] == "NULL" else int(r[0])
        g = None if r[1] == "NULL" else int(r[1])
        d = None if r[2] == "NULL" else dt.date.fromisoformat(r[2])
        s = None if r[3] == "NULL" else r[3]
        v = None if r[4] == "NULL" else int(r[4])
        out.append((rid, g, d, s, v))
    return sorted(out, key=sort_key)


def sort_key(row):
    return tuple((0, 0) if x is None else (1, x) for x in row)


def part_key(kind, row):
    rid, g, d, s, _ = row
    if kind == "plain":
        return ()
    if kind == "identity":
        return (g,)
    if kind == "day":
        return (d,)
    if kind == "bucket":
        return (None if rid is None else BUCKET4(rid),)
    if kind == "truncate":
        return (None if s is None else TRUNC2(s),)
    raise ValueError(kind)


def sql_lit(x, typ):
    if x is None:
        return f"CAST(NULL AS {typ})"
    if typ == "DATE":
        return f"DATE '{x.isoformat()}'"
    if typ == "VARCHAR":
        return "'" + x.replace("'", "''") + "'"
    return f"CAST({x} AS {typ})"


def values_sql(rows):
    if not rows:
        return "SELECT CAST(NULL AS BIGINT) AS id, CAST(NULL AS INT) AS g, CAST(NULL AS DATE) AS d, CAST(NULL AS VARCHAR) AS s, CAST(NULL AS BIGINT) AS v WHERE false"
    tuples = []
    for rid, g, d, s, v in rows:
        tuples.append(f"({sql_lit(rid, 'BIGINT')}, {sql_lit(g, 'INT')}, {sql_lit(d, 'DATE')}, {sql_lit(s, 'VARCHAR')}, {sql_lit(v, 'BIGINT')})")
    return "VALUES " + ", ".join(tuples)


def rand_row(next_id):
    rid = next_id if R.random() > 0.1 else None
    g = R.choice([0, 1, 2, None])
    d = R.choice(DAYS + [None])
    s = R.choice(STRS)
    v = R.randint(-100, 100)
    return (rid, g, d, s, v)


def add_folder_equality_delete(root, values):
    """Writes a global v2 equality delete file on column `id` to a --folder table."""
    class Deletes(ManifestWriterV2):
        def content(self):
            return ManifestContent.DELETES

        @property
        def _meta(self):
            return {**super()._meta, "content": "deletes"}

    metadata = f"{root}/metadata"
    version = int(open(f"{metadata}/version-hint.text").read().strip())
    table = StaticTable.from_metadata(f"{metadata}/v{version}.metadata.json")
    io_obj, snap, field = table.io, table.current_snapshot(), table.schema().find_field("id")
    tag = uuid.uuid4().hex[:8]
    path = f"{root}/data/eq-{tag}.parquet"
    os.makedirs(os.path.dirname(path), exist_ok=True)
    pq.write_table(
        pa.table({"id": pa.array(values, pa.int64())}, schema=pa.schema([pa.field("id", pa.int64(), True, {b"PARQUET:field_id": str(field.field_id).encode()})])),
        path,
    )
    with open(f"{metadata}/v{version}.metadata.json") as f:
        meta = json.load(f)
    spec = next((sp for sp in table.specs().values() if not sp.fields), None)
    if spec is None:
        spec = PartitionSpec(spec_id=max(sp["spec-id"] for sp in meta["partition-specs"]) + 1)
        meta["partition-specs"].append({"spec-id": spec.spec_id, "fields": []})
    d = DataFile.from_args(
        content=DataFileContent.EQUALITY_DELETES,
        file_path=path,
        file_format=FileFormat.PARQUET,
        partition=Record(),
        record_count=len(values),
        file_size_in_bytes=os.path.getsize(path),
        column_sizes={},
        value_counts={},
        null_value_counts={},
        nan_value_counts={},
        lower_bounds={},
        upper_bounds={},
        split_offsets=None,
        equality_ids=[field.field_id],
        key_metadata=None,
        sort_order_id=None,
    )
    d.spec_id = spec.spec_id
    seq = meta["last-sequence-number"] + 1
    sid = snap.snapshot_id + 1000003
    mpath = f"{metadata}/eq-{tag}-m0.avro"
    lpath = f"{metadata}/eq-{tag}-list.avro"
    with Deletes(spec, table.schema(), io_obj.new_output(mpath), sid, "deflate") as w:
        w.add_entry(ManifestEntry.from_args(status=ManifestEntryStatus.ADDED, snapshot_id=sid, sequence_number=None, file_sequence_number=None, data_file=d))
    manifest = w.to_manifest_file()
    with write_manifest_list(2, io_obj.new_output(lpath), sid, snap.snapshot_id, seq, "deflate") as w:
        w.add_manifests([manifest] + snap.manifests(io_obj))
    new_snap = {
        "sequence-number": seq,
        "snapshot-id": sid,
        "parent-snapshot-id": snap.snapshot_id,
        "timestamp-ms": int(time.time() * 1000),
        "summary": {"operation": "delete", "added-delete-files": "1", "added-equality-deletes": str(len(values))},
        "manifest-list": lpath,
        "schema-id": meta["current-schema-id"],
    }
    meta["snapshots"].append(new_snap)
    meta["current-snapshot-id"] = sid
    meta["last-sequence-number"] = seq
    meta.setdefault("refs", {})["main"] = {"snapshot-id": sid, "type": "branch"}
    meta.setdefault("snapshot-log", []).append({"timestamp-ms": new_snap["timestamp-ms"], "snapshot-id": sid})
    with open(f"{metadata}/v{version + 1}.metadata.json", "w") as f:
        json.dump(meta, f)
    with open(f"{metadata}/version-hint.text", "w") as f:
        f.write(str(version + 1))


def apply_model(kind, mode, current, batch):
    if mode == "static":
        return sorted(batch, key=sort_key)
    if not batch:
        return list(current)
    touched = {part_key(kind, r) for r in batch}
    kept = [r for r in current if part_key(kind, r) not in touched]
    return sorted(kept + batch, key=sort_key)


def run_random_suite(catalog):
    label = "rest" if catalog else "folder"
    specs = [
        (f"ow_{label}_plain_v2", "plain", "", 2),
        (f"ow_{label}_plain_v3", "plain", "", 3),
        (f"ow_{label}_id_v2", "identity", "PARTITIONED BY (g)", 2),
        (f"ow_{label}_day_v3", "day", "PARTITIONED BY (day(d))", 3),
        (f"ow_{label}_bkt_v2", "bucket", "PARTITIONED BY (bucket(4, id))", 2),
        (f"ow_{label}_tr_v3", "truncate", "PARTITIONED BY (truncate(2, s))", 3),
    ]
    models = {}
    uuids = {}
    nid = 1
    for name, kind, part_sql, ver in specs:
        run_ice(f"CREATE TABLE {name} (id BIGINT, g INT, d DATE, s VARCHAR, v BIGINT) {part_sql} WITH ('format-version' = '{ver}')", catalog=catalog)
        seed_rows = [rand_row(nid + i) for i in range(12)]
        nid += 12
        # Ensure at least one null in the partition column.
        seed_rows.append((None, None, None, None, 42))
        run_ice(f"INSERT INTO {name} {values_sql(seed_rows)}", catalog=catalog)
        # Create position deletes (v2) or deletion vectors (v3) on a subset of rows.
        gone_ids = [r[0] for r in seed_rows if r[0] is not None][:3]
        if gone_ids:
            run_ice(f"DELETE FROM {name} WHERE id IN ({', '.join(map(str, gone_ids))})", catalog=catalog)
            seed_rows = [r for r in seed_rows if r[0] not in gone_ids]
        # Add equality deletes on --folder v2 tables.
        if not catalog and ver == 2:
            eq_ids = [r[0] for r in seed_rows if r[0] is not None][:2]
            if eq_ids:
                add_folder_equality_delete(os.path.join(W, name), eq_ids)
                seed_rows = [r for r in seed_rows if r[0] not in eq_ids]
        models[name] = sorted(seed_rows, key=sort_key)
        tbl = load_pyiceberg(name, catalog=catalog)
        uuids[name] = tbl.metadata.table_uuid
        assert ice_rows(name, catalog=catalog) == models[name], f"init mismatch {name}"
        if not has_equality_deletes(tbl):
            assert py_rows(tbl) == models[name], f"init pyiceberg mismatch {name}"

    for r_idx in range(ROUNDS):
        name, kind, _, ver = R.choice(specs)
        mode = R.choice(["static", "dynamic"])
        prev_rows = list(models[name])
        tbl_before = load_pyiceberg(name, catalog=catalog)
        prev_snap = tbl_before.current_snapshot().snapshot_id if tbl_before.current_snapshot() else None
        prev_snaps = len(tbl_before.metadata.snapshots)

        # Mix: empty query, self-reading query, and random values batch.
        pick = R.random()
        if pick < 0.15:
            batch = []
            q = f"SELECT id, g, d, s, v FROM {name} WHERE false"
        elif pick < 0.35 and prev_rows:
            thresh = R.randint(-50, 50)
            batch = [(r[0], r[1], r[2], r[3], r[4] + 1) for r in prev_rows if r[4] > thresh]
            q = f"SELECT id, g, d, s, v + 1 FROM {name} WHERE v > {thresh}"
        else:
            cnt = R.randint(1, 8)
            batch = [rand_row(nid + i) for i in range(cnt)]
            nid += cnt
            q = values_sql(batch)

        noise = R.choice(["", " INTO", " TABLE"])
        prefix = f"SET iceberg_partition_overwrite_mode = '{mode}'; "
        stmt = f"{prefix}INSERT OVERWRITE{noise} {name} {q}"
        out = run_ice(stmt, catalog=catalog)
        assert out == [[str(len(batch))]], f"{label} round {r_idx} count {out} != {len(batch)} for {stmt}"

        expected = apply_model(kind, mode, prev_rows, batch)
        models[name] = expected
        tbl_after = load_pyiceberg(name, catalog=catalog)
        assert tbl_after.metadata.table_uuid == uuids[name], f"uuid changed on {name}"

        if mode == "dynamic" and not batch:
            assert len(tbl_after.metadata.snapshots) == prev_snaps, f"dynamic empty added snapshot on {name}"
        elif mode == "static" and not batch and not prev_rows:
            pass
        else:
            assert len(tbl_after.metadata.snapshots) == prev_snaps + 1, f"expected +1 snapshot on {name}"
            assert tbl_after.current_snapshot().summary.operation.value == "overwrite"

        got_ice = ice_rows(name, catalog=catalog)
        assert got_ice == expected, f"{label} round {r_idx} ice mismatch on {name} ({mode}): {got_ice} != {expected}"
        if mode == "static":
            assert not has_equality_deletes(tbl_after), f"static overwrite left equality deletes on {name}"
        if not has_equality_deletes(tbl_after):
            got_py = py_rows(tbl_after)
            assert got_py == expected, f"{label} round {r_idx} pyiceberg mismatch on {name} ({mode}): {got_py} != {expected}"

        if prev_snap is not None:
            if not has_equality_deletes(tbl_after, snapshot_id=prev_snap):
                assert py_rows(tbl_after, snapshot_id=prev_snap) == prev_rows, f"{label} round {r_idx} time-travel pyiceberg mismatch on {name}"
            assert ice_rows(name, catalog=catalog, version=prev_snap) == prev_rows, f"{label} round {r_idx} time-travel ice mismatch on {name}"

        # Occasionally add a fresh position delete so later overwrites encounter delete files too.
        if expected and R.random() < 0.35:
            cand = [r[0] for r in expected if r[0] is not None]
            if cand:
                victim = R.choice(cand)
                run_ice(f"DELETE FROM {name} WHERE id = {victim}", catalog=catalog)
                models[name] = [r for r in expected if r[0] != victim]


def test_empty_and_self_read():
    for catalog in (False, True):
        name = f"ow_edge_{'cat' if catalog else 'dir'}"
        run_ice(f"CREATE TABLE {name} (id BIGINT, g INT, d DATE, s VARCHAR, v BIGINT) PARTITIONED BY (g)", catalog=catalog)
        init = [(1, 1, DAYS[0], "aa", 10), (2, 2, DAYS[1], "bb", 20), (3, None, None, None, 30)]
        run_ice(f"INSERT INTO {name} {values_sql(init)}", catalog=catalog)
        # Dynamic empty changes nothing.
        tbl0 = load_pyiceberg(name, catalog=catalog)
        snaps0 = len(tbl0.metadata.snapshots)
        assert run_ice(f"SET iceberg_partition_overwrite_mode = 'dynamic'; INSERT OVERWRITE {name} SELECT * FROM {name} WHERE false", catalog=catalog) == [["0"]]
        tbl1 = load_pyiceberg(name, catalog=catalog)
        assert len(tbl1.metadata.snapshots) == snaps0 and py_rows(tbl1) == sorted(init, key=sort_key)
        # Self-reading dynamic overwrite replaces only g=1.
        assert run_ice(f"SET iceberg_partition_overwrite_mode = 'dynamic'; INSERT OVERWRITE {name} SELECT id, g, d, s, v * 10 FROM {name} WHERE g = 1", catalog=catalog) == [["1"]]
        want1 = sorted([(1, 1, DAYS[0], "aa", 100), (2, 2, DAYS[1], "bb", 20), (3, None, None, None, 30)], key=sort_key)
        assert py_rows(load_pyiceberg(name, catalog=catalog)) == want1
        # Static empty leaves an empty table and keeps prior snapshot readable.
        snap_before = load_pyiceberg(name, catalog=catalog).current_snapshot().snapshot_id
        assert run_ice(f"INSERT OVERWRITE {name} SELECT * FROM {name} WHERE false", catalog=catalog) == [["0"]]
        tbl2 = load_pyiceberg(name, catalog=catalog)
        assert py_rows(tbl2) == []
        assert py_rows(tbl2, snapshot_id=snap_before) == want1


def test_sequence_defaults():
    """A default from a sequence goes on from one statement to the next, each its own process."""
    run_ice("CREATE SEQUENCE ow_seq")
    run_ice("CREATE TABLE ow_numbered (i BIGINT DEFAULT nextval('ow_seq'), v BIGINT)")
    run_ice("INSERT INTO ow_numbered (v) VALUES (1), (2)")
    run_ice("INSERT OVERWRITE ow_numbered (v) VALUES (7), (8)")
    run_ice("INSERT INTO ow_numbered (v) VALUES (9)")
    assert run_ice("SELECT i, v FROM ow_numbered ORDER BY i") == [["3", "7"], ["4", "8"], ["5", "9"]]
    assert run_ice("INSERT OVERWRITE ow_numbered (v) VALUES (5) RETURNING i, v") == [["6", "5"]]


def test_transaction_and_rollback():
    tdir = tempfile.mkdtemp(prefix="ow-tx-", dir=W)
    run_ice("CREATE TABLE tx (id BIGINT, g INT, d DATE, s VARCHAR, v BIGINT) PARTITIONED BY (g)", folder=tdir)
    init = [(1, 1, DAYS[0], "a", 10), (2, 2, DAYS[1], "b", 20)]
    run_ice(f"INSERT INTO tx {values_sql(init)}", folder=tdir)
    # Rollback undoes overwrite and removes temporary data files.
    run_ice(f"BEGIN; INSERT OVERWRITE tx {values_sql([(9, 9, DAYS[2], 'z', 90)])}; ROLLBACK", folder=tdir)
    assert ice_rows("tx", folder=tdir) == sorted(init, key=sort_key)
    named = {r[0].split("/")[-1] for r in run_ice("SELECT file_path FROM tx.all_files", folder=tdir)}
    on_disk = set(os.listdir(os.path.join(tdir, "tx", "data")))
    assert on_disk == named, f"orphan files after rollback: {on_disk - named}"
    # Commit after prior insert in same transaction.
    run_ice(
        f"SET iceberg_partition_overwrite_mode = 'dynamic'; BEGIN; "
        f"INSERT INTO tx {values_sql([(3, 3, DAYS[2], 'c', 30)])}; "
        f"INSERT OVERWRITE tx {values_sql([(30, 3, DAYS[2], 'cc', 300)])}; COMMIT",
        folder=tdir,
    )
    assert ice_rows("tx", folder=tdir) == sorted([(1, 1, DAYS[0], "a", 10), (2, 2, DAYS[1], "b", 20), (30, 3, DAYS[2], "cc", 300)], key=sort_key)


def test_concurrent_writers():
    # Static and dynamic overwrites racing against a concurrent INSERT through the REST catalog.
    for mode in ("static", "dynamic"):
        for k in range(4):
            name = f"ow_race_{mode}_{k}"
            run_ice(f"CREATE TABLE {name} (id BIGINT, g INT, d DATE, s VARCHAR, v BIGINT) PARTITIONED BY (g)", catalog=True)
            base = [(1, 1, DAYS[0], "a", 10), (2, 2, DAYS[1], "b", 20)]
            run_ice(f"INSERT INTO {name} {values_sql(base)}", catalog=True)
            ins_row = [(100, 1, DAYS[0], "ins", 1000)]
            ow_row = [(200, 1, DAYS[0], "ow", 2000)]
            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
                f_ow = ex.submit(run_ice, f"SET iceberg_partition_overwrite_mode = '{mode}'; INSERT OVERWRITE {name} {values_sql(ow_row)}", True)
                f_ins = ex.submit(run_ice, f"INSERT INTO {name} {values_sql(ins_row)}", True)
                f_ow.result()
                f_ins.result()
            got = py_rows(load_pyiceberg(name, catalog=True))
            # Either INSERT committed wholly before OVERWRITE, or wholly after OVERWRITE.
            ins_first = apply_model("identity", mode, sorted(base + ins_row, key=sort_key), ow_row)
            ow_first = sorted(apply_model("identity", mode, base, ow_row) + ins_row, key=sort_key)
            assert got in (ins_first, ow_first), f"race ({mode} #{k}) invalid state: got={got}, ins_first={ins_first}, ow_first={ow_first}"


def test_refusals():
    run_ice("CREATE TABLE ref (id BIGINT PRIMARY KEY, g INT) PARTITIONED BY (g)")
    run_ice("INSERT INTO ref VALUES (1, 1), (2, 2)")
    # Syntax refusals.
    for bad in [
        "INSERT OVERWRITE ref DEFAULT VALUES",
        "INSERT OVERWRITE ref VALUES (1, 1) ON CONFLICT DO NOTHING",
        "INSERT OR REPLACE OVERWRITE ref VALUES (1, 1)",
        "INSERT OR IGNORE OVERWRITE ref VALUES (1, 1)",
        "INSERT OVERWRITE ref PARTITION (g = 1) VALUES (1, 1)",
    ]:
        run_ice(bad, expect_err=True)
    # Invalid setting.
    run_ice("SET iceberg_partition_overwrite_mode = 'invalid'", expect_err=True)
    # Dynamic PK collision with remaining partition refused; reusing replaced partition's key succeeds.
    err = run_ice("SET iceberg_partition_overwrite_mode = 'dynamic'; INSERT OVERWRITE ref VALUES (2, 1)", expect_err=True)
    assert "Duplicate key" in err, err
    assert run_ice("SET iceberg_partition_overwrite_mode = 'dynamic'; INSERT OVERWRITE ref VALUES (1, 1)") == [["1"]]
    # Old partition spec refused in dynamic mode until rewrite_data_files.
    run_ice("CREATE TABLE ev (id BIGINT, a INT, b INT) PARTITIONED BY (a)")
    run_ice("INSERT INTO ev VALUES (1, 1, 10), (2, 2, 20)")
    run_ice("ALTER TABLE ev SET PARTITIONED BY (b)")
    err = run_ice("SET iceberg_partition_overwrite_mode = 'dynamic'; INSERT OVERWRITE ev VALUES (3, 9, 10)", expect_err=True)
    assert "rewrite_data_files" in err, err
    run_ice("CALL rewrite_data_files('ev', options => map('rewrite-all', 'true'))")
    assert run_ice("SET iceberg_partition_overwrite_mode = 'dynamic'; INSERT OVERWRITE ev VALUES (3, 9, 10)") == [["1"]]
    # DELETE trigger refused.
    run_ice("CREATE TABLE trg_log (x INT)")
    run_ice("CREATE TABLE trg_t (id INT)")
    run_ice("CREATE TRIGGER del_t AFTER DELETE ON trg_t FOR EACH STATEMENT INSERT INTO trg_log VALUES (1)")
    err = run_ice("INSERT OVERWRITE trg_t VALUES (1)", expect_err=True)
    assert "DELETE triggers" in err, err
    # Read-only transaction refused.
    run_ice("BEGIN READ ONLY; INSERT OVERWRITE ref VALUES (9, 9)", expect_err=True)
    # External access disabled refused for path targets.
    run_ice(f"SET enable_external_access = false; INSERT OVERWRITE '{W}/ref' VALUES (9, 9)", expect_err=True)


run_random_suite(catalog=False)
run_random_suite(catalog=True)
test_empty_and_self_read()
test_sequence_defaults()
test_transaction_and_rollback()
test_concurrent_writers()
test_refusals()
GOOD = True
print(f"overwrites ok (seed={SEED}, rounds={ROUNDS})")
