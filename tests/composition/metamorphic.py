#!/usr/bin/env python3
"""Metamorphic equivalence oracles for Iceblood.

Usage:
    python3 tests/composition/metamorphic.py /path/to/iceblood [--oracle all|literal|view|external] [--verbose]

Implements three metamorphic equivalence oracles plus a global NUL-byte (\x00) leak check:
1. Literal-lifting oracle:
   Compares baseline literal queries against:
     (a) SET VARIABLE v = <lit>; ... getvariable('v')
     (b) scalar subquery (SELECT <lit>) where SQL-valid
     (c) CREATE MACRO m() AS <lit>; ... m()
2. View + catalog-relocation oracle:
   Compares running query Q directly against:
     (a) ATTACH ':memory:' AS lab; USE lab; CREATE VIEW v1 AS Q; SELECT * FROM v1
     (b) CREATE VIEW v2 AS SELECT * FROM v1; SELECT * FROM v2
     (c) ATTACH ':memory:' AS other; USE other; SELECT * FROM lab.v1 and SELECT * FROM lab.v2
     (d) CREATE TEMP VIEW tv AS Q; SELECT * FROM tv (relocated to other only if Q reads no tables)
3. External-table / COPY round-trip oracle:
   - COPY ... TO -> read_<fmt> round-trip equivalence across CSV, TSV, Parquet, JSON
     (unpartitioned and Hive-partitioned dt=2026-01-01/, dt=2026-01-02/).
   - CREATE TABLE ... WITH (format = ..., location = ...) (both without and with explicit
     column definitions), verifying either identical rows to read_<fmt> or an explicit error,
     and verifying the dataset directory snapshot hash is byte-for-byte unchanged before/after
     CREATE and DROP.
4. Global NUL-byte leak check:
   Every query/error stdout, stderr, and decoded JSON result across all oracles is checked
   for raw \x00 bytes or JSON-escaped \\u0000 sequences.
"""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import os
import pathlib
import subprocess
import sys
import tempfile
from typing import Any

SENTINEL_VALUE = "__ICEBLOOD_META_SENTINEL__"
SENTINEL_SQL = f"SELECT '{SENTINEL_VALUE}' AS __meta_sentinel"
SENTINEL_LINE = f'{{"__meta_sentinel":"{SENTINEL_VALUE}"}}'


@dataclasses.dataclass
class RunResult:
    ok: bool
    columns: list[str]
    rows: list[list[Any]]
    error: str
    returncode: int
    stdout_bytes: bytes
    stderr_bytes: bytes
    nul_leak: str | None = None
    failure_kind: str = ""  # "", "sql_error", "crash", "timeout", "protocol_error"


@dataclasses.dataclass
class Finding:
    oracle: str
    case: str
    variant: str
    kind: str  # NUL_LEAK | BASELINE_FAILED | VARIANT_ERROR | EXEC_FAILURE | WRONG_ROWS | DIR_MUTATED | ROUNDTRIP_MISMATCH
    baseline_sql: str
    variant_sql: str
    expected: str
    actual: str


@dataclasses.dataclass
class OracleStats:
    passed: int = 0
    failed: int = 0
    explicit_error_ok: int = 0
    nul_leaks: int = 0


def _contains_nul_in_value(val: Any) -> bool:
    if isinstance(val, str):
        return "\x00" in val
    if isinstance(val, list):
        return any(_contains_nul_in_value(item) for item in val)
    if isinstance(val, dict):
        return any(
            _contains_nul_in_value(k) or _contains_nul_in_value(v)
            for k, v in val.items()
        )
    return False


def _clean_stderr(stderr_bytes: bytes) -> str:
    text = stderr_bytes.decode("utf-8", errors="replace")
    lines = [
        line
        for line in text.splitlines()
        if line.strip() and not line.startswith("time_us=")
    ]
    return "\n".join(lines).strip()


def run_session(
    binary: str,
    setup_stmts: list[str],
    query_sql: str | None,
    timeout: float = 30.0,
) -> RunResult:
    """Run a multi-statement SQL session via `iceblood --no-init --mode jsonlines`."""
    parts: list[str] = []
    for stmt in setup_stmts:
        s = stmt.strip().rstrip(";")
        if s:
            parts.append(s + ";")
    if query_sql is not None:
        parts.append(SENTINEL_SQL + ";")
        parts.append(query_sql.strip().rstrip(";") + ";")
    script = "\n".join(parts) + "\n"

    try:
        proc = subprocess.run(
            [binary, "--no-init", "--mode", "jsonlines"],
            input=script.encode("utf-8"),
            capture_output=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        out_b = exc.stdout if isinstance(exc.stdout, bytes) else b""
        err_b = exc.stderr if isinstance(exc.stderr, bytes) else b""
        nul_leak = None
        if b"\x00" in out_b:
            nul_leak = "raw \\x00 byte in stdout before timeout"
        elif b"\x00" in err_b:
            nul_leak = "raw \\x00 byte in stderr before timeout"
        return RunResult(
            ok=False,
            columns=[],
            rows=[],
            error=f"TIMEOUT after {timeout}s",
            returncode=-1,
            stdout_bytes=out_b,
            stderr_bytes=err_b,
            nul_leak=nul_leak,
            failure_kind="timeout",
        )

    nul_leak: str | None = None
    if b"\x00" in proc.stdout:
        nul_leak = f"raw \\x00 byte in stdout ({proc.stdout.count(b'\\x00')} occurrences)"
    elif b"\x00" in proc.stderr:
        nul_leak = f"raw \\x00 byte in stderr ({proc.stderr.count(b'\\x00')} occurrences)"
    elif b"\\u0000" in proc.stdout:
        nul_leak = "JSON-escaped \\u0000 sequence in stdout"
    elif b"\\u0000" in proc.stderr:
        nul_leak = "JSON-escaped \\u0000 sequence in stderr"

    err_text = _clean_stderr(proc.stderr)
    if proc.returncode != 0:
        is_crash = proc.returncode < 0 or proc.returncode >= 128 or (not err_text)
        return RunResult(
            ok=False,
            columns=[],
            rows=[],
            error=err_text or f"non-zero exit code {proc.returncode}",
            returncode=proc.returncode,
            stdout_bytes=proc.stdout,
            stderr_bytes=proc.stderr,
            nul_leak=nul_leak,
            failure_kind="crash" if is_crash else "sql_error",
        )

    if query_sql is None:
        return RunResult(
            ok=True,
            columns=[],
            rows=[],
            error="",
            returncode=0,
            stdout_bytes=proc.stdout,
            stderr_bytes=proc.stderr,
            nul_leak=nul_leak,
            failure_kind="",
        )

    stdout_text = proc.stdout.decode("utf-8", errors="replace")
    lines = [ln for ln in stdout_text.splitlines() if ln.strip()]
    sentinel_idx = -1
    for i, ln in enumerate(lines):
        if ln == SENTINEL_LINE:
            sentinel_idx = i
    if sentinel_idx == -1:
        return RunResult(
            ok=False,
            columns=[],
            rows=[],
            error=f"sentinel missing from stdout; stderr={err_text!r}",
            returncode=proc.returncode,
            stdout_bytes=proc.stdout,
            stderr_bytes=proc.stderr,
            nul_leak=nul_leak,
            failure_kind="protocol_error",
        )

    columns: list[str] = []
    rows: list[list[Any]] = []
    for ln in lines[sentinel_idx + 1 :]:
        try:
            pairs = json.loads(ln, object_pairs_hook=list)
        except json.JSONDecodeError as exc:
            return RunResult(
                ok=False,
                columns=[],
                rows=[],
                error=f"invalid JSON line {ln!r}: {exc}",
                returncode=proc.returncode,
                stdout_bytes=proc.stdout,
                stderr_bytes=proc.stderr,
                nul_leak=nul_leak,
                failure_kind="protocol_error",
            )
        if not isinstance(pairs, list) or not all(
            isinstance(pair, tuple) and len(pair) == 2 for pair in pairs
        ):
            return RunResult(
                ok=False,
                columns=[],
                rows=[],
                error=f"unexpected JSON row shape {ln!r}",
                returncode=proc.returncode,
                stdout_bytes=proc.stdout,
                stderr_bytes=proc.stderr,
                nul_leak=nul_leak,
                failure_kind="protocol_error",
            )
        if not columns:
            columns = [k for k, _ in pairs]
        vals = [v for _, v in pairs]
        if nul_leak is None:
            for k, v in pairs:
                if _contains_nul_in_value(k) or _contains_nul_in_value(v):
                    nul_leak = f"NUL char in parsed JSON row: {ln[:200]!r}"
                    break
        rows.append(vals)

    return RunResult(
        ok=True,
        columns=columns,
        rows=rows,
        error="",
        returncode=0,
        stdout_bytes=proc.stdout,
        stderr_bytes=proc.stderr,
        nul_leak=nul_leak,
        failure_kind="",
    )


def canon_val(v: Any, numeric_tolerant: bool = False) -> tuple[str, Any]:
    """Canonicalize a JSON value, distinguishing bool from int and None from ''."""
    if v is None:
        return ("null", "")
    if isinstance(v, bool):
        return ("bool", v)
    if isinstance(v, int):
        if numeric_tolerant:
            return ("num", round(float(v), 9))
        return ("int", v)
    if isinstance(v, float):
        if numeric_tolerant:
            return ("num", round(v, 9))
        return ("float", round(v, 12))
    if isinstance(v, str):
        return ("str", v)
    return ("json", json.dumps(v, sort_keys=True))


def canon_rows(
    rows: list[list[Any]],
    *,
    ordered: bool = True,
    numeric_tolerant: bool = False,
) -> list[tuple[tuple[str, Any], ...]]:
    encoded = [
        tuple(canon_val(v, numeric_tolerant=numeric_tolerant) for v in row)
        for row in rows
    ]
    if not ordered:
        encoded.sort()
    return encoded


def format_rows(rows: list[list[Any]], limit: int = 8) -> str:
    shown = rows[:limit]
    suffix = f" ... (+{len(rows) - limit} more)" if len(rows) > limit else ""
    return f"{len(rows)} row(s): {shown!r}{suffix}"


def snapshot_dir_hash(root: pathlib.Path) -> str:
    """Compute a deterministic SHA-256 snapshot hash of directory structure and file bytes."""
    h = hashlib.sha256()
    if not root.exists():
        h.update(b"MISSING")
        return h.hexdigest()
    if root.is_file():
        h.update(b"FILE:")
        h.update(root.name.encode("utf-8"))
        h.update(b":")
        h.update(root.read_bytes())
        return h.hexdigest()
    entries = sorted(root.rglob("*"), key=lambda p: p.relative_to(root).as_posix())
    for entry in entries:
        rel = entry.relative_to(root).as_posix().encode("utf-8")
        if entry.is_dir():
            h.update(b"D:" + rel + b"\n")
        elif entry.is_file():
            data = entry.read_bytes()
            file_hash = hashlib.sha256(data).hexdigest().encode("ascii")
            h.update(
                b"F:"
                + rel
                + b":"
                + str(len(data)).encode("ascii")
                + b":"
                + file_hash
                + b"\n"
            )
        else:
            h.update(b"O:" + rel + b"\n")
    return h.hexdigest()


def format_script(setup_stmts: list[str], query_sql: str | None) -> str:
    parts = [s.strip().rstrip(";") + ";" for s in setup_stmts if s.strip()]
    if query_sql is not None:
        parts.append(query_sql.strip().rstrip(";") + ";")
    return "\n".join(parts)


class DatasetFixture:
    """Deterministic temporary CSV, TSV, Parquet, JSON, and Hive-partitioned datasets."""

    def __init__(self, binary: str, root: pathlib.Path) -> None:
        self.root = root
        self.people_csv = root / "people.csv"
        self.noheader_csv = root / "noheader.csv"
        self.people_tsv = root / "people.tsv"
        self.people_parquet = root / "people.parquet"
        self.people_json = root / "people.json"

        self.shards_dir = root / "shards"
        self.shards_dir.mkdir(parents=True, exist_ok=True)
        self.part1_csv = self.shards_dir / "part_1.csv"
        self.part2_csv = self.shards_dir / "part_2.csv"
        self.part1_parquet = self.shards_dir / "part_1.parquet"
        self.part2_parquet = self.shards_dir / "part_2.parquet"

        # Pre-built unpartitioned & Hive-partitioned datasets (isolated dirs for snapshot hashing)
        self.ext_root = root / "ext_datasets"
        self.ext_unpart_csv_dir = self.ext_root / "unpart_csv"
        self.ext_unpart_tsv_dir = self.ext_root / "unpart_tsv"
        self.ext_unpart_parquet_dir = self.ext_root / "unpart_parquet"
        self.ext_unpart_json_dir = self.ext_root / "unpart_json"
        self.ext_hive_csv_dir = self.ext_root / "hive_csv"
        self.ext_hive_tsv_dir = self.ext_root / "hive_tsv"
        self.ext_hive_parquet_dir = self.ext_root / "hive_parquet"
        self.ext_hive_json_dir = self.ext_root / "hive_json"

        for d in (
            self.ext_unpart_csv_dir,
            self.ext_unpart_tsv_dir,
            self.ext_unpart_parquet_dir,
            self.ext_unpart_json_dir,
            self.ext_hive_csv_dir / "dt=2026-01-01",
            self.ext_hive_csv_dir / "dt=2026-01-02",
            self.ext_hive_tsv_dir / "dt=2026-01-01",
            self.ext_hive_tsv_dir / "dt=2026-01-02",
            self.ext_hive_parquet_dir / "dt=2026-01-01",
            self.ext_hive_parquet_dir / "dt=2026-01-02",
            self.ext_hive_json_dir / "dt=2026-01-01",
            self.ext_hive_json_dir / "dt=2026-01-02",
        ):
            d.mkdir(parents=True, exist_ok=True)

        self._write_files(binary)

    def _write_files(self, binary: str) -> None:
        self.people_csv.write_text(
            "id,name,score,active,dt\n"
            "1,alice,10.5,true,2026-01-01\n"
            "2,bob,20.25,false,2026-01-02\n"
            "3,carol,30.0,true,2026-01-03\n"
            "4,dave,40.75,false,2026-01-04\n"
            "5,eve,50.5,true,2026-01-05\n",
            encoding="utf-8",
        )
        self.noheader_csv.write_text(
            "1;alice\n"
            "2;bob\n"
            "3;carol\n",
            encoding="utf-8",
        )
        self.people_tsv.write_text(
            "id\tname\tscore\tactive\tdt\n"
            "1\talice\t10.5\ttrue\t2026-01-01\n"
            "2\tbob\t20.25\tfalse\t2026-01-02\n"
            "3\tcarol\t30.0\ttrue\t2026-01-03\n"
            "4\tdave\t40.75\tfalse\t2026-01-04\n"
            "5\teve\t50.5\ttrue\t2026-01-05\n",
            encoding="utf-8",
        )
        self.people_json.write_text(
            '{"id":1,"name":"alice","score":10.5,"active":true,"dt":"2026-01-01"}\n'
            '{"id":2,"name":"bob","score":20.25,"active":false,"dt":"2026-01-02"}\n'
            '{"id":3,"name":"carol","score":30.0,"active":true,"dt":"2026-01-03"}\n'
            '{"id":4,"name":"dave","score":40.75,"active":false,"dt":"2026-01-04"}\n'
            '{"id":5,"name":"eve","score":50.5,"active":true,"dt":"2026-01-05"}\n',
            encoding="utf-8",
        )
        self.part1_csv.write_text(
            "id,name\n1,alice\n2,bob\n",
            encoding="utf-8",
        )
        self.part2_csv.write_text(
            "id,name\n3,carol\n4,dave\n",
            encoding="utf-8",
        )

        # Unpartitioned external datasets
        (self.ext_unpart_csv_dir / "data.csv").write_text(
            "id,name,score,active,dt\n"
            "1,alice,10.5,true,2026-01-01\n"
            "2,bob,20.25,false,2026-01-01\n"
            "3,carol,30.0,true,2026-01-02\n"
            "4,dave,40.75,false,2026-01-02\n",
            encoding="utf-8",
        )
        (self.ext_unpart_tsv_dir / "data.tsv").write_text(
            "id\tname\tscore\tactive\tdt\n"
            "1\talice\t10.5\ttrue\t2026-01-01\n"
            "2\tbob\t20.25\tfalse\t2026-01-01\n"
            "3\tcarol\t30.0\ttrue\t2026-01-02\n"
            "4\tdave\t40.75\tfalse\t2026-01-02\n",
            encoding="utf-8",
        )
        (self.ext_unpart_json_dir / "data.json").write_text(
            '{"id":1,"name":"alice","score":10.5,"active":true,"dt":"2026-01-01"}\n'
            '{"id":2,"name":"bob","score":20.25,"active":false,"dt":"2026-01-01"}\n'
            '{"id":3,"name":"carol","score":30.0,"active":true,"dt":"2026-01-02"}\n'
            '{"id":4,"name":"dave","score":40.75,"active":false,"dt":"2026-01-02"}\n',
            encoding="utf-8",
        )

        # Hive-partitioned external datasets (dt=2026-01-01, dt=2026-01-02)
        (self.ext_hive_csv_dir / "dt=2026-01-01" / "part.csv").write_text(
            "id,name,score,active\n1,alice,10.5,true\n2,bob,20.25,false\n",
            encoding="utf-8",
        )
        (self.ext_hive_csv_dir / "dt=2026-01-02" / "part.csv").write_text(
            "id,name,score,active\n3,carol,30.0,true\n4,dave,40.75,false\n",
            encoding="utf-8",
        )
        (self.ext_hive_tsv_dir / "dt=2026-01-01" / "part.tsv").write_text(
            "id\tname\tscore\tactive\n1\talice\t10.5\ttrue\n2\tbob\t20.25\tfalse\n",
            encoding="utf-8",
        )
        (self.ext_hive_tsv_dir / "dt=2026-01-02" / "part.tsv").write_text(
            "id\tname\tscore\tactive\n3\tcarol\t30.0\ttrue\n4\tdave\t40.75\tfalse\n",
            encoding="utf-8",
        )
        (self.ext_hive_json_dir / "dt=2026-01-01" / "part.json").write_text(
            '{"id":1,"name":"alice","score":10.5,"active":true}\n'
            '{"id":2,"name":"bob","score":20.25,"active":false}\n',
            encoding="utf-8",
        )
        (self.ext_hive_json_dir / "dt=2026-01-02" / "part.json").write_text(
            '{"id":3,"name":"carol","score":30.0,"active":true}\n'
            '{"id":4,"name":"dave","score":40.75,"active":false}\n',
            encoding="utf-8",
        )

        # Generate Parquet fixtures via Iceblood COPY so no third-party Python libs are needed.
        parquet_setup = [
            f"COPY (SELECT 1 AS id, 'alice' AS name, CAST(10.5 AS DOUBLE) AS score, true AS active, DATE '2026-01-01' AS dt "
            f"UNION ALL SELECT 2, 'bob', CAST(20.25 AS DOUBLE), false, DATE '2026-01-02' "
            f"UNION ALL SELECT 3, 'carol', CAST(30.0 AS DOUBLE), true, DATE '2026-01-03' "
            f"UNION ALL SELECT 4, 'dave', CAST(40.75 AS DOUBLE), false, DATE '2026-01-04' "
            f"UNION ALL SELECT 5, 'eve', CAST(50.5 AS DOUBLE), true, DATE '2026-01-05') "
            f"TO '{self.people_parquet}' (FORMAT PARQUET)",
            f"COPY (SELECT 1 AS id, 'alice' AS name UNION ALL SELECT 2, 'bob') "
            f"TO '{self.part1_parquet}' (FORMAT PARQUET)",
            f"COPY (SELECT 3 AS id, 'carol' AS name UNION ALL SELECT 4, 'dave') "
            f"TO '{self.part2_parquet}' (FORMAT PARQUET)",
            f"COPY (SELECT 1 AS id, 'alice' AS name, CAST(10.5 AS DOUBLE) AS score, true AS active, '2026-01-01' AS dt "
            f"UNION ALL SELECT 2, 'bob', CAST(20.25 AS DOUBLE), false, '2026-01-01' "
            f"UNION ALL SELECT 3, 'carol', CAST(30.0 AS DOUBLE), true, '2026-01-02' "
            f"UNION ALL SELECT 4, 'dave', CAST(40.75 AS DOUBLE), false, '2026-01-02') "
            f"TO '{self.ext_unpart_parquet_dir / 'data.parquet'}' (FORMAT PARQUET)",
            f"COPY (SELECT 1 AS id, 'alice' AS name, CAST(10.5 AS DOUBLE) AS score, true AS active "
            f"UNION ALL SELECT 2, 'bob', CAST(20.25 AS DOUBLE), false) "
            f"TO '{self.ext_hive_parquet_dir / 'dt=2026-01-01' / 'part.parquet'}' (FORMAT PARQUET)",
            f"COPY (SELECT 3 AS id, 'carol' AS name, CAST(30.0 AS DOUBLE) AS score, true AS active "
            f"UNION ALL SELECT 4, 'dave', CAST(40.75 AS DOUBLE), false) "
            f"TO '{self.ext_hive_parquet_dir / 'dt=2026-01-02' / 'part.parquet'}' (FORMAT PARQUET)",
        ]
        res = run_session(binary, parquet_setup, None)
        if not res.ok:
            raise RuntimeError(f"Failed to generate Parquet fixtures: {res.error}")
        if res.nul_leak:
            raise RuntimeError(f"NUL leak while generating Parquet fixtures: {res.nul_leak}")


IN_MEMORY_TABLE_SETUP = [
    "ATTACH ':memory:' AS mem",
    "USE mem",
    (
        "CREATE TABLE t AS "
        "SELECT 1 AS id, 'alice' AS name, CAST(10.5 AS DOUBLE) AS score, true AS active, DATE '2026-01-01' AS dt "
        "UNION ALL SELECT 2, 'bob', CAST(20.25 AS DOUBLE), false, DATE '2026-01-02' "
        "UNION ALL SELECT 3, 'carol', CAST(30.0 AS DOUBLE), true, DATE '2026-01-03' "
        "UNION ALL SELECT 4, 'dave', CAST(40.75 AS DOUBLE), false, DATE '2026-01-04' "
        "UNION ALL SELECT 5, 'eve', CAST(50.5 AS DOUBLE), true, DATE '2026-01-05'"
    ),
]


@dataclasses.dataclass
class LiteralCase:
    name: str
    template: str
    literal: str
    setup: list[str] = dataclasses.field(default_factory=list)
    test_var: bool = True
    test_subquery: bool = True
    test_macro: bool = True
    ordered: bool = True


def build_literal_cases(fx: DatasetFixture) -> list[LiteralCase]:
    p_csv = fx.people_csv.as_posix()
    nh_csv = fx.noheader_csv.as_posix()
    p_pq = fx.people_parquet.as_posix()
    p_json = fx.people_json.as_posix()
    p1_csv = fx.part1_csv.as_posix()
    p2_csv = fx.part2_csv.as_posix()
    p1_pq = fx.part1_parquet.as_posix()
    p2_pq = fx.part2_parquet.as_posix()
    shards_csv_glob = (fx.shards_dir / "part_*.csv").as_posix()
    shards_pq_glob = (fx.shards_dir / "part_*.parquet").as_posix()
    hive_csv_glob = (fx.ext_hive_csv_dir / "dt=*" / "part.csv").as_posix()
    hive_pq_glob = (fx.ext_hive_parquet_dir / "dt=*" / "part.parquet").as_posix()
    hive_json_glob = (fx.ext_hive_json_dir / "dt=*" / "part.json").as_posix()

    return [
        # --- Scalars: int, float, varchar, date, bool, null ---
        LiteralCase(
            name="scalar_int_filter",
            setup=IN_MEMORY_TABLE_SETUP,
            template="SELECT id, name FROM t WHERE id > {LIT} ORDER BY id",
            literal="2",
        ),
        LiteralCase(
            name="scalar_int_arith",
            setup=IN_MEMORY_TABLE_SETUP,
            template="SELECT id, id + {LIT} AS shifted FROM t ORDER BY id",
            literal="10",
        ),
        LiteralCase(
            name="scalar_float_filter",
            setup=IN_MEMORY_TABLE_SETUP,
            template="SELECT id, score FROM t WHERE score >= {LIT} ORDER BY id",
            literal="20.25",
        ),
        LiteralCase(
            name="scalar_varchar_filter",
            setup=IN_MEMORY_TABLE_SETUP,
            template="SELECT id, name FROM t WHERE name = {LIT} ORDER BY id",
            literal="'bob'",
        ),
        LiteralCase(
            name="scalar_varchar_concat",
            setup=IN_MEMORY_TABLE_SETUP,
            template="SELECT id, name || {LIT} AS tagged FROM t ORDER BY id",
            literal="'_ok'",
        ),
        LiteralCase(
            name="scalar_date_filter",
            setup=IN_MEMORY_TABLE_SETUP,
            template="SELECT id, dt FROM t WHERE dt >= {LIT} ORDER BY id",
            literal="DATE '2026-01-03'",
        ),
        LiteralCase(
            name="scalar_bool_filter",
            setup=IN_MEMORY_TABLE_SETUP,
            template="SELECT id, active FROM t WHERE active = {LIT} ORDER BY id",
            literal="true",
        ),
        LiteralCase(
            name="scalar_varchar_like",
            setup=IN_MEMORY_TABLE_SETUP,
            template="SELECT id, name FROM t WHERE name LIKE {LIT} ORDER BY id",
            literal="'a%'",
        ),
        LiteralCase(
            name="scalar_null_coalesce",
            template="SELECT COALESCE({LIT}, 7) AS val",
            literal="NULL",
        ),
        # --- Lists ---
        LiteralCase(
            name="list_varchar_project",
            template="SELECT {LIT} AS items",
            literal="['a', 'b']",
        ),
        LiteralCase(
            name="list_int_project",
            template="SELECT {LIT} AS nums",
            literal="[1, 2]",
        ),
        LiteralCase(
            name="list_varchar_contains",
            setup=IN_MEMORY_TABLE_SETUP,
            template="SELECT id, name FROM t WHERE list_contains({LIT}, name) ORDER BY id",
            literal="['alice', 'carol']",
        ),
        LiteralCase(
            name="list_int_contains",
            setup=IN_MEMORY_TABLE_SETUP,
            template="SELECT id FROM t WHERE list_contains({LIT}, id) ORDER BY id",
            literal="[1, 2]",
        ),
        LiteralCase(
            name="list_int_unnest",
            template="SELECT x FROM (SELECT unnest({LIT}) AS x) ORDER BY x",
            literal="[1, 2]",
        ),
        LiteralCase(
            name="list_varchar_unnest",
            template="SELECT x FROM (SELECT unnest({LIT}) AS x) ORDER BY x",
            literal="['a', 'b']",
        ),
        LiteralCase(
            name="list_read_csv_paths",
            template="SELECT id, name FROM read_csv({LIT}) ORDER BY id",
            literal=f"['{p1_csv}', '{p2_csv}']",
            test_subquery=False,  # table-function arg cannot be a scalar subquery in SQL
        ),
        LiteralCase(
            name="list_read_parquet_paths",
            template="SELECT id, name FROM read_parquet({LIT}) ORDER BY id",
            literal=f"['{p1_pq}', '{p2_pq}']",
            test_subquery=False,
        ),
        LiteralCase(
            name="list_read_csv_names",
            template=f"SELECT id, name FROM read_csv('{nh_csv}', delim=';', header=false, names={{LIT}}) ORDER BY id",
            literal="['id', 'name']",
            test_subquery=False,
        ),
        LiteralCase(
            name="list_read_csv_types",
            template=f"SELECT column0, column1 FROM read_csv('{nh_csv}', delim=';', header=false, types={{LIT}}) ORDER BY column0",
            literal="['INT', 'VARCHAR']",
            test_subquery=False,
        ),
        LiteralCase(
            name="list_read_csv_nullstr",
            template=f"SELECT column0, column1 FROM read_csv('{nh_csv}', delim=';', header=false, nullstr={{LIT}}) ORDER BY column0",
            literal="['NA', 'bob']",
            test_subquery=False,
        ),
        # --- Structs ---
        LiteralCase(
            name="struct_literal_project",
            template="SELECT {LIT} AS schema_map",
            literal="{'id': 'INT', 'name': 'VARCHAR'}",
        ),
        LiteralCase(
            name="struct_field_access",
            template="SELECT ({LIT}).name AS col_type",
            literal="{'id': 'INT', 'name': 'VARCHAR'}",
        ),
        LiteralCase(
            name="struct_read_csv_columns",
            template=f"SELECT id, name FROM read_csv('{nh_csv}', delim=';', header=false, columns={{LIT}}) ORDER BY id",
            literal="{'id': 'INT', 'name': 'VARCHAR'}",
            test_subquery=False,
        ),
        LiteralCase(
            name="struct_read_csv_types",
            template=f"SELECT column0, column1 FROM read_csv('{nh_csv}', delim=';', header=false, types={{LIT}}) ORDER BY column0",
            literal="{'column0': 'INT', 'column1': 'VARCHAR'}",
            test_subquery=False,
        ),
        LiteralCase(
            name="struct_read_csv_dtypes",
            template=f"SELECT column0, column1 FROM read_csv('{nh_csv}', delim=';', header=false, dtypes={{LIT}}) ORDER BY column0",
            literal="{'column0': 'INT', 'column1': 'VARCHAR'}",
            test_subquery=False,
        ),
        LiteralCase(
            name="struct_read_json_columns",
            template=f"SELECT id, name FROM read_json('{p_json}', columns={{LIT}}) ORDER BY id",
            literal="{'id': 'INT', 'name': 'VARCHAR'}",
            test_subquery=False,
        ),
        LiteralCase(
            name="struct_read_csv_hive_types",
            template=f"SELECT id, dt FROM read_csv('{hive_csv_glob}', hive_partitioning=true, hive_types={{LIT}}) ORDER BY id",
            literal="{'dt': 'DATE'}",
            test_subquery=False,
        ),
        LiteralCase(
            name="struct_read_parquet_hive_types",
            template=f"SELECT id, dt FROM read_parquet('{hive_pq_glob}', hive_partitioning=true, hive_types={{LIT}}) ORDER BY id",
            literal="{'dt': 'DATE'}",
            test_subquery=False,
        ),
        LiteralCase(
            name="struct_read_json_hive_types",
            template=f"SELECT id, dt FROM read_json('{hive_json_glob}', hive_partitioning=true, hive_types={{LIT}}) ORDER BY id",
            literal="{'dt': 'DATE'}",
            test_subquery=False,
        ),
        # --- File paths & glob patterns ---
        LiteralCase(
            name="path_read_csv",
            template="SELECT id, name FROM read_csv({LIT}) ORDER BY id",
            literal=f"'{p_csv}'",
            test_subquery=False,
        ),
        LiteralCase(
            name="path_read_parquet",
            template="SELECT id, name FROM read_parquet({LIT}) ORDER BY id",
            literal=f"'{p_pq}'",
            test_subquery=False,
        ),
        LiteralCase(
            name="path_read_json",
            template="SELECT id, name FROM read_json({LIT}) ORDER BY id",
            literal=f"'{p_json}'",
            test_subquery=False,
        ),
        LiteralCase(
            name="glob_fn",
            template="SELECT file FROM glob({LIT}) ORDER BY file",
            literal=f"'{shards_csv_glob}'",
            test_subquery=False,
        ),
        LiteralCase(
            name="glob_read_csv",
            template="SELECT id, name FROM read_csv({LIT}) ORDER BY id",
            literal=f"'{shards_csv_glob}'",
            test_subquery=False,
        ),
        LiteralCase(
            name="glob_read_parquet",
            template="SELECT id, name FROM read_parquet({LIT}) ORDER BY id",
            literal=f"'{shards_pq_glob}'",
            test_subquery=False,
        ),
        # --- read_csv / read_parquet / read_json options ---
        LiteralCase(
            name="read_csv_opt_delim",
            template=f"SELECT column0, column1 FROM read_csv('{nh_csv}', header=false, delim={{LIT}}) ORDER BY column0",
            literal="';'",
            test_subquery=False,
        ),
        LiteralCase(
            name="read_csv_opt_header",
            template=f"SELECT column0, column1 FROM read_csv('{nh_csv}', delim=';', header={{LIT}}) ORDER BY column0",
            literal="false",
            test_subquery=False,
        ),
        LiteralCase(
            name="read_csv_opt_skip",
            template=f"SELECT id, name FROM read_csv('{p_csv}', skip={{LIT}}) ORDER BY id",
            literal="0",
            test_subquery=False,
        ),
        LiteralCase(
            name="read_csv_opt_sample_size",
            template=f"SELECT id, name FROM read_csv('{p_csv}', sample_size={{LIT}}) ORDER BY id",
            literal="2",
            test_subquery=False,
        ),
        LiteralCase(
            name="read_csv_opt_hive",
            template=f"SELECT id, dt FROM read_csv('{hive_csv_glob}', hive_partitioning={{LIT}}) ORDER BY id",
            literal="true",
            test_subquery=False,
        ),
        LiteralCase(
            name="read_parquet_opt_filename",
            template=f"SELECT id, filename IS NOT NULL AS has_fn FROM read_parquet('{p_pq}', filename={{LIT}}) ORDER BY id",
            literal="true",
            test_subquery=False,
        ),
        LiteralCase(
            name="read_parquet_opt_file_row_number",
            template=f"SELECT id, file_row_number FROM read_parquet('{p_pq}', file_row_number={{LIT}}) ORDER BY id",
            literal="true",
            test_subquery=False,
        ),
        LiteralCase(
            name="read_parquet_opt_hive",
            template=f"SELECT id, dt FROM read_parquet('{hive_pq_glob}', hive_partitioning={{LIT}}) ORDER BY id",
            literal="true",
            test_subquery=False,
        ),
        LiteralCase(
            name="read_json_opt_format",
            template=f"SELECT id, name FROM read_json('{p_json}', format={{LIT}}) ORDER BY id",
            literal="'newline_delimited'",
            test_subquery=False,
        ),
        # --- Regexes ---
        LiteralCase(
            name="regex_matches",
            setup=IN_MEMORY_TABLE_SETUP,
            template="SELECT id, name FROM t WHERE regexp_matches(name, {LIT}) ORDER BY id",
            literal="'^[ab]'",
        ),
        LiteralCase(
            name="regex_extract",
            setup=IN_MEMORY_TABLE_SETUP,
            template="SELECT id, regexp_extract(name, {LIT}) AS m FROM t ORDER BY id",
            literal="'[aeiou]+'",
        ),
        LiteralCase(
            name="regex_replace",
            setup=IN_MEMORY_TABLE_SETUP,
            template="SELECT id, regexp_replace(name, {LIT}, 'X') AS r FROM t ORDER BY id",
            literal="'[aeiou]'",
        ),
        LiteralCase(
            name="columns_regex",
            template="SELECT COLUMNS({LIT}) FROM (SELECT 1 AS a1, 2 AS a2, 3 AS b1)",
            literal="'^a.*'",
            test_subquery=False,
        ),
        # --- COLUMNS(c -> ...) and COLUMNS(lambda c: ...) ---
        LiteralCase(
            name="columns_arrow_like",
            setup=["SET lambda_syntax='ENABLE_SINGLE_ARROW'"],
            template="SELECT COLUMNS(c -> c LIKE {LIT}) FROM (SELECT 1 AS a1, 2 AS a2, 3 AS b1)",
            literal="'a%'",
            test_subquery=False,
        ),
        LiteralCase(
            name="columns_arrow_regex",
            setup=["SET lambda_syntax='ENABLE_SINGLE_ARROW'"],
            template="SELECT COLUMNS(c -> regexp_matches(c, {LIT})) FROM (SELECT 1 AS a1, 2 AS a2, 3 AS b1)",
            literal="'^a'",
            test_subquery=False,
        ),
        LiteralCase(
            name="columns_arrow_in",
            setup=["SET lambda_syntax='ENABLE_SINGLE_ARROW'"],
            template="SELECT COLUMNS(c -> c IN ({LIT}, 'b1')) FROM (SELECT 1 AS a1, 2 AS a2, 3 AS b1)",
            literal="'a1'",
            test_subquery=False,
        ),
        LiteralCase(
            name="columns_lambda_like",
            template="SELECT COLUMNS(lambda c: c LIKE {LIT}) FROM (SELECT 1 AS a1, 2 AS a2, 3 AS b1)",
            literal="'a%'",
            test_subquery=False,
        ),
        LiteralCase(
            name="columns_lambda_in",
            template="SELECT COLUMNS(lambda c: c IN ({LIT}, 'b1')) FROM (SELECT 1 AS a1, 2 AS a2, 3 AS b1)",
            literal="'a1'",
            test_subquery=False,
        ),
        # --- LIMIT / OFFSET ---
        LiteralCase(
            name="limit_value",
            setup=IN_MEMORY_TABLE_SETUP,
            template="SELECT id FROM t ORDER BY id LIMIT {LIT}",
            literal="3",
        ),
        LiteralCase(
            name="offset_value",
            setup=IN_MEMORY_TABLE_SETUP,
            template="SELECT id FROM t ORDER BY id LIMIT 2 OFFSET {LIT}",
            literal="2",
        ),
        LiteralCase(
            name="limit_on_parquet",
            template=f"SELECT id FROM read_parquet('{p_pq}') ORDER BY id LIMIT {{LIT}}",
            literal="2",
        ),
        # --- IN lists ---
        LiteralCase(
            name="in_list_int_elem",
            setup=IN_MEMORY_TABLE_SETUP,
            template="SELECT id FROM t WHERE id IN ({LIT}, 5) ORDER BY id",
            literal="2",
        ),
        LiteralCase(
            name="in_list_varchar_elem",
            setup=IN_MEMORY_TABLE_SETUP,
            template="SELECT id, name FROM t WHERE name IN ({LIT}, 'dave') ORDER BY id",
            literal="'alice'",
        ),
        LiteralCase(
            name="in_list_date_elem",
            setup=IN_MEMORY_TABLE_SETUP,
            template="SELECT id FROM t WHERE dt IN ({LIT}, DATE '2026-01-05') ORDER BY id",
            literal="DATE '2026-01-02'",
        ),
        LiteralCase(
            name="in_subquery_unnest_list",
            setup=IN_MEMORY_TABLE_SETUP,
            template="SELECT id FROM t WHERE id IN (SELECT unnest({LIT})) ORDER BY id",
            literal="[1, 3, 5]",
        ),
    ]


def run_literal_oracle(
    binary: str,
    fx: DatasetFixture,
    findings: list[Finding],
    verbose: bool = False,
) -> OracleStats:
    stats = OracleStats()
    cases = build_literal_cases(fx)

    for case in cases:
        base_query = case.template.replace("{LIT}", case.literal)
        base_res = run_session(binary, case.setup, base_query)
        base_script = format_script(case.setup, base_query)

        if base_res.nul_leak:
            stats.nul_leaks += 1
            stats.failed += 1
            findings.append(
                Finding(
                    oracle="literal",
                    case=case.name,
                    variant="baseline",
                    kind="NUL_LEAK",
                    baseline_sql=base_script,
                    variant_sql=base_script,
                    expected="no NUL bytes in output/stderr",
                    actual=base_res.nul_leak,
                )
            )
            continue

        if not base_res.ok:
            stats.failed += 1
            findings.append(
                Finding(
                    oracle="literal",
                    case=case.name,
                    variant="baseline",
                    kind="BASELINE_FAILED",
                    baseline_sql=base_script,
                    variant_sql=base_script,
                    expected="baseline query succeeds",
                    actual=base_res.error,
                )
            )
            continue

        base_canon = canon_rows(base_res.rows, ordered=case.ordered)

        variants: list[tuple[str, list[str], str]] = []
        if case.test_var:
            variants.append(
                (
                    "set_variable",
                    [*case.setup, f"SET VARIABLE v = {case.literal}"],
                    case.template.replace("{LIT}", "getvariable('v')"),
                )
            )
        if case.test_subquery:
            variants.append(
                (
                    "scalar_subquery",
                    list(case.setup),
                    case.template.replace("{LIT}", f"(SELECT {case.literal})"),
                )
            )
        if case.test_macro:
            variants.append(
                (
                    "create_macro",
                    [*case.setup, f"CREATE MACRO m() AS {case.literal}"],
                    case.template.replace("{LIT}", "m()"),
                )
            )

        for var_name, var_setup, var_query in variants:
            res = run_session(binary, var_setup, var_query)
            var_script = format_script(var_setup, var_query)

            if res.nul_leak:
                stats.nul_leaks += 1
                stats.failed += 1
                findings.append(
                    Finding(
                        oracle="literal",
                        case=case.name,
                        variant=var_name,
                        kind="NUL_LEAK",
                        baseline_sql=base_script,
                        variant_sql=var_script,
                        expected="no NUL bytes in output/stderr",
                        actual=res.nul_leak,
                    )
                )
                continue

            if not res.ok:
                stats.failed += 1
                findings.append(
                    Finding(
                        oracle="literal",
                        case=case.name,
                        variant=var_name,
                        kind="VARIANT_ERROR",
                        baseline_sql=base_script,
                        variant_sql=var_script,
                        expected=format_rows(base_res.rows),
                        actual=f"ERROR: {res.error}",
                    )
                )
                continue

            var_canon = canon_rows(res.rows, ordered=case.ordered)
            if var_canon != base_canon:
                stats.failed += 1
                findings.append(
                    Finding(
                        oracle="literal",
                        case=case.name,
                        variant=var_name,
                        kind="WRONG_ROWS",
                        baseline_sql=base_script,
                        variant_sql=var_script,
                        expected=format_rows(base_res.rows),
                        actual=format_rows(res.rows),
                    )
                )
            else:
                stats.passed += 1
                if verbose:
                    print(f"[PASS] literal/{case.name}/{var_name}")

    return stats


@dataclasses.dataclass
class ViewCase:
    name: str
    query: str
    lab_setup: list[str] = dataclasses.field(default_factory=list)
    other_setup: list[str] = dataclasses.field(default_factory=list)


def build_view_cases(fx: DatasetFixture) -> list[ViewCase]:
    p_csv = fx.people_csv.as_posix()
    nh_csv = fx.noheader_csv.as_posix()
    p_pq = fx.people_parquet.as_posix()
    p_json = fx.people_json.as_posix()
    shards_csv_glob = (fx.shards_dir / "part_*.csv").as_posix()
    hive_csv_glob = (fx.ext_hive_csv_dir / "dt=*" / "part.csv").as_posix()
    hive_pq_glob = (fx.ext_hive_parquet_dir / "dt=*" / "part.parquet").as_posix()

    return [
        ViewCase(
            name="read_csv",
            query=f"SELECT id, name, score FROM read_csv('{p_csv}') ORDER BY id",
        ),
        ViewCase(
            name="read_csv_options",
            query=f"SELECT column0 AS id, column1 AS name FROM read_csv('{nh_csv}', delim=';', header=false) ORDER BY column0",
        ),
        ViewCase(
            name="read_parquet",
            query=f"SELECT id, name, score, active, dt FROM read_parquet('{p_pq}') ORDER BY id",
        ),
        ViewCase(
            name="read_json",
            query=f"SELECT id, name, score FROM read_json('{p_json}') ORDER BY id",
        ),
        ViewCase(
            name="glob",
            query=f"SELECT file FROM glob('{shards_csv_glob}') ORDER BY file",
        ),
        ViewCase(
            name="hive_read_csv",
            query=f"SELECT id, name, score, active, dt FROM read_csv('{hive_csv_glob}', hive_partitioning=true) ORDER BY id",
        ),
        ViewCase(
            name="hive_read_parquet",
            query=f"SELECT id, name, score, active, dt FROM read_parquet('{hive_pq_glob}', hive_partitioning=true) ORDER BY id",
        ),
        ViewCase(
            name="values",
            query="SELECT id, label, amt FROM (VALUES (1, 'a', 10.5), (2, 'b', 20.5), (3, 'c', 30.5)) AS v(id, label, amt) ORDER BY id",
        ),
        ViewCase(
            name="unnest",
            query="SELECT x, y FROM (SELECT unnest([1, 2, 3]) AS x, unnest(['x', 'y', 'z']) AS y) ORDER BY x",
        ),
        ViewCase(
            name="cte",
            query=(
                f"WITH active_people AS (SELECT id, name, score FROM read_csv('{p_csv}') WHERE active = true), "
                f"boosted AS (SELECT id, name, score * 2 AS score2 FROM active_people) "
                f"SELECT id, name, score2 FROM boosted ORDER BY id"
            ),
        ),
        ViewCase(
            name="join_csv_parquet",
            query=(
                f"SELECT c.id, c.name, p.score "
                f"FROM read_csv('{p_csv}') c "
                f"JOIN read_parquet('{p_pq}') p ON c.id = p.id "
                f"WHERE c.id <= 4 ORDER BY c.id"
            ),
        ),
        ViewCase(
            name="window_functions",
            query=(
                f"SELECT id, name, score, "
                f"ROW_NUMBER() OVER (ORDER BY score DESC) AS rn, "
                f"SUM(score) OVER (ORDER BY id) AS running_sum "
                f"FROM read_parquet('{p_pq}') ORDER BY id"
            ),
        ),
        ViewCase(
            name="aggregates",
            query=(
                f"SELECT active, COUNT(*) AS cnt, SUM(score) AS total_score, MIN(id) AS min_id "
                f"FROM read_csv('{p_csv}') GROUP BY active ORDER BY active"
            ),
        ),
        ViewCase(
            name="cte_join_window_json_parquet",
            query=(
                f"WITH p AS (SELECT id, name, score, active FROM read_parquet('{p_pq}')), "
                f"j AS (SELECT id, dt FROM read_json('{p_json}')) "
                f"SELECT p.id, p.name, j.dt, RANK() OVER (PARTITION BY p.active ORDER BY p.score DESC) AS rnk "
                f"FROM p JOIN j ON p.id = j.id ORDER BY p.id"
            ),
        ),
        ViewCase(
            name="unqualified_catalog_table_in_view",
            lab_setup=[
                "CREATE TABLE local_items AS SELECT 1 AS id, 'alpha' AS tag UNION ALL SELECT 2, 'beta'",
            ],
            query="SELECT id, tag FROM local_items ORDER BY id",
        ),
        ViewCase(
            name="shadowed_catalog_table_in_view",
            lab_setup=[
                "CREATE TABLE local_items AS SELECT 1 AS id, 'from_lab' AS tag UNION ALL SELECT 2, 'lab_two'",
            ],
            other_setup=[
                "CREATE TABLE local_items AS SELECT 999 AS id, 'WRONG_CATALOG' AS tag",
            ],
            query="SELECT id, tag FROM local_items ORDER BY id",
        ),
    ]


def run_view_oracle(
    binary: str,
    fx: DatasetFixture,
    findings: list[Finding],
    verbose: bool = False,
) -> OracleStats:
    stats = OracleStats()
    cases = build_view_cases(fx)

    for case in cases:
        if case.lab_setup:
            base_setup = ["ATTACH ':memory:' AS lab", "USE lab", *case.lab_setup]
        else:
            base_setup = []
        base_res = run_session(binary, base_setup, case.query)
        base_script = format_script(base_setup, case.query)

        if base_res.nul_leak:
            stats.nul_leaks += 1
            stats.failed += 1
            findings.append(
                Finding(
                    oracle="view",
                    case=case.name,
                    variant="baseline",
                    kind="NUL_LEAK",
                    baseline_sql=base_script,
                    variant_sql=base_script,
                    expected="no NUL bytes in output/stderr",
                    actual=base_res.nul_leak,
                )
            )
            continue

        if not base_res.ok:
            stats.failed += 1
            findings.append(
                Finding(
                    oracle="view",
                    case=case.name,
                    variant="baseline",
                    kind="BASELINE_FAILED",
                    baseline_sql=base_script,
                    variant_sql=base_script,
                    expected="baseline query succeeds",
                    actual=base_res.error,
                )
            )
            continue

        base_canon = canon_rows(base_res.rows, ordered=False)

        lab_init = ["ATTACH ':memory:' AS lab", "USE lab", *case.lab_setup]
        other_init = ["ATTACH ':memory:' AS other", "USE other", *case.other_setup]
        variants: list[tuple[str, list[str], str]] = [
            (
                "lab_v1",
                [*lab_init, f"CREATE VIEW v1 AS {case.query}"],
                "SELECT * FROM v1",
            ),
            (
                "lab_v2",
                [
                    *lab_init,
                    f"CREATE VIEW v1 AS {case.query}",
                    "CREATE VIEW v2 AS SELECT * FROM v1",
                ],
                "SELECT * FROM v2",
            ),
            (
                "other_select_lab_v1",
                [
                    *lab_init,
                    f"CREATE VIEW v1 AS {case.query}",
                    *other_init,
                ],
                "SELECT * FROM lab.v1",
            ),
            (
                "other_select_lab_v2",
                [
                    *lab_init,
                    f"CREATE VIEW v1 AS {case.query}",
                    "CREATE VIEW v2 AS SELECT * FROM v1",
                    *other_init,
                ],
                "SELECT * FROM lab.v2",
            ),
            (
                "temp_view_tv",
                [*base_setup, f"CREATE TEMP VIEW tv AS {case.query}"],
                "SELECT * FROM tv",
            ),
        ]
        # DuckDB binds the tables of a temporary view against the search path at each use, not at its creation,
        # so only a query without tables of its own keeps its rows once another catalog is in use.
        if not case.lab_setup:
            variants.append(
                (
                    "temp_view_relocated",
                    [*lab_init, f"CREATE TEMP VIEW tv AS {case.query}", *other_init],
                    "SELECT * FROM tv",
                )
            )

        for var_name, var_setup, var_query in variants:
            res = run_session(binary, var_setup, var_query)
            var_script = format_script(var_setup, var_query)

            if res.nul_leak:
                stats.nul_leaks += 1
                stats.failed += 1
                findings.append(
                    Finding(
                        oracle="view",
                        case=case.name,
                        variant=var_name,
                        kind="NUL_LEAK",
                        baseline_sql=base_script,
                        variant_sql=var_script,
                        expected="no NUL bytes in output/stderr",
                        actual=res.nul_leak,
                    )
                )
                continue

            if not res.ok:
                stats.failed += 1
                findings.append(
                    Finding(
                        oracle="view",
                        case=case.name,
                        variant=var_name,
                        kind="VARIANT_ERROR",
                        baseline_sql=base_script,
                        variant_sql=var_script,
                        expected=format_rows(base_res.rows),
                        actual=f"ERROR: {res.error}",
                    )
                )
                continue

            var_canon = canon_rows(res.rows, ordered=False)
            if var_canon != base_canon:
                stats.failed += 1
                findings.append(
                    Finding(
                        oracle="view",
                        case=case.name,
                        variant=var_name,
                        kind="WRONG_ROWS",
                        baseline_sql=base_script,
                        variant_sql=var_script,
                        expected=format_rows(base_res.rows),
                        actual=format_rows(res.rows),
                    )
                )
            else:
                stats.passed += 1
                if verbose:
                    print(f"[PASS] view/{case.name}/{var_name}")

    return stats


def run_external_oracle(
    binary: str,
    fx: DatasetFixture,
    findings: list[Finding],
    verbose: bool = False,
) -> OracleStats:
    stats = OracleStats()

    # ------------------------------------------------------------------
    # Part A: COPY ... TO -> read_<fmt> round-trip equivalence
    # ------------------------------------------------------------------
    copy_dir = fx.root / "copy_roundtrip"
    copy_dir.mkdir(parents=True, exist_ok=True)

    src_setup = [
        "ATTACH ':memory:' AS mem",
        "USE mem",
        (
            "CREATE TABLE src AS "
            "SELECT 1 AS id, 'alice, jr' AS name, CAST(10.5 AS DOUBLE) AS score, true AS active, '2026-01-01' AS dt "
            "UNION ALL SELECT 2, NULL, NULL, false, '2026-01-01' "
            "UNION ALL SELECT 3, 'carol \"c\"', CAST(30.0 AS DOUBLE), NULL, '2026-01-02' "
            "UNION ALL SELECT 4, 'dave', CAST(40.75 AS DOUBLE), false, '2026-01-02'"
        ),
    ]
    src_query = "SELECT id, name, score, active, dt FROM src ORDER BY id"
    src_base = run_session(binary, src_setup, src_query)
    src_base_script = format_script(src_setup, src_query)

    if src_base.nul_leak:
        stats.nul_leaks += 1
        stats.failed += 1
        findings.append(
            Finding(
                oracle="external",
                case="copy_source",
                variant="baseline",
                kind="NUL_LEAK",
                baseline_sql=src_base_script,
                variant_sql=src_base_script,
                expected="no NUL bytes in output/stderr",
                actual=src_base.nul_leak,
            )
        )
        return stats
    if not src_base.ok:
        stats.failed += 1
        findings.append(
            Finding(
                oracle="external",
                case="copy_source",
                variant="baseline",
                kind="BASELINE_FAILED",
                baseline_sql=src_base_script,
                variant_sql=src_base_script,
                expected="source query succeeds",
                actual=src_base.error,
            )
        )
        return stats

    src_canon = canon_rows(src_base.rows, ordered=True, numeric_tolerant=True)

    copy_cases: list[tuple[str, str, str]] = [
        (
            "copy_csv_unpart",
            f"COPY (SELECT id, name, score, active, dt FROM src ORDER BY id) TO '{(copy_dir / 'out.csv').as_posix()}' (FORMAT CSV, HEADER true)",
            f"SELECT id, name, score, active, dt FROM read_csv('{(copy_dir / 'out.csv').as_posix()}') ORDER BY id",
        ),
        (
            "copy_tsv_unpart",
            f"COPY (SELECT id, name, score, active, dt FROM src ORDER BY id) TO '{(copy_dir / 'out.tsv').as_posix()}' (FORMAT CSV, DELIMITER '\t', HEADER true)",
            f"SELECT id, name, score, active, dt FROM read_csv('{(copy_dir / 'out.tsv').as_posix()}', delim='\t') ORDER BY id",
        ),
        (
            "copy_parquet_unpart",
            f"COPY (SELECT id, name, score, active, dt FROM src ORDER BY id) TO '{(copy_dir / 'out.parquet').as_posix()}' (FORMAT PARQUET)",
            f"SELECT id, name, score, active, dt FROM read_parquet('{(copy_dir / 'out.parquet').as_posix()}') ORDER BY id",
        ),
        (
            "copy_json_unpart",
            f"COPY (SELECT id, name, score, active, dt FROM src ORDER BY id) TO '{(copy_dir / 'out.json').as_posix()}' (FORMAT JSON)",
            f"SELECT id, name, score, active, dt FROM read_json('{(copy_dir / 'out.json').as_posix()}') ORDER BY id",
        ),
        (
            "copy_json_array_unpart",
            f"COPY (SELECT id, name, score, active, dt FROM src ORDER BY id) TO '{(copy_dir / 'out_arr.json').as_posix()}' (FORMAT JSON, ARRAY true)",
            f"SELECT id, name, score, active, dt FROM read_json('{(copy_dir / 'out_arr.json').as_posix()}') ORDER BY id",
        ),
        (
            "copy_csv_hive",
            f"COPY (SELECT id, name, score, active, dt FROM src ORDER BY id) TO '{(copy_dir / 'hive_csv').as_posix()}' (FORMAT CSV, HEADER true, PARTITION_BY (dt))",
            f"SELECT id, name, score, active, dt FROM read_csv('{(copy_dir / 'hive_csv').as_posix()}/dt=*/*.csv', hive_partitioning=true) ORDER BY id",
        ),
        (
            "copy_tsv_hive",
            f"COPY (SELECT id, name, score, active, dt FROM src ORDER BY id) TO '{(copy_dir / 'hive_tsv').as_posix()}' (FORMAT CSV, DELIMITER '\t', HEADER true, PARTITION_BY (dt))",
            f"SELECT id, name, score, active, dt FROM read_csv('{(copy_dir / 'hive_tsv').as_posix()}/dt=*/*', delim='\t', hive_partitioning=true) ORDER BY id",
        ),
        (
            "copy_parquet_hive",
            f"COPY (SELECT id, name, score, active, dt FROM src ORDER BY id) TO '{(copy_dir / 'hive_parquet').as_posix()}' (FORMAT PARQUET, PARTITION_BY (dt))",
            f"SELECT id, name, score, active, dt FROM read_parquet('{(copy_dir / 'hive_parquet').as_posix()}/dt=*/*.parquet', hive_partitioning=true) ORDER BY id",
        ),
        (
            "copy_json_hive",
            f"COPY (SELECT id, name, score, active, dt FROM src ORDER BY id) TO '{(copy_dir / 'hive_json').as_posix()}' (FORMAT JSON, PARTITION_BY (dt))",
            f"SELECT id, name, score, active, dt FROM read_json('{(copy_dir / 'hive_json').as_posix()}/dt=*/*.json', hive_partitioning=true) ORDER BY id",
        ),
    ]

    for case_name, copy_stmt, read_stmt in copy_cases:
        rt_setup = [*src_setup, copy_stmt]
        res = run_session(binary, rt_setup, read_stmt)
        rt_script = format_script(rt_setup, read_stmt)

        if res.nul_leak:
            stats.nul_leaks += 1
            stats.failed += 1
            findings.append(
                Finding(
                    oracle="external",
                    case=case_name,
                    variant="copy_roundtrip",
                    kind="NUL_LEAK",
                    baseline_sql=src_base_script,
                    variant_sql=rt_script,
                    expected="no NUL bytes in output/stderr",
                    actual=res.nul_leak,
                )
            )
            continue

        if not res.ok:
            stats.failed += 1
            findings.append(
                Finding(
                    oracle="external",
                    case=case_name,
                    variant="copy_roundtrip",
                    kind="VARIANT_ERROR",
                    baseline_sql=src_base_script,
                    variant_sql=rt_script,
                    expected=format_rows(src_base.rows),
                    actual=f"ERROR: {res.error}",
                )
            )
            continue

        rt_canon = canon_rows(res.rows, ordered=True, numeric_tolerant=True)
        if rt_canon != src_canon:
            stats.failed += 1
            findings.append(
                Finding(
                    oracle="external",
                    case=case_name,
                    variant="copy_roundtrip",
                    kind="ROUNDTRIP_MISMATCH",
                    baseline_sql=src_base_script,
                    variant_sql=rt_script,
                    expected=format_rows(src_base.rows),
                    actual=format_rows(res.rows),
                )
            )
        else:
            stats.passed += 1
            if verbose:
                print(f"[PASS] external/{case_name}/copy_roundtrip")

    # ------------------------------------------------------------------
    # Part B: CREATE TABLE ... WITH (format = ..., location = ...)
    #         + directory snapshot immutability before/after CREATE & DROP
    # ------------------------------------------------------------------
    ext_datasets: list[tuple[str, str, pathlib.Path, str, str, str]] = [
        # (name, format_name, snapshot_dir, location_arg, read_baseline_sql, col_defs)
        (
            "ext_unpart_csv",
            "csv",
            fx.ext_unpart_csv_dir,
            (fx.ext_unpart_csv_dir / "data.csv").as_posix(),
            f"SELECT id, name, score, active, dt FROM read_csv('{(fx.ext_unpart_csv_dir / 'data.csv').as_posix()}') ORDER BY id",
            "id INT, name VARCHAR, score DOUBLE, active BOOLEAN, dt VARCHAR",
        ),
        (
            "ext_unpart_tsv",
            "tsv",
            fx.ext_unpart_tsv_dir,
            (fx.ext_unpart_tsv_dir / "data.tsv").as_posix(),
            f"SELECT id, name, score, active, dt FROM read_csv('{(fx.ext_unpart_tsv_dir / 'data.tsv').as_posix()}', delim='\t') ORDER BY id",
            "id INT, name VARCHAR, score DOUBLE, active BOOLEAN, dt VARCHAR",
        ),
        (
            "ext_unpart_parquet",
            "parquet",
            fx.ext_unpart_parquet_dir,
            (fx.ext_unpart_parquet_dir / "data.parquet").as_posix(),
            f"SELECT id, name, score, active, dt FROM read_parquet('{(fx.ext_unpart_parquet_dir / 'data.parquet').as_posix()}') ORDER BY id",
            "id INT, name VARCHAR, score DOUBLE, active BOOLEAN, dt VARCHAR",
        ),
        (
            "ext_unpart_json",
            "json",
            fx.ext_unpart_json_dir,
            (fx.ext_unpart_json_dir / "data.json").as_posix(),
            f"SELECT id, name, score, active, dt FROM read_json('{(fx.ext_unpart_json_dir / 'data.json').as_posix()}') ORDER BY id",
            "id INT, name VARCHAR, score DOUBLE, active BOOLEAN, dt VARCHAR",
        ),
        (
            "ext_hive_csv",
            "csv",
            fx.ext_hive_csv_dir,
            fx.ext_hive_csv_dir.as_posix(),
            f"SELECT id, name, score, active, dt FROM read_csv('{fx.ext_hive_csv_dir.as_posix()}/dt=*/part.csv', hive_partitioning=true) ORDER BY id",
            "id INT, name VARCHAR, score DOUBLE, active BOOLEAN, dt VARCHAR",
        ),
        (
            "ext_hive_tsv",
            "tsv",
            fx.ext_hive_tsv_dir,
            fx.ext_hive_tsv_dir.as_posix(),
            f"SELECT id, name, score, active, dt FROM read_csv('{fx.ext_hive_tsv_dir.as_posix()}/dt=*/part.tsv', delim='\t', hive_partitioning=true) ORDER BY id",
            "id INT, name VARCHAR, score DOUBLE, active BOOLEAN, dt VARCHAR",
        ),
        (
            "ext_hive_parquet",
            "parquet",
            fx.ext_hive_parquet_dir,
            fx.ext_hive_parquet_dir.as_posix(),
            f"SELECT id, name, score, active, dt FROM read_parquet('{fx.ext_hive_parquet_dir.as_posix()}/dt=*/part.parquet', hive_partitioning=true) ORDER BY id",
            "id INT, name VARCHAR, score DOUBLE, active BOOLEAN, dt VARCHAR",
        ),
        (
            "ext_hive_json",
            "json",
            fx.ext_hive_json_dir,
            fx.ext_hive_json_dir.as_posix(),
            f"SELECT id, name, score, active, dt FROM read_json('{fx.ext_hive_json_dir.as_posix()}/dt=*/part.json', hive_partitioning=true) ORDER BY id",
            "id INT, name VARCHAR, score DOUBLE, active BOOLEAN, dt VARCHAR",
        ),
    ]

    for ds_name, fmt, snap_dir, location, read_sql, col_defs in ext_datasets:
        base_res = run_session(binary, [], read_sql)
        if base_res.nul_leak:
            stats.nul_leaks += 1
            stats.failed += 1
            findings.append(
                Finding(
                    oracle="external",
                    case=ds_name,
                    variant="read_baseline",
                    kind="NUL_LEAK",
                    baseline_sql=read_sql,
                    variant_sql=read_sql,
                    expected="no NUL bytes in output/stderr",
                    actual=base_res.nul_leak,
                )
            )
            continue
        if not base_res.ok:
            stats.failed += 1
            findings.append(
                Finding(
                    oracle="external",
                    case=ds_name,
                    variant="read_baseline",
                    kind="BASELINE_FAILED",
                    baseline_sql=read_sql,
                    variant_sql=read_sql,
                    expected="read_<fmt> baseline succeeds",
                    actual=base_res.error,
                )
            )
            continue

        base_canon = canon_rows(base_res.rows, ordered=False, numeric_tolerant=True)

        ddl_forms = [
            (
                "create_with_inferred",
                f"CREATE TABLE ext_t WITH (format = '{fmt}', location = '{location}')",
            ),
            (
                "create_with_columns",
                f"CREATE TABLE ext_t ({col_defs}) WITH (format = '{fmt}', location = '{location}')",
            ),
        ]

        for ddl_variant, create_stmt in ddl_forms:
            hash_before = snapshot_dir_hash(snap_dir)

            # 1) CREATE + SELECT
            create_setup = [
                "ATTACH ':memory:' AS extcat",
                "USE extcat",
                create_stmt,
            ]
            select_sql = "SELECT * FROM ext_t"
            create_res = run_session(binary, create_setup, select_sql)
            create_script = format_script(create_setup, select_sql)
            hash_after_create = snapshot_dir_hash(snap_dir)

            if create_res.nul_leak:
                stats.nul_leaks += 1
                stats.failed += 1
                findings.append(
                    Finding(
                        oracle="external",
                        case=ds_name,
                        variant=ddl_variant,
                        kind="NUL_LEAK",
                        baseline_sql=read_sql,
                        variant_sql=create_script,
                        expected="no NUL bytes in output/stderr",
                        actual=create_res.nul_leak,
                    )
                )
                continue

            if hash_after_create != hash_before:
                stats.failed += 1
                findings.append(
                    Finding(
                        oracle="external",
                        case=ds_name,
                        variant=f"{ddl_variant}_create_immutability",
                        kind="DIR_MUTATED",
                        baseline_sql=read_sql,
                        variant_sql=create_script,
                        expected=f"dir snapshot {hash_before}",
                        actual=f"dir snapshot {hash_after_create} (mutated on CREATE!)",
                    )
                )
                continue

            if not create_res.ok:
                if create_res.failure_kind == "sql_error":
                    # Explicit SQL rejection is acceptable when CREATE TABLE ... WITH (...) is not implemented.
                    stats.explicit_error_ok += 1
                    if verbose:
                        print(f"[EXPLICIT_ERR_OK] external/{ds_name}/{ddl_variant}: {create_res.error}")
                else:
                    stats.failed += 1
                    findings.append(
                        Finding(
                            oracle="external",
                            case=ds_name,
                            variant=ddl_variant,
                            kind="EXEC_FAILURE",
                            baseline_sql=read_sql,
                            variant_sql=create_script,
                            expected=f"either explicit SQL error OR {format_rows(base_res.rows)}",
                            actual=f"{create_res.failure_kind.upper()}: {create_res.error}",
                        )
                    )
            else:
                # If CREATE succeeded, SELECT * MUST match read_<fmt> rows (not silently return 0 rows!).
                ext_canon = canon_rows(
                    create_res.rows, ordered=False, numeric_tolerant=True
                )
                if ext_canon != base_canon:
                    stats.failed += 1
                    findings.append(
                        Finding(
                            oracle="external",
                            case=ds_name,
                            variant=ddl_variant,
                            kind="WRONG_ROWS",
                            baseline_sql=read_sql,
                            variant_sql=create_script,
                            expected=f"either explicit error OR {format_rows(base_res.rows)}",
                            actual=format_rows(create_res.rows),
                        )
                    )
                else:
                    stats.passed += 1
                    if verbose:
                        print(f"[PASS] external/{ds_name}/{ddl_variant}")

                # 2) CREATE + DROP immutability check (only meaningful if CREATE succeeded)
                drop_setup = [
                    "ATTACH ':memory:' AS extcat",
                    "USE extcat",
                    create_stmt,
                    "DROP TABLE ext_t",
                ]
                drop_res = run_session(binary, drop_setup, None)
                drop_script = format_script(drop_setup, None)
                hash_after_drop = snapshot_dir_hash(snap_dir)

                if drop_res.nul_leak:
                    stats.nul_leaks += 1
                    stats.failed += 1
                    findings.append(
                        Finding(
                            oracle="external",
                            case=ds_name,
                            variant=f"{ddl_variant}_drop",
                            kind="NUL_LEAK",
                            baseline_sql=read_sql,
                            variant_sql=drop_script,
                            expected="no NUL bytes in output/stderr",
                            actual=drop_res.nul_leak,
                        )
                    )
                elif hash_after_drop != hash_before:
                    stats.failed += 1
                    findings.append(
                        Finding(
                            oracle="external",
                            case=ds_name,
                            variant=f"{ddl_variant}_drop_immutability",
                            kind="DIR_MUTATED",
                            baseline_sql=read_sql,
                            variant_sql=drop_script,
                            expected=f"dir snapshot {hash_before}",
                            actual=f"dir snapshot {hash_after_drop} (mutated on DROP!)",
                        )
                    )
                elif not drop_res.ok:
                    stats.failed += 1
                    findings.append(
                        Finding(
                            oracle="external",
                            case=ds_name,
                            variant=f"{ddl_variant}_drop",
                            kind="VARIANT_ERROR",
                            baseline_sql=read_sql,
                            variant_sql=drop_script,
                            expected="DROP TABLE ext_t succeeds without touching dataset dir",
                            actual=f"ERROR: {drop_res.error}",
                        )
                    )
                else:
                    stats.passed += 1
                    if verbose:
                        print(f"[PASS] external/{ds_name}/{ddl_variant}_drop_immutability")

    return stats


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run Iceblood metamorphic equivalence oracles."
    )
    parser.add_argument(
        "binary",
        help="Path to the iceblood binary (e.g., iceblood-out/iceblood)",
    )
    parser.add_argument(
        "--oracle",
        choices=("all", "literal", "view", "external"),
        default="all",
        help="Which oracle(s) to run (default: all)",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Print every passing check",
    )
    parser.add_argument(
        "--json-report",
        type=pathlib.Path,
        default=None,
        help="Optional path to write machine-readable JSON report",
    )
    args = parser.parse_args()

    binary_path = pathlib.Path(args.binary).resolve()
    if not binary_path.is_file() or not os.access(binary_path, os.X_OK):
        print(f"error: iceblood binary not executable: {binary_path}", file=sys.stderr)
        return 2

    findings: list[Finding] = []
    summary: dict[str, OracleStats] = {}

    with tempfile.TemporaryDirectory(prefix="iceblood-metamorphic-") as tmp:
        fx = DatasetFixture(str(binary_path), pathlib.Path(tmp))

        if args.oracle in ("all", "literal"):
            summary["literal"] = run_literal_oracle(
                str(binary_path), fx, findings, verbose=args.verbose
            )
        if args.oracle in ("all", "view"):
            summary["view"] = run_view_oracle(
                str(binary_path), fx, findings, verbose=args.verbose
            )
        if args.oracle in ("all", "external"):
            summary["external"] = run_external_oracle(
                str(binary_path), fx, findings, verbose=args.verbose
            )

    print("=== Metamorphic Equivalence Oracle Summary ===")
    total_passed = 0
    total_failed = 0
    total_explicit_ok = 0
    total_nul = 0
    for name, st in summary.items():
        total_passed += st.passed
        total_failed += st.failed
        total_explicit_ok += st.explicit_error_ok
        total_nul += st.nul_leaks
        extra = f", explicit_error_ok={st.explicit_error_ok}" if st.explicit_error_ok else ""
        print(
            f"  {name:10s}: passed={st.passed}, failed={st.failed}{extra}, nul_leaks={st.nul_leaks}"
        )
    print(
        f"  {'TOTAL':10s}: passed={total_passed}, failed={total_failed}, "
        f"explicit_error_ok={total_explicit_ok}, nul_leaks={total_nul}"
    )

    if findings:
        print(f"\n=== Findings ({len(findings)}) ===")
        for idx, f in enumerate(findings, 1):
            print(f"\n[{idx}] {f.oracle}/{f.case}/{f.variant} :: {f.kind}")
            print("  Baseline SQL:")
            for line in f.baseline_sql.splitlines():
                print(f"    {line}")
            print("  Variant SQL:")
            for line in f.variant_sql.splitlines():
                print(f"    {line}")
            print(f"  Expected: {f.expected}")
            print(f"  Actual:   {f.actual}")

    if args.json_report is not None:
        payload = {
            "binary": str(binary_path),
            "summary": {k: dataclasses.asdict(v) for k, v in summary.items()},
            "findings": [dataclasses.asdict(f) for f in findings],
        }
        args.json_report.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    return 0 if total_failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
