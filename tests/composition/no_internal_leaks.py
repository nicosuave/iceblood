#!/usr/bin/env python3
"""Probes user-facing surfaces for leaked NUL-prefixed internal synthetic tokens.

Usage: no_internal_leaks.py ICEBLOOD
"""

import collections
import os
import pathlib
import re
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "python" / "src"))
import iceblood  # noqa: E402
from iceblood import errors  # noqa: E402

# Matches raw NUL bytes, JSON-escaped \u0000, or literal \0 followed by known internal synthetic prefixes.
LEAK_RE = re.compile(
    r"\x00|\\u0000|\\0(?:"
    r"function|past|at|external|deletes|made(?:_rows|\d+)?|changed_rows|name|file|"
    r"given|place|accept_keys|with|ready|is_value|on\d+_\d+|which|rows|into|"
    r"csv|start|fault|json|show|out|over|item|variable|#\d+"
    r")(?![a-z_])"
)
TOKEN_RE = re.compile(r"(?:\x00|\\u0000|\\0)[#A-Za-z0-9_.:-]*")


def _find_leaks(value, surface="value"):
    """Collects (surface, token, snippet) for every internal-token leak in `value`. Skips bytes (BLOBs)."""
    found = []
    if isinstance(value, str):
        if m := LEAK_RE.search(value):
            tok = TOKEN_RE.search(value, m.start())
            token = tok.group(0) if tok else m.group(0)
            snippet = value[max(0, m.start() - 30) : m.end() + 50]
            found.append((surface, token, snippet))
    elif isinstance(value, dict):
        for k, v in value.items():
            found.extend(_find_leaks(k, f"{surface}.key"))
            found.extend(_find_leaks(v, f"{surface}[{k!r}]"))
    elif isinstance(value, (list, tuple)):
        for i, item in enumerate(value):
            found.extend(_find_leaks(item, f"{surface}[{i}]"))
    return found


class Harness:
    def __init__(self, binary, folder):
        self.binary = os.path.abspath(binary)
        self.folder = folder
        os.environ["ICEBLOOD_BINARY"] = self.binary
        self.conn = iceblood.connect(folder=self.folder, init=False)
        self.probes = 0
        self.leaks = []
        self.crashes = []

    def close(self):
        if self.conn and not self.conn.closed:
            self.conn.close()

    def _reconnect(self):
        self.close()
        self.conn = iceblood.connect(folder=self.folder, init=False)

    def probe(self, label, sql, expect_ok=False):
        self.probes += 1
        try:
            res = self.conn.execute(sql)
            cols = res.columns
            types = res.types
            rows = res.fetchall() if types else []
        except errors.Error as e:
            msg = str(e)
            if self.conn.closed:
                self.crashes.append((label, sql, msg[:300]))
                self._reconnect()
                return None
            for surface, token, snippet in _find_leaks(msg, "error"):
                self.leaks.append((label, sql, surface, token, snippet))
            if expect_ok:
                raise RuntimeError(f"setup failed [{label}]: {msg}\nSQL: {sql}") from e
            return None

        for ci, col_name in enumerate(cols):
            for surface, token, snippet in _find_leaks(col_name, f"column[{ci}]"):
                self.leaks.append((label, sql, surface, token, snippet))
        for ti, kind in enumerate(types):
            for surface, token, snippet in _find_leaks(kind, f"type[{ti}]"):
                self.leaks.append((label, sql, surface, token, snippet))
        for ri, row in enumerate(rows):
            for ci, cell in enumerate(row):
                cname = cols[ci] if ci < len(cols) else str(ci)
                for surface, token, snippet in _find_leaks(cell, f"row[{ri}].{cname}"):
                    self.leaks.append((label, sql, surface, token, snippet))
        return rows

    def probe_cli(self, label, args, output_file=None):
        self.probes += 1
        res = subprocess.run(
            [self.binary, "--no-init", *args],
            capture_output=True,
            timeout=60,
        )
        for stream_name, raw in (("stdout", res.stdout), ("stderr", res.stderr)):
            text = raw.decode("utf-8", "replace")
            for surface, token, snippet in _find_leaks(text, f"cli:{stream_name}"):
                self.leaks.append((label, " ".join(args), surface, token, snippet))
        if output_file is not None and pathlib.Path(output_file).exists():
            text = pathlib.Path(output_file).read_text(encoding="utf-8", errors="replace")
            for surface, token, snippet in _find_leaks(text, f"file:{pathlib.Path(output_file).name}"):
                self.leaks.append((label, " ".join(args), surface, token, snippet))


def run_suite(binary):
    with tempfile.TemporaryDirectory(prefix="iceblood-no-leaks-") as tmp:
        root = pathlib.Path(tmp)
        (root / "part=1").mkdir()
        (root / "part=2").mkdir()

        csv_f = (root / "part=1" / "a.csv").as_posix()
        csv_b = (root / "part=2" / "b.csv").as_posix()
        bad_csv = (root / "bad.csv").as_posix()
        del_csv = (root / "deleted.csv").as_posix()
        json_f = (root / "a.json").as_posix()
        json_b = (root / "b.json").as_posix()
        nested_json = (root / "nested.json").as_posix()
        pq_f = (root / "part=1" / "a.parquet").as_posix()
        pq_b = (root / "part=2" / "b.parquet").as_posix()
        missing_csv = (root / "does_not_exist.csv").as_posix()
        missing_pq = (root / "does_not_exist.parquet").as_posix()
        missing_json = (root / "does_not_exist.json").as_posix()

        pathlib.Path(csv_f).write_text("id,name,val\n1,alice,10\n2,bob,20\n")
        pathlib.Path(csv_b).write_text("id,extra\n3,foo\n")
        pathlib.Path(bad_csv).write_text("id,name\n1,alice\nnotanint,bob\n")
        pathlib.Path(del_csv).write_text("x,y\n1,2\n")
        pathlib.Path(json_f).write_text('{"id": 1, "name": "alice"}\n{"id": 2, "name": "bob"}\n')
        pathlib.Path(json_b).write_text('{"id": 3, "extra": "z"}\n')
        pathlib.Path(nested_json).write_text('{"id": 1, "arr": [{"k": 10}, {"k": 20}]}\n')

        db_dir = (root / "db").as_posix()
        h = Harness(binary, db_dir)
        try:
            # ---- Setup tables, files, snapshots, views, temp views, attached :memory: DB ----
            h.probe("setup", f"COPY (SELECT 1 AS id, 'alice' AS name, 10 AS val UNION ALL SELECT 2, 'bob', 20) TO '{pq_f}' (FORMAT PARQUET)", expect_ok=True)
            h.probe("setup", f"COPY (SELECT 3 AS id, 'extra_v' AS extra) TO '{pq_b}' (FORMAT PARQUET)", expect_ok=True)
            h.probe("setup", "CREATE TABLE t (id INT PRIMARY KEY, name VARCHAR, val INT)", expect_ok=True)
            h.probe("setup", "INSERT INTO t VALUES (1, 'alice', 10), (2, 'bob', 20)", expect_ok=True)
            h.probe("setup", "INSERT INTO t VALUES (3, 'carol', 30)", expect_ok=True)
            h.probe("setup", "DELETE FROM t WHERE id = 2", expect_ok=True)
            h.probe("setup", "UPDATE t SET val = 99 WHERE id = 1", expect_ok=True)

            snaps = h.probe("setup", "SELECT snapshot_id FROM iceberg_snapshots('t') ORDER BY sequence_number", expect_ok=True)
            snap1 = snaps[0][0]
            snap2 = snaps[-1][0]

            for sql in [
                f"CREATE VIEW v_csv AS SELECT * FROM read_csv('{csv_f}')",
                f"CREATE VIEW v_pq AS SELECT * FROM read_parquet('{pq_f}')",
                f"CREATE VIEW v_json AS SELECT * FROM read_json('{json_f}')",
                "CREATE VIEW v_nested AS SELECT id, name FROM v_csv WHERE id > 0",
                "CREATE VIEW v_nested2 AS SELECT * FROM v_nested JOIN v_pq USING (id)",
                f"CREATE TEMP VIEW tv_csv AS SELECT * FROM read_csv('{csv_f}')",
                "CREATE TEMP TABLE tt AS SELECT 1 AS k, 'x' AS s",
                f"CREATE SECURE VIEW sv_csv AS SELECT * FROM read_csv('{csv_f}')",
                f"CREATE VIEW v_at AS SELECT * FROM t AT (VERSION => {snap1})",
                "CREATE VIEW v_at_nested AS SELECT * FROM v_at",
                f"CREATE VIEW v_at_v2 AS SELECT * FROM t AT (VERSION => {snap2})",
                f"CREATE VIEW v_del AS SELECT * FROM read_csv('{del_csv}')",
                "CREATE TABLE to_drop (x INT)",
                "CREATE VIEW v_broken_tbl AS SELECT * FROM to_drop",
                "CREATE VIEW cyc1 AS SELECT 1 AS a",
                "CREATE VIEW cyc2 AS SELECT * FROM cyc1",
                "CREATE OR REPLACE VIEW cyc1 AS SELECT * FROM cyc2",
                "ATTACH ':memory:' AS memdb",
                "CREATE TABLE memdb.mt (a INT, b VARCHAR)",
                "INSERT INTO memdb.mt VALUES (1, 'm')",
                f"CREATE VIEW memdb.mv AS SELECT * FROM read_csv('{csv_f}')",
                "CREATE TABLE tr_src (id INT, v VARCHAR)",
                "CREATE TABLE tr_dst (id INT, v VARCHAR)",
                "CREATE TRIGGER tr1 AFTER INSERT ON tr_src FOR EACH ROW INSERT INTO tr_dst VALUES (NEW.id, NEW.v)",
            ]:
                h.probe("setup", sql)

            # ---- 1. EXPLAIN / EXPLAIN ANALYZE / DESCRIBE / SUMMARIZE matrix ----
            targets = [
                ("read_csv", f"SELECT * FROM read_csv('{csv_f}')"),
                ("read_csv_typed", f"SELECT * FROM read_csv('{csv_f}', columns={{'id': 'INT', 'name': 'VARCHAR', 'val': 'INT'}})"),
                ("read_csv_fname", f"SELECT * FROM read_csv('{csv_f}', filename=true)"),
                ("read_csv_hive_union", f"SELECT * FROM read_csv('{root.as_posix()}/part=*/*.csv', hive_partitioning=true, union_by_name=true, filename=true)"),
                ("read_csv_rejects", f"SELECT * FROM read_csv('{bad_csv}', columns={{'id': 'INT', 'name': 'VARCHAR'}}, store_rejects=true)"),
                ("read_csv_ignore_err", f"SELECT * FROM read_csv('{bad_csv}', columns={{'id': 'INT', 'name': 'VARCHAR'}}, ignore_errors=true)"),
                ("read_csv_selfjoin", f"SELECT a.id FROM read_csv('{csv_f}') a JOIN read_csv('{csv_f}') b ON a.id = b.id"),
                ("read_parquet", f"SELECT * FROM read_parquet('{pq_f}')"),
                ("read_parquet_hive_union", f"SELECT * FROM read_parquet('{root.as_posix()}/part=*/*.parquet', hive_partitioning=true, union_by_name=true, filename=true, file_row_number=true)"),
                ("read_json", f"SELECT * FROM read_json('{json_f}')"),
                ("read_json_typed", f"SELECT * FROM read_json('{json_f}', columns={{'id': 'INT', 'name': 'VARCHAR'}})"),
                ("read_json_nested", f"SELECT * FROM read_json('{nested_json}', columns={{'id': 'INT', 'arr': 'STRUCT(k INT)[]'}}, filename=true)"),
                ("read_json_union", f"SELECT * FROM read_json('{root.as_posix()}/*.json', union_by_name=true, filename=true)"),
                ("v_csv", "SELECT * FROM v_csv"),
                ("v_pq", "SELECT * FROM v_pq"),
                ("v_json", "SELECT * FROM v_json"),
                ("v_nested", "SELECT * FROM v_nested"),
                ("v_nested2", "SELECT * FROM v_nested2"),
                ("tv_csv", "SELECT * FROM tv_csv"),
                ("sv_csv", "SELECT * FROM sv_csv"),
                ("at_version", f"SELECT * FROM t AT (VERSION => {snap1})"),
                ("v_at", "SELECT * FROM v_at"),
                ("v_at_nested", "SELECT * FROM v_at_nested"),
                ("v_at_join", "SELECT a.id FROM v_at a JOIN v_at_v2 b ON a.id = b.id"),
                ("changes", f"SELECT * FROM changes('t', {snap1}, {snap2})"),
                ("query_table_t", "SELECT * FROM query_table('t')"),
                ("query_table_v_csv", "SELECT * FROM query_table('v_csv')"),
                ("glob", f"SELECT * FROM glob('{root.as_posix()}/part=*/*.csv')"),
                ("duckdb_tables", "SELECT * FROM duckdb_tables()"),
                ("duckdb_views", "SELECT * FROM duckdb_views()"),
                ("duckdb_columns", "SELECT * FROM duckdb_columns()"),
                ("pivot", "PIVOT t ON name USING sum(val) GROUP BY id"),
                ("unpivot", "UNPIVOT t ON id, val"),
                ("unpivot_cols", "UNPIVOT t ON COLUMNS('id|val') INTO NAME k VALUE v"),
                ("columns_missing_group", "SELECT COLUMNS('(.*)') AS '\\9' FROM t"),
                ("columns_group2", "SELECT COLUMNS('(.*)') AS '\\2' FROM t"),
                ("columns_lambda", "SELECT COLUMNS(c -> c LIKE 'v%') FROM t"),
                ("star_replace", "SELECT * REPLACE (val + 1 AS val) EXCLUDE (name) FROM t"),
            ]
            prefixes = [
                ("SELECT", ""),
                ("EXPLAIN", "EXPLAIN "),
                ("EXPLAIN_JSON", "EXPLAIN (FORMAT JSON) "),
                ("EXPLAIN_ANALYZE", "EXPLAIN ANALYZE "),
                ("EXPLAIN_ANALYZE_JSON", "EXPLAIN (ANALYZE, FORMAT JSON) "),
                ("DESCRIBE", "DESCRIBE "),
                ("SUMMARIZE", "SUMMARIZE "),
            ]
            for name, q in targets:
                for p_label, prefix in prefixes:
                    h.probe(f"{p_label}:{name}", f"{prefix}{q}")

            # Persist a view using the unmatched-capture COLUMNS alias to check catalog propagation.
            h.probe("columns_view", "CREATE VIEW v_col_missing_group AS SELECT COLUMNS('(.*)') AS '\\9' FROM t")

            # ---- 2. Catalog & metadata introspection while views / temp views / :memory: DBs exist ----
            for q in [
                "SHOW TABLES",
                "SHOW ALL TABLES",
                "SHOW DATABASES",
                "SELECT * FROM information_schema.tables",
                "SELECT * FROM information_schema.columns",
                "SELECT * FROM information_schema.schemata",
                "SELECT * FROM duckdb_tables()",
                "SELECT * FROM duckdb_views()",
                "SELECT * FROM duckdb_columns()",
                "SELECT * FROM duckdb_databases()",
                "SELECT * FROM duckdb_schemas()",
                "SELECT * FROM duckdb_constraints()",
                "SELECT * FROM duckdb_sequences()",
                "PRAGMA show_tables",
                "PRAGMA show_tables_expanded",
                "PRAGMA table_info('t')",
                "PRAGMA table_info('v_csv')",
                "PRAGMA table_info('v_at')",
                "PRAGMA table_info('v_col_missing_group')",
                "DESCRIBE t",
                "DESCRIBE v_csv",
                "DESCRIBE v_nested",
                "DESCRIBE tv_csv",
                "DESCRIBE v_at",
                "DESCRIBE v_col_missing_group",
                "SUMMARIZE t",
                "SUMMARIZE v_csv",
                "SUMMARIZE v_nested",
            ]:
                h.probe("catalog", q)

            # ---- 3. Deliberate error paths ----
            os.unlink(del_csv)
            h.probe("setup_break", "DROP TABLE to_drop")

            error_probes = [
                # Missing columns
                ("err_missing_col", f"SELECT no_such_col FROM read_csv('{csv_f}')"),
                ("err_missing_col", f"SELECT no_such_col FROM read_parquet('{pq_f}')"),
                ("err_missing_col", f"SELECT no_such_col FROM read_json('{json_f}')"),
                ("err_missing_col", "SELECT no_such_col FROM v_csv"),
                ("err_missing_col", "SELECT no_such_col FROM v_nested"),
                ("err_missing_col", "SELECT no_such_col FROM tv_csv"),
                ("err_missing_col", "SELECT no_such_col FROM v_at"),
                ("err_missing_col", "SELECT no_such_col FROM v_at_nested"),
                ("err_missing_col", f"SELECT no_such_col FROM t AT (VERSION => {snap1})"),
                ("err_missing_col", f"SELECT no_such_col FROM changes('t', {snap1}, {snap2})"),
                ("err_missing_col", "SELECT no_such_col FROM query_table('t')"),
                ("err_missing_col", "SELECT no_such_col FROM query_table('v_csv')"),
                ("err_missing_col", f"SELECT no_such_col FROM glob('{root.as_posix()}/*.csv')"),
                ("err_missing_col", "SELECT no_such_col FROM duckdb_tables()"),
                ("err_missing_col", "SELECT no_such_col FROM duckdb_views()"),
                # Bad types
                ("err_bad_type", f"SELECT * FROM read_csv('{bad_csv}', columns={{'id': 'INT', 'name': 'VARCHAR'}})"),
                ("err_bad_type", f"SELECT id + 'not_a_number' FROM read_csv('{csv_f}')"),
                ("err_bad_type", f"SELECT id + 'not_a_number' FROM read_parquet('{pq_f}')"),
                ("err_bad_type", f"SELECT id + 'not_a_number' FROM read_json('{json_f}')"),
                ("err_bad_type", "ALTER TABLE t ALTER COLUMN name TYPE INT"),
                # Missing files
                ("err_missing_file", f"SELECT * FROM read_csv('{missing_csv}')"),
                ("err_missing_file", f"SELECT * FROM read_parquet('{missing_pq}')"),
                ("err_missing_file", f"SELECT * FROM read_json('{missing_json}')"),
                ("err_missing_file", f"SELECT * FROM read_text('{missing_csv}')"),
                ("err_missing_file", f"SELECT * FROM read_blob('{missing_csv}')"),
                ("err_missing_file", f"EXPLAIN SELECT * FROM read_csv('{missing_csv}')"),
                ("err_missing_file", f"DESCRIBE SELECT * FROM read_csv('{missing_csv}')"),
                # Subqueries in options
                ("err_subquery_opt", f"SELECT * FROM read_csv((SELECT '{csv_f}'))"),
                ("err_subquery_opt", f"SELECT * FROM read_csv('{csv_f}', header=(SELECT true))"),
                ("err_subquery_opt", f"SELECT * FROM read_csv('{csv_f}', delim=(SELECT ','))"),
                ("err_subquery_opt", f"SELECT * FROM read_parquet((SELECT '{pq_f}'))"),
                ("err_subquery_opt", f"SELECT * FROM read_json((SELECT '{json_f}'))"),
                # Bad read_csv / read_parquet / read_json arguments
                ("err_bad_args", "SELECT * FROM read_csv()"),
                ("err_bad_args", "SELECT * FROM read_csv(123)"),
                ("err_bad_args", f"SELECT * FROM read_csv('{csv_f}', bogus_opt=true)"),
                ("err_bad_args", f"SELECT * FROM read_csv('{csv_f}', columns=123)"),
                ("err_bad_args", "SELECT * FROM read_parquet()"),
                ("err_bad_args", "SELECT * FROM read_parquet(123)"),
                ("err_bad_args", f"SELECT * FROM read_parquet('{pq_f}', bogus_opt=true)"),
                ("err_bad_args", "SELECT * FROM read_json()"),
                ("err_bad_args", f"SELECT * FROM read_json('{json_f}', bogus_opt=true)"),
                # Views with broken inner queries
                ("err_broken_view", "SELECT * FROM v_del"),
                ("err_broken_view", "EXPLAIN SELECT * FROM v_del"),
                ("err_broken_view", "EXPLAIN ANALYZE SELECT * FROM v_del"),
                ("err_broken_view", "DESCRIBE v_del"),
                ("err_broken_view", "SUMMARIZE v_del"),
                ("err_broken_view", "SELECT * FROM v_broken_tbl"),
                ("err_broken_view", "EXPLAIN SELECT * FROM v_broken_tbl"),
                ("err_broken_view", "DESCRIBE v_broken_tbl"),
                # Cyclic views
                ("err_cyclic_view", "SELECT * FROM cyc1"),
                ("err_cyclic_view", "EXPLAIN SELECT * FROM cyc1"),
                ("err_cyclic_view", "DESCRIBE cyc1"),
                # LATERAL with file readers
                ("lateral_files", f"SELECT * FROM t, LATERAL (SELECT * FROM read_csv('{csv_f}') WHERE id = t.id)"),
                ("lateral_files", f"SELECT * FROM t, LATERAL read_csv('{csv_f}')"),
                ("lateral_files", f"SELECT * FROM t, LATERAL (SELECT * FROM read_parquet('{pq_f}') WHERE id = t.id)"),
                ("lateral_files", f"SELECT * FROM t, LATERAL read_parquet('{pq_f}')"),
                ("lateral_files", f"SELECT * FROM t, LATERAL (SELECT * FROM read_json('{json_f}') WHERE id = t.id)"),
                ("lateral_files", f"EXPLAIN SELECT * FROM t, LATERAL (SELECT * FROM read_csv('{csv_f}') WHERE id = t.id)"),
                ("lateral_files", f"EXPLAIN ANALYZE SELECT * FROM t, LATERAL (SELECT * FROM read_csv('{csv_f}') WHERE id = t.id)"),
                # AT (VERSION => ...) invalid versions
                ("err_invalid_at", "SELECT * FROM t AT (VERSION => -1)"),
                ("err_invalid_at", "SELECT * FROM t AT (VERSION => 999999999999)"),
                ("err_invalid_at", "SELECT * FROM t AT (VERSION => 'bad_version')"),
                ("err_invalid_at", "SELECT * FROM t AT (VERSION => (SELECT 1))"),
                ("err_invalid_at", "SELECT * FROM v_csv AT (VERSION => 1)"),
                ("err_invalid_at", "SELECT * FROM tt AT (VERSION => 1)"),
                ("err_invalid_at", f"SELECT * FROM read_csv('{csv_f}') AT (VERSION => 1)"),
                ("err_invalid_at", "EXPLAIN SELECT * FROM t AT (VERSION => 999999999999)"),
                # DML / DDL targeting views or table functions
                ("err_dml_view", "INSERT INTO v_csv VALUES (9, 'z', 90)"),
                ("err_dml_view", "UPDATE v_csv SET name = 'z' WHERE id = 1"),
                ("err_dml_view", "DELETE FROM v_csv WHERE id = 1"),
                ("err_dml_view", "INSERT INTO tv_csv VALUES (9, 'z', 90)"),
                ("err_dml_view", "UPDATE tv_csv SET name = 'z'"),
                ("err_dml_view", "DELETE FROM tv_csv"),
                ("err_dml_view", "INSERT INTO v_nested VALUES (9, 'z')"),
                ("err_dml_view", "UPDATE v_nested SET name = 'z'"),
                ("err_dml_view", "DELETE FROM v_nested"),
                ("err_dml_view", "INSERT INTO v_at VALUES (9, 'z', 90)"),
                ("err_dml_view", "UPDATE v_at SET name = 'z'"),
                ("err_dml_view", "DELETE FROM v_at"),
                ("err_dml_view", "TRUNCATE TABLE v_csv"),
                ("err_dml_view", "ALTER TABLE v_csv ADD COLUMN z INT"),
                ("err_dml_fn", f"INSERT INTO read_csv('{csv_f}') VALUES (9, 'z', 90)"),
                ("err_dml_fn", f"UPDATE read_csv('{csv_f}') SET name = 'z'"),
                ("err_dml_fn", f"DELETE FROM read_csv('{csv_f}')"),
                ("err_dml_fn", f"INSERT INTO read_parquet('{pq_f}') VALUES (9, 'z', 90)"),
                ("err_dml_fn", "INSERT INTO duckdb_tables() VALUES (1)"),
                ("err_dml_fn", "DELETE FROM duckdb_tables()"),
                # DML / upsert / writable CTE / trigger EXPLAIN ANALYZE
                ("dml_explain", "EXPLAIN INSERT INTO t VALUES (10, 'x', 100)"),
                ("dml_explain", "EXPLAIN ANALYZE INSERT INTO t VALUES (10, 'x', 100)"),
                ("dml_explain", "EXPLAIN ANALYZE INSERT INTO t VALUES (1, 'a', 1), (20, 'b', 2) ON CONFLICT (id) DO NOTHING"),
                ("dml_explain", "EXPLAIN ANALYZE INSERT INTO t VALUES (1, 'a', 1), (21, 'b', 2) ON CONFLICT (id) DO UPDATE SET val = excluded.val"),
                ("dml_explain", "EXPLAIN ANALYZE MERGE INTO t USING (SELECT 1 AS id, 'a' AS name, 5 AS val) s ON t.id = s.id WHEN MATCHED THEN UPDATE SET val = s.val"),
                ("dml_explain", "EXPLAIN ANALYZE WITH w AS (INSERT INTO t VALUES (30, 'y', 110) RETURNING *) SELECT * FROM w"),
                ("dml_explain", "EXPLAIN ANALYZE INSERT INTO tr_src VALUES (1, 'hello')"),
                ("dml_explain", "CREATE TRIGGER tr_bad AFTER INSERT ON tr_src FOR EACH ROW INSERT INTO tr_dst VALUES (NEW.no_col, 'x')"),
            ]
            for label, sql in error_probes:
                h.probe(label, sql)

            # ---- 4. PRAGMA enable_profiling output ----
            prof_json = (root / "pragma_prof.json").as_posix()
            h.probe("pragma_prof", "PRAGMA enable_profiling = 'json'")
            h.probe("pragma_prof", f"PRAGMA profiling_output = '{prof_json}'")
            h.probe("pragma_prof", f"SELECT * FROM read_csv('{csv_f}')")
            if pathlib.Path(prof_json).exists():
                text = pathlib.Path(prof_json).read_text(encoding="utf-8", errors="replace")
                for surface, token, snippet in _find_leaks(text, "pragma:profiling_output"):
                    h.leaks.append(("pragma_prof:read_csv", f"SELECT * FROM read_csv('{csv_f}')", surface, token, snippet))
            h.probe("pragma_prof", f"SELECT * FROM t AT (VERSION => {snap1})")
            if pathlib.Path(prof_json).exists():
                text = pathlib.Path(prof_json).read_text(encoding="utf-8", errors="replace")
                for surface, token, snippet in _find_leaks(text, "pragma:profiling_output"):
                    h.leaks.append(("pragma_prof:at_version", f"SELECT * FROM t AT (VERSION => {snap1})", surface, token, snippet))
            h.probe("pragma_prof", "PRAGMA disable_profiling")

            # ---- 5. CLI observability flags (--stats, --profile, --profile-output) ----
            h.probe_cli("cli_stats:cte_csv", ["--stats", f"WITH c AS (SELECT * FROM read_csv('{csv_f}')) SELECT a.id FROM c a JOIN c b ON a.id = b.id"])
            h.probe_cli("cli_stats:cte_parquet", ["--stats", f"WITH c AS (SELECT * FROM read_parquet('{pq_f}')) SELECT a.id FROM c a JOIN c b ON a.id = b.id"])
            h.probe_cli("cli_stats:at_version", ["--folder", db_dir, "--stats", f"SELECT a.id FROM t AT (VERSION => {snap1}) a JOIN t AT (VERSION => {snap1}) b ON a.id = b.id"])
            h.probe_cli("cli_profile:read_csv", ["--profile", f"SELECT * FROM read_csv('{csv_f}')"])
            h.probe_cli("cli_profile:read_json", ["--profile", f"SELECT * FROM read_json('{json_f}')"])
            h.probe_cli("cli_profile:at_version", ["--folder", db_dir, "--profile", f"SELECT * FROM t AT (VERSION => {snap1})"])

            for name, args in [
                ("cli_profile_out:read_csv", [f"SELECT * FROM read_csv('{csv_f}')"]),
                ("cli_profile_out:read_json", [f"SELECT * FROM read_json('{json_f}')"]),
                ("cli_profile_out:at_version", ["--folder", db_dir, f"SELECT * FROM t AT (VERSION => {snap1})"]),
            ]:
                out_f = (root / f"{name.replace(':', '_')}.jsonl").as_posix()
                h.probe_cli(name, ["--profile-output", out_f, *args], output_file=out_f)

        finally:
            h.close()

    return h.probes, h.leaks, h.crashes


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    probes, leaks, crashes = run_suite(sys.argv[1])
    if crashes:
        print(f"CRASHES: {len(crashes)}")
        for label, sql, msg in crashes:
            print(f"  FAIL crash [{label}]: {msg}\n    SQL: {sql}")
    if leaks:
        by_token = collections.Counter(token for _, _, _, token, _ in leaks)
        print(f"LEAKS: {len(leaks)} across {probes} probes")
        print("By token:")
        for tok, count in by_token.most_common():
            print(f"  {tok!r}: {count}")
        print("\nDetails:")
        for label, sql, surface, token, snippet in leaks:
            print(f"  FAIL [{label}] {surface} token={token!r}: {snippet!r}")
            print(f"       SQL: {sql}")
    else:
        print(f"OK: {probes} probes, 0 internal token leaks, {len(crashes)} crashes")
    return 1 if (leaks or crashes) else 0


if __name__ == "__main__":
    sys.exit(main())
