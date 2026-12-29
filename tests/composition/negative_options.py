#!/usr/bin/env python3
"""Deterministic negative-option and zero-silent-ignore probe suite for Iceblood.

Drives `iceblood pipe --no-init` via `python/src/iceblood` against a temporary
warehouse directory with real fixture files (Parquet, CSV, JSON, NDJSON, text,
Iceberg table) and probes every option-accepting SQL construct with:
  1. Clearly bogus / unknown options
  2. Misspelled real options
  3. Tricky / unimplemented DuckDB options & semantic enforcement checks

Reports every construct that SILENTLY ACCEPTED a bogus, misspelled, invalid, or
unenforced option/clause without honoring it or returning an error.

Usage:
    python3 tests/composition/negative_options.py ICEBLOOD
"""

from __future__ import annotations

import dataclasses
import os
import pathlib
import shutil
import sys
import tempfile
import time
from typing import Callable, List, Optional, Tuple

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "python" / "src"))


@dataclasses.dataclass
class ProbeResult:
    category: str
    name: str
    sql: str
    expectation: str  # "must_error", "must_honor", "must_succeed"
    outcome: str  # "PASS", "SILENT_ACCEPT", "UNHONORED", "UNEXPECTED_ERROR", "CRASH"
    detail: str


class Harness:
    def __init__(self, binary: pathlib.Path, workdir: pathlib.Path):
        self.binary = binary
        self.workdir = workdir
        self.warehouse = workdir / "warehouse"
        self.warehouse.mkdir(parents=True, exist_ok=True)
        self.spill = workdir / "spill"
        self.spill.mkdir(parents=True, exist_ok=True)
        self.files = workdir / "files"
        self.files.mkdir(parents=True, exist_ok=True)

        os.environ["ICEBLOOD_BINARY"] = str(binary)
        import iceblood

        self.iceblood = iceblood
        self.conn = self._open_conn()
        self._prepare_fixtures()

    def _open_conn(self):
        return self.iceblood.connect(
            folder=self.warehouse,
            init=False,
            memory=512 * 1024 * 1024,
            workers=2,
            temp=self.spill,
        )

    def reset_conn(self):
        try:
            self.conn.close()
        except Exception:
            pass
        self.conn = self._open_conn()

    def exec(self, sql: str) -> Tuple[bool, object]:
        """Execute SQL; return (ok, rows_or_error_str)."""
        try:
            res = self.conn.execute(sql)
            rows = res.fetchall() if res.types else []
            return True, rows
        except self.iceblood.Error as e:
            if self.conn.closed:
                self.reset_conn()
                return False, f"CRASH: {e}"
            return False, str(e)
        except Exception as e:
            self.reset_conn()
            return False, f"CRASH: {e}"

    def _prepare_fixtures(self):
        # Create a real Iceberg table with data for COPY TO, iceberg_scan, changes, sampling, etc.
        ok, err = self.exec("CREATE TABLE base_t (id INT, name VARCHAR, val DOUBLE)")
        assert ok, f"fixture base_t failed: {err}"
        ok, err = self.exec(
            "INSERT INTO base_t VALUES (1, 'Alice', 10.5), (2, 'Bob', 20.0), (3, 'charlie', 30.25), (4, 'Dave', 40.0), (5, 'Eve', 50.0)"
        )
        assert ok, f"fixture insert failed: {err}"

        # Create real CSV, JSON, NDJSON, Parquet, and text fixture files
        self.csv_file = self.files / "sample.csv"
        self.csv_file.write_text("id,name,val\n1,Alice,10.5\n2,Bob,20.0\n3,Charlie,30.25\n")

        self.bad_csv_file = self.files / "bad.csv"
        self.bad_csv_file.write_text("id,name\n1,ok\nnot_an_int,bad\n3,ok2\n")

        self.json_file = self.files / "sample.json"
        self.json_file.write_text('[{"id":1,"name":"Alice"},{"id":2,"name":"Bob"}]\n')

        self.ndjson_file = self.files / "sample.ndjson"
        self.ndjson_file.write_text('{"id":1,"name":"Alice","payload":"' + ("x" * 200) + '"}\n{"id":2,"name":"Bob","payload":"short"}\n')

        self.txt_file = self.files / "sample.txt"
        self.txt_file.write_text("hello world\nsecond line\n")

        self.pq_file = self.files / "sample.parquet"
        ok, err = self.exec(f"COPY base_t TO '{self.pq_file}' (FORMAT PARQUET)")
        assert ok, f"fixture parquet failed: {err}"

        # Create a table for COPY FROM tests
        ok, err = self.exec("CREATE TABLE copy_target (id INT, name VARCHAR, val DOUBLE)")
        assert ok, f"fixture copy_target failed: {err}"

    def close(self):
        try:
            self.conn.close()
        except Exception:
            pass


class Suite:
    def __init__(self, harness: Harness):
        self.h = harness
        self.warehouse = harness.warehouse
        self.files = harness.files
        self.csv_file = harness.csv_file
        self.bad_csv_file = harness.bad_csv_file
        self.json_file = harness.json_file
        self.ndjson_file = harness.ndjson_file
        self.txt_file = harness.txt_file
        self.pq_file = harness.pq_file
        self.results: List[ProbeResult] = []
        self._counter = 0

    def tmp_out(self, ext: str) -> str:
        self._counter += 1
        return str(self.h.files / f"out_{self._counter}.{ext}")

    def tmp_dir(self) -> str:
        self._counter += 1
        return str(self.h.files / f"dir_{self._counter}")

    def tmp_tbl(self, prefix: str = "tbl") -> str:
        self._counter += 1
        return f"{prefix}_{self._counter}"

    def expect_error(self, category: str, name: str, sql: str) -> None:
        ok, res = self.h.exec(sql)
        if not ok:
            if isinstance(res, str) and res.startswith("CRASH:"):
                self.results.append(ProbeResult(category, name, sql, "must_error", "CRASH", res))
            else:
                self.results.append(ProbeResult(category, name, sql, "must_error", "PASS", str(res)))
        else:
            self.results.append(
                ProbeResult(category, name, sql, "must_error", "SILENT_ACCEPT", f"accepted without error (rows={res!r})")
            )

    def expect_succeed(self, category: str, name: str, sql: str) -> None:
        ok, res = self.h.exec(sql)
        if ok:
            self.results.append(ProbeResult(category, name, sql, "must_succeed", "PASS", f"rows={res!r}"))
        else:
            outcome = "CRASH" if (isinstance(res, str) and res.startswith("CRASH:")) else "UNEXPECTED_ERROR"
            self.results.append(ProbeResult(category, name, sql, "must_succeed", outcome, str(res)))

    def check_semantic(
        self,
        category: str,
        name: str,
        sql_summary: str,
        fn: Callable[[Harness], Tuple[bool, str]],
    ) -> None:
        try:
            ok, detail = fn(self.h)
            self.results.append(
                ProbeResult(category, name, sql_summary, "must_honor", "PASS" if ok else "UNHONORED", detail)
            )
        except Exception as e:
            self.results.append(ProbeResult(category, name, sql_summary, "must_honor", "CRASH", str(e)))

    # -----------------------------------------------------------------------
    # 1. CREATE TABLE ... WITH (...)
    # -----------------------------------------------------------------------
    def run_create_table_with(self) -> None:
        cat = "CREATE TABLE WITH"
        # Legitimate pass-through Iceberg properties should work
        t = self.tmp_tbl("ct_ok")
        self.expect_succeed(
            cat,
            "legit_iceberg_codec",
            f"CREATE TABLE {t} (a INT) WITH ('write.parquet.compression-codec' = 'zstd')",
        )
        t = self.tmp_tbl("ct_ok_prop")
        self.expect_succeed(
            cat,
            "legit_iceberg_history_prop",
            f"CREATE TABLE {t} (a INT) WITH ('history.expire.min-snapshots-to-keep' = '5')",
        )
        # Invalid codec value on known Iceberg key should error
        t = self.tmp_tbl("ct_badcodec")
        self.expect_error(
            cat,
            "invalid_codec_value",
            f"CREATE TABLE {t} (a INT) WITH ('write.parquet.compression-codec' = 'bogus_codec_xyz')",
        )
        # Bogus / misspelled / DuckDB-style options
        for label, opt in [
            ("bogus_opt_xyz", "bogus_opt_xyz = '1'"),
            ("nonsense_bool", "nonsense = 'true'"),
            ("misspelled_loc", f"loc = '{self.tmp_dir()}'"),
            ("misspelled_fmt", "fmt = 'csv'"),
            ("misspelled_format_version", "format_vers = '2'"),
            ("tricky_format_csv", "format = 'csv'"),
            ("tricky_read_only_mode", "read_only_mode = 'true'"),
            ("tricky_compression_typo", "'write.parquet.compression_codec' = 'zstd'"),
        ]:
            t = self.tmp_tbl("ct")
            self.expect_error(cat, label, f"CREATE TABLE {t} (a INT) WITH ({opt})")

        # Semantic check: does `location = '...'` actually work (or error cleanly)?
        loc = self.tmp_dir()
        t = self.tmp_tbl("ct_loc")

        def check_location(h: Harness) -> Tuple[bool, str]:
            ok, err = h.exec(f"CREATE TABLE {t} (a INT) WITH (location = '{loc}')")
            if not ok:
                return True, f"rejected cleanly: {err}"
            ok2, err2 = h.exec(f"INSERT INTO {t} VALUES (42)")
            if not ok2:
                return False, f"CREATE accepted location but INSERT failed: {err2}"
            exists = pathlib.Path(loc).exists() and any(pathlib.Path(loc).rglob("*"))
            return exists, f"files created under location={loc}: {exists}"

        self.check_semantic(cat, "location_option_honored", f"CREATE TABLE ... WITH (location = '{loc}')", check_location)

        # Semantic check: CREATE TABLE WITH (format = 'csv', location = '<dir_with_csv>')
        # Must either reject `format = 'csv'` OR actually read the CSV rows (and NOT silently
        # create an empty Iceberg table mutating the CSV directory!).
        csv_dir = pathlib.Path(self.tmp_dir())
        csv_dir.mkdir(parents=True, exist_ok=True)
        (csv_dir / "data.csv").write_text("id,name,val\n1,Alice,10.5\n2,Bob,20.0\n")
        t_ext = self.tmp_tbl("ct_ext_csv")

        def check_ext_csv(h: Harness) -> Tuple[bool, str]:
            ok, err = h.exec(
                f"CREATE TABLE {t_ext} (id INT, name VARCHAR, val DOUBLE) WITH (format = 'csv', location = '{csv_dir}')"
            )
            if not ok:
                return True, f"rejected cleanly: {err}"
            ok2, rows = h.exec(f"SELECT count(*) FROM {t_ext}")
            mutated = (csv_dir / "metadata").exists()
            if ok2 and rows == [(2,)] and not mutated:
                return True, f"read 2 CSV rows without mutating {csv_dir}"
            return (
                False,
                f"silently created empty Iceberg table instead of CSV external table (rows={rows}, created_metadata_dir={mutated})",
            )

        self.check_semantic(
            cat,
            "external_csv_format_and_location",
            f"CREATE TABLE ... WITH (format = 'csv', location = '{csv_dir}')",
            check_ext_csv,
        )

        # CREATE INDEX USING lookup WITH (...) — pkg/engine/index_defs.blood:create_lookup ignores make.options!
        idx = self.tmp_tbl("idx_lk")
        self.expect_error(
            "CREATE INDEX WITH",
            "lookup_bogus_opt_xyz",
            f"CREATE INDEX {idx} ON base_t USING lookup (id) WITH (bogus_opt_xyz = '1')",
        )
        idx2 = self.tmp_tbl("idx_txt")
        self.expect_error(
            "CREATE INDEX WITH",
            "text_bogus_opt_xyz",
            f"CREATE INDEX {idx2} ON base_t USING text (name) WITH (bogus_opt_xyz = '1')",
        )

    # -----------------------------------------------------------------------
    # 2. COPY ... TO ... (...) and COPY ... FROM ... (...)
    # -----------------------------------------------------------------------
    def run_copy(self) -> None:
        cat_to = "COPY TO"
        for fmt, ext in [("PARQUET", "parquet"), ("CSV", "csv"), ("JSON", "json")]:
            for label, opt in [
                ("bogus_opt_xyz", "bogus_opt_xyz '1'"),
                ("nonsense_true", "nonsense true"),
                ("misspelled_delimeter", "delimeter ','"),
                ("misspelled_headers", "headers false"),
                ("misspelled_hive_partition", "hive_partition true"),
                ("misspelled_union_name", "union_name true"),
                ("misspelled_loc", "loc '/tmp/x'"),
                ("misspelled_fmt", "fmt 'csv'"),
                ("misspelled_read_only_mode", "read_only_mode true"),
            ]:
                out = self.tmp_out(ext)
                self.expect_error(cat_to, f"{fmt}_{label}", f"COPY base_t TO '{out}' (FORMAT {fmt}, {opt})")

        # Tricky / DuckDB options on COPY TO
        self.expect_error(
            cat_to,
            "PARQUET_auto_detect_false",
            f"COPY base_t TO '{self.tmp_out('parquet')}' (FORMAT PARQUET, auto_detect false)",
        )
        self.expect_error(
            cat_to,
            "CSV_ignore_errors_true",
            f"COPY base_t TO '{self.tmp_out('csv')}' (FORMAT CSV, ignore_errors true)",
        )
        self.expect_error(
            cat_to,
            "CSV_sample_size_neg1",
            f"COPY base_t TO '{self.tmp_out('csv')}' (FORMAT CSV, sample_size -1)",
        )
        self.expect_error(
            cat_to,
            "CSV_skip_1",
            f"COPY base_t TO '{self.tmp_out('csv')}' (FORMAT CSV, skip 1)",
        )
        self.expect_error(
            cat_to,
            "CSV_max_line_size_100",
            f"COPY base_t TO '{self.tmp_out('csv')}' (FORMAT CSV, max_line_size 100)",
        )
        self.expect_error(
            cat_to,
            "PARQUET_location_opt",
            f"COPY base_t TO '{self.tmp_out('parquet')}' (FORMAT PARQUET, location '/tmp/x')",
        )
        # Sneaky: COPY TO CSV STRICT_MODE — pkg/engine/copy_text.blood:48 does `let _ = switched(o)?`!
        self.expect_error(
            cat_to,
            "CSV_strict_mode_ignored_opt",
            f"COPY base_t TO '{self.tmp_out('csv')}' (FORMAT CSV, strict_mode false)",
        )
        # Sneaky: COPY TO PARQUET USE_TMP_FILE false — pkg/engine/copy.blood:224 ignores `false` and always sets p.temporary = true!
        self.expect_error(
            cat_to,
            "PARQUET_use_tmp_file_false_ignored",
            f"COPY base_t TO '{self.tmp_out('parquet')}' (FORMAT PARQUET, use_tmp_file false)",
        )

        # Verify real supported COPY TO options actually work (partition_by, overwrite_or_ignore, per_thread_output)
        pdir = self.tmp_dir()
        self.expect_succeed(
            cat_to,
            "PARQUET_partition_by_valid",
            f"COPY base_t TO '{pdir}' (FORMAT PARQUET, PARTITION_BY (name), OVERWRITE_OR_IGNORE true)",
        )
        tdir = self.tmp_dir()
        self.expect_succeed(
            cat_to,
            "PARQUET_per_thread_output_valid",
            f"COPY base_t TO '{tdir}' (FORMAT PARQUET, PER_THREAD_OUTPUT true, OVERWRITE_OR_IGNORE true)",
        )

        cat_from = "COPY FROM"
        for fmt, src in [("CSV", self.csv_file), ("JSON", self.json_file), ("PARQUET", self.pq_file)]:
            for label, opt in [
                ("bogus_opt_xyz", "bogus_opt_xyz '1'"),
                ("nonsense_true", "nonsense true"),
                ("misspelled_delimeter", "delimeter ','"),
                ("misspelled_headers", "headers false"),
                ("misspelled_hive_partition", "hive_partition true"),
                ("misspelled_union_name", "union_name true"),
                ("misspelled_loc", "loc '/tmp/x'"),
                ("misspelled_fmt", "fmt 'csv'"),
                ("misspelled_read_only_mode", "read_only_mode true"),
                ("tricky_partition_by", "partition_by (id)"),
                ("tricky_overwrite_or_ignore", "overwrite_or_ignore true"),
                ("tricky_per_thread_output", "per_thread_output true"),
                ("tricky_location", "location '/tmp/x'"),
            ]:
                self.expect_error(cat_from, f"{fmt}_{label}", f"COPY copy_target FROM '{src}' (FORMAT {fmt}, {opt})")

        # Sneaky: COPY FROM PARQUET with bogus compression value — pkg/sql/statement.blood:1146 skips it!
        self.expect_error(
            cat_from,
            "PARQUET_bogus_compression_ignored",
            f"COPY copy_target FROM '{self.pq_file}' (FORMAT PARQUET, COMPRESSION 'bogus_codec_xyz')",
        )
        # Tricky COPY FROM CSV options: verify auto_detect, ignore_errors, sample_size, skip, max_line_size
        self.expect_error(
            cat_from,
            "PARQUET_auto_detect_false",
            f"COPY copy_target FROM '{self.pq_file}' (FORMAT PARQUET, auto_detect false)",
        )
        self.expect_error(
            cat_from,
            "PARQUET_skip_1",
            f"COPY copy_target FROM '{self.pq_file}' (FORMAT PARQUET, skip 1)",
        )
        self.expect_error(
            cat_from,
            "PARQUET_max_line_size_100",
            f"COPY copy_target FROM '{self.pq_file}' (FORMAT PARQUET, max_line_size 100)",
        )

    # -----------------------------------------------------------------------
    # 3. Table functions: read_csv, read_parquet, read_json, read_ndjson,
    #    read_text, read_blob, glob, iceberg_scan, changes
    # -----------------------------------------------------------------------
    def run_table_functions(self) -> None:
        bogus_and_misspelled = [
            ("bogus_opt_xyz", "bogus_opt_xyz := '1'"),
            ("nonsense_true", "nonsense := true"),
            ("misspelled_delimeter", "delimeter := ','"),
            ("misspelled_headers", "headers := false"),
            ("misspelled_hive_partition", "hive_partition := true"),
            ("misspelled_union_name", "union_name := true"),
            ("misspelled_loc", "loc := '/tmp/x'"),
            ("misspelled_fmt", "fmt := 'csv'"),
            ("misspelled_read_only_mode", "read_only_mode := true"),
        ]

        # read_csv
        cat = "read_csv"
        for label, opt in bogus_and_misspelled + [
            ("tricky_partition_by", "partition_by := ['id']"),
            ("tricky_overwrite_or_ignore", "overwrite_or_ignore := true"),
            ("tricky_per_thread_output", "per_thread_output := true"),
            ("tricky_format_csv", "format := 'csv'"),
            ("tricky_location", "location := '/tmp/x'"),
        ]:
            self.expect_error(cat, label, f"SELECT * FROM read_csv('{self.csv_file}', {opt})")

        # Semantic checks on real read_csv options: skip=1, max_line_size=5, ignore_errors=true, auto_detect=false, sample_size=-1
        def check_csv_skip(h: Harness) -> Tuple[bool, str]:
            ok, rows = h.exec(f"SELECT count(*) FROM read_csv('{self.csv_file}', skip := 1, header := false)")
            if not ok:
                return False, f"errored: {rows}"
            # sample.csv has 1 header + 3 data rows; skipping 1 line with header=false yields 3 rows
            return rows == [(3,)], f"rows={rows}"

        self.check_semantic(cat, "skip_1_honored", "read_csv(..., skip := 1, header := false)", check_csv_skip)

        def check_csv_max_line_size(h: Harness) -> Tuple[bool, str]:
            # Lines in sample.csv are ~15 bytes; max_line_size := 5 should fail!
            ok, res = h.exec(f"SELECT * FROM read_csv('{self.csv_file}', max_line_size := 5)")
            if not ok:
                return True, f"enforced max_line_size: {res}"
            return False, f"silently ignored max_line_size=5, returned {res}"

        self.check_semantic(cat, "max_line_size_enforced", "read_csv(..., max_line_size := 5)", check_csv_max_line_size)

        def check_csv_buffer_size(h: Harness) -> Tuple[bool, str]:
            # pkg/engine/csv_files.blood:192 parses buffer_size and then ignores it (`if key != "buffer_size"`)
            ok, res = h.exec(f"SELECT count(*) FROM read_csv('{self.csv_file}', buffer_size := 1)")
            if not ok:
                return True, f"enforced/rejected tiny buffer_size=1: {res}"
            return False, f"silently accepted buffer_size=1 without effect (rows={res})"

        self.check_semantic(cat, "buffer_size_tiny_ignored", "read_csv(..., buffer_size := 1)", check_csv_buffer_size)

        def check_csv_ignore_errors(h: Harness) -> Tuple[bool, str]:
            ok, rows = h.exec(
                f"SELECT id, name FROM read_csv('{self.bad_csv_file}', columns := {{'id': 'INT', 'name': 'VARCHAR'}}, header := true, ignore_errors := true)"
            )
            if not ok:
                return False, f"errored: {rows}"
            return len(rows) == 2, f"rows={rows}"

        self.check_semantic(cat, "ignore_errors_honored", "read_csv(bad.csv, ignore_errors := true)", check_csv_ignore_errors)

        def check_csv_auto_detect_false(h: Harness) -> Tuple[bool, str]:
            ok, res = h.exec(f"SELECT * FROM read_csv('{self.csv_file}', auto_detect := false)")
            # Without columns, DuckDB errors when auto_detect=false
            if not ok:
                return True, f"rejected auto_detect=false without columns: {res}"
            return False, f"accepted auto_detect=false without columns: {res}"

        self.check_semantic(cat, "auto_detect_false_without_columns", "read_csv(..., auto_detect := false)", check_csv_auto_detect_false)

        # read_parquet
        cat = "read_parquet"
        for label, opt in bogus_and_misspelled + [
            ("tricky_auto_detect", "auto_detect := false"),
            ("tricky_ignore_errors", "ignore_errors := true"),
            ("tricky_sample_size", "sample_size := -1"),
            ("tricky_skip", "skip := 1"),
            ("tricky_max_line_size", "max_line_size := 100"),
            ("tricky_partition_by", "partition_by := ['id']"),
            ("tricky_overwrite_or_ignore", "overwrite_or_ignore := true"),
            ("tricky_per_thread_output", "per_thread_output := true"),
            ("tricky_format", "format := 'csv'"),
            ("tricky_location", "location := '/tmp/x'"),
            # Sneaky: pkg/engine/files.blood:305 returns immediately without validating value!
            ("sneaky_compression_bogus", "compression := 'bogus_codec_xyz'"),
            ("sneaky_explicit_cardinality_bogus", "explicit_cardinality := 'not_a_number'"),
            ("sneaky_debug_use_openssl_bogus", "debug_use_openssl := 'not_a_bool'"),
        ]:
            self.expect_error(cat, label, f"SELECT * FROM read_parquet('{self.pq_file}', {opt})")

        # read_json & read_ndjson
        for fn, src in [("read_json", self.json_file), ("read_ndjson", self.ndjson_file)]:
            for label, opt in bogus_and_misspelled + [
                ("tricky_skip", "skip := 1"),
                ("tricky_max_line_size", "max_line_size := 100"),
                ("tricky_partition_by", "partition_by := ['id']"),
                ("tricky_overwrite_or_ignore", "overwrite_or_ignore := true"),
                ("tricky_per_thread_output", "per_thread_output := true"),
                ("tricky_location", "location := '/tmp/x'"),
                ("tricky_format_csv", "format := 'csv'"),
            ]:
                self.expect_error(fn, label, f"SELECT * FROM {fn}('{src}', {opt})")

        # Sneaky: read_json / read_ndjson `maximum_object_size` — pkg/engine/json_files.blood:110 discards it!
        def check_json_max_obj(h: Harness) -> Tuple[bool, str]:
            # ndjson_file has a >200-byte JSON object; maximum_object_size := 10 (or -5!) should reject/error!
            ok, res = h.exec(f"SELECT * FROM read_ndjson('{self.ndjson_file}', maximum_object_size := 10)")
            if not ok:
                return True, f"enforced maximum_object_size=10: {res}"
            return False, f"silently ignored maximum_object_size=10 on >200B object, returned {len(res)} rows"

        self.check_semantic(
            "read_ndjson",
            "maximum_object_size_10_enforced",
            "read_ndjson(..., maximum_object_size := 10)",
            check_json_max_obj,
        )
        self.expect_error(
            "read_ndjson",
            "maximum_object_size_negative",
            f"SELECT * FROM read_ndjson('{self.ndjson_file}', maximum_object_size := -5)",
        )

        # read_text & read_blob
        for fn in ["read_text", "read_blob"]:
            for label, opt in [
                ("bogus_opt_xyz", "bogus_opt_xyz := '1'"),
                ("nonsense_true", "nonsense := true"),
                ("misspelled_delimeter", "delimeter := ','"),
                ("tricky_auto_detect", "auto_detect := false"),
                ("tricky_format", "format := 'csv'"),
            ]:
                self.expect_error(fn, label, f"SELECT * FROM {fn}('{self.txt_file}', {opt})")

        # glob
        cat = "glob"
        for label, opt in [
            ("bogus_opt_xyz", "bogus_opt_xyz := '1'"),
            ("nonsense_true", "nonsense := true"),
            ("misspelled_hive_partition", "hive_partition := true"),
            ("tricky_ignore_errors", "ignore_errors := true"),
        ]:
            self.expect_error(cat, label, f"SELECT * FROM glob('{self.files}/*.csv', {opt})")

        # iceberg_scan
        cat = "iceberg_scan"
        tbl_path = self.warehouse / "base_t"
        for label, opt in bogus_and_misspelled + [
            ("tricky_auto_detect", "auto_detect := false"),
            ("tricky_ignore_errors", "ignore_errors := true"),
            ("tricky_sample_size", "sample_size := -1"),
            ("tricky_format", "format := 'csv'"),
            ("tricky_location", "location := '/tmp/x'"),
            ("sneaky_allow_moved_paths_bogus_type", "allow_moved_paths := 'not_a_bool_xyz'"),
            ("sneaky_allow_moved_paths_int", "allow_moved_paths := 12345"),
        ]:
            self.expect_error(cat, label, f"SELECT * FROM iceberg_scan('{tbl_path}', {opt})")

        # changes (changelog / table-valued function or CALL create_changelog_view)
        cat = "changes"
        for label, opt in [
            ("changes_bogus_opt", "bogus_opt_xyz := '1'"),
            ("changes_nonsense", "nonsense := true"),
            ("changes_misspelled_fmt", "fmt := 'csv'"),
        ]:
            self.expect_error(cat, label, f"SELECT * FROM changes('base_t', {opt})")
        self.expect_error(
            cat,
            "create_changelog_view_bogus_arg",
            "CALL system.create_changelog_view(table => 'base_t', bogus_opt_xyz => '1')",
        )
        self.expect_error(
            cat,
            "create_changelog_view_bogus_options_key",
            "CALL system.create_changelog_view(table => 'base_t', changelog_view => 'clv1', options => map('bogus_opt_xyz', '1'))",
        )

    # -----------------------------------------------------------------------
    # 4. ATTACH ... (...)
    # -----------------------------------------------------------------------
    def run_attach(self) -> None:
        cat = "ATTACH"
        # ATTACH ':memory:'
        for label, opt in [
            ("memory_bogus_opt_xyz", "bogus_opt_xyz '1'"),
            ("memory_nonsense", "nonsense true"),
            ("memory_misspelled_read_only_mode", "read_only_mode true"),
            ("memory_misspelled_fmt", "fmt 'csv'"),
            ("memory_misspelled_loc", "loc '/tmp/x'"),
            # Sneaky STORED_HOW in pkg/sql/session.blood:56 silently accepts & discards!
            ("memory_stored_how_compress_bogus", "compress 'bogus_codec_xyz'"),
            ("memory_stored_how_encryption_cipher", "encryption_cipher 'aes256'"),
            ("memory_stored_how_block_size", "block_size 12345"),
            ("memory_stored_how_row_group_size", "row_group_size 999"),
            ("memory_stored_how_storage_version", "storage_version 'v99.99'"),
            ("memory_stored_how_type_bogus", "type 'bogus_db_type'"),
        ]:
            alias = self.tmp_tbl("mem")
            self.expect_error(cat, label, f"ATTACH ':memory:' AS {alias} ({opt})")

        # ATTACH Iceberg REST (dummy URI, should fail on bad settings before network)
        for label, opt in [
            ("iceberg_bogus_opt_xyz", "TYPE iceberg, URI 'http://127.0.0.1:1', bogus_opt_xyz '1'"),
            ("iceberg_nonsense", "TYPE iceberg, URI 'http://127.0.0.1:1', nonsense true"),
            ("iceberg_misspelled_read_only_mode", "TYPE iceberg, URI 'http://127.0.0.1:1', read_only_mode true"),
            ("iceberg_misspelled_loc", "TYPE iceberg, URI 'http://127.0.0.1:1', loc '/tmp/x'"),
            # Sneaky IGNORED list in pkg/engine/attach.blood:390!
            ("iceberg_ignored_remove_files_on_delete_bogus", "TYPE iceberg, URI 'http://127.0.0.1:1', remove_files_on_delete 'bogus_val'"),
            ("iceberg_ignored_max_table_staleness_bogus", "TYPE iceberg, URI 'http://127.0.0.1:1', max_table_staleness 'not_a_duration'"),
            ("iceberg_ignored_use_metadata_location_bogus", "TYPE iceberg, URI 'http://127.0.0.1:1', use_metadata_location 'nonsense'"),
        ]:
            alias = self.tmp_tbl("cat")
            self.expect_error(cat, label, f"ATTACH 'wh' AS {alias} ({opt})")

        # ATTACH local folder
        fdir = self.tmp_dir()
        pathlib.Path(fdir).mkdir(parents=True, exist_ok=True)
        for label, opt in [
            ("folder_bogus_opt_xyz", "bogus_opt_xyz '1'"),
            ("folder_misspelled_read_only_mode", "read_only_mode true"),
        ]:
            alias = self.tmp_tbl("fld")
            self.expect_error(cat, label, f"ATTACH '{fdir}' AS {alias} ({opt})")

    # -----------------------------------------------------------------------
    # 5. CREATE SECRET ... (...)
    # -----------------------------------------------------------------------
    def run_create_secret(self) -> None:
        cat = "CREATE SECRET"
        # Iceberg secret (default or TYPE iceberg) — pkg/engine/attach.blood:170-187!
        for label, opt in [
            ("iceberg_bogus_opt_xyz", "TYPE iceberg, bogus_opt_xyz '1'"),
            ("iceberg_nonsense_true", "TYPE iceberg, nonsense true"),
            ("iceberg_misspelled_token", "TYPE iceberg, tokn 'abc'"),
            ("iceberg_misspelled_client_id", "TYPE iceberg, clinet_id 'abc'"),
            ("iceberg_misspelled_read_only_mode", "TYPE iceberg, read_only_mode true"),
            ("default_type_bogus_opt", "bogus_opt_xyz '1'"),
        ]:
            s = self.tmp_tbl("sec")
            self.expect_error(cat, label, f"CREATE SECRET {s} ({opt})")

        # S3, HTTP, Postgres secrets
        for stype, extra in [
            ("s3", "KEY_ID 'k', SECRET 's'"),
            ("http", "BEARER_TOKEN 't'"),
            ("postgres", "HOST '127.0.0.1', USER 'u'"),
        ]:
            for label, opt in [
                ("bogus_opt_xyz", "bogus_opt_xyz '1'"),
                ("nonsense_true", "nonsense true"),
                ("misspelled_loc", "loc '/tmp/x'"),
            ]:
                s = self.tmp_tbl("sec")
                self.expect_error(cat, f"{stype}_{label}", f"CREATE SECRET {s} (TYPE {stype}, {extra}, {opt})")

    # -----------------------------------------------------------------------
    # 6. SET and PRAGMA
    # -----------------------------------------------------------------------
    def run_set_and_pragma(self) -> None:
        cat = "SET / PRAGMA"
        for label, sql in [
            ("set_bogus_opt_xyz", "SET bogus_opt_xyz = '1'"),
            ("set_nonsense_true", "SET nonsense = true"),
            ("set_misspelled_threads", "SET thread = 2"),
            ("set_misspelled_memory_limit", "SET mem_limit = '1GB'"),
            ("set_misspelled_read_only_mode", "SET read_only_mode = true"),
            ("set_misspelled_timezone", "SET time_zon = 'UTC'"),
            ("pragma_bogus_bare", "PRAGMA bogus_pragma_xyz"),
            ("pragma_bogus_assign", "PRAGMA bogus_pragma_xyz = '1'"),
            ("pragma_bogus_call", "PRAGMA bogus_pragma_xyz('1')"),
            ("pragma_misspelled_threads", "PRAGMA thread = 2"),
            # Sneaky NO_EFFECT options in pkg/engine/kept.blood:35-53 — are values even validated, or silently ignored?!
            ("set_no_effect_force_compression_bogus", "SET force_compression = 'bogus_codec_xyz'"),
            ("set_no_effect_default_block_size_bogus", "SET default_block_size = 'not_a_number'"),
            ("set_no_effect_allow_unsigned_ext_bogus", "SET allow_unsigned_extensions = 'not_a_bool'"),
            ("set_no_effect_explain_output_bogus", "SET explain_output = 'bogus_mode'"),
            ("set_no_effect_checkpoint_threshold_bogus", "SET checkpoint_threshold = 'bogus_size'"),
            ("set_no_effect_async_threads_bogus", "SET async_threads = 'not_an_int'"),
            ("pragma_no_pragma_force_checkpoint", "PRAGMA force_checkpoint"),
        ]:
            self.expect_error(cat, label, sql)

    # -----------------------------------------------------------------------
    # 7. CREATE TABLE constraints & column modifiers
    # -----------------------------------------------------------------------
    def run_constraints(self) -> None:
        cat = "CONSTRAINTS"

        # CHECK constraint enforcement
        t = self.tmp_tbl("chk")

        def check_check_enforced(h: Harness) -> Tuple[bool, str]:
            ok, err = h.exec(f"CREATE TABLE {t} (x INT CHECK (x > 0))")
            if not ok:
                return True, f"rejected at CREATE: {err}"
            ok2, res2 = h.exec(f"INSERT INTO {t} VALUES (-5)")
            if not ok2:
                return True, f"enforced CHECK on INSERT: {res2}"
            return False, "SILENTLY ACCEPTED row violating CHECK (x > 0)!"

        self.check_semantic(cat, "CHECK_enforced", "CREATE TABLE ... (x INT CHECK (x > 0)); INSERT (-5)", check_check_enforced)

        # UNIQUE constraint enforcement
        t = self.tmp_tbl("uniq")

        def check_unique_enforced(h: Harness) -> Tuple[bool, str]:
            ok, err = h.exec(f"CREATE TABLE {t} (x INT UNIQUE)")
            if not ok:
                return True, f"rejected at CREATE: {err}"
            ok1, e1 = h.exec(f"INSERT INTO {t} VALUES (1)")
            if not ok1:
                return False, f"first insert failed: {e1}"
            ok2, res2 = h.exec(f"INSERT INTO {t} VALUES (1)")
            if not ok2:
                return True, f"enforced UNIQUE on duplicate INSERT: {res2}"
            return False, "SILENTLY ACCEPTED duplicate row violating UNIQUE!"

        self.check_semantic(cat, "UNIQUE_enforced", "CREATE TABLE ... (x INT UNIQUE); INSERT (1); INSERT (1)", check_unique_enforced)

        # PRIMARY KEY enforcement (duplicate + NULL)
        t = self.tmp_tbl("pk")

        def check_pk_enforced(h: Harness) -> Tuple[bool, str]:
            ok, err = h.exec(f"CREATE TABLE {t} (id INT PRIMARY KEY, v INT)")
            if not ok:
                return True, f"rejected at CREATE: {err}"
            ok1, e1 = h.exec(f"INSERT INTO {t} VALUES (1, 10)")
            if not ok1:
                return False, f"first insert failed: {e1}"
            ok_dup, res_dup = h.exec(f"INSERT INTO {t} VALUES (1, 20)")
            ok_null, res_null = h.exec(f"INSERT INTO {t} VALUES (NULL, 30)")
            if ok_dup:
                return False, "SILENTLY ACCEPTED duplicate PRIMARY KEY!"
            if ok_null:
                return False, "SILENTLY ACCEPTED NULL PRIMARY KEY!"
            return True, f"enforced PK (dup={res_dup}; null={res_null})"

        self.check_semantic(cat, "PRIMARY_KEY_enforced", "CREATE TABLE ... (id INT PRIMARY KEY)", check_pk_enforced)

        # FOREIGN KEY (should error cleanly, not silently accept!)
        t = self.tmp_tbl("fk")
        self.expect_error(cat, "FOREIGN_KEY_table_level", f"CREATE TABLE {t} (id INT, FOREIGN KEY (id) REFERENCES base_t(id))")
        t = self.tmp_tbl("fk_col")
        self.expect_error(cat, "FOREIGN_KEY_column_level", f"CREATE TABLE {t} (id INT REFERENCES base_t(id))")

        # GENERATED ALWAYS AS
        t = self.tmp_tbl("gen")

        def check_generated(h: Harness) -> Tuple[bool, str]:
            ok, err = h.exec(f"CREATE TABLE {t} (a INT, b INT GENERATED ALWAYS AS (a * 2) VIRTUAL)")
            if not ok:
                return True, f"rejected cleanly: {err}"
            ok1, e1 = h.exec(f"INSERT INTO {t} (a) VALUES (7)")
            if not ok1:
                return False, f"insert failed: {e1}"
            ok2, rows = h.exec(f"SELECT a, b FROM {t}")
            if not ok2:
                return False, f"select failed: {rows}"
            return rows == [(7, 14)], f"rows={rows}"

        self.check_semantic(cat, "GENERATED_ALWAYS_AS_honored", "GENERATED ALWAYS AS (a * 2) VIRTUAL", check_generated)

        # GENERATED ALWAYS AS ... STORED (check if silently treated as virtual or rejected or stored)
        t = self.tmp_tbl("gen_s")

        def check_generated_stored(h: Harness) -> Tuple[bool, str]:
            ok, err = h.exec(f"CREATE TABLE {t} (a INT, b INT GENERATED ALWAYS AS (a * 3) STORED)")
            if not ok:
                return True, f"rejected cleanly: {err}"
            ok1, e1 = h.exec(f"INSERT INTO {t} (a) VALUES (5)")
            if not ok1:
                return False, f"insert failed: {e1}"
            ok2, rows = h.exec(f"SELECT a, b FROM {t}")
            return ok2 and rows == [(5, 15)], f"rows={rows}"

        self.check_semantic(cat, "GENERATED_STORED_honored", "GENERATED ALWAYS AS (a * 3) STORED", check_generated_stored)

        # COLLATE: bogus collation must error; valid COLLATE NOCASE must actually be case-insensitive
        t = self.tmp_tbl("col_bad")
        self.expect_error(cat, "COLLATE_bogus_name", f"CREATE TABLE {t} (s VARCHAR COLLATE bogus_collation_xyz)")

        t = self.tmp_tbl("col_ok")

        def check_collate_nocase(h: Harness) -> Tuple[bool, str]:
            ok, err = h.exec(f"CREATE TABLE {t} (s VARCHAR COLLATE NOCASE)")
            if not ok:
                return True, f"rejected cleanly: {err}"
            ok1, e1 = h.exec(f"INSERT INTO {t} VALUES ('Alice')")
            if not ok1:
                return False, f"insert failed: {e1}"
            ok2, rows = h.exec(f"SELECT count(*) FROM {t} WHERE s = 'alice'")
            return ok2 and rows == [(1,)], f"rows={rows}"

        self.check_semantic(cat, "COLLATE_NOCASE_honored", "CREATE TABLE ... (s VARCHAR COLLATE NOCASE)", check_collate_nocase)

        # DEFERRABLE / NOT DEFERRABLE / INITIALLY DEFERRED on constraints?
        t = self.tmp_tbl("c_def")
        self.expect_error(cat, "CHECK_DEFERRABLE_unsupported", f"CREATE TABLE {t} (x INT CHECK (x > 0) DEFERRABLE INITIALLY DEFERRED)")

    # -----------------------------------------------------------------------
    # 8. INSERT OR IGNORE, INSERT OR REPLACE, ON CONFLICT
    # -----------------------------------------------------------------------
    def run_insert_conflict(self) -> None:
        cat = "INSERT CONFLICT"

        # With PRIMARY KEY: verify INSERT OR IGNORE, INSERT OR REPLACE, ON CONFLICT DO NOTHING / DO UPDATE
        t = self.tmp_tbl("ins_pk")

        def check_conflict_pk(h: Harness) -> Tuple[bool, str]:
            ok, err = h.exec(f"CREATE TABLE {t} (id INT PRIMARY KEY, v VARCHAR)")
            if not ok:
                return False, f"create failed: {err}"
            assert h.exec(f"INSERT INTO {t} VALUES (1, 'a')")[0]
            ok_ig, e_ig = h.exec(f"INSERT OR IGNORE INTO {t} VALUES (1, 'ignored'), (2, 'b')")
            if not ok_ig:
                return False, f"INSERT OR IGNORE failed: {e_ig}"
            ok_rp, e_rp = h.exec(f"INSERT OR REPLACE INTO {t} VALUES (1, 'replaced')")
            if not ok_rp:
                return False, f"INSERT OR REPLACE failed: {e_rp}"
            ok_oc, e_oc = h.exec(
                f"INSERT INTO {t} VALUES (2, 'new_b'), (3, 'c') ON CONFLICT (id) DO UPDATE SET v = EXCLUDED.v"
            )
            if not ok_oc:
                return False, f"ON CONFLICT DO UPDATE failed: {e_oc}"
            ok_dn, e_dn = h.exec(f"INSERT INTO {t} VALUES (3, 'skip') ON CONFLICT DO NOTHING")
            if not ok_dn:
                return False, f"ON CONFLICT DO NOTHING failed: {e_dn}"
            _, rows = h.exec(f"SELECT id, v FROM {t} ORDER BY id")
            expected = [(1, "replaced"), (2, "new_b"), (3, "c")]
            return rows == expected, f"got={rows}, expected={expected}"

        self.check_semantic(cat, "conflict_with_pk_honored", "INSERT OR IGNORE / REPLACE / ON CONFLICT on PK table", check_conflict_pk)

        # Without any PK/UNIQUE: INSERT OR IGNORE / OR REPLACE / ON CONFLICT should error (not silently duplicate!)
        t2 = self.tmp_tbl("ins_nopk")
        assert self.h.exec(f"CREATE TABLE {t2} (id INT, v VARCHAR)")[0]
        assert self.h.exec(f"INSERT INTO {t2} VALUES (1, 'a')")[0]
        self.expect_error(cat, "INSERT_OR_IGNORE_no_pk", f"INSERT OR IGNORE INTO {t2} VALUES (1, 'b')")
        self.expect_error(cat, "INSERT_OR_REPLACE_no_pk", f"INSERT OR REPLACE INTO {t2} VALUES (1, 'b')")
        self.expect_error(cat, "ON_CONFLICT_DO_NOTHING_no_pk", f"INSERT INTO {t2} VALUES (1, 'b') ON CONFLICT DO NOTHING")
        self.expect_error(cat, "ON_CONFLICT_col_no_pk", f"INSERT INTO {t2} VALUES (1, 'b') ON CONFLICT (id) DO NOTHING")
        # Bogus conflict action
        self.expect_error(cat, "INSERT_OR_BOGUS", f"INSERT OR BOGUS INTO {t2} VALUES (1, 'b')")

    # -----------------------------------------------------------------------
    # 9. SELECT ... FOR UPDATE, TABLESAMPLE, USING SAMPLE
    # -----------------------------------------------------------------------
    def run_select_clauses(self) -> None:
        cat = "SELECT CLAUSES"
        # FOR UPDATE / FOR SHARE / SKIP LOCKED / NOWAIT — should error (not silently ignore locking clause!)
        self.expect_error(cat, "SELECT_FOR_UPDATE", "SELECT * FROM base_t FOR UPDATE")
        self.expect_error(cat, "SELECT_FOR_SHARE", "SELECT * FROM base_t FOR SHARE")
        self.expect_error(cat, "SELECT_FOR_UPDATE_NOWAIT", "SELECT * FROM base_t FOR UPDATE NOWAIT")
        self.expect_error(cat, "SELECT_FOR_UPDATE_SKIP_LOCKED", "SELECT * FROM base_t FOR UPDATE SKIP LOCKED")

        # TABLESAMPLE / USING SAMPLE with bogus method / bogus options
        self.expect_error(cat, "TABLESAMPLE_bogus_method", "SELECT * FROM base_t TABLESAMPLE bogus_method_xyz(50 PERCENT)")
        self.expect_error(cat, "USING_SAMPLE_bogus_method", "SELECT * FROM base_t USING SAMPLE bogus_method_xyz(2 ROWS)")
        self.expect_error(cat, "TABLESAMPLE_over_100_pct", "SELECT * FROM base_t TABLESAMPLE 150 PERCENT")
        self.expect_error(cat, "USING_SAMPLE_negative_rows", "SELECT * FROM base_t USING SAMPLE -5 ROWS")

        # Semantic check: TABLESAMPLE SYSTEM(50 PERCENT) REPEATABLE (42) actually samples deterministically
        def check_tablesample_system(h: Harness) -> Tuple[bool, str]:
            ok1, r1 = h.exec("SELECT i FROM (SELECT range AS i FROM range(100)) TABLESAMPLE SYSTEM(50 PERCENT) REPEATABLE (42)")
            ok2, r2 = h.exec("SELECT i FROM (SELECT range AS i FROM range(100)) TABLESAMPLE SYSTEM(50 PERCENT) REPEATABLE (42)")
            if not ok1 or not ok2:
                return False, f"errored: {r1} / {r2}"
            return 0 < len(r1) < 100 and sorted(r1) == sorted(r2), f"len(r1)={len(r1)}, deterministic={sorted(r1) == sorted(r2)}"

        self.check_semantic(
            cat,
            "TABLESAMPLE_SYSTEM_honored",
            "SELECT i FROM (SELECT range AS i FROM range(100)) TABLESAMPLE SYSTEM(50 PERCENT) REPEATABLE (42)",
            check_tablesample_system,
        )

        # Semantic check: USING SAMPLE 2 ROWS actually returns 2 rows (out of 5)
        def check_using_sample(h: Harness) -> Tuple[bool, str]:
            ok, rows = h.exec("SELECT id FROM base_t USING SAMPLE 2 ROWS")
            if not ok:
                return False, f"errored: {rows}"
            return len(rows) == 2, f"returned {len(rows)} rows (expected 2): {rows}"

        self.check_semantic(cat, "USING_SAMPLE_2_ROWS_honored", "SELECT id FROM base_t USING SAMPLE 2 ROWS", check_using_sample)

        # Semantic check: TABLESAMPLE RESERVOIR(2 ROWS) REPEATABLE (42) deterministic
        def check_tablesample_repeatable(h: Harness) -> Tuple[bool, str]:
            ok1, r1 = h.exec("SELECT id FROM base_t TABLESAMPLE RESERVOIR(2 ROWS) REPEATABLE (42)")
            ok2, r2 = h.exec("SELECT id FROM base_t TABLESAMPLE RESERVOIR(2 ROWS) REPEATABLE (42)")
            if not ok1 or not ok2:
                return False, f"errored: {r1} / {r2}"
            return len(r1) == 2 and sorted(r1) == sorted(r2), f"r1={r1}, r2={r2}"

        self.check_semantic(
            cat,
            "TABLESAMPLE_RESERVOIR_REPEATABLE",
            "TABLESAMPLE RESERVOIR(2 ROWS) REPEATABLE (42)",
            check_tablesample_repeatable,
        )

    def run_all(self) -> None:
        self.run_create_table_with()
        self.run_copy()
        self.run_table_functions()
        self.run_attach()
        self.run_create_secret()
        self.run_set_and_pragma()
        self.run_constraints()
        self.run_insert_conflict()
        self.run_select_clauses()


def wait_for_binary(path: pathlib.Path, timeout_s: int = 120) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if path.is_file() and os.access(path, os.X_OK):
            return
        time.sleep(1.0)
    raise SystemExit(f"binary not executable after {timeout_s}s: {path}")


def main() -> int:
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    binary = pathlib.Path(sys.argv[1])
    wait_for_binary(binary)

    workdir = pathlib.Path(tempfile.mkdtemp(prefix="iceblood-neg-opts-"))
    try:
        harness = Harness(binary, workdir)
        try:
            suite = Suite(harness)
            suite.run_all()
        finally:
            harness.close()
    finally:
        shutil.rmtree(workdir, ignore_errors=True)

    passed = [r for r in suite.results if r.outcome == "PASS"]
    silent = [r for r in suite.results if r.outcome == "SILENT_ACCEPT"]
    unhonored = [r for r in suite.results if r.outcome == "UNHONORED"]
    unexp = [r for r in suite.results if r.outcome == "UNEXPECTED_ERROR"]
    crashes = [r for r in suite.results if r.outcome == "CRASH"]

    print(
        f"Ran {len(suite.results)} negative-option / zero-silent-ignore probes against {binary}: "
        f"{len(passed)} PASS, {len(silent)} SILENT_ACCEPT, {len(unhonored)} UNHONORED, "
        f"{len(unexp)} UNEXPECTED_ERROR, {len(crashes)} CRASH"
    )

    if silent:
        print("\n=== SILENT_ACCEPT (accepted bogus/misspelled/ignored option without error) ===")
        for r in silent:
            print(f"  [{r.category}] {r.name}")
            print(f"    SQL:    {r.sql}")
            print(f"    Detail: {r.detail}")

    if unhonored:
        print("\n=== UNHONORED (accepted option/clause but did not honor its semantics) ===")
        for r in unhonored:
            print(f"  [{r.category}] {r.name}")
            print(f"    SQL:    {r.sql}")
            print(f"    Detail: {r.detail}")

    if unexp:
        print("\n=== UNEXPECTED_ERROR (valid baseline case failed) ===")
        for r in unexp:
            print(f"  [{r.category}] {r.name}")
            print(f"    SQL:    {r.sql}")
            print(f"    Detail: {r.detail}")

    if crashes:
        print("\n=== CRASH ===")
        for r in crashes:
            print(f"  [{r.category}] {r.name}")
            print(f"    SQL:    {r.sql}")
            print(f"    Detail: {r.detail}")

    return 1 if (silent or unhonored or unexp or crashes) else 0


if __name__ == "__main__":
    sys.exit(main())
