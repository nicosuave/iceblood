"""End-to-end tests for per-statement write options (snapshot-property.* and commit-empty) over REST catalog and --folder.
write_options.py ICEBLOOD. Covers INSERT, INSERT OVERWRITE (static and dynamic), UPDATE, DELETE (filtered and whole-table),
MERGE, RETURNING, WITH writes, ON CONFLICT, PRIMARY KEY, branches, PREPARE/EXECUTE, variables, EXPLAIN, rebased transactions,
concurrent empty MERGE validation, table_changes, expire_snapshots, incremental materialized views, search indexes,
non-Iceberg refusals (DuckLake SQLite and external file tables), and read-back with PyIceberg and DuckDB's Iceberg extension."""
import atexit, csv, io, json, os, re, shutil, struct, subprocess, sys, tempfile, time
from pyiceberg.catalog.rest import RestCatalog
from pyiceberg.table import StaticTable
import duckdb_ext_dir

BIN = os.path.abspath(sys.argv[1])
W = tempfile.mkdtemp(prefix="write-options-")
GOOD = False
SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "rest_catalog.py")


def cleanup():
    if GOOD:
        shutil.rmtree(W, ignore_errors=True)
    else:
        print("tables kept in", W)


atexit.register(cleanup)


def start_catalog(root):
    log = os.path.join(W, "catalog.log")
    with open(log, "w") as f:
        proc = subprocess.Popen([sys.executable, SCRIPT, "0", root, "bucket"], stdout=f, stderr=subprocess.STDOUT)
    atexit.register(proc.kill)
    for _ in range(600):
        with open(log) as f:
            m = re.search(r"Running on (http://127\.0\.0\.1:\d+)", f.read())
        if m:
            return m[1]
        if proc.poll() is not None:
            break
        time.sleep(0.05)
    with open(log) as f:
        raise SystemExit(f"rest_catalog failed to start: {f.read()[-2000:]}")


CAT_ROOT = os.path.join(W, "rest")
FOLDER = os.path.join(W, "folder")
TMP_DIR = os.path.join(W, "tmp")
os.makedirs(CAT_ROOT, exist_ok=True)
os.makedirs(FOLDER, exist_ok=True)
os.makedirs(TMP_DIR, exist_ok=True)

URI = start_catalog(CAT_ROOT)
BASE_ENV = dict(os.environ, NO_PROXY="127.0.0.1", no_proxy="127.0.0.1")
CAT_ENV = dict(BASE_ENV, ICEBERG_CATALOG_URI=URI)
CATALOG = RestCatalog("c", uri=URI)
try:
    CATALOG.create_namespace("default")
except Exception:
    pass


def run_ice(sql, catalog=False, expect_err=False):
    args = [BIN, "--no-init", "--temp", TMP_DIR]
    env = CAT_ENV if catalog else BASE_ENV
    if not catalog:
        args += ["--folder", FOLDER]
    args += ["--file", "/dev/stdin"]
    r = subprocess.run(args, input=sql, capture_output=True, text=True, env=env)
    if expect_err:
        assert r.returncode != 0, f"expected error for:\n{sql}\nstdout:\n{r.stdout}"
        return (r.stderr or r.stdout).strip()
    assert r.returncode == 0, f"failed ({r.returncode}):\n{sql}\nstderr:\n{r.stderr}\nstdout:\n{r.stdout}"
    lines = [row for row in csv.reader(io.StringIO(r.stdout)) if row]
    return lines[1:] if lines else []


def load_pyiceberg(name, catalog=False):
    if catalog:
        return CATALOG.load_table(("default", name))
    root = os.path.join(FOLDER, name)
    v = int(open(f"{root}/metadata/version-hint.text").read().strip())
    return StaticTable.from_metadata(f"{root}/metadata/v{v}.metadata.json")


def py_rows(tbl):
    return sorted(tuple(r.values()) for r in tbl.scan().to_arrow().to_pylist())


def snap_props(snap):
    return dict(snap.summary.additional_properties) if snap and snap.summary else {}


def test_empty_only_snapshot(catalog):
    """A table whose only snapshot is an empty commit-empty snapshot is readable by iceblood, PyIceberg, and DuckDB."""
    t = "empty_only"
    run_ice(
        f"""
        CREATE TABLE {t} (id BIGINT, v VARCHAR);
        INSERT INTO {t} WITH ('commit-empty' = true, 'snapshot-property.Bootstrap' = 'init', 'snapshot-property.Attempt' = 1)
        SELECT 1, 'x' WHERE false;
        """,
        catalog=catalog,
    )
    assert run_ice(f"SELECT count(*) FROM {t};", catalog=catalog) == [["0"]]
    snaps = run_ice(
        f"SELECT operation, summary['Bootstrap'], summary['Attempt'], summary['total-records'] FROM {t}.snapshots;",
        catalog=catalog,
    )
    assert snaps == [["append", "init", "1", "0"]], f"unexpected snaps: {snaps}"

    tbl = load_pyiceberg(t, catalog=catalog)
    assert len(tbl.snapshots()) == 1
    snap = tbl.current_snapshot()
    assert snap.summary.operation.value == "append"
    props = snap_props(snap)
    assert props.get("Bootstrap") == "init"
    assert props.get("Attempt") == "1"
    assert snap.manifests(tbl.io) == []
    assert tbl.scan().to_arrow().num_rows == 0

    if not catalog:
        v = int(open(f"{FOLDER}/{t}/metadata/version-hint.text").read().strip())
        meta = f"{FOLDER}/{t}/metadata/v{v}.metadata.json"
        con = duckdb_ext_dir.connect()
        assert con.execute(f"SELECT count(*) FROM iceberg_scan('{meta}')").fetchall() == [(0,)]
        snap_rows = con.execute(f"SELECT snapshot_id FROM iceberg_snapshots('{meta}')").fetchall()
        assert len(snap_rows) == 1


def test_all_dml_and_properties(catalog):
    """Every DML kind (non-empty and empty with commit-empty), case preservation, expressions, variables, PREPARE, RETURNING, EXPLAIN."""
    t = "dml_all"
    run_ice(
        f"""
        CREATE TABLE {t} (id BIGINT, g INT, v VARCHAR) PARTITIONED BY (g);
        INSERT INTO {t} WITH ('snapshot-property.MixedKey' = 'run-1', 'snapshot-property.n' = 42, 'snapshot-property.flag' = true)
        VALUES (1, 1, 'a'), (2, 2, 'b');

        -- Default commit-empty = false: empty writes add no snapshots.
        INSERT INTO {t} WITH ('snapshot-property.dropped' = 'no') SELECT 9, 9, 'z' WHERE false;
        UPDATE {t} WITH ('snapshot-property.dropped' = 'no') SET v = 'x' WHERE id = 999;
        DELETE FROM {t} WITH ('snapshot-property.dropped' = 'no') WHERE id = 999;
        MERGE INTO {t} WITH ('snapshot-property.dropped' = 'no') tgt
        USING (SELECT 999::BIGINT AS id, 1::INT AS g, 'z' AS v) src ON tgt.id = src.id
        WHEN MATCHED THEN UPDATE SET v = src.v;
        SET iceberg_partition_overwrite_mode = 'dynamic';
        INSERT OVERWRITE {t} WITH ('snapshot-property.dropped' = 'no') SELECT 1, 1, 'z' WHERE false;
        """,
        catalog=catalog,
    )
    assert run_ice(f"SELECT count(*) FROM {t}.snapshots;", catalog=catalog) == [["1"]]

    # Non-empty UPDATE, DELETE, MERGE, static/dynamic INSERT OVERWRITE + empty commit-empty for every statement kind.
    run_ice(
        f"""
        SET VARIABLE env = 'prod';
        UPDATE {t} WITH ('snapshot-property.step' = getvariable('env') || '-upd') u SET v = 'a2' WHERE u.id = 1;
        DELETE FROM {t} WITH ('snapshot-property.step' = 'del') d WHERE d.id = 2;
        MERGE INTO {t} WITH ('snapshot-property.step' = 'mrg') tgt
        USING (VALUES (1, 1, 'a3'), (3, 3, 'c')) src(id, g, v) ON tgt.id = src.id
        WHEN MATCHED THEN UPDATE SET v = src.v
        WHEN NOT MATCHED THEN INSERT (id, g, v) VALUES (src.id, src.g, src.v);

        -- Empty commits with commit-empty = true.
        INSERT INTO {t} WITH ('snapshot-property.step' = 'e-ins', 'commit-empty' = true) SELECT 9, 9, 'z' WHERE false RETURNING id;
        UPDATE {t} WITH ('snapshot-property.step' = 'e-upd', 'commit-empty' = true) SET v = 'x' WHERE id = 999;
        DELETE FROM {t} WITH ('snapshot-property.step' = 'e-del', 'commit-empty' = true) WHERE id = 999;
        MERGE INTO {t} WITH ('snapshot-property.step' = 'e-mrg', 'commit-empty' = true) tgt
        USING (SELECT 999::BIGINT AS id, 1::INT AS g, 'z' AS v) src ON tgt.id = src.id
        WHEN MATCHED THEN UPDATE SET v = src.v;

        SET iceberg_partition_overwrite_mode = 'dynamic';
        INSERT OVERWRITE {t} WITH ('snapshot-property.step' = 'dyn-ow') VALUES (3, 3, 'c2');
        INSERT OVERWRITE {t} WITH ('snapshot-property.step' = 'e-dyn-ow', 'commit-empty' = true) SELECT 9, 9, 'z' WHERE false;

        SET iceberg_partition_overwrite_mode = 'static';
        INSERT OVERWRITE {t} WITH ('snapshot-property.step' = 'stat-ow') VALUES (10, 1, 'ten');
        INSERT OVERWRITE {t} WITH ('snapshot-property.step' = 'stat-clear') SELECT 1, 1, 'z' WHERE false;
        INSERT OVERWRITE {t} WITH ('snapshot-property.step' = 'e-stat-ow', 'commit-empty' = true) SELECT 1, 1, 'z' WHERE false;
        DELETE FROM {t} WITH ('snapshot-property.step' = 'e-del-all', 'commit-empty' = true);

        PREPARE p_ins AS INSERT INTO {t} WITH ('snapshot-property.step' = $1, 'commit-empty' = $2) VALUES ($3, $4, $5);
        EXECUTE p_ins('prep-1', false, 20, 2, 'twenty');

        EXPLAIN INSERT INTO {t} WITH ('snapshot-property.step' = 'never', 'commit-empty' = true) SELECT 1, 1, 'z' WHERE false;
        """,
        catalog=catalog,
    )

    got_snaps = run_ice(
        f"SELECT operation, summary['MixedKey'], summary['n'], summary['flag'], summary['step'] FROM {t}.snapshots ORDER BY committed_at;",
        catalog=catalog,
    )
    want_snaps = [
        ["append", "run-1", "42", "true", "NULL"],
        ["overwrite", "NULL", "NULL", "NULL", "prod-upd"],
        ["delete", "NULL", "NULL", "NULL", "del"],
        ["overwrite", "NULL", "NULL", "NULL", "mrg"],
        ["append", "NULL", "NULL", "NULL", "e-ins"],
        ["append", "NULL", "NULL", "NULL", "e-upd"],
        ["append", "NULL", "NULL", "NULL", "e-del"],
        ["append", "NULL", "NULL", "NULL", "e-mrg"],
        ["overwrite", "NULL", "NULL", "NULL", "dyn-ow"],
        ["overwrite", "NULL", "NULL", "NULL", "e-dyn-ow"],
        ["overwrite", "NULL", "NULL", "NULL", "stat-ow"],
        ["overwrite", "NULL", "NULL", "NULL", "stat-clear"],
        ["overwrite", "NULL", "NULL", "NULL", "e-stat-ow"],
        ["append", "NULL", "NULL", "NULL", "e-del-all"],
        ["append", "NULL", "NULL", "NULL", "prep-1"],
    ]
    assert got_snaps == want_snaps, f"got:\n{got_snaps}\nwant:\n{want_snaps}"

    tbl = load_pyiceberg(t, catalog=catalog)
    assert py_rows(tbl) == [(20, 2, "twenty")]
    py_steps = [snap_props(s).get("step") for s in tbl.snapshots()]
    assert py_steps == [None, "prod-upd", "del", "mrg", "e-ins", "e-upd", "e-del", "e-mrg", "dyn-ow", "e-dyn-ow", "stat-ow", "stat-clear", "e-stat-ow", "e-del-all", "prep-1"]
    assert snap_props(tbl.snapshots()[0])["MixedKey"] == "run-1"
    assert snap_props(tbl.snapshots()[0])["n"] == "42"
    assert snap_props(tbl.snapshots()[0])["flag"] == "true"

    if not catalog:
        v = int(open(f"{FOLDER}/{t}/metadata/version-hint.text").read().strip())
        meta = f"{FOLDER}/{t}/metadata/v{v}.metadata.json"
        con = duckdb_ext_dir.connect()
        assert con.execute(f"SELECT id, g, v FROM iceberg_scan('{meta}')").fetchall() == [(20, 2, "twenty")]


def open_pipe(catalog=False):
    cmd = [BIN, "pipe", "--no-init", "--temp", TMP_DIR] + ([] if catalog else ["--folder", FOLDER])
    env = CAT_ENV if catalog else BASE_ENV
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
    atexit.register(proc.kill)

    def read_frame():
        hdr = proc.stdout.read(8)
        assert len(hdr) == 8, f"pipe EOF: {proc.stderr.read().decode(errors='replace')}"
        (n,) = struct.unpack("<Q", hdr)
        return proc.stdout.read(n)

    def send_frame(data):
        proc.stdin.write(struct.pack("<Q", len(data)) + data)
        proc.stdin.flush()

    hello = json.loads(read_frame().decode())
    assert "error" not in hello, f"pipe startup error: {hello}"
    seq = [0]

    def run(sql):
        seq[0] += 1
        send_frame(json.dumps({"id": seq[0], "sql": sql, "stop": 0}).encode())
        send_frame(b"")
        head = json.loads(read_frame().decode())
        assert "error" not in head, f"pipe error on {sql!r}: {head}"
        if "types" in head:
            while True:
                chunk = read_frame()
                if not chunk:
                    break
            tail = json.loads(read_frame().decode())
            assert "error" not in tail, f"pipe tail error on {sql!r}: {tail}"
        return head

    def close():
        proc.stdin.close()
        proc.wait(timeout=10)

    return run, close


def test_branches_with_on_conflict_and_tx_rebase(catalog):
    """Branches, WITH writes, ON CONFLICT, PRIMARY KEY, and rebased transaction commits."""
    t = "advanced"
    run_ice(
        f"""
        CREATE TABLE {t} (id BIGINT PRIMARY KEY, v VARCHAR);
        INSERT INTO {t} WITH ('snapshot-property.tag' = 'init') VALUES (1, 'one');
        INSERT INTO {t} WITH ('snapshot-property.tag' = 'oc-noop', 'commit-empty' = true) VALUES (1, 'dup') ON CONFLICT (id) DO NOTHING;
        INSERT INTO {t} WITH ('snapshot-property.tag' = 'oc-upd') VALUES (1, 'ONE') ON CONFLICT (id) DO UPDATE SET v = excluded.v;
        WITH moved AS (
            INSERT INTO {t} WITH ('snapshot-property.tag' = 'w1') VALUES (2, 'two') RETURNING id
        )
        UPDATE {t} WITH ('snapshot-property.tag' = 'w2') SET v = 'TWO' FROM moved WHERE {t}.id = moved.id;
        """,
        catalog=catalog,
    )
    tags = run_ice(f"SELECT summary['tag'] FROM {t}.snapshots ORDER BY committed_at;", catalog=catalog)
    assert tags == [["init"], ["oc-noop"], ["oc-upd"], ["w1"], ["w2"]], f"tags: {tags}"

    # Branch write.
    run_ice(
        f"""
        CREATE TABLE br (id BIGINT, v VARCHAR);
        INSERT INTO br VALUES (1, 'a');
        ALTER TABLE br CREATE BRANCH dev;
        INSERT INTO br.branch_dev WITH ('snapshot-property.tag' = 'dev-e', 'commit-empty' = true) SELECT 2, 'b' WHERE false;
        """,
        catalog=catalog,
    )
    dev_tag = run_ice(
        "SELECT summary['tag'] FROM br.snapshots WHERE snapshot_id = (SELECT snapshot_id FROM br.refs WHERE name = 'dev');",
        catalog=catalog,
    )
    assert dev_tag == [["dev-e"]]

    # Rebased transaction: two concurrent sessions on the same table via `iceblood pipe`.
    tx = "tx_rebase"
    run_ice(f"CREATE TABLE {tx} (id BIGINT, v BIGINT); INSERT INTO {tx} VALUES (1, 10);", catalog=catalog)
    p1_run, p1_close = open_pipe(catalog=catalog)
    p1_run("BEGIN")
    p1_run(f"INSERT INTO {tx} WITH ('snapshot-property.tx' = 's1') VALUES (2, 20)")
    p1_run(f"UPDATE {tx} WITH ('snapshot-property.tx' = 's2', 'commit-empty' = true) SET v = 99 WHERE id = 999")
    # Session 2 commits concurrently.
    run_ice(f"INSERT INTO {tx} WITH ('snapshot-property.tx' = 'other') VALUES (3, 30);", catalog=catalog)
    p1_run("COMMIT")
    p1_close()

    assert run_ice(f"SELECT id, v FROM {tx} ORDER BY id;", catalog=catalog) == [["1", "10"], ["2", "20"], ["3", "30"]]
    tx_props = run_ice(f"SELECT summary['tx'] FROM {tx}.snapshots ORDER BY committed_at;", catalog=catalog)
    assert tx_props == [["NULL"], ["other"], ["s1"], ["s2"]], f"tx_props: {tx_props}"
    tbl = load_pyiceberg(tx, catalog=catalog)
    assert py_rows(tbl) == [(1, 10), (2, 20), (3, 30)]


def test_maintenance_and_downstream(catalog):
    """table_changes, incremental matviews, search indexes, and expire_snapshots treat empty snapshots as no change."""
    t = "maint"
    run_ice(
        f"""
        CREATE TABLE {t} (id BIGINT, body VARCHAR);
        INSERT INTO {t} WITH ('commit-empty' = true, 'snapshot-property.m' = 'e0') SELECT 1, 'x' WHERE false;
        INSERT INTO {t} VALUES (1, 'hello world'), (2, 'iceberg engine');
        """,
        catalog=catalog,
    )
    s_data = run_ice(f"SELECT snapshot_id FROM {t}.snapshots ORDER BY committed_at DESC LIMIT 1;", catalog=catalog)[0][0]
    run_ice(
        f"""
        UPDATE {t} WITH ('commit-empty' = true, 'snapshot-property.m' = 'e1') SET body = 'none' WHERE id = 99;
        CREATE MATERIALIZED VIEW mv_{t} AS SELECT id, count(*) AS n FROM {t} GROUP BY id;
        INSERT INTO {t} WITH ('commit-empty' = true, 'snapshot-property.m' = 'e2') SELECT 3, 'z' WHERE false;
        """,
        catalog=catalog,
    )
    assert run_ice(f"SELECT count(*) FROM table_changes('{t}', start_snapshot_id => {s_data});", catalog=catalog) == [["0"]]
    ref = run_ice(f"REFRESH MATERIALIZED VIEW mv_{t} INCREMENTAL;", catalog=catalog)
    assert len(ref) == 1 and ref[0][0] == "incremental" and ref[0][2] == "0" and ref[0][3] == "0", f"ref: {ref}"

    run_ice(
        f"""
        CREATE INDEX idx_{t} ON {t} USING text (body);
        DELETE FROM {t} WITH ('commit-empty' = true, 'snapshot-property.m' = 'e3') WHERE id = 999;
        REINDEX TABLE {t};
        CALL system.expire_snapshots(table => '{t}', older_than => TIMESTAMP '2100-01-01 00:00:00', retain_last => 1);
        """,
        catalog=catalog,
    )
    assert run_ice(f"SELECT id, body FROM {t} ORDER BY id;", catalog=catalog) == [["1", "hello world"], ["2", "iceberg engine"]]
    assert run_ice(f"SELECT id FROM {t} WHERE bm25(body, 'iceberg') > 0;", catalog=catalog) == [["2"]]
    snaps = run_ice(f"SELECT operation, summary['m'] FROM {t}.snapshots ORDER BY committed_at;", catalog=catalog)
    if catalog:
        # In a REST catalog, expire_snapshots adds a `replace` snapshot when moving search-index statistics.
        assert snaps == [["append", "e3"], ["replace", "NULL"]], f"unexpected snaps after expire: {snaps}"
    else:
        assert snaps == [["append", "e3"]], f"unexpected snaps after expire: {snaps}"


def test_errors_and_non_iceberg():
    """Refuses invalid option names, duplicates, reserved keys, NULLs, unsupported statements, DuckLake, and external tables."""
    run_ice("CREATE TABLE err_t (id BIGINT, v VARCHAR);", catalog=True)
    bad_cases = [
        ("unknown option", "INSERT INTO err_t WITH ('bogus' = '1') VALUES (1, 'a');", "unknown"),
        ("duplicate option", "INSERT INTO err_t WITH ('commit-empty' = true, 'COMMIT-EMPTY' = false) VALUES (1, 'a');", "more than once"),
        ("empty property name", "INSERT INTO err_t WITH ('snapshot-property.' = '1') VALUES (1, 'a');", "empty"),
        ("reserved exact", "INSERT INTO err_t WITH ('snapshot-property.operation' = 'x') VALUES (1, 'a');", "reserved"),
        ("reserved prefix mixed case", "INSERT INTO err_t WITH ('snapshot-property.Added-Records' = '1') VALUES (1, 'a');", "reserved"),
        ("reserved refresh prefix", "INSERT INTO err_t WITH ('snapshot-property.iceblood.refresh-mode' = 'x') VALUES (1, 'a');", "reserved"),
        ("null property", "INSERT INTO err_t WITH ('snapshot-property.k' = NULL) VALUES (1, 'a');", "NULL"),
        ("null commit-empty", "INSERT INTO err_t WITH ('commit-empty' = NULL) VALUES (1, 'a');", "NULL"),
        ("non-bool commit-empty", "INSERT INTO err_t WITH ('commit-empty' = 'true') VALUES (1, 'a');", "boolean"),
        ("subquery in option", "INSERT INTO err_t WITH ('snapshot-property.k' = (SELECT 'a')) VALUES (1, 'a');", ""),
        ("random in option", "INSERT INTO err_t WITH ('snapshot-property.k' = random()) VALUES (1, 'a');", ""),
        ("explain invalid option", "EXPLAIN INSERT INTO err_t WITH ('snapshot-property.operation' = 'x') VALUES (1, 'a');", "reserved"),
        ("truncate with options", "TRUNCATE err_t WITH ('commit-empty' = true);", ""),
        ("copy with options", "COPY err_t WITH ('commit-empty' = true) FROM 'x.parquet';", ""),
    ]
    for label, sql, needle in bad_cases:
        msg = run_ice(sql, catalog=True, expect_err=True)
        if needle:
            assert needle.lower() in msg.lower(), f"{label}: expected {needle!r} in {msg!r}"

    # External file table refusal.
    ext_pq = os.path.join(W, "ext.parquet")
    run_ice(f"COPY (SELECT 1::BIGINT AS id) TO '{ext_pq}'; CREATE TABLE ext (id BIGINT) WITH (format = 'parquet', location = '{ext_pq}');", catalog=False)
    run_ice("INSERT INTO ext WITH ('snapshot-property.k' = '1') VALUES (2);", catalog=False, expect_err=True)

    # DuckLake SQLite refusal.
    dl_db = os.path.join(W, "dl.ducklake")
    dl_data = os.path.join(W, "dl_data")
    os.makedirs(dl_data, exist_ok=True)
    msg = run_ice(
        f"""
        ATTACH 'ducklake:sqlite:{dl_db}' AS dl (DATA_PATH '{dl_data}');
        CREATE TABLE dl.t (id BIGINT);
        INSERT INTO dl.t WITH ('snapshot-property.k' = '1') VALUES (1);
        """,
        catalog=False,
        expect_err=True,
    )
    assert "write options" in msg.lower() or "ducklake" in msg.lower() or "iceberg" in msg.lower(), f"unexpected ducklake err: {msg!r}"


for use_catalog in (True, False):
    test_empty_only_snapshot(use_catalog)
    test_all_dml_and_properties(use_catalog)
    test_branches_with_on_conflict_and_tx_rebase(use_catalog)
    test_maintenance_and_downstream(use_catalog)

test_errors_and_non_iceberg()
GOOD = True
print("write_options: all checks passed (REST catalog + folder + PyIceberg + DuckDB Iceberg)")
