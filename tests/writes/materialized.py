"""Randomized and targeted tests for Iceberg materialized views.

    materialized.py ICEBLOOD [SEED [COUNT]]

Runs COUNT (default 3) randomized seeds starting at SEED (default 1) across folder lakes,
rest_catalog.py, and rest_catalog.py with DROP_UNKNOWN=1 (stripping draft `storage-table`),
testing random MV definitions (filters, joins, groupings, windows, nested views, nested MVs)
and random mutations (INSERT, DELETE, UPDATE, MERGE, compaction, rollback, expire, direct
storage writes, metadata-only schema renames, session setting changes, MV renames, branch
writes, and another client's commits). After every step `SELECT * FROM mv` must equal the
live definition, and after every REFRESH `EXPLAIN` must say `storage table`.

Also tests:
- concurrent refreshes (2 refreshers + 1 source writer)
- killed refresh leaving old contents and no orphan files
- HTTP/S3 request counting proving a fresh MV reads zero source manifests or data files
"""
import concurrent.futures
import csv
import io
import json
import os
import random
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

ICE = os.path.abspath(sys.argv[1])
START_SEED = int(sys.argv[2]) if len(sys.argv) > 2 else 1
SEED_COUNT = int(sys.argv[3]) if len(sys.argv) > 3 else 3
HERE = os.path.dirname(os.path.abspath(__file__))
CLEAN_ENV = {k: v for k, v in os.environ.items() if not k.startswith(("AWS_", "ICEBERG_", "ICEBLOOD_"))}


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_port(port):
    for _ in range(100):
        try:
            socket.create_connection(("127.0.0.1", port), 1).close()
            return
        except OSError:
            time.sleep(0.05)
    raise RuntimeError(f"port {port} did not open")


def start_rest(data_dir, bucket, s3_endpoint=None, drop_unknown=False):
    port = free_port()
    env = dict(os.environ)
    if drop_unknown:
        env["DROP_UNKNOWN"] = "1"
    else:
        env.pop("DROP_UNKNOWN", None)
    target = s3_endpoint if s3_endpoint else data_dir
    proc = subprocess.Popen(
        [sys.executable, os.path.join(HERE, "rest_catalog.py"), str(port), target, bucket],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
    )
    wait_port(port)
    return proc, port


class TinyS3:
    """Minimal path-style HTTP S3 server recording every GET/HEAD/PUT/DELETE path."""

    def __init__(self, root):
        self.root = root
        self.lock = threading.Lock()
        self.log = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def _fpath(self):
                p = urlsplit(self.path).path.lstrip("/")
                return p, os.path.join(outer.root, p)

            def _send(self, code, data=b"", headers=()):
                try:
                    self.send_response(code)
                    for k, v in headers:
                        self.send_header(k, v)
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    if data:
                        self.wfile.write(data)
                except (BrokenPipeError, ConnectionResetError):
                    pass

            def do_PUT(self):
                rel, fp = self._fpath()
                n = int(self.headers.get("Content-Length") or 0)
                try:
                    body = self.rfile.read(n) if n else b""
                except (BrokenPipeError, ConnectionResetError):
                    return
                os.makedirs(os.path.dirname(fp), exist_ok=True)
                with open(fp, "wb") as f:
                    f.write(body)
                with outer.lock:
                    outer.log.append(("PUT", rel))
                self._send(200, b"", [("ETag", '"1"')])

            def do_GET(self):
                rel, fp = self._fpath()
                with outer.lock:
                    outer.log.append(("GET", rel))
                if not os.path.isfile(fp):
                    self._send(404)
                    return
                with open(fp, "rb") as f:
                    data = f.read()
                rng = self.headers.get("Range")
                if rng and rng.startswith("bytes="):
                    a, b = rng[6:].split("-", 1)
                    start = int(a) if a else 0
                    end = int(b) if b else len(data) - 1
                    chunk = data[start : end + 1]
                    self._send(206, chunk, [("Content-Range", f"bytes {start}-{min(end, len(data)-1)}/{len(data)}")])
                    return
                self._send(200, data)

            def do_HEAD(self):
                rel, fp = self._fpath()
                with outer.lock:
                    outer.log.append(("HEAD", rel))
                if not os.path.isfile(fp):
                    self._send(404)
                    return
                sz = os.path.getsize(fp)
                try:
                    self.send_response(200)
                    self.send_header("Content-Length", str(sz))
                    self.end_headers()
                except (BrokenPipeError, ConnectionResetError):
                    pass

            def do_DELETE(self):
                rel, fp = self._fpath()
                with outer.lock:
                    outer.log.append(("DELETE", rel))
                if os.path.isfile(fp):
                    os.remove(fp)
                self._send(204)

        class QuietServer(ThreadingHTTPServer):
            def handle_error(self, request, client_address):
                exc = sys.exc_info()[1]
                if isinstance(exc, (BrokenPipeError, ConnectionResetError)):
                    return
                super().handle_error(request, client_address)

        self.server = QuietServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def reset(self):
        with self.lock:
            self.log.clear()

    def snapshot(self):
        with self.lock:
            return list(self.log)

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class Client:
    def __init__(self, args, env):
        self.args = list(args)
        self.env = dict(env)

    def run(self, sql, check=True, timeout=60):
        p = subprocess.run(
            [ICE, "--no-init", "--mode", "csv", *self.args, sql],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=self.env,
            timeout=timeout,
        )
        if check and p.returncode != 0:
            raise AssertionError(f"SQL failed ({p.returncode}): {sql}\n{p.stderr[-800:]}")
        return p.returncode, p.stdout, p.stderr

    def table(self, sql):
        _, out, _ = self.run(sql)
        parsed = list(csv.reader(io.StringIO(out)))
        if not parsed:
            return [], []
        return parsed[0], parsed[1:]

    def rows(self, sql):
        _, body = self.table(sql)
        return body

    def explain(self, sql):
        _, out, _ = self.run(f"EXPLAIN {sql}")
        return out


def sorted_rows(rows):
    return sorted(rows, key=lambda r: tuple(r))


def assert_mv_matches(client, mv_name, live_sql, context="", check_header=True):
    got_hdr, got_rows = client.table(f"SELECT * FROM {mv_name}")
    want_hdr, want_rows = client.table(live_sql)
    if check_header and got_hdr != want_hdr:
        raise AssertionError(
            f"MV column header mismatch ({context}) for {mv_name}:\n  got : {got_hdr}\n  want: {want_hdr}\n  live: {live_sql}"
        )
    if sorted_rows(got_rows) != sorted_rows(want_rows):
        raise AssertionError(
            f"MV mismatch ({context}) for {mv_name}:\n  got : {sorted_rows(got_rows)[:10]}\n  want: {sorted_rows(want_rows)[:10]}\n  live: {live_sql}"
        )
    # Compare typeof() of every column when there is at least one row.
    if got_rows and got_hdr:
        def qcol(c):
            return '"' + c.replace('"', '""') + '"'
        mv_types = client.rows(
            f"SELECT {', '.join(f'typeof({qcol(c)})' for c in got_hdr)} FROM {mv_name} LIMIT 1"
        )
        live_types = client.rows(
            f"SELECT {', '.join(f'typeof({qcol(c)})' for c in want_hdr)} FROM ({live_sql}) AS _q LIMIT 1"
        )
        if mv_types != live_types:
            raise AssertionError(
                f"MV typeof() mismatch ({context}) for {mv_name}:\n  got : {mv_types}\n  want: {live_types}\n  live: {live_sql}"
            )


def assert_explain_storage(client, mv_name, context=""):
    exp = client.explain(f"SELECT * FROM {mv_name}")
    leaf = mv_name.split(".")[-1]
    if f"{leaf}: storage table" not in exp and f"{mv_name}: storage table" not in exp:
        raise AssertionError(f"EXPLAIN did not use storage table ({context}) for {mv_name}:\n{exp}")


def run_seed(seed, mode, rest_port=None):
    rng = random.Random(seed)
    tmp_dir = None
    if mode == "folder":
        tmp_dir = tempfile.mkdtemp(prefix=f"mv_seed_{seed}_")
        client = Client(["--folder", tmp_dir], CLEAN_ENV)
        client2 = Client(["--folder", tmp_dir], CLEAN_ENV)
        ns = ""
    else:
        env = CLEAN_ENV | {"ICEBERG_CATALOG_URI": f"http://127.0.0.1:{rest_port}"}
        client = Client([], env)
        client2 = Client([], env)
        ns = f"s{seed}"
        client.run(f"CREATE SCHEMA {ns}")

    def qn(name):
        return f"{ns}.{name}" if ns else name

    try:
        a = qn("a")
        b = qn("b")
        c_swap = qn("c_swap")
        c_promo = qn("c_promo")
        vp = qn("v_plain")
        mv1 = qn("mv1")
        mv2 = qn("mv2")
        mv_swap = qn("mv_swap")
        mv_promo = qn("mv_promo")
        mv_sess = qn("mv_sess")

        # Seed base tables with random initial data.
        client.run(f"CREATE TABLE {a} (id INT, grp VARCHAR, val INT, ts TIMESTAMPTZ)")
        client.run(f"CREATE TABLE {b} (grp VARCHAR, mult INT)")
        client.run(f"CREATE TABLE {c_swap} (x INT, y INT)")
        client.run(f"CREATE TABLE {c_promo} (id INT, amt DECIMAL(5, 2))")

        a_vals = []
        for i in range(1, rng.randint(6, 12)):
            g = rng.choice(["g1", "g2", "g3", "g4"])
            v = rng.randint(-20, 50)
            hr = rng.randint(0, 23)
            a_vals.append(f"({i}, '{g}', {v}, TIMESTAMPTZ '2026-06-15 {hr:02d}:00:00+00')")
        client.run(f"INSERT INTO {a} VALUES {', '.join(a_vals)}")
        client.run(f"INSERT INTO {b} VALUES ('g1', 2), ('g2', 3), ('g3', 5), ('g4', 1)")
        client.run(f"INSERT INTO {c_swap} VALUES (10, 20), (30, 40)")
        client.run(f"INSERT INTO {c_promo} VALUES (1, 12.34), (2, 56.78)")

        # Plain view over `a`.
        vp_filter = rng.choice(["val >= -100", "val > 0", "id % 2 = 0", "grp IN ('g1', 'g2', 'g3')"])
        vp_sql = f"SELECT id, grp, val FROM {a} WHERE {vp_filter}"
        client.run(f"CREATE VIEW {vp} AS {vp_sql}")

        # Choose random MV1 definition shape: star, filter, join, grouping, window, or over plain view.
        mv1_kind = rng.choice(["star", "filter", "join", "group", "window", "view_group"])
        if mv1_kind == "star":
            mv1_sql = f"SELECT * FROM {a}"
        elif mv1_kind == "filter":
            mv1_sql = f"SELECT id, grp, val FROM {a} WHERE val > {rng.randint(-10, 10)}"
        elif mv1_kind == "join":
            mv1_sql = f"SELECT a.id, a.grp, a.val * b.mult AS scaled FROM {a} a JOIN {b} b ON a.grp = b.grp"
        elif mv1_kind == "group":
            mv1_sql = f"SELECT grp, count(*) AS cnt, sum(val) AS total FROM {a} GROUP BY grp"
        elif mv1_kind == "window":
            mv1_sql = f"SELECT id, grp, val, row_number() OVER (PARTITION BY grp ORDER BY id) AS rn FROM {a}"
        else:
            mv1_sql = f"SELECT v.grp, sum(v.val * b.mult) AS weighted FROM {vp} v JOIN {b} b ON v.grp = b.grp GROUP BY v.grp"

        with_no_data = rng.random() < 0.35
        cols_clause = ""
        if mv1_kind == "group" and rng.random() < 0.4:
            cols_clause = " (g, c, tot)"
        part_clause = " PARTITIONED BY (grp)" if mv1_kind in ("star", "filter", "group", "window") and not cols_clause and rng.random() < 0.4 else ""
        tail = " WITH NO DATA" if with_no_data else ""
        client.run(f"CREATE MATERIALIZED VIEW {mv1}{cols_clause}{part_clause} AS {mv1_sql}{tail}")

        # Nested MV2 over MV1.
        if mv1_kind == "group":
            total_col = "tot" if cols_clause else "total"
            mv2_sql = f"SELECT count(*) AS groups, sum({total_col}) AS grand FROM {mv1}"
        elif mv1_kind == "join":
            mv2_sql = f"SELECT grp, sum(scaled) AS sum_scaled FROM {mv1} GROUP BY grp"
        elif mv1_kind == "window":
            mv2_sql = f"SELECT id, grp, val FROM {mv1} WHERE rn = 1"
        elif mv1_kind == "view_group":
            mv2_sql = f"SELECT sum(weighted) AS total_w FROM {mv1}"
        else:
            mv2_sql = f"SELECT grp, count(*) AS n FROM {mv1} GROUP BY grp"

        mv1_live_hdr = f"SELECT * FROM ({mv1_sql}) AS _v(g, c, tot)" if cols_clause else mv1_sql
        mv2_live = mv2_sql.replace(mv1, f"({mv1_sql}) AS _mv1") if not cols_clause else f"SELECT count(*) AS groups, sum(tot) AS grand FROM ({mv1_sql}) AS _mv1(g, c, tot)"
        client.run(f"CREATE MATERIALIZED VIEW {mv2} AS {mv2_sql}")

        # Initial checks.
        assert_mv_matches(client, mv1, mv1_live_hdr, f"seed {seed} init mv1")
        assert_mv_matches(client, mv2, mv2_live, f"seed {seed} init mv2")
        if with_no_data:
            client.run(f"REFRESH MATERIALIZED VIEW {mv1}")
        assert_explain_storage(client, mv1, f"seed {seed} init mv1")
        assert_explain_storage(client, mv2, f"seed {seed} init mv2")

        # Keep track of active MV1 name (for RENAME tests) and storage table name.
        cur_mv1 = mv1
        cur_mv1_storage = f"{mv1}__storage"
        next_id = 100

        # Create SELECT * MVs for rule 4 schema-swap/rename & type-promotion checks, plus rule 5 settings MV!
        mv_swap_sql = f"SELECT * FROM {c_swap}"
        client.run(f"CREATE MATERIALIZED VIEW {mv_swap} AS {mv_swap_sql}")
        assert_explain_storage(client, mv_swap, f"seed {seed} init mv_swap")

        mv_promo_sql = f"SELECT * FROM {c_promo}"
        client.run(f"CREATE MATERIALIZED VIEW {mv_promo} AS {mv_promo_sql}")
        assert_explain_storage(client, mv_promo, f"seed {seed} init mv_promo")

        mv_sess_sql = f"SELECT id, val / 2 AS half, strftime(ts, '%Y-%m-%d %H') AS hr FROM {a}"
        client.run(f"CREATE MATERIALIZED VIEW {mv_sess} AS {mv_sess_sql}")
        assert_explain_storage(client, mv_sess, f"seed {seed} init mv_sess")

        # Perform randomized mutations covering every freshness rule & mutation kind.
        # Ensure rule 1 (direct storage write), rule 3 (source mutation), rule 4 (schema swap), and rule 5 (session settings)
        # ALL run in EVERY seed so intentional break tests fail reliably on seed 1!
        guaranteed = ["direct_storage_write", "source_dml", "schema_swap", "session_settings"]
        extras = [
            "source_dml",
            "source_merge",
            "type_promote",
            "compaction",
            "rollback",
            "expire",
            "nested_view_change",
            "other_client_commit",
            "branch_write",
            "rename_mv",
            "refresh_both",
        ]
        plan = list(guaranteed) + rng.sample(extras, 5)
        rng.shuffle(plan)

        for step_idx, action in enumerate(plan):
            tag = f"seed {seed} ({mode}) step {step_idx} {action}"
            if action == "direct_storage_write":
                # Rule 1: write directly into storage table of mv_swap (guaranteed 2 INT columns).
                client.run(f"REFRESH MATERIALIZED VIEW {mv_swap}")
                assert_explain_storage(client, mv_swap, f"{tag} before poison")
                # Locate current storage table name (may be __storage or __storage_1 after OR REPLACE).
                st_name = f"{mv_swap}__storage"
                rc_ins, _, _ = client.run(f"INSERT INTO {st_name} VALUES (99999, -99999)", check=False)
                if rc_ins != 0:
                    st_name = f"{mv_swap}__storage_1"
                    client.run(f"INSERT INTO {st_name} VALUES (99999, -99999)")
                assert_mv_matches(client, mv_swap, mv_swap_sql, f"{tag} after poison")
                client.run(f"REFRESH MATERIALIZED VIEW {mv_swap}")
                assert_explain_storage(client, mv_swap, f"{tag} after refresh")
                assert_mv_matches(client, mv_swap, mv_swap_sql, f"{tag} post-refresh")

            elif action == "source_dml":
                op = rng.choice(["insert", "update", "delete"])
                if op == "insert":
                    next_id += 1
                    g = rng.choice(["g1", "g2", "g3", "g4"])
                    v = rng.randint(-15, 60)
                    client.run(f"INSERT INTO {a} VALUES ({next_id}, '{g}', {v}, TIMESTAMPTZ '2026-06-15 12:00:00+00')")
                elif op == "update":
                    g = rng.choice(["g1", "g2", "g3", "g4"])
                    client.run(f"UPDATE {a} SET val = val + 7 WHERE grp = '{g}'")
                else:
                    client.run(f"DELETE FROM {a} WHERE id % 5 = 0")
                assert_mv_matches(client, cur_mv1, mv1_live_hdr, tag)
                assert_mv_matches(client, mv2, mv2_live, tag)
                if rng.random() < 0.7:
                    client.run(f"REFRESH MATERIALIZED VIEW {cur_mv1}")
                    assert_explain_storage(client, cur_mv1, tag)
                    assert_mv_matches(client, cur_mv1, mv1_live_hdr, f"{tag} post-refresh")

            elif action == "source_merge":
                next_id += 1
                client.run(
                    f"MERGE INTO {b} dst USING (VALUES ('g1', 4), ('g5', 7)) src(grp, mult) "
                    f"ON dst.grp = src.grp WHEN MATCHED THEN UPDATE SET mult = src.mult "
                    f"WHEN NOT MATCHED THEN INSERT VALUES (src.grp, src.mult)"
                )
                assert_mv_matches(client, cur_mv1, mv1_live_hdr, tag)
                assert_mv_matches(client, mv2, mv2_live, tag)

            elif action == "schema_swap":
                # Rule 4 + Point 1: metadata-only column swap on SELECT * source (NO new snapshot!).
                # SELECT * FROM mv_swap must match live (swapped headers + values), REFRESH must FAIL
                # without committing, and CREATE OR REPLACE must restore storage reads.
                client.run(f"REFRESH MATERIALIZED VIEW {mv_swap}")
                assert_explain_storage(client, mv_swap, f"{tag} pre-swap")
                client.run(f"ALTER TABLE {c_swap} RENAME COLUMN x TO _tmp_mv_col")
                client.run(f"ALTER TABLE {c_swap} RENAME COLUMN y TO x")
                client.run(f"ALTER TABLE {c_swap} RENAME COLUMN _tmp_mv_col TO y")
                assert_mv_matches(client, mv_swap, mv_swap_sql, f"{tag} after swap")
                rc_ref, _, err_ref = client.run(f"REFRESH MATERIALIZED VIEW {mv_swap}", check=False)
                if rc_ref == 0 or "CREATE OR REPLACE MATERIALIZED VIEW" not in err_ref:
                    raise AssertionError(f"REFRESH should have refused swapped SELECT * columns ({tag}): rc={rc_ref} err={err_ref}")
                # Must still run live and return swapped columns/values after failed refresh!
                assert_mv_matches(client, mv_swap, mv_swap_sql, f"{tag} after refused refresh")
                client.run(f"CREATE OR REPLACE MATERIALIZED VIEW {mv_swap} AS {mv_swap_sql}")
                assert_explain_storage(client, mv_swap, f"{tag} post-replace")
                assert_mv_matches(client, mv_swap, mv_swap_sql, f"{tag} post-replace")

            elif action == "type_promote":
                # Point 1: promote INT -> BIGINT and DECIMAL(5,2) -> DECIMAL(12,2) on SELECT * source.
                client.run(f"ALTER TABLE {c_promo} ALTER COLUMN id TYPE BIGINT")
                client.run(f"ALTER TABLE {c_promo} ALTER COLUMN amt TYPE DECIMAL(12, 2)")
                client.run(f"INSERT INTO {c_promo} VALUES (5000000000, 1234567890.12)")
                assert_mv_matches(client, mv_promo, mv_promo_sql, f"{tag} after promote")
                rc_ref, _, err_ref = client.run(f"REFRESH MATERIALIZED VIEW {mv_promo}", check=False)
                if rc_ref == 0 or "CREATE OR REPLACE MATERIALIZED VIEW" not in err_ref:
                    raise AssertionError(f"REFRESH should have refused promoted types ({tag}): rc={rc_ref} err={err_ref}")
                assert_mv_matches(client, mv_promo, mv_promo_sql, f"{tag} after refused refresh")
                client.run(f"CREATE OR REPLACE MATERIALIZED VIEW {mv_promo} AS {mv_promo_sql}")
                assert_explain_storage(client, mv_promo, f"{tag} post-replace")
                assert_mv_matches(client, mv_promo, mv_promo_sql, f"{tag} post-replace")

            elif action == "session_settings":
                # Rule 5: change TimeZone & integer_division in a single session over fresh mv_sess!
                client.run(f"REFRESH MATERIALIZED VIEW {mv_sess}")
                assert_explain_storage(client, mv_sess, f"{tag} pre-settings")
                combo_mv = client.rows(
                    f"SET TimeZone = 'America/New_York'; SET integer_division = true; SELECT * FROM {mv_sess}"
                )
                combo_live = client.rows(
                    f"SET TimeZone = 'America/New_York'; SET integer_division = true; {mv_sess_sql}"
                )
                if sorted_rows(combo_mv) != sorted_rows(combo_live):
                    raise AssertionError(
                        f"Rule 5 session settings mismatch ({tag}):\n  mv  : {sorted_rows(combo_mv)[:5]}\n  live: {sorted_rows(combo_live)[:5]}"
                    )

            elif action == "compaction":
                client.run(f"REFRESH MATERIALIZED VIEW {cur_mv1}")
                assert_explain_storage(client, cur_mv1, f"{tag} pre-compact")
                client.run(f"CALL rewrite_data_files('{cur_mv1_storage}', options => map('rewrite-all', 'true'))")
                assert_explain_storage(client, cur_mv1, f"{tag} post-compact")
                assert_mv_matches(client, cur_mv1, mv1_live_hdr, tag)

            elif action == "rollback":
                anc = client.rows(
                    f"SELECT parent_id FROM {a}.snapshots WHERE snapshot_id = "
                    f"(SELECT snapshot_id FROM {a}.refs WHERE name = 'main') "
                    f"AND parent_id IN (SELECT snapshot_id FROM {a}.snapshots)"
                )
                if anc and anc[0][0] and anc[0][0] != "NULL":
                    client.run(f"REFRESH MATERIALIZED VIEW {cur_mv1}")
                    assert_explain_storage(client, cur_mv1, f"{tag} pre-rollback")
                    target_snap = anc[0][0]
                    client.run(f"CALL rollback_to_snapshot('{a}', {target_snap})")
                    assert_mv_matches(client, cur_mv1, mv1_live_hdr, tag)
                    assert_mv_matches(client, mv2, mv2_live, tag)

            elif action == "expire":
                client.run(f"CALL expire_snapshots('{a}', older_than => TIMESTAMP '2099-01-01 00:00:00', retain_last => 1)")
                assert_mv_matches(client, cur_mv1, mv1_live_hdr, tag)
                assert_mv_matches(client, mv2, mv2_live, tag)

            elif action == "nested_view_change":
                new_pred = rng.choice(["val >= 0", "val < 30", "id > 2"])
                client.run(f"CREATE OR REPLACE VIEW {vp} AS SELECT id, grp, val FROM {a} WHERE {new_pred}")
                assert_mv_matches(client, cur_mv1, mv1_live_hdr, tag)
                assert_mv_matches(client, mv2, mv2_live, tag)

            elif action == "other_client_commit":
                next_id += 1
                client.run(f"REFRESH MATERIALIZED VIEW {cur_mv1}")
                assert_explain_storage(client, cur_mv1, f"{tag} pre-other")
                client2.run(f"INSERT INTO {a} VALUES ({next_id}, 'g2', 77, TIMESTAMPTZ '2026-06-15 18:00:00+00')")
                assert_mv_matches(client, cur_mv1, mv1_live_hdr, tag)
                assert_mv_matches(client, mv2, mv2_live, tag)

            elif action == "branch_write":
                br_mv = qn("mv_br")
                client.run(f"ALTER TABLE {a} CREATE OR REPLACE BRANCH dev")
                br_sql = f"SELECT id, val FROM {a}.branch_dev"
                client.run(f"CREATE OR REPLACE MATERIALIZED VIEW {br_mv} AS {br_sql}")
                assert_explain_storage(client, br_mv, f"{tag} pre-branch-write")
                next_id += 1
                client.run(f"INSERT INTO {a}.branch_dev VALUES ({next_id}, 'g1', 33, TIMESTAMPTZ '2026-06-15 09:00:00+00')")
                assert_mv_matches(client, br_mv, br_sql, tag)
                client.run(f"REFRESH MATERIALIZED VIEW {br_mv}")
                assert_explain_storage(client, br_mv, f"{tag} post-branch-refresh")
                assert_mv_matches(client, br_mv, br_sql, f"{tag} post-refresh")
                client.run(f"DROP MATERIALIZED VIEW {br_mv}")

            elif action == "rename_mv":
                # Rename mv_swap -> mv_swap_ren and back (keeps storage table and freshness!).
                ren = qn("mv_swap_ren")
                client.run(f"REFRESH MATERIALIZED VIEW {mv_swap}")
                client.run(f"ALTER MATERIALIZED VIEW {mv_swap} RENAME TO mv_swap_ren")
                assert_explain_storage(client, ren, f"{tag} after rename")
                assert_mv_matches(client, ren, mv_swap_sql, f"{tag} after rename")
                client.run(f"ALTER MATERIALIZED VIEW {ren} RENAME TO mv_swap")
                assert_explain_storage(client, mv_swap, f"{tag} after rename back")

            elif action == "refresh_both":
                client.run(f"REFRESH MATERIALIZED VIEW {cur_mv1}")
                assert_explain_storage(client, cur_mv1, f"{tag} mv1")
                client.run(f"REFRESH MATERIALIZED VIEW {mv2}")
                assert_explain_storage(client, mv2, f"{tag} mv2")
                assert_mv_matches(client, cur_mv1, mv1_live_hdr, tag)
                assert_mv_matches(client, mv2, mv2_live, tag)

        # Final refresh + exact check on all MVs.
        client.run(f"REFRESH MATERIALIZED VIEW {cur_mv1}")
        assert_explain_storage(client, cur_mv1, f"seed {seed} final mv1")
        client.run(f"REFRESH MATERIALIZED VIEW {mv2}")
        assert_explain_storage(client, mv2, f"seed {seed} final mv2")
        assert_mv_matches(client, cur_mv1, mv1_live_hdr, f"seed {seed} final mv1")
        assert_mv_matches(client, mv2, mv2_live, f"seed {seed} final mv2")
    finally:
        if tmp_dir:
            shutil.rmtree(tmp_dir, ignore_errors=True)


def test_concurrency(rest_port):
    """Two clients refreshing concurrently while a third continuously writes to the source."""
    for mode in ("folder", "rest"):
        tmp_dir = tempfile.mkdtemp(prefix=f"mv_conc_{mode}_") if mode == "folder" else None
        try:
            if mode == "folder":
                c = Client(["--folder", tmp_dir], CLEAN_ENV)
                t, mv = "src", "mv_c"
            else:
                c = Client([], CLEAN_ENV | {"ICEBERG_CATALOG_URI": f"http://127.0.0.1:{rest_port}"})
                c.run("CREATE SCHEMA conc")
                t, mv = "conc.src", "conc.mv_c"

            c.run(f"CREATE TABLE {t} (id INT, grp VARCHAR, v INT)")
            c.run(f"INSERT INTO {t} SELECT range::INT, 'g' || (range % 4), range::INT FROM range(100)")
            live_sql = f"SELECT grp, count(*) AS cnt, sum(v) AS total FROM {t} GROUP BY grp"
            c.run(f"CREATE MATERIALIZED VIEW {mv} AS {live_sql}")

            stop = threading.Event()
            errors = []
            refresh_ok = [0, 0]

            def writer():
                n = 1000
                while not stop.is_set():
                    try:
                        c.run(f"INSERT INTO {t} VALUES ({n}, 'g{n % 4}', {n})")
                        n += 1
                    except Exception as e:
                        errors.append(f"writer({mode}): {e}")
                        return

            def refresher(idx):
                for _ in range(5):
                    try:
                        rc, _, err = c.run(f"REFRESH MATERIALIZED VIEW {mv} FULL", check=False)
                        if rc == 0:
                            refresh_ok[idx] += 1
                        elif "conflict" not in err.lower() and "changed" not in err.lower():
                            errors.append(f"refresher {idx} ({mode}): {err[-300:]}")
                            return
                    except Exception as e:
                        errors.append(f"refresher {idx} ({mode}): {e}")
                        return

            tw = threading.Thread(target=writer)
            tr1 = threading.Thread(target=refresher, args=(0,))
            tr2 = threading.Thread(target=refresher, args=(1,))
            tw.start()
            tr1.start()
            tr2.start()
            tr1.join()
            tr2.join()
            stop.set()
            tw.join()

            if errors:
                raise AssertionError("\n".join(errors))
            assert sum(refresh_ok) >= 2, f"too few successful concurrent refreshes in {mode}: {refresh_ok}"

            # Once writes stop, MV must match live query (even before final refresh) and after refresh use storage.
            assert_mv_matches(c, mv, live_sql, f"concurrency {mode} pre-final-refresh")
            c.run(f"REFRESH MATERIALIZED VIEW {mv}")
            assert_explain_storage(c, mv, f"concurrency {mode} final")
            assert_mv_matches(c, mv, live_sql, f"concurrency {mode} final")
        finally:
            if tmp_dir:
                shutil.rmtree(tmp_dir, ignore_errors=True)
    print("concurrency ok (folder + rest)", flush=True)


def test_schema_cascade(rest_port):
    """DROP SCHEMA .. CASCADE takes materialized views along, with their storage."""
    for mode in ("folder", "rest"):
        tmp_dir = tempfile.mkdtemp(prefix=f"mv_cascade_{mode}_") if mode == "folder" else None
        try:
            c = Client(["--folder", tmp_dir], CLEAN_ENV) if tmp_dir else Client([], CLEAN_ENV | {"ICEBERG_CATALOG_URI": f"http://127.0.0.1:{rest_port}"})
            c.run("CREATE SCHEMA mv_gone")
            c.run("CREATE TABLE mv_gone.t AS SELECT 1 AS i")
            c.run("CREATE MATERIALIZED VIEW mv_gone.m AS SELECT i FROM mv_gone.t")
            c.run("CREATE VIEW mv_gone.v AS SELECT i FROM mv_gone.m")
            c.run("DROP SCHEMA mv_gone CASCADE")
            # Without CASCADE this fails if a storage table is left.
            c.run("CREATE SCHEMA mv_gone")
            c.run("DROP SCHEMA mv_gone")
        finally:
            if tmp_dir:
                shutil.rmtree(tmp_dir, ignore_errors=True)
    print("DROP SCHEMA CASCADE ok (folder + rest)", flush=True)


def test_killed_refresh():
    """Killing a refresh mid-flight leaves old storage contents intact and no orphan data files."""
    tmp_dir = tempfile.mkdtemp(prefix="mv_kill_")
    try:
        c = Client(["--folder", tmp_dir], CLEAN_ENV)
        c.run("CREATE TABLE big (id BIGINT, g INT)")
        c.run("INSERT INTO big SELECT range, (range % 50000)::INT FROM range(300000)")
        c.run("CREATE MATERIALIZED VIEW mv_k AS SELECT id, g, id * 2 AS v FROM big")
        before_rows = sorted_rows(c.rows("SELECT count(*), sum(id), sum(v) FROM mv_k"))
        c.run("INSERT INTO big SELECT range + 300000, (range % 50000)::INT FROM range(300000)")
        expected_after = sorted_rows(c.rows("SELECT count(*), sum(id), sum(id * 2) FROM big"))

        # Measure a full refresh so we can send signals mid-flight.
        t0 = time.perf_counter()
        c.run("REFRESH MATERIALIZED VIEW mv_k FULL")
        dur = time.perf_counter() - t0
        # Reset back to before_rows snapshot by creating a fresh MV state.
        c.run("DELETE FROM big WHERE id >= 300000")
        c.run("REFRESH MATERIALIZED VIEW mv_k FULL")
        c.run("INSERT INTO big SELECT range + 300000, (range % 50000)::INT FROM range(300000)")

        storage_data = os.path.join(tmp_dir, "mv_k__storage", "data")

        def on_disk():
            return {os.path.join(a, f) for a, _, fs in os.walk(storage_data) for f in fs} if os.path.isdir(storage_data) else set()

        for sig, frac in ((signal.SIGINT, 0.35), (signal.SIGTERM, 0.65), (signal.SIGINT, 0.85)):
            had = on_disk()
            p = subprocess.Popen(
                [ICE, "--no-init", "--mode", "csv", "--folder", tmp_dir, "REFRESH MATERIALIZED VIEW mv_k FULL"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                env=CLEAN_ENV,
            )
            time.sleep(max(0.005, dur * frac))
            p.send_signal(sig)
            p.communicate(timeout=30)

            now_storage = sorted_rows(c.rows("SELECT count(*), sum(id), sum(v) FROM mv_k__storage"))
            if now_storage not in (before_rows, expected_after):
                raise AssertionError(f"killed refresh left corrupt storage state after {sig}: {now_storage}")
            named = {r[0].removeprefix("file://") for r in c.rows("SELECT file_path FROM mv_k__storage.files")}
            orphans = on_disk() - named - had
            if orphans:
                raise AssertionError(f"killed refresh left orphan files: {orphans}")
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
    print("killed refresh ok (no corruption, no orphan files)", flush=True)


def test_request_counting():
    """Verify a fresh MV reads ZERO source manifests, manifest lists, or data files over S3."""
    tmp_dir = tempfile.mkdtemp(prefix="mv_reqs_")
    s3 = TinyS3(tmp_dir)
    rest_proc, rest_port = start_rest(tmp_dir, "lake", s3_endpoint=f"http://127.0.0.1:{s3.port}")
    try:
        env = CLEAN_ENV | {
            "ICEBERG_CATALOG_URI": f"http://127.0.0.1:{rest_port}",
            "AWS_ACCESS_KEY_ID": "test",
            "AWS_SECRET_ACCESS_KEY": "test",
            "AWS_REGION": "us-east-1",
            "AWS_ENDPOINT_URL": f"http://127.0.0.1:{s3.port}",
        }
        c = Client([], env)
        c.run("CREATE TABLE default.src_orders (id INT, grp VARCHAR, amt INT)")
        c.run("INSERT INTO default.src_orders VALUES (1, 'east', 100), (2, 'east', 50), (3, 'west', 200)")
        c.run("CREATE TABLE default.src_dim (grp VARCHAR, rate INT)")
        c.run("INSERT INTO default.src_dim VALUES ('east', 2), ('west', 3)")
        c.run(
            "CREATE MATERIALIZED VIEW default.mv_rev AS "
            "SELECT o.grp, sum(o.amt * d.rate) AS rev FROM default.src_orders o JOIN default.src_dim d ON o.grp = d.grp GROUP BY o.grp"
        )
        assert_explain_storage(c, "default.mv_rev", "request counting")

        # 1. Fresh MV query: ZERO S3 GETs to src_orders or src_dim!
        s3.reset()
        got = sorted_rows(c.rows("SELECT grp, rev FROM default.mv_rev"))
        assert got == [["east", "300"], ["west", "600"]], f"unexpected mv_rev rows: {got}"
        reqs = s3.snapshot()
        source_gets = [p for m, p in reqs if m in ("GET", "HEAD") and ("src_orders" in p or "src_dim" in p)]
        if source_gets:
            raise AssertionError(f"fresh MV read source S3 files (manifests/data): {source_gets}")
        storage_gets = [p for m, p in reqs if m == "GET" and "mv_rev__storage" in p]
        assert storage_gets, f"expected storage table S3 GETs, got {reqs}"

        # 2. Plain query (no MV): zero extra catalog table loads!
        stats_before = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{rest_port}/v1/stats").read())
        assert sorted_rows(c.rows("SELECT count(*) FROM default.src_orders")) == [["3"]]
        stats_after = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{rest_port}/v1/stats").read())
        delta_sent = stats_after["sent"] - stats_before["sent"]
        assert delta_sent == 1, f"plain query sent {delta_sent} table loads instead of 1"
    finally:
        rest_proc.kill()
        rest_proc.wait()
        s3.close()
        shutil.rmtree(tmp_dir, ignore_errors=True)
    print("request counting ok (0 source manifests/data read when fresh, 0 extra requests without MV)", flush=True)


def main():
    t0 = time.monotonic()
    rest_dir = tempfile.mkdtemp(prefix="mv_rest_")
    rest_drop_dir = tempfile.mkdtemp(prefix="mv_rest_drop_")
    rest_proc, rest_port = start_rest(rest_dir, "rest", drop_unknown=False)
    rest_drop_proc, rest_drop_port = start_rest(rest_drop_dir, "rest_drop", drop_unknown=True)
    try:
        modes = ["folder", "rest", "rest_drop"]
        tasks = []
        for s in range(START_SEED, START_SEED + SEED_COUNT):
            m = modes[(s - 1) % 3]
            port = rest_port if m == "rest" else (rest_drop_port if m == "rest_drop" else None)
            tasks.append((s, m, port))

        workers = min(8, max(1, len(tasks)))
        done = 0
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
            futs = {ex.submit(run_seed, s, m, p): (s, m) for s, m, p in tasks}
            for fut in concurrent.futures.as_completed(futs):
                s, m = futs[fut]
                fut.result()
                done += 1
                if done % 25 == 0 or done == len(tasks):
                    print(f"seeds {done}/{len(tasks)} ok ({time.monotonic() - t0:.1f}s)", flush=True)

        test_concurrency(rest_port)
        test_schema_cascade(rest_port)
        test_killed_refresh()
        test_request_counting()
        print(f"ALL OK ({SEED_COUNT} seeds + concurrency + killed refresh + request counting in {time.monotonic() - t0:.1f}s)")
    finally:
        rest_proc.kill()
        rest_proc.wait()
        rest_drop_proc.kill()
        rest_drop_proc.wait()
        shutil.rmtree(rest_dir, ignore_errors=True)
        shutil.rmtree(rest_drop_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
