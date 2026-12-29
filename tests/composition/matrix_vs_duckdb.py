#!/usr/bin/env python3
"""Combinatorial differential matrix comparing Iceblood against DuckDB.

Usage:
    python3 tests/composition/matrix_vs_duckdb.py /path/to/iceblood [--workers N] [--json-out PATH]

Runs a deterministic Cartesian matrix across:
  - 4 contexts: default folder/memory DB, ATTACH ':memory:' AS lab; USE lab,
    CREATE SCHEMA s; USE s, and SET search_path = 's,main'
  - 10 source families (14 variants): base table, view, nested view (v2 -> v1),
    temp view, read_csv (plain, header=false+columns, hive_partitioning=true),
    read_parquet (plain, hive_partitioning=true), read_json, read_ndjson,
    glob, VALUES, unnest
  - 7 binding/composition families (27 variants): literals, SET VARIABLE / getvariable
    (scalar, list, struct, source-arg, list-source-arg), CTE, subquery argument
    (scalar WHERE/SELECT + direct arg), LATERAL (CROSS/LEFT x subquery/unnest/range),
    COLUMNS(lambda) (starts_with, ends_with, contains, regexp_matches, list_contains,
    IN, LIKE, ILIKE, length), CREATE MACRO (scalar, table, parameterized source-arg)
  - Plus a deterministic cross-composition suite covering multi-feature interactions
    (views over readers/macros/variables, search_path shadowing, variables inside
    COLUMNS lambdas, macros calling macros/variables/LATERAL, etc.).

Classifies every cell into:
  - PASS_BOTH_OK
  - PASS_BOTH_ERR
  - WRONG_RESULT         (CRITICAL: both succeeded, different rows/values/columns)
  - CRASH_OR_TIMEOUT     (CRITICAL: Iceblood crashed, timed out, or emitted malformed output)
  - SILENT_ACCEPT        (HIGH: DuckDB errored, Iceblood succeeded)
  - INTERNAL_LEAK        (HIGH: Iceblood output/error/column contains NUL byte '\\0')
  - ERROR_WHERE_DUCKDB_OK (sub-classified into 'unsupported' vs 'unexpected')
"""

from __future__ import annotations

import argparse
import collections
import concurrent.futures
import dataclasses
import datetime
import decimal
import json
import math
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import time
from typing import Any

import duckdb

QUOTED_RE = re.compile(r"""["'(),:=\[\]\\{}]|^\s|\s$""")

UNSUPPORTED_PATTERNS = (
    "not supported",
    "unsupported",
    "doesn't support",
    "does not support",
    "isn't supported",
    "is not supported",
    "not implemented",
    "can't yet",
    "cannot yet",
    "only supported",
    "outlasts the session",
)

TIMEOUT_SECONDS = 15.0


@dataclasses.dataclass(frozen=True)
class ContextSpec:
    name: str
    use_folder: bool
    setup_sql: tuple[str, ...]


@dataclasses.dataclass(frozen=True)
class SourceSpec:
    name: str
    family: str
    kind: str  # "standard", "glob", "unnest"
    setup_sql: tuple[str, ...]
    from_sql: str
    # Optional template for passing a dynamic path/list expression directly into a table function.
    # `{arg}` is replaced by an SQL expression like `getvariable('p')`, `(SELECT ...)`, or `p`.
    arg_from_template: str | None = None
    default_arg_sql: str | None = None
    list_arg_sql: str | None = None


@dataclasses.dataclass(frozen=True)
class Cell:
    suite: str  # "matrix" or "cross"
    context: str
    source: str
    binding: str
    use_folder: bool
    statements: tuple[str, ...]
    ordered: bool = False
    check_col_names: bool = False

    @property
    def cell_id(self) -> str:
        return f"{self.suite} | {self.context} | {self.source} | {self.binding}"


@dataclasses.dataclass
class CellResult:
    cell: Cell
    classification: str
    subkind: str  # "", "unsupported", "unexpected", "crash", "timeout", etc.
    detail: str
    dd_ok: bool
    ib_ok: bool
    dd_err: str | None = None
    ib_err: str | None = None
    dd_rows: Any = None
    ib_rows: Any = None
    dd_cols: list[str] | None = None
    ib_cols: list[str] | None = None


def wait_for_binary(binary: str, max_wait: float = 120.0) -> str:
    """Wait briefly if the binary is currently being built."""
    deadline = time.monotonic() + max_wait
    printed = False
    while True:
        if os.path.isfile(binary) and os.access(binary, os.X_OK):
            # Verify it is not mid-write (ETXTBSY) by checking a trivial --version call.
            try:
                p = subprocess.run([binary, "--version"], capture_output=True, timeout=5)
                if p.returncode == 0:
                    return binary
            except OSError:
                pass
        if time.monotonic() >= deadline:
            raise SystemExit(f"error: binary not executable after {max_wait:.0f}s: {binary}")
        if not printed:
            print(f"Waiting for {binary} to become executable...", file=sys.stderr, flush=True)
            printed = True
        time.sleep(1.0)


def build_fixtures(root: pathlib.Path) -> dict[str, str]:
    """Create deterministic CSV, Parquet, JSON, NDJSON, Hive, and glob fixtures."""
    root.mkdir(parents=True, exist_ok=True)

    rows = [
        (1, "x", 10, 100, "alpha"),
        (2, "x", 20, 200, "beta"),
        (3, "y", 30, 300, "gamma"),
        (4, "y", None, 400, "delta"),
    ]

    plain_csv = root / "plain.csv"
    plain_csv.write_text(
        "id,grp,amt,meta_a,meta_b\n"
        "1,x,10,100,alpha\n"
        "2,x,20,200,beta\n"
        "3,y,30,300,gamma\n"
        "4,y,,400,delta\n",
        encoding="utf-8",
    )

    noheader_csv = root / "noheader.csv"
    noheader_csv.write_text(
        "1,x,10,100,alpha\n"
        "2,x,20,200,beta\n"
        "3,y,30,300,gamma\n"
        "4,y,,400,delta\n",
        encoding="utf-8",
    )

    hive_csv = root / "hive_csv"
    (hive_csv / "grp=x").mkdir(parents=True)
    (hive_csv / "grp=y").mkdir(parents=True)
    (hive_csv / "grp=x" / "part.csv").write_text(
        "id,amt,meta_a,meta_b\n"
        "1,10,100,alpha\n"
        "2,20,200,beta\n",
        encoding="utf-8",
    )
    (hive_csv / "grp=y" / "part.csv").write_text(
        "id,amt,meta_a,meta_b\n"
        "3,30,300,gamma\n"
        "4,,400,delta\n",
        encoding="utf-8",
    )

    data_json = root / "data.json"
    json_objs = [
        {"id": r[0], "grp": r[1], "amt": r[2], "meta_a": r[3], "meta_b": r[4]}
        for r in rows
    ]
    data_json.write_text(json.dumps(json_objs), encoding="utf-8")

    data_ndjson = root / "data.ndjson"
    data_ndjson.write_text(
        "\n".join(json.dumps(obj) for obj in json_objs) + "\n",
        encoding="utf-8",
    )

    plain_parquet = root / "plain.parquet"
    hive_pq = root / "hive_pq"
    (hive_pq / "grp=x").mkdir(parents=True)
    (hive_pq / "grp=y").mkdir(parents=True)

    con = duckdb.connect(":memory:")
    try:
        con.execute(
            "CREATE TABLE tmp (id INT, grp VARCHAR, amt INT, meta_a INT, meta_b VARCHAR);"
            "INSERT INTO tmp VALUES "
            "(1, 'x', 10, 100, 'alpha'),"
            "(2, 'x', 20, 200, 'beta'),"
            "(3, 'y', 30, 300, 'gamma'),"
            "(4, 'y', NULL, 400, 'delta');"
        )
        con.execute(f"COPY tmp TO '{plain_parquet}' (FORMAT PARQUET)")
        con.execute(
            f"COPY (SELECT id, amt, meta_a, meta_b FROM tmp WHERE grp = 'x') "
            f"TO '{hive_pq / 'grp=x' / 'part.parquet'}' (FORMAT PARQUET)"
        )
        con.execute(
            f"COPY (SELECT id, amt, meta_a, meta_b FROM tmp WHERE grp = 'y') "
            f"TO '{hive_pq / 'grp=y' / 'part.parquet'}' (FORMAT PARQUET)"
        )
    finally:
        con.close()

    glob_dir = root / "glob_dir"
    glob_dir.mkdir(parents=True)
    for fname, val in [("a_1.csv", 1), ("b_2.csv", 2), ("c_3.csv", 3)]:
        (glob_dir / fname).write_text(f"v\n{val}\n", encoding="utf-8")

    return {
        "root": str(root),
        "plain_csv": str(plain_csv),
        "noheader_csv": str(noheader_csv),
        "hive_csv_glob": str(hive_csv / "grp=*" / "part.csv"),
        "plain_parquet": str(plain_parquet),
        "hive_pq_glob": str(hive_pq / "grp=*" / "part.parquet"),
        "data_json": str(data_json),
        "data_ndjson": str(data_ndjson),
        "glob_pattern": str(glob_dir / "*.csv"),
    }


def make_contexts() -> list[ContextSpec]:
    return [
        ContextSpec(
            name="default_db",
            use_folder=True,
            setup_sql=(),
        ),
        ContextSpec(
            name="attach_memory",
            use_folder=False,
            setup_sql=(
                "ATTACH ':memory:' AS lab",
                "USE lab",
            ),
        ),
        ContextSpec(
            name="custom_schema",
            use_folder=True,
            setup_sql=(
                "CREATE SCHEMA s",
                "USE s",
            ),
        ),
        ContextSpec(
            name="search_path",
            use_folder=True,
            setup_sql=(
                "CREATE SCHEMA s",
                "SET search_path = 's,main'",
            ),
        ),
    ]


BASE_TABLE_DDL = (
    "CREATE TABLE base_t (id INT, grp VARCHAR, amt INT, meta_a INT, meta_b VARCHAR)",
    "INSERT INTO base_t VALUES "
    "(1, 'x', 10, 100, 'alpha'), "
    "(2, 'x', 20, 200, 'beta'), "
    "(3, 'y', 30, 300, 'gamma'), "
    "(4, 'y', NULL, 400, 'delta')",
)


def make_sources(fx: dict[str, str]) -> list[SourceSpec]:
    nohdr_cols = "{'id': 'INT', 'grp': 'VARCHAR', 'amt': 'INT', 'meta_a': 'INT', 'meta_b': 'VARCHAR'}"
    return [
        SourceSpec(
            name="base_table",
            family="base_table",
            kind="standard",
            setup_sql=(
                "CREATE TABLE src (id INT, grp VARCHAR, amt INT, meta_a INT, meta_b VARCHAR)",
                "INSERT INTO src VALUES "
                "(1, 'x', 10, 100, 'alpha'), "
                "(2, 'x', 20, 200, 'beta'), "
                "(3, 'y', 30, 300, 'gamma'), "
                "(4, 'y', NULL, 400, 'delta')",
            ),
            from_sql="src",
        ),
        SourceSpec(
            name="view",
            family="view",
            kind="standard",
            setup_sql=(
                *BASE_TABLE_DDL,
                "CREATE VIEW src AS SELECT id, grp, amt, meta_a, meta_b FROM base_t WHERE id >= 1",
            ),
            from_sql="src",
        ),
        SourceSpec(
            name="nested_view",
            family="nested_view",
            kind="standard",
            setup_sql=(
                *BASE_TABLE_DDL,
                "CREATE VIEW v1 AS SELECT id, grp, amt, meta_a, meta_b FROM base_t WHERE id <= 4",
                "CREATE VIEW v2 AS SELECT id, grp, amt, meta_a, meta_b FROM v1 WHERE id >= 1",
            ),
            from_sql="v2",
        ),
        SourceSpec(
            name="temp_view",
            family="temp_view",
            kind="standard",
            setup_sql=(
                *BASE_TABLE_DDL,
                "CREATE TEMP VIEW src AS SELECT id, grp, amt, meta_a, meta_b FROM base_t",
            ),
            from_sql="src",
        ),
        SourceSpec(
            name="read_csv_plain",
            family="read_csv",
            kind="standard",
            setup_sql=(),
            from_sql=f"read_csv('{fx['plain_csv']}')",
            arg_from_template="read_csv({arg})",
            default_arg_sql=f"'{fx['plain_csv']}'",
            list_arg_sql=f"['{fx['plain_csv']}']",
        ),
        SourceSpec(
            name="read_csv_noheader_cols",
            family="read_csv",
            kind="standard",
            setup_sql=(),
            from_sql=f"read_csv('{fx['noheader_csv']}', header = false, columns = {nohdr_cols})",
            arg_from_template=f"read_csv({{arg}}, header = false, columns = {nohdr_cols})",
            default_arg_sql=f"'{fx['noheader_csv']}'",
            list_arg_sql=f"['{fx['noheader_csv']}']",
        ),
        SourceSpec(
            name="read_csv_hive",
            family="read_csv",
            kind="standard",
            setup_sql=(),
            from_sql=f"read_csv('{fx['hive_csv_glob']}', hive_partitioning = true)",
            arg_from_template="read_csv({arg}, hive_partitioning = true)",
            default_arg_sql=f"'{fx['hive_csv_glob']}'",
            list_arg_sql=f"['{fx['hive_csv_glob']}']",
        ),
        SourceSpec(
            name="read_parquet_plain",
            family="read_parquet",
            kind="standard",
            setup_sql=(),
            from_sql=f"read_parquet('{fx['plain_parquet']}')",
            arg_from_template="read_parquet({arg})",
            default_arg_sql=f"'{fx['plain_parquet']}'",
            list_arg_sql=f"['{fx['plain_parquet']}']",
        ),
        SourceSpec(
            name="read_parquet_hive",
            family="read_parquet",
            kind="standard",
            setup_sql=(),
            from_sql=f"read_parquet('{fx['hive_pq_glob']}', hive_partitioning = true)",
            arg_from_template="read_parquet({arg}, hive_partitioning = true)",
            default_arg_sql=f"'{fx['hive_pq_glob']}'",
            list_arg_sql=f"['{fx['hive_pq_glob']}']",
        ),
        SourceSpec(
            name="read_json",
            family="read_json",
            kind="standard",
            setup_sql=(),
            from_sql=f"read_json('{fx['data_json']}')",
            arg_from_template="read_json({arg})",
            default_arg_sql=f"'{fx['data_json']}'",
            list_arg_sql=f"['{fx['data_json']}']",
        ),
        SourceSpec(
            name="read_ndjson",
            family="read_ndjson",
            kind="standard",
            setup_sql=(),
            from_sql=f"read_ndjson('{fx['data_ndjson']}')",
            arg_from_template="read_ndjson({arg})",
            default_arg_sql=f"'{fx['data_ndjson']}'",
            list_arg_sql=f"['{fx['data_ndjson']}']",
        ),
        SourceSpec(
            name="glob",
            family="glob",
            kind="glob",
            setup_sql=(),
            from_sql=f"glob('{fx['glob_pattern']}')",
            arg_from_template="glob({arg})",
            default_arg_sql=f"'{fx['glob_pattern']}'",
            list_arg_sql=f"['{fx['glob_pattern']}']",
        ),
        SourceSpec(
            name="values",
            family="values",
            kind="standard",
            setup_sql=(),
            from_sql=(
                "(VALUES "
                "(1, 'x', 10, 100, 'alpha'), "
                "(2, 'x', 20, 200, 'beta'), "
                "(3, 'y', 30, 300, 'gamma'), "
                "(4, 'y', NULL, 400, 'delta')"
                ") AS vals(id, grp, amt, meta_a, meta_b)"
            ),
        ),
        SourceSpec(
            name="unnest",
            family="unnest",
            kind="unnest",
            setup_sql=(),
            from_sql="unnest([1, 2, 3, 4]) AS un(id)",
            arg_from_template="unnest({arg}) AS un(id)",
            default_arg_sql="[1, 2, 3, 4]",
            list_arg_sql="[1, 2, 3, 4]",
        ),
    ]


def _alias_from(src: SourceSpec, alias: str = "t") -> str:
    """Wrap or alias a FROM source cleanly (avoiding double alias on VALUES/unnest)."""
    if src.name in ("values", "unnest"):
        return f"(SELECT * FROM {src.from_sql}) AS {alias}"
    return f"{src.from_sql} AS {alias}"


def build_binding_statements(src: SourceSpec, binding: str) -> tuple[tuple[str, ...], bool, bool]:
    """Return (extra_statements, ordered, check_col_names) for (src, binding)."""
    f = src.from_sql
    fa = _alias_from(src, "t")
    kind = src.kind

    # 1. Literals
    if binding == "literal":
        if kind == "standard":
            return (f"SELECT id, grp, amt, meta_a, meta_b FROM {f} WHERE id >= 2 AND grp = 'y'",), False, False
        if kind == "glob":
            return (f"SELECT file FROM {f} WHERE file LIKE '%b_2.csv' OR file LIKE '%c_3.csv'",), False, False
        return (f"SELECT id FROM {f} WHERE id >= 2",), False, False

    # 2. SET VARIABLE / getvariable (scalar, list, struct, direct source arg, list source arg)
    if binding == "var_scalar":
        if kind == "standard":
            return (
                "SET VARIABLE v_min = 2",
                "SET VARIABLE v_grp = 'y'",
                f"SELECT id, grp, amt FROM {f} WHERE id >= getvariable('v_min') AND grp = getvariable('v_grp')",
            ), False, False
        if kind == "glob":
            return (
                "SET VARIABLE v_pat = '%a_1.csv'",
                f"SELECT file FROM {f} WHERE file LIKE getvariable('v_pat')",
            ), False, False
        return (
            "SET VARIABLE v_min = 3",
            f"SELECT id FROM {f} WHERE id >= getvariable('v_min')",
        ), False, False

    if binding == "var_list":
        if kind == "standard":
            return (
                "SET VARIABLE v_ids = [1, 3]",
                f"SELECT id, grp, amt FROM {f} WHERE list_contains(getvariable('v_ids'), id)",
            ), False, False
        if kind == "glob":
            return (
                "SET VARIABLE v_names = ['a_1.csv', 'c_3.csv']",
                f"SELECT file FROM {f} WHERE list_contains(getvariable('v_names'), regexp_extract(file, '[^/]+$'))",
            ), False, False
        return (
            "SET VARIABLE v_ids = [2, 4]",
            f"SELECT id FROM {f} WHERE list_contains(getvariable('v_ids'), id)",
        ), False, False

    if binding == "var_struct":
        if kind == "standard":
            return (
                "SET VARIABLE v_cfg = {'min_id': 2, 'tag': 'ok'}",
                f"SELECT id, grp, getvariable('v_cfg').tag AS cfg_tag FROM {f} WHERE id >= getvariable('v_cfg').min_id",
            ), False, False
        if kind == "glob":
            return (
                "SET VARIABLE v_cfg = {'pat': '%b_2.csv', 'tag': 'ok'}",
                f"SELECT file, getvariable('v_cfg').tag AS cfg_tag FROM {f} WHERE file LIKE getvariable('v_cfg').pat",
            ), False, False
        return (
            "SET VARIABLE v_cfg = {'min_id': 2, 'tag': 'ok'}",
            f"SELECT id, getvariable('v_cfg').tag AS cfg_tag FROM {f} WHERE id >= getvariable('v_cfg').min_id",
        ), False, False

    if binding == "var_source_arg":
        if src.arg_from_template and src.default_arg_sql:
            dyn_from = src.arg_from_template.replace("{arg}", "getvariable('v_arg')")
            proj = "file" if kind == "glob" else ("id" if kind == "unnest" else "id, grp, amt")
            return (
                f"SET VARIABLE v_arg = {src.default_arg_sql}",
                f"SELECT {proj} FROM {dyn_from}",
            ), False, False
        return (
            "SET VARIABLE v_lo = 2",
            "SET VARIABLE v_hi = 3",
            f"SELECT id, grp, amt FROM {f} WHERE id BETWEEN getvariable('v_lo') AND getvariable('v_hi')",
        ), False, False

    if binding == "var_list_source_arg":
        if src.arg_from_template and src.list_arg_sql:
            if kind == "glob":
                dyn_from = src.arg_from_template.replace("{arg}", "getvariable('v_list')[1]")
                return (
                    f"SET VARIABLE v_list = {src.list_arg_sql}",
                    f"SELECT file FROM {dyn_from}",
                ), False, False
            dyn_from = src.arg_from_template.replace("{arg}", "getvariable('v_list')")
            proj = "id" if kind == "unnest" else "id, grp, amt"
            return (
                f"SET VARIABLE v_list = {src.list_arg_sql}",
                f"SELECT {proj} FROM {dyn_from}",
            ), False, False
        return (
            "SET VARIABLE v_grps = ['x', 'z']",
            f"SELECT id, grp, amt FROM {f} WHERE list_contains(getvariable('v_grps'), grp)",
        ), False, False

    # 3. CTE
    if binding == "cte":
        if kind == "standard":
            return (
                f"WITH c1 AS (SELECT id, grp, amt, meta_a FROM {f}), "
                "c2 AS (SELECT id, grp, coalesce(amt, 0) + meta_a AS total FROM c1 WHERE id >= 2) "
                "SELECT id, grp, total FROM c2",
            ), False, False
        if kind == "glob":
            return (
                f"WITH c1 AS (SELECT file FROM {f}), "
                "c2 AS (SELECT file, length(file) AS flen FROM c1) "
                "SELECT file, flen FROM c2",
            ), False, False
        return (
            f"WITH c1 AS (SELECT id FROM {f}), "
            "c2 AS (SELECT id, id * 10 AS scaled FROM c1 WHERE id >= 2) "
            "SELECT id, scaled FROM c2",
        ), False, False

    # 4. Subquery argument (scalar WHERE/SELECT + direct table-function arg)
    if binding == "subquery_scalar":
        if kind == "standard":
            return (
                f"SELECT id, grp, (SELECT max(id) FROM {f}) AS mx "
                f"FROM {f} WHERE id >= (SELECT min(id) + 1 FROM {f})",
            ), False, False
        if kind == "glob":
            return (
                f"SELECT file, (SELECT count(*) FROM {f}) AS cnt "
                f"FROM {f} WHERE file >= (SELECT min(file) FROM {f})",
            ), False, False
        return (
            f"SELECT id, (SELECT max(id) FROM {f}) AS mx "
            f"FROM {f} WHERE id >= (SELECT min(id) + 1 FROM {f})",
        ), False, False

    if binding == "subquery_direct_arg":
        if src.arg_from_template and src.default_arg_sql:
            # Note: DuckDB rejects subqueries in file/glob table functions (tests SILENT_ACCEPT),
            # while accepting subqueries in unnest((SELECT [1,2,3,4])).
            dyn_from = src.arg_from_template.replace("{arg}", f"(SELECT {src.default_arg_sql})")
            proj = "file" if kind == "glob" else ("id" if kind == "unnest" else "id, grp")
            return (f"SELECT {proj} FROM {dyn_from}",), False, False
        return (
            f"SET VARIABLE v_sub = (SELECT max(id) - 1 FROM {f})",
            f"SELECT id, grp FROM {f} WHERE id >= getvariable('v_sub')",
        ), False, False

    # 5. LATERAL (CROSS / LEFT x subquery / unnest / range)
    if binding == "lateral_cross_subquery":
        if kind == "standard":
            return (
                f"SELECT t.id, l.scaled, l.tag FROM {fa} "
                "CROSS JOIN LATERAL (SELECT t.id * 10 AS scaled, t.grp || '_lat' AS tag) AS l",
            ), False, False
        if kind == "glob":
            return (
                f"SELECT t.file, l.tag FROM {fa} "
                "CROSS JOIN LATERAL (SELECT t.file || '_lat' AS tag) AS l",
            ), False, False
        return (
            f"SELECT t.id, l.scaled FROM {fa} "
            "CROSS JOIN LATERAL (SELECT t.id * 10 AS scaled) AS l",
        ), False, False

    if binding == "lateral_left_subquery":
        if kind == "standard":
            return (
                f"SELECT t.id, l.scaled FROM {fa} "
                "LEFT JOIN LATERAL (SELECT t.id * 10 AS scaled WHERE t.id > 2) AS l ON true",
            ), False, False
        if kind == "glob":
            return (
                f"SELECT t.file, l.hit FROM {fa} "
                "LEFT JOIN LATERAL (SELECT 1 AS hit WHERE t.file LIKE '%b_2.csv') AS l ON true",
            ), False, False
        return (
            f"SELECT t.id, l.scaled FROM {fa} "
            "LEFT JOIN LATERAL (SELECT t.id * 10 AS scaled WHERE t.id > 2) AS l ON true",
        ), False, False

    if binding == "lateral_cross_unnest":
        if kind == "glob":
            return (
                f"SELECT t.file, u.v FROM {fa} "
                "CROSS JOIN LATERAL unnest([t.file, 'extra']) AS u(v)",
            ), False, False
        return (
            f"SELECT t.id, u.v FROM {fa} "
            "CROSS JOIN LATERAL unnest([t.id, t.id + 100]) AS u(v)",
        ), False, False

    if binding == "lateral_left_unnest":
        if kind == "glob":
            return (
                f"SELECT t.file, u.v FROM {fa} "
                "LEFT JOIN LATERAL unnest(CASE WHEN t.file LIKE '%b_2.csv' THEN [t.file] ELSE [] END) AS u(v) ON true",
            ), False, False
        return (
            f"SELECT t.id, u.v FROM {fa} "
            "LEFT JOIN LATERAL unnest(CASE WHEN t.id > 2 THEN [t.id, t.id + 10] ELSE [] END) AS u(v) ON true",
        ), False, False

    if binding == "lateral_cross_range":
        if kind == "glob":
            return (
                f"SELECT t.file, r.n FROM {fa} "
                "CROSS JOIN LATERAL range(0, CASE WHEN t.file LIKE '%a_1.csv' THEN 2 ELSE 1 END) AS r(n)",
            ), False, False
        return (
            f"SELECT t.id, r.n FROM {fa} "
            "CROSS JOIN LATERAL range(0, t.id) AS r(n)",
        ), False, False

    if binding == "lateral_left_range":
        if kind == "glob":
            return (
                f"SELECT t.file, r.n FROM {fa} "
                "LEFT JOIN LATERAL range(0, CASE WHEN t.file LIKE '%b_2.csv' THEN 2 ELSE 0 END) AS r(n) ON true",
            ), False, False
        return (
            f"SELECT t.id, r.n FROM {fa} "
            "LEFT JOIN LATERAL range(0, CASE WHEN t.id > 2 THEN t.id - 1 ELSE 0 END) AS r(n) ON true",
        ), False, False

    # 6. COLUMNS(lambda) — all 9 predicates
    if binding.startswith("columns_"):
        preds_standard = {
            "columns_starts_with": "starts_with(c, 'meta_')",
            "columns_ends_with": "ends_with(c, '_a') OR ends_with(c, 'id')",
            "columns_contains": "contains(c, 'm')",
            "columns_regexp_matches": "regexp_matches(c, '^(id|meta_.*)$')",
            "columns_list_contains": "list_contains(['id', 'grp', 'meta_a'], c)",
            "columns_in": "c IN ('id', 'amt', 'meta_b')",
            "columns_like": "c LIKE 'meta_%'",
            "columns_ilike": "c ILIKE 'META_%'",
            "columns_length": "length(c) <= 3",
        }
        preds_glob = {
            "columns_starts_with": "starts_with(c, 'fi')",
            "columns_ends_with": "ends_with(c, 'le')",
            "columns_contains": "contains(c, 'il')",
            "columns_regexp_matches": "regexp_matches(c, '^f.*e$')",
            "columns_list_contains": "list_contains(['file', 'other'], c)",
            "columns_in": "c IN ('file', 'other')",
            "columns_like": "c LIKE 'f%e'",
            "columns_ilike": "c ILIKE 'F%E'",
            "columns_length": "length(c) = 4",
        }
        preds_unnest = {
            "columns_starts_with": "starts_with(c, 'i')",
            "columns_ends_with": "ends_with(c, 'd')",
            "columns_contains": "contains(c, 'i')",
            "columns_regexp_matches": "regexp_matches(c, '^i.$')",
            "columns_list_contains": "list_contains(['id', 'other'], c)",
            "columns_in": "c IN ('id', 'other')",
            "columns_like": "c LIKE 'i_'",
            "columns_ilike": "c ILIKE 'I_'",
            "columns_length": "length(c) = 2",
        }
        pred_map = preds_standard if kind == "standard" else (preds_glob if kind == "glob" else preds_unnest)
        pred = pred_map[binding]
        return (f"SELECT COLUMNS(lambda c: {pred}) FROM {f}",), False, True

    # 7. CREATE MACRO (scalar, table, parameterized source arg)
    if binding == "macro_scalar":
        if kind == "standard":
            return (
                "CREATE MACRO bump(x, k) AS coalesce(x, 0) + k",
                f"SELECT id, bump(amt, 5) AS bumped FROM {f}",
            ), False, False
        if kind == "glob":
            return (
                "CREATE MACRO tag_f(x) AS x || '_m'",
                f"SELECT tag_f(file) AS tagged FROM {f}",
            ), False, False
        return (
            "CREATE MACRO bump(x, k) AS x + k",
            f"SELECT id, bump(id, 5) AS bumped FROM {f}",
        ), False, False

    if binding == "macro_table":
        if kind == "standard":
            return (
                f"CREATE MACRO m_src(lo) AS TABLE SELECT id, grp, amt FROM {f} WHERE id >= lo",
                "SELECT id, grp, amt FROM m_src(2)",
            ), False, False
        if kind == "glob":
            return (
                f"CREATE MACRO m_src(pat) AS TABLE SELECT file FROM {f} WHERE file LIKE pat",
                "SELECT file FROM m_src('%b_2.csv')",
            ), False, False
        return (
            f"CREATE MACRO m_src(lo) AS TABLE SELECT id FROM {f} WHERE id >= lo",
            "SELECT id FROM m_src(2)",
        ), False, False

    if binding == "macro_source_arg":
        if src.arg_from_template and src.default_arg_sql:
            dyn_from = src.arg_from_template.replace("{arg}", "p")
            proj = "file" if kind == "glob" else ("id" if kind == "unnest" else "id, grp, amt")
            return (
                f"CREATE MACRO m_read(p) AS TABLE SELECT {proj} FROM {dyn_from}",
                f"SELECT {proj} FROM m_read({src.default_arg_sql})",
            ), False, False
        return (
            f"CREATE MACRO m_filt(lo) AS TABLE SELECT id, grp FROM {f} WHERE id >= lo",
            "WITH c AS (SELECT * FROM m_filt(3)) SELECT id, grp FROM c",
        ), False, False

    raise ValueError(f"unknown binding: {binding}")


BINDINGS = [
    "literal",
    "var_scalar",
    "var_list",
    "var_struct",
    "var_source_arg",
    "var_list_source_arg",
    "cte",
    "subquery_scalar",
    "subquery_direct_arg",
    "lateral_cross_subquery",
    "lateral_left_subquery",
    "lateral_cross_unnest",
    "lateral_left_unnest",
    "lateral_cross_range",
    "lateral_left_range",
    "columns_starts_with",
    "columns_ends_with",
    "columns_contains",
    "columns_regexp_matches",
    "columns_list_contains",
    "columns_in",
    "columns_like",
    "columns_ilike",
    "columns_length",
    "macro_scalar",
    "macro_table",
    "macro_source_arg",
]


def build_cross_composition_cells(fx: dict[str, str]) -> list[Cell]:
    """Additional targeted cross-feature composition & negative/edge-case tests."""
    cells: list[Cell] = []

    def add(ctx: str, src: str, binding: str, use_folder: bool, stmts: list[str], ordered: bool = False, check_col_names: bool = False):
        cells.append(
            Cell(
                suite="cross",
                context=ctx,
                source=src,
                binding=binding,
                use_folder=use_folder,
                statements=tuple(stmts),
                ordered=ordered,
                check_col_names=check_col_names,
            )
        )

    # 1. Views & temp views over file/table-function sources + variables/macros/COLUMNS
    add("default_db", "view_over_csv", "view_plus_var", True, [
        f"CREATE VIEW v_csv AS SELECT id, grp, amt, meta_a, meta_b FROM read_csv('{fx['plain_csv']}')",
        "SET VARIABLE v = 2",
        "SELECT id, grp FROM v_csv WHERE id >= getvariable('v')",
    ])
    add("default_db", "view_over_parquet", "view_plus_columns", True, [
        f"CREATE VIEW v_pq AS SELECT * FROM read_parquet('{fx['plain_parquet']}')",
        "SELECT COLUMNS(lambda c: starts_with(c, 'meta_')) FROM v_pq",
    ], check_col_names=True)
    add("default_db", "view_over_json", "view_plus_lateral", True, [
        f"CREATE VIEW v_js AS SELECT * FROM read_json('{fx['data_json']}')",
        "SELECT v.id, u.x FROM v_js AS v CROSS JOIN LATERAL unnest([v.id, v.meta_a]) AS u(x)",
    ])
    add("default_db", "view_over_glob", "view_plus_macro", True, [
        f"CREATE VIEW v_gl AS SELECT file FROM glob('{fx['glob_pattern']}')",
        "CREATE MACRO fbase(p) AS regexp_extract(p, '[^/]+$')",
        "SELECT fbase(file) AS name FROM v_gl",
    ])
    add("default_db", "temp_view_over_var_csv", "temp_view_plus_var", True, [
        f"SET VARIABLE p = '{fx['plain_csv']}'",
        "CREATE TEMP VIEW tv AS SELECT id, grp FROM read_csv(getvariable('p'))",
        "SELECT id, grp FROM tv WHERE id > 1",
    ])
    add("attach_memory", "temp_view_over_lab", "attach_plus_temp_view", False, [
        "ATTACH ':memory:' AS lab",
        "USE lab",
        "CREATE TABLE t (id INT, grp VARCHAR)",
        "INSERT INTO t VALUES (1, 'a'), (2, 'b')",
        "CREATE TEMP VIEW tv AS SELECT id, grp FROM t WHERE id = 2",
        "SELECT * FROM tv",
    ])
    add("attach_memory", "nested_view_cross_schema", "attach_plus_search_path", False, [
        "ATTACH ':memory:' AS lab",
        "USE lab",
        "CREATE SCHEMA s",
        "CREATE TABLE s.t (id INT, val VARCHAR)",
        "INSERT INTO s.t VALUES (1, 'from_s')",
        "CREATE TABLE main.t (id INT, val VARCHAR)",
        "INSERT INTO main.t VALUES (1, 'from_main')",
        "SET search_path = 's,main'",
        "SELECT * FROM t",
    ])

    # 2. search_path shadowing across tables, views, macros
    add("search_path", "table_shadow", "s_wins_over_main", True, [
        "CREATE SCHEMA s",
        "CREATE TABLE main.t (id INT, src VARCHAR)",
        "INSERT INTO main.t VALUES (1, 'main')",
        "CREATE TABLE s.t (id INT, src VARCHAR)",
        "INSERT INTO s.t VALUES (1, 's')",
        "SET search_path = 's,main'",
        "SELECT * FROM t",
    ])
    add("search_path", "view_shadow", "s_view_wins_over_main_table", True, [
        "CREATE SCHEMA s",
        "CREATE TABLE main.t (id INT, src VARCHAR)",
        "INSERT INTO main.t VALUES (1, 'main_tbl')",
        "CREATE VIEW s.t AS SELECT 2 AS id, 's_view' AS src",
        "SET search_path = 's,main'",
        "SELECT * FROM t",
    ])
    add("search_path", "fallback_to_main", "main_table_visible", True, [
        "CREATE SCHEMA s",
        "CREATE TABLE main.only_main (id INT)",
        "INSERT INTO main.only_main VALUES (42)",
        "SET search_path = 's,main'",
        "SELECT * FROM only_main",
    ])
    add("search_path", "macro_shadow", "s_macro_wins_over_main", True, [
        "CREATE SCHEMA s",
        "CREATE MACRO main.pick() AS 'from_main'",
        "CREATE MACRO s.pick() AS 'from_s'",
        "SET search_path = 's,main'",
        "SELECT pick()",
    ])
    add("search_path", "table_macro_fallback", "main_table_macro_visible", True, [
        "CREATE SCHEMA s",
        "CREATE MACRO main.mt(n) AS TABLE SELECT n * 2 AS v",
        "SET search_path = 's,main'",
        "SELECT * FROM mt(21)",
    ])
    add("search_path", "view_referencing_unqualified", "view_binding_stability", True, [
        "CREATE SCHEMA s",
        "CREATE TABLE s.t (id INT, src VARCHAR)",
        "INSERT INTO s.t VALUES (1, 's')",
        "CREATE TABLE main.t (id INT, src VARCHAR)",
        "INSERT INTO main.t VALUES (2, 'main')",
        "SET search_path = 's,main'",
        "CREATE VIEW s.v AS SELECT * FROM t",
        "SET search_path = 'main'",
        "SELECT * FROM s.v",
    ])

    # 3. COLUMNS(lambda) deep compositions
    add("default_db", "base_table", "columns_with_var_list", True, [
        *BASE_TABLE_DDL,
        "SET VARIABLE wanted = ['id', 'meta_a']",
        "SELECT COLUMNS(lambda c: list_contains(getvariable('wanted'), c)) FROM base_t",
    ], check_col_names=True)
    add("default_db", "base_table", "columns_in_cte", True, [
        *BASE_TABLE_DDL,
        "WITH c AS (SELECT COLUMNS(lambda x: starts_with(x, 'meta_') OR x = 'id') FROM base_t) SELECT * FROM c",
    ], check_col_names=True)
    add("default_db", "base_table", "columns_in_view", True, [
        *BASE_TABLE_DDL,
        "CREATE VIEW v_cols AS SELECT COLUMNS(lambda c: c LIKE 'meta_%' OR c = 'id') FROM base_t",
        "SELECT * FROM v_cols",
    ], check_col_names=True)
    add("default_db", "base_table", "columns_in_table_macro", True, [
        *BASE_TABLE_DDL,
        "CREATE MACRO m_cols() AS TABLE SELECT COLUMNS(lambda c: c IN ('id', 'meta_a')) FROM base_t",
        "SELECT * FROM m_cols()",
    ], check_col_names=True)
    add("default_db", "base_table", "columns_with_expr_and_agg", True, [
        *BASE_TABLE_DDL,
        "SELECT sum(COLUMNS(lambda c: c IN ('id', 'amt', 'meta_a'))) FROM base_t",
    ])
    add("default_db", "base_table", "columns_with_scalar_macro", True, [
        *BASE_TABLE_DDL,
        "CREATE MACRO dbl(x) AS coalesce(x, 0) * 2",
        "SELECT dbl(COLUMNS(lambda c: c IN ('id', 'amt', 'meta_a'))) FROM base_t",
    ])
    add("default_db", "read_parquet_hive", "columns_over_hive_parquet_cte", True, [
        f"WITH h AS (SELECT * FROM read_parquet('{fx['hive_pq_glob']}', hive_partitioning = true)) "
        "SELECT COLUMNS(lambda c: c IN ('id', 'grp', 'meta_a')) FROM h",
    ], check_col_names=True)

    # 4. Macro + Variable + CTE + LATERAL compositions
    add("default_db", "base_table", "macro_calling_getvariable", True, [
        *BASE_TABLE_DDL,
        "SET VARIABLE k = 100",
        "CREATE MACRO add_k(x) AS x + getvariable('k')",
        "SELECT id, add_k(id) AS v FROM base_t",
    ])
    add("default_db", "base_table", "table_macro_calling_getvariable", True, [
        *BASE_TABLE_DDL,
        "SET VARIABLE min_id = 3",
        "CREATE MACRO big_rows() AS TABLE SELECT id, grp FROM base_t WHERE id >= getvariable('min_id')",
        "SELECT * FROM big_rows()",
    ])
    add("default_db", "base_table", "nested_scalar_macros", True, [
        *BASE_TABLE_DDL,
        "CREATE MACRO f1(x) AS x + 1",
        "CREATE MACRO f2(x) AS f1(x) * 10",
        "SELECT id, f2(id) AS v FROM base_t",
    ])
    add("default_db", "base_table", "nested_table_macros", True, [
        *BASE_TABLE_DDL,
        "CREATE MACRO m1(lo) AS TABLE SELECT id, grp, amt FROM base_t WHERE id >= lo",
        "CREATE MACRO m2(lo, g) AS TABLE SELECT id, amt FROM m1(lo) WHERE grp = g",
        "SELECT * FROM m2(2, 'y')",
    ])
    add("default_db", "base_table", "lateral_calling_scalar_macro", True, [
        *BASE_TABLE_DDL,
        "CREATE MACRO triple(x) AS x * 3",
        "SELECT b.id, l.v FROM base_t AS b CROSS JOIN LATERAL (SELECT triple(b.id) AS v) AS l",
    ])
    add("default_db", "base_table", "lateral_calling_table_macro", True, [
        *BASE_TABLE_DDL,
        "CREATE MACRO expand_id(x) AS TABLE SELECT unnest([x, x + 10]) AS e",
        "SELECT b.id, l.e FROM base_t AS b CROSS JOIN LATERAL expand_id(b.id) AS l",
    ])
    add("default_db", "read_csv_plain", "scalar_macro_as_csv_path", True, [
        f"CREATE MACRO csv_path() AS '{fx['plain_csv']}'",
        "SELECT id, grp FROM read_csv(csv_path())",
    ])
    add("default_db", "read_parquet_plain", "scalar_macro_as_parquet_path", True, [
        f"CREATE MACRO pq_path() AS '{fx['plain_parquet']}'",
        "SELECT id, grp FROM read_parquet(pq_path())",
    ])
    add("default_db", "glob", "scalar_macro_as_glob_pattern", True, [
        f"CREATE MACRO gpat() AS '{fx['glob_pattern']}'",
        "SELECT file FROM glob(gpat())",
    ])
    add("default_db", "read_csv_noheader_cols", "var_struct_as_csv_columns_opt", True, [
        "SET VARIABLE cols = {'id': 'INT', 'grp': 'VARCHAR', 'amt': 'INT', 'meta_a': 'INT', 'meta_b': 'VARCHAR'}",
        f"SELECT id, grp, amt FROM read_csv('{fx['noheader_csv']}', header = false, columns = getvariable('cols'))",
    ])
    add("default_db", "base_table", "cte_plus_lateral_plus_var", True, [
        *BASE_TABLE_DDL,
        "SET VARIABLE mult = 5",
        "WITH c AS (SELECT id, grp FROM base_t WHERE id <= 3) "
        "SELECT c.id, r.n, r.n * getvariable('mult') AS scaled "
        "FROM c LEFT JOIN LATERAL range(0, c.id - 1) AS r(n) ON true",
    ])
    add("custom_schema", "nested_view", "schema_macro_over_nested_view", True, [
        "CREATE SCHEMA s",
        "USE s",
        *BASE_TABLE_DDL,
        "CREATE VIEW v1 AS SELECT id, grp, amt FROM base_t",
        "CREATE VIEW v2 AS SELECT id, grp, amt FROM v1 WHERE id >= 2",
        "CREATE MACRO m_v2(g) AS TABLE SELECT id, amt FROM v2 WHERE grp = g",
        "SELECT * FROM m_v2('y')",
    ])
    add("attach_memory", "base_table", "attach_macro_and_var_and_columns", False, [
        "ATTACH ':memory:' AS lab",
        "USE lab",
        *BASE_TABLE_DDL,
        "SET VARIABLE lo = 2",
        "CREATE MACRO m_lab(x) AS x * 2",
        "SELECT m_lab(id) AS doubled, COLUMNS(lambda c: starts_with(c, 'meta_')) FROM base_t WHERE id >= getvariable('lo')",
    ])

    # 5. Macro scoping across USE <schema>, ATTACH/USE <catalog>, SET search_path, and DROP MACRO
    add("custom_schema", "macro_scope", "macro_use_s_overwritten_by_main", True, [
        "CREATE SCHEMA s",
        "USE s",
        "CREATE MACRO f() AS 'from_s'",
        "CREATE OR REPLACE MACRO main.f() AS 'from_main'",
        "SELECT f()",
    ])
    add("custom_schema", "macro_scope", "table_macro_use_s_overwritten_by_main", True, [
        "CREATE SCHEMA s",
        "USE s",
        "CREATE MACRO tm() AS TABLE SELECT 'from_s' AS v",
        "CREATE OR REPLACE MACRO main.tm() AS TABLE SELECT 'from_main' AS v",
        "SELECT * FROM tm()",
    ])
    add("search_path", "macro_scope", "macro_search_path_overwritten_by_main", True, [
        "CREATE SCHEMA s",
        "SET search_path = 's,main'",
        "CREATE MACRO f() AS 'from_s'",
        "CREATE OR REPLACE MACRO main.f() AS 'from_main'",
        "SELECT f()",
    ])
    add("attach_memory", "macro_scope", "macro_attach_lab_overwritten_by_lab2", False, [
        "ATTACH ':memory:' AS lab1",
        "ATTACH ':memory:' AS lab2",
        "USE lab1",
        "CREATE MACRO f() AS 'from_lab1'",
        "USE lab2",
        "CREATE OR REPLACE MACRO f() AS 'from_lab2'",
        "USE lab1",
        "SELECT f()",
    ])
    add("custom_schema", "macro_scope", "macro_use_s_duckdb_functions", True, [
        "CREATE SCHEMA s",
        "USE s",
        "CREATE MACRO f(x) AS x + 1",
        "SELECT schema_name, function_name FROM duckdb_functions() WHERE function_name = 'f'",
    ])
    add("attach_memory", "macro_scope", "macro_3part_duckdb_functions", False, [
        "ATTACH ':memory:' AS lab",
        "USE lab",
        "CREATE SCHEMA s",
        "CREATE MACRO lab.s.f(x) AS x + 1",
        "SELECT database_name, schema_name, function_name FROM duckdb_functions() WHERE function_name = 'f'",
    ])
    add("custom_schema", "macro_scope", "macro_leaks_out_of_schema", True, [
        "CREATE SCHEMA s",
        "USE s",
        "CREATE MACRO f() AS 'from_s'",
        "USE main",
        "SELECT f()",
    ])
    add("custom_schema", "macro_scope", "table_macro_leaks_out_of_schema", True, [
        "CREATE SCHEMA s",
        "USE s",
        "CREATE MACRO tm() AS TABLE SELECT 'from_s' AS v",
        "USE main",
        "SELECT * FROM tm()",
    ])
    add("attach_memory", "macro_scope", "macro_leaks_out_of_attach_lab", False, [
        "ATTACH ':memory:' AS lab1",
        "ATTACH ':memory:' AS lab2",
        "USE lab1",
        "CREATE MACRO f() AS 'from_lab1'",
        "USE lab2",
        "SELECT f()",
    ])
    add("attach_memory", "macro_scope", "table_macro_leaks_out_of_attach_lab", False, [
        "ATTACH ':memory:' AS lab1",
        "ATTACH ':memory:' AS lab2",
        "USE lab1",
        "CREATE MACRO tm() AS TABLE SELECT 'from_lab1' AS v",
        "USE lab2",
        "SELECT * FROM tm()",
    ])
    add("custom_schema", "macro_scope", "macro_use_s_then_explicit_s_dup", True, [
        "CREATE SCHEMA s",
        "USE s",
        "CREATE MACRO f() AS 'first'",
        "CREATE MACRO s.f() AS 'second'",
        "SELECT f()",
    ])
    add("custom_schema", "macro_scope", "macro_method_chain_confusion", True, [
        "CREATE SCHEMA s",
        "USE s",
        "CREATE MACRO f(a, b) AS a + b",
        "USE main",
        "CREATE TABLE t(s INT)",
        "INSERT INTO t VALUES (100)",
        "SELECT s.f(5) FROM t",
    ])
    add("custom_schema", "macro_scope", "drop_macro_in_use_s_drops_main", True, [
        "CREATE SCHEMA s",
        "CREATE MACRO main.f() AS 'main'",
        "USE s",
        "CREATE MACRO s.f() AS 's'",
        "DROP MACRO f",
        "USE main",
        "SELECT f()",
    ])
    add("custom_schema", "macro_scope", "drop_macro_in_use_s_leaves_s_alive", True, [
        "CREATE SCHEMA s",
        "CREATE MACRO main.f() AS 'main'",
        "USE s",
        "CREATE MACRO s.f() AS 's'",
        "DROP MACRO f",
        "SELECT s.f()",
    ])
    add("custom_schema", "macro_scope", "scalar_macro_use_s_qual_call", True, [
        "CREATE SCHEMA s",
        "USE s",
        "CREATE MACRO f(x) AS x + 1",
        "USE main",
        "SELECT s.f(5)",
    ])
    add("custom_schema", "macro_scope", "table_macro_use_s_qual_call", True, [
        "CREATE SCHEMA s",
        "USE s",
        "CREATE MACRO tm(x) AS TABLE SELECT x + 1 AS v",
        "USE main",
        "SELECT * FROM s.tm(5)",
    ])
    add("attach_memory", "macro_scope", "scalar_macro_attach_lab_qual_call", False, [
        "ATTACH ':memory:' AS lab1",
        "ATTACH ':memory:' AS lab2",
        "USE lab1",
        "CREATE MACRO f(x) AS x + 10",
        "USE lab2",
        "SELECT lab1.main.f(5)",
    ])
    add("attach_memory", "macro_scope", "table_macro_attach_lab_qual_call", False, [
        "ATTACH ':memory:' AS lab1",
        "ATTACH ':memory:' AS lab2",
        "USE lab1",
        "CREATE MACRO tm(x) AS TABLE SELECT x + 10 AS v",
        "USE lab2",
        "SELECT * FROM lab1.main.tm(5)",
    ])
    add("custom_schema", "macro_scope", "scalar_macro_use_s_shadow_create", True, [
        "CREATE SCHEMA s",
        "CREATE MACRO f() AS 'main'",
        "USE s",
        "CREATE MACRO f() AS 's'",
        "USE main",
        "SELECT f()",
    ])
    add("custom_schema", "macro_scope", "table_macro_use_s_shadow_create", True, [
        "CREATE SCHEMA s",
        "CREATE MACRO tm() AS TABLE SELECT 'main' AS v",
        "USE s",
        "CREATE MACRO tm() AS TABLE SELECT 's' AS v",
        "USE main",
        "SELECT * FROM tm()",
    ])
    add("attach_memory", "macro_scope", "scalar_macro_attach_lab_shadow_create", False, [
        "ATTACH ':memory:' AS lab1",
        "ATTACH ':memory:' AS lab2",
        "USE lab1",
        "CREATE MACRO f() AS 'lab1'",
        "USE lab2",
        "CREATE MACRO f() AS 'lab2'",
        "USE lab1",
        "SELECT f()",
    ])
    add("attach_memory", "macro_scope", "table_macro_attach_lab_shadow_create", False, [
        "ATTACH ':memory:' AS lab1",
        "ATTACH ':memory:' AS lab2",
        "USE lab1",
        "CREATE MACRO tm() AS TABLE SELECT 'lab1' AS v",
        "USE lab2",
        "CREATE MACRO tm() AS TABLE SELECT 'lab2' AS v",
        "USE lab1",
        "SELECT * FROM tm()",
    ])
    add("attach_memory", "macro_scope", "attach_search_path_scalar_macro", False, [
        "ATTACH ':memory:' AS lab",
        "USE lab",
        "CREATE SCHEMA s",
        "CREATE MACRO lab.s.f(x) AS x + 100",
        "SET search_path = 's,main'",
        "SELECT f(5)",
    ])
    add("attach_memory", "macro_scope", "attach_search_path_table_macro", False, [
        "ATTACH ':memory:' AS lab",
        "USE lab",
        "CREATE SCHEMA s",
        "CREATE MACRO lab.s.tm(x) AS TABLE SELECT x + 100 AS v",
        "SET search_path = 's,main'",
        "SELECT * FROM tm(5)",
    ])
    add("search_path", "macro_scope", "table_macro_unbound_table_resolved_later", True, [
        "CREATE SCHEMA s",
        "CREATE TABLE s.t(id INT)",
        "INSERT INTO s.t VALUES (10)",
        "CREATE MACRO tm() AS TABLE SELECT id FROM t",
        "SET search_path = 's,main'",
        "SELECT * FROM tm()",
    ])

    # 6. Additional reader option bindings, view/variable rebind, LATERAL & COLUMNS(lambda) deep cases
    add("default_db", "read_csv_plain", "var_bool_as_csv_header_opt", True, [
        "SET VARIABLE h = true",
        f"SELECT id, grp FROM read_csv('{fx['plain_csv']}', header = getvariable('h'))",
    ])
    add("default_db", "read_parquet_plain", "var_bool_as_parquet_hive_opt", True, [
        "SET VARIABLE hp = false",
        f"SELECT id, grp FROM read_parquet('{fx['plain_parquet']}', hive_partitioning = getvariable('hp'))",
    ])
    add("default_db", "read_csv_plain", "macro_bool_as_csv_header_opt", True, [
        "CREATE MACRO hdr() AS true",
        f"SELECT id, grp FROM read_csv('{fx['plain_csv']}', header = hdr())",
    ])
    add("default_db", "view", "view_with_getvariable_rebind", True, [
        "SET VARIABLE k = 10",
        "CREATE VIEW v AS SELECT getvariable('k') AS x",
        "SET VARIABLE k = 20",
        "SELECT * FROM v",
    ])
    add("default_db", "temp_view", "temp_view_with_getvariable_rebind", True, [
        "SET VARIABLE k = 10",
        "CREATE TEMP VIEW tv AS SELECT getvariable('k') AS x",
        "SET VARIABLE k = 20",
        "SELECT * FROM tv",
    ])
    add("default_db", "base_table", "lateral_left_on_cond", True, [
        *BASE_TABLE_DDL,
        "SELECT b.id, l.v FROM base_t AS b LEFT JOIN LATERAL (SELECT b.id * 10 AS v) AS l ON l.v > 20",
    ])
    add("default_db", "base_table", "lateral_left_agg_empty", True, [
        *BASE_TABLE_DDL,
        "SELECT b.id, l.cnt FROM base_t AS b LEFT JOIN LATERAL "
        "(SELECT count(*) AS cnt FROM (VALUES (2), (3)) AS u(x) WHERE u.x = b.id) AS l ON true",
    ])
    add("default_db", "base_table", "lateral_left_unnest_null", True, [
        "CREATE TABLE t(id INT, xs INT[])",
        "INSERT INTO t VALUES (1, [10, 20]), (2, []), (3, NULL)",
        "SELECT t.id, u.v FROM t LEFT JOIN LATERAL unnest(t.xs) AS u(v) ON true",
    ])
    add("default_db", "base_table", "lateral_limit_orderby", True, [
        "CREATE TABLE a(x INT)",
        "INSERT INTO a VALUES (1), (2), (3)",
        "CREATE TABLE b(k INT, v INT)",
        "INSERT INTO b VALUES (1, 10), (1, 30), (1, 20), (2, 5), (2, 15)",
        "SELECT a.x, l.v FROM a LEFT JOIN LATERAL (SELECT b.v FROM b WHERE b.k = a.x ORDER BY b.v DESC LIMIT 1) AS l ON true",
    ])
    add("default_db", "base_table", "columns_lambda_prefix", True, [
        *BASE_TABLE_DDL,
        "SELECT COLUMNS(lambda c: prefix(c, 'meta_')) FROM base_t",
    ], check_col_names=True)
    add("default_db", "base_table", "columns_lambda_suffix", True, [
        *BASE_TABLE_DDL,
        "SELECT COLUMNS(lambda c: suffix(c, '_a')) FROM base_t",
    ], check_col_names=True)
    add("default_db", "base_table", "columns_lambda_substr", True, [
        *BASE_TABLE_DDL,
        "SELECT COLUMNS(lambda c: substr(c, 1, 4) = 'meta') FROM base_t",
    ], check_col_names=True)
    add("default_db", "base_table", "columns_lambda_in_where", True, [
        *BASE_TABLE_DDL,
        "SELECT id FROM base_t WHERE COLUMNS(lambda c: c IN ('id', 'meta_a')) >= 2",
    ])
    add("default_db", "base_table", "columns_lambda_star_unpack_coalesce", True, [
        "SELECT coalesce(*COLUMNS(lambda c: c = 'id')) FROM (SELECT NULL::INT AS id) JOIN (SELECT 2 AS id) ON true",
    ])

    # 7. Negative / SILENT_ACCEPT probes
    add("default_db", "base_table", "neg_missing_variable", True, [
        *BASE_TABLE_DDL,
        "SELECT getvariable('does_not_exist') FROM base_t",
    ])
    add("default_db", "base_table", "neg_columns_empty_match", True, [
        *BASE_TABLE_DDL,
        "SELECT COLUMNS(lambda c: starts_with(c, 'zzz_none_')) FROM base_t",
    ])
    add("default_db", "base_table", "neg_macro_wrong_arity", True, [
        "CREATE MACRO m2(a, b) AS a + b",
        "SELECT m2(1)",
    ])
    add("default_db", "base_table", "neg_use_missing_schema", True, [
        "USE no_such_schema",
        "SELECT 1",
    ])
    add("search_path", "base_table", "neg_search_path_spaces", True, [
        "CREATE SCHEMA s",
        "CREATE TABLE s.t(id INT)",
        "INSERT INTO s.t VALUES (7)",
        "SET search_path = 's, main'",
        "SELECT * FROM t",
    ])
    add("default_db", "read_csv_plain", "neg_lateral_read_csv_col_ref", True, [
        f"WITH paths(p) AS (VALUES ('{fx['plain_csv']}')) "
        "SELECT * FROM paths CROSS JOIN LATERAL read_csv(paths.p)",
    ])
    add("default_db", "read_parquet_plain", "neg_lateral_read_parquet_col_ref", True, [
        f"WITH paths(p) AS (VALUES ('{fx['plain_parquet']}')) "
        "SELECT * FROM paths CROSS JOIN LATERAL read_parquet(paths.p)",
    ])
    add("default_db", "glob", "neg_lateral_glob_qual_col_ref", True, [
        f"WITH pats(p) AS (VALUES ('{fx['glob_pattern']}')) "
        "SELECT * FROM pats CROSS JOIN LATERAL glob(pats.p)",
    ])
    add("default_db", "glob", "neg_lateral_glob_unqual_col_ref", True, [
        f"WITH pats(p) AS (VALUES ('{fx['glob_pattern']}')) "
        "SELECT * FROM pats CROSS JOIN LATERAL glob(p)",
    ])
    add("default_db", "base_table", "neg_deprecated_arrow_lambda", True, [
        *BASE_TABLE_DDL,
        "SELECT COLUMNS(c -> starts_with(c, 'meta_')) FROM base_t",
    ])
    add("default_db", "base_table", "neg_two_columns_lambdas_same_expr", True, [
        *BASE_TABLE_DDL,
        "SELECT COLUMNS(lambda c: c LIKE 'meta_%') + COLUMNS(lambda c: c LIKE 'meta_%') FROM base_t",
    ])

    return cells


def build_all_cells(fx: dict[str, str]) -> list[Cell]:
    contexts = make_contexts()
    sources = make_sources(fx)
    cells: list[Cell] = []
    for ctx in contexts:
        for src in sources:
            for binding in BINDINGS:
                extra_stmts, ordered, check_col_names = build_binding_statements(src, binding)
                stmts = (*ctx.setup_sql, *src.setup_sql, *extra_stmts)
                cells.append(
                    Cell(
                        suite="matrix",
                        context=ctx.name,
                        source=src.name,
                        binding=binding,
                        use_folder=ctx.use_folder,
                        statements=stmts,
                        ordered=ordered,
                        check_col_names=check_col_names,
                    )
                )
    cells.extend(build_cross_composition_cells(fx))
    return cells


# ---- Value normalization ----

def _quote_duckdb_inner(text: str, always: bool = False) -> str:
    if always or not text or text.lower() == "null" or QUOTED_RE.search(text):
        return "'" + text.replace("\\", "\\\\").replace("'", "\\'") + "'"
    return text


def format_duckdb_nested(val: Any) -> str:
    """Format Python list/dict from DuckDB fetchall() to match DuckDB CAST(... AS VARCHAR)."""
    if val is None:
        return "NULL"
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, (int, decimal.Decimal)):
        return str(val)
    if isinstance(val, float):
        if math.isnan(val):
            return "nan"
        if math.isinf(val):
            return "inf" if val > 0 else "-inf"
        return repr(val)
    if isinstance(val, list):
        parts = []
        for item in val:
            if item is None:
                parts.append("NULL")
            elif isinstance(item, (list, dict)):
                parts.append(format_duckdb_nested(item))
            elif isinstance(item, str):
                parts.append(_quote_duckdb_inner(item))
            else:
                parts.append(format_duckdb_nested(item))
        return "[" + ", ".join(parts) + "]"
    if isinstance(val, dict):
        parts = []
        for k, v in val.items():
            k_str = _quote_duckdb_inner(str(k), always=True)
            if v is None:
                v_str = "NULL"
            elif isinstance(v, (list, dict)):
                v_str = format_duckdb_nested(v)
            elif isinstance(v, str):
                v_str = _quote_duckdb_inner(v)
            else:
                v_str = format_duckdb_nested(v)
            parts.append(f"{k_str}: {v_str}")
        return "{" + ", ".join(parts) + "}"
    if isinstance(val, datetime.datetime):
        return val.isoformat(sep=" ")
    if isinstance(val, (datetime.date, datetime.time)):
        return val.isoformat()
    return str(val)


def normalize_value(val: Any) -> tuple[str, str]:
    """Normalize a scalar/nested value from DuckDB or Iceblood JSON into a comparable key."""
    if val is None:
        return ("NULL", "")
    if isinstance(val, bool):
        return ("BOOL", "true" if val else "false")
    if isinstance(val, int):
        return ("NUM", str(val))
    if isinstance(val, decimal.Decimal):
        if val.is_nan():
            return ("FLT", "nan")
        if val.is_infinite():
            return ("FLT", "inf" if val > 0 else "-inf")
        if val == val.to_integral_value():
            return ("NUM", str(int(val)))
        return ("NUM", format(val.normalize(), "f"))
    if isinstance(val, float):
        if math.isnan(val):
            return ("FLT", "nan")
        if math.isinf(val):
            return ("FLT", "inf" if val > 0 else "-inf")
        if val == 0.0:
            return ("NUM", "0")
        if val.is_integer() and abs(val) < 1e18:
            return ("NUM", str(int(val)))
        return ("NUM", f"{val:.12g}")
    if isinstance(val, (list, dict)):
        return ("STR", format_duckdb_nested(val))
    if isinstance(val, datetime.datetime):
        return ("STR", val.isoformat(sep=" "))
    if isinstance(val, (datetime.date, datetime.time)):
        return ("STR", val.isoformat())
    if isinstance(val, (bytes, bytearray)):
        return ("STR", repr(bytes(val)))
    return ("STR", str(val))


def normalize_rows(rows: list[tuple[Any, ...]], ordered: bool) -> list[tuple[tuple[str, str], ...]]:
    norm = [tuple(normalize_value(v) for v in row) for row in rows]
    if not ordered:
        norm.sort()
    return norm


# ---- Execution engines ----

def run_duckdb(cell: Cell) -> tuple[bool, list[str], list[tuple[Any, ...]], str | None]:
    con = duckdb.connect(":memory:")
    try:
        for stmt in cell.statements:
            con.execute(stmt)
        if con.description is None:
            return True, [], [], None
        cols = [str(d[0]) for d in con.description]
        rows = con.fetchall()
        return True, cols, rows, None
    except Exception as exc:
        return False, [], [], str(exc).strip()
    finally:
        con.close()


def _parse_json_arrays(text: str) -> tuple[list[Any], bool]:
    """Parse sequential JSON values from `iceblood --mode json`, preserving duplicate keys."""
    dec = json.JSONDecoder(object_pairs_hook=list, parse_float=decimal.Decimal)
    idx = 0
    n = len(text)
    arrays: list[Any] = []
    has_nul_in_decoded = False

    def _scan_nul(obj: Any) -> bool:
        if isinstance(obj, str):
            return "\x00" in obj
        if isinstance(obj, list):
            return any(_scan_nul(x) for x in obj)
        if isinstance(obj, tuple):
            return any(_scan_nul(x) for x in obj)
        return False

    while idx < n:
        while idx < n and text[idx].isspace():
            idx += 1
        if idx >= n:
            break
        obj, end = dec.raw_decode(text, idx)
        if _scan_nul(obj):
            has_nul_in_decoded = True
        arrays.append(obj)
        idx = end
    return arrays, has_nul_in_decoded


def _clean_ib_stderr(raw_err: str) -> str:
    lines = [
        ln for ln in raw_err.splitlines()
        if ln.strip() and not ln.strip().startswith("time_us=")
    ]
    return "\n".join(lines).strip()


def run_iceblood(
    binary: str, cell: Cell, work_root: pathlib.Path
) -> tuple[bool, list[str], list[tuple[Any, ...]], str | None, bool, str]:
    """Run a cell on Iceblood in an isolated process.

    Returns (ok, cols, rows, err_msg, has_nul_leak, failure_subkind).
    """
    script = ";\n".join(cell.statements) + ";"
    cmd = [binary, "--no-init", "--workers", "1", "--mode", "json"]
    tmp_ctx = tempfile.TemporaryDirectory(dir=work_root) if cell.use_folder else None
    try:
        if tmp_ctx is not None:
            cmd.extend(["--folder", tmp_ctx.name])
        cmd.append(script)
        try:
            proc = subprocess.run(cmd, capture_output=True, timeout=TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            return False, [], [], f"timeout after {TIMEOUT_SECONDS:.0f}s", False, "timeout"

        raw_out = proc.stdout
        raw_err = proc.stderr
        raw_nul = (b"\x00" in raw_out) or (b"\x00" in raw_err)

        out_text = raw_out.decode("utf-8", errors="replace")
        err_text = _clean_ib_stderr(raw_err.decode("utf-8", errors="replace"))

        if proc.returncode != 0:
            is_crash = proc.returncode < 0 or proc.returncode >= 128 or (not err_text)
            subkind = "crash" if is_crash else "error"
            msg = err_text or f"process exited with code {proc.returncode}"
            if raw_nul or ("\x00" in msg) or ("\\u0000" in out_text) or ("\\u0000" in err_text):
                return False, [], [], msg, True, subkind
            return False, [], [], msg, False, subkind

        try:
            arrays, decoded_nul = _parse_json_arrays(out_text)
        except json.JSONDecodeError as exc:
            msg = f"malformed JSON output from iceblood: {exc}: {out_text[:200]!r}"
            return False, [], [], msg, raw_nul, "crash"

        has_nul = raw_nul or decoded_nul
        if not arrays:
            return True, [], [], None, has_nul, ""

        last = arrays[-1]
        if not isinstance(last, list):
            return False, [], [], f"unexpected JSON result type: {type(last).__name__}", has_nul, "crash"
        if not last:
            return True, [], [], None, has_nul, ""

        # Each row is a list of (col_name, val) pairs because of object_pairs_hook=list.
        cols = [pair[0] for pair in last[0]]
        rows = [tuple(pair[1] for pair in row) for row in last]
        return True, cols, rows, None, has_nul, ""
    finally:
        if tmp_ctx is not None:
            tmp_ctx.cleanup()


def is_intentional_unsupported(err: str) -> bool:
    low = err.lower()
    return any(pat in low for pat in UNSUPPORTED_PATTERNS)


def evaluate_cell(binary: str, cell: Cell, work_root: pathlib.Path) -> CellResult:
    dd_ok, dd_cols, dd_rows, dd_err = run_duckdb(cell)
    ib_ok, ib_cols, ib_rows, ib_err, has_nul, ib_subkind = run_iceblood(binary, cell, work_root)

    if has_nul:
        return CellResult(
            cell=cell,
            classification="INTERNAL_LEAK",
            subkind="nul_byte",
            detail="NUL byte ('\\0') detected in Iceblood output/error/column",
            dd_ok=dd_ok,
            ib_ok=ib_ok,
            dd_err=dd_err,
            ib_err=ib_err,
            dd_rows=dd_rows,
            ib_rows=ib_rows,
            dd_cols=dd_cols,
            ib_cols=ib_cols,
        )

    if not ib_ok and ib_subkind in ("crash", "timeout"):
        return CellResult(
            cell=cell,
            classification="CRASH_OR_TIMEOUT",
            subkind=ib_subkind,
            detail=ib_err or f"iceblood {ib_subkind}",
            dd_ok=dd_ok,
            ib_ok=False,
            dd_err=dd_err,
            ib_err=ib_err,
            dd_rows=dd_rows if dd_ok else None,
            dd_cols=dd_cols if dd_ok else None,
        )

    if not dd_ok and not ib_ok:
        return CellResult(
            cell=cell,
            classification="PASS_BOTH_ERR",
            subkind="",
            detail="both engines errored",
            dd_ok=False,
            ib_ok=False,
            dd_err=dd_err,
            ib_err=ib_err,
        )

    if not dd_ok and ib_ok:
        return CellResult(
            cell=cell,
            classification="SILENT_ACCEPT",
            subkind="",
            detail=f"DuckDB errored ({dd_err}), Iceblood returned {len(ib_rows)} row(s)",
            dd_ok=False,
            ib_ok=True,
            dd_err=dd_err,
            ib_rows=ib_rows,
            ib_cols=ib_cols,
        )

    if dd_ok and not ib_ok:
        err = ib_err or ""
        if is_intentional_unsupported(err):
            sub = "unsupported"
        else:
            sub = "unexpected"
        return CellResult(
            cell=cell,
            classification="ERROR_WHERE_DUCKDB_OK",
            subkind=sub,
            detail=err,
            dd_ok=True,
            ib_ok=False,
            ib_err=err,
            dd_rows=dd_rows,
            dd_cols=dd_cols,
        )

    # Both succeeded — compare results.
    dd_norm = normalize_rows(dd_rows, ordered=cell.ordered)
    ib_norm = normalize_rows(ib_rows, ordered=cell.ordered)

    if len(dd_norm) != len(ib_norm):
        return CellResult(
            cell=cell,
            classification="WRONG_RESULT",
            subkind="row_count",
            detail=f"row count mismatch: DuckDB={len(dd_norm)}, Iceblood={len(ib_norm)}",
            dd_ok=True,
            ib_ok=True,
            dd_rows=dd_rows,
            ib_rows=ib_rows,
            dd_cols=dd_cols,
            ib_cols=ib_cols,
        )

    if dd_norm and len(dd_cols) != len(ib_cols):
        return CellResult(
            cell=cell,
            classification="WRONG_RESULT",
            subkind="col_count",
            detail=f"column count mismatch: DuckDB={dd_cols}, Iceblood={ib_cols}",
            dd_ok=True,
            ib_ok=True,
            dd_rows=dd_rows,
            ib_rows=ib_rows,
            dd_cols=dd_cols,
            ib_cols=ib_cols,
        )

    if dd_norm != ib_norm:
        return CellResult(
            cell=cell,
            classification="WRONG_RESULT",
            subkind="values",
            detail=f"value mismatch: DuckDB={dd_rows[:5]!r} vs Iceblood={ib_rows[:5]!r}",
            dd_ok=True,
            ib_ok=True,
            dd_rows=dd_rows,
            ib_rows=ib_rows,
            dd_cols=dd_cols,
            ib_cols=ib_cols,
        )

    if cell.check_col_names and dd_norm:
        if [c.lower() for c in dd_cols] != [c.lower() for c in ib_cols]:
            return CellResult(
                cell=cell,
                classification="WRONG_RESULT",
                subkind="col_names",
                detail=f"column names mismatch: DuckDB={dd_cols} vs Iceblood={ib_cols}",
                dd_ok=True,
                ib_ok=True,
                dd_rows=dd_rows,
                ib_rows=ib_rows,
                dd_cols=dd_cols,
                ib_cols=ib_cols,
            )

    return CellResult(
        cell=cell,
        classification="PASS_BOTH_OK",
        subkind="",
        detail="ok",
        dd_ok=True,
        ib_ok=True,
        dd_cols=dd_cols,
        ib_cols=ib_cols,
    )


def _normalize_error_signature(err: str, fixture_root: str) -> str:
    """Collapse line/col numbers and temp paths for grouping identical error roots."""
    s = err.replace(fixture_root, "<FIXTURE>")
    s = re.sub(r"iceblood:\s*\d+:\d+:\s*", "iceblood: ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _format_repro(cell: Cell) -> str:
    mode = "--folder <TMPDIR>" if cell.use_folder else "(no --folder)"
    sql = ";\n  ".join(cell.statements) + ";"
    return f"[{cell.cell_id}] ({mode})\n  {sql}"


def print_report(results: list[CellResult], fixture_root: str, elapsed: float) -> None:
    counts = collections.Counter(r.classification for r in results)
    crash_sub = collections.Counter(
        r.subkind for r in results if r.classification == "CRASH_OR_TIMEOUT"
    )
    err_sub = collections.Counter(
        r.subkind for r in results if r.classification == "ERROR_WHERE_DUCKDB_OK"
    )

    matrix_results = [r for r in results if r.cell.suite == "matrix"]
    cross_results = [r for r in results if r.cell.suite == "cross"]

    print("=" * 78)
    print(f"COMBINATORIAL DIFFERENTIAL MATRIX vs DUCKDB ({duckdb.__version__})")
    print("=" * 78)
    print(f"Total cells run: {len(results)} (matrix={len(matrix_results)}, cross={len(cross_results)}) in {elapsed:.2f}s")
    print(f"  PASS_BOTH_OK                       : {counts['PASS_BOTH_OK']}")
    print(f"  PASS_BOTH_ERR                      : {counts['PASS_BOTH_ERR']}")
    print(f"  WRONG_RESULT           [CRITICAL]  : {counts['WRONG_RESULT']}")
    print(f"  CRASH_OR_TIMEOUT       [CRITICAL]  : {counts['CRASH_OR_TIMEOUT']}")
    for sk in ("crash", "timeout"):
        if crash_sub[sk]:
            print(f"    - {sk:<14}                 : {crash_sub[sk]}")
    print(f"  SILENT_ACCEPT          [HIGH]      : {counts['SILENT_ACCEPT']}")
    print(f"  INTERNAL_LEAK          [HIGH]      : {counts['INTERNAL_LEAK']}")
    print(f"  ERROR_WHERE_DUCKDB_OK  [TOTAL]     : {counts['ERROR_WHERE_DUCKDB_OK']}")
    for sk in ("unexpected", "unsupported"):
        if err_sub[sk]:
            print(f"    - {sk:<14}                 : {err_sub[sk]}")

    # Matrix breakdowns by Context, Source, Binding
    print("\n--- Matrix breakdown by Context ---")
    for ctx in [c.name for c in make_contexts()]:
        sub = [r for r in matrix_results if r.cell.context == ctx]
        c = collections.Counter(r.classification for r in sub)
        print(
            f"  {ctx:<16} total={len(sub):3d} ok={c['PASS_BOTH_OK']:3d} both_err={c['PASS_BOTH_ERR']:2d} "
            f"wrong={c['WRONG_RESULT']:2d} crash={c['CRASH_OR_TIMEOUT']:2d} "
            f"silent={c['SILENT_ACCEPT']:2d} leak={c['INTERNAL_LEAK']:2d} "
            f"ib_err={c['ERROR_WHERE_DUCKDB_OK']:3d}"
        )

    print("\n--- Matrix breakdown by Source ---")
    seen_sources = list(dict.fromkeys(r.cell.source for r in matrix_results))
    for src in seen_sources:
        sub = [r for r in matrix_results if r.cell.source == src]
        c = collections.Counter(r.classification for r in sub)
        print(
            f"  {src:<24} total={len(sub):3d} ok={c['PASS_BOTH_OK']:3d} both_err={c['PASS_BOTH_ERR']:2d} "
            f"wrong={c['WRONG_RESULT']:2d} crash={c['CRASH_OR_TIMEOUT']:2d} "
            f"silent={c['SILENT_ACCEPT']:2d} leak={c['INTERNAL_LEAK']:2d} "
            f"ib_err={c['ERROR_WHERE_DUCKDB_OK']:3d}"
        )

    print("\n--- Matrix breakdown by Binding ---")
    for bnd in BINDINGS:
        sub = [r for r in matrix_results if r.cell.binding == bnd]
        c = collections.Counter(r.classification for r in sub)
        print(
            f"  {bnd:<24} total={len(sub):3d} ok={c['PASS_BOTH_OK']:3d} both_err={c['PASS_BOTH_ERR']:2d} "
            f"wrong={c['WRONG_RESULT']:2d} crash={c['CRASH_OR_TIMEOUT']:2d} "
            f"silent={c['SILENT_ACCEPT']:2d} leak={c['INTERNAL_LEAK']:2d} "
            f"ib_err={c['ERROR_WHERE_DUCKDB_OK']:3d}"
        )

    # Detailed sections for CRITICAL & HIGH findings
    for cls, label in [
        ("WRONG_RESULT", "CRITICAL: WRONG_RESULT"),
        ("CRASH_OR_TIMEOUT", "CRITICAL: CRASH_OR_TIMEOUT"),
        ("INTERNAL_LEAK", "HIGH: INTERNAL_LEAK"),
        ("SILENT_ACCEPT", "HIGH: SILENT_ACCEPT"),
    ]:
        items = [r for r in results if r.classification == cls]
        print(f"\n{'=' * 78}\n{label} ({len(items)} cells)\n{'=' * 78}")
        if not items:
            print("  (none)")
            continue
        # Group by (source, binding, subkind) or show all if <= 30
        if len(items) <= 40:
            for r in items:
                print(f"\n* {_format_repro(r.cell)}")
                print(f"  detail  : {r.detail}")
                if r.dd_err:
                    print(f"  dd_err  : {r.dd_err}")
                if r.ib_err:
                    print(f"  ib_err  : {r.ib_err}")
                if r.dd_ok and r.dd_rows is not None:
                    print(f"  dd_cols : {r.dd_cols}")
                    print(f"  dd_rows : {r.dd_rows[:5]}")
                if r.ib_ok and r.ib_rows is not None:
                    print(f"  ib_cols : {r.ib_cols}")
                    print(f"  ib_rows : {r.ib_rows[:5]}")
        else:
            grouped: dict[tuple[str, str], list[CellResult]] = collections.defaultdict(list)
            for r in items:
                grouped[(r.cell.binding, r.subkind)].append(r)
            for (bnd, sk), grp in sorted(grouped.items(), key=lambda kv: -len(kv[1])):
                ex = grp[0]
                ctxs = sorted({x.cell.context for x in grp})
                srcs = sorted({x.cell.source for x in grp})
                print(f"\n* [{len(grp)} cells] binding={bnd} subkind={sk}")
                print(f"  contexts: {ctxs}")
                print(f"  sources : {srcs}")
                print(f"  example : {_format_repro(ex.cell)}")
                print(f"  detail  : {ex.detail}")

    # Clustered ERROR_WHERE_DUCKDB_OK
    ib_errs = [r for r in results if r.classification == "ERROR_WHERE_DUCKDB_OK"]
    print(f"\n{'=' * 78}\nERROR_WHERE_DUCKDB_OK ({len(ib_errs)} cells, clustered by error signature)\n{'=' * 78}")
    if not ib_errs:
        print("  (none)")
    else:
        clusters: dict[tuple[str, str], list[CellResult]] = collections.defaultdict(list)
        for r in ib_errs:
            sig = _normalize_error_signature(r.ib_err or "", fixture_root)
            clusters[(r.subkind, sig)].append(r)
        for (subkind, sig), grp in sorted(clusters.items(), key=lambda kv: (kv[0][0] == "unsupported", -len(kv[1]), kv[0][1])):
            ex = grp[0]
            ctxs = sorted({x.cell.context for x in grp})
            srcs = sorted({x.cell.source for x in grp})
            bnds = sorted({x.cell.binding for x in grp})
            print(f"\n* [{subkind.upper()} | {len(grp)} cells] {sig}")
            print(f"  contexts ({len(ctxs)}): {ctxs}")
            print(f"  sources  ({len(srcs)}): {srcs}")
            print(f"  bindings ({len(bnds)}): {bnds}")
            print(f"  example  : {_format_repro(ex.cell)}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Combinatorial differential matrix vs DuckDB")
    parser.add_argument("binary", help="Path to iceblood binary")
    parser.add_argument("--workers", type=int, default=min(8, os.cpu_count() or 4), help="Parallel worker count")
    parser.add_argument("--json-out", type=str, default=None, help="Optional path to write full JSON results")
    args = parser.parse_args()

    binary = wait_for_binary(args.binary)

    with tempfile.TemporaryDirectory(prefix="iceblood_matrix_") as tmp:
        tmp_path = pathlib.Path(tmp)
        fixture_dir = tmp_path / "fixtures"
        work_dir = tmp_path / "work"
        work_dir.mkdir(parents=True)

        fx = build_fixtures(fixture_dir)
        cells = build_all_cells(fx)

        t0 = time.monotonic()
        results: list[CellResult] = [None] * len(cells)  # type: ignore[list-item]
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
            fut_map = {
                pool.submit(evaluate_cell, binary, cell, work_dir): idx
                for idx, cell in enumerate(cells)
            }
            for fut in concurrent.futures.as_completed(fut_map):
                idx = fut_map[fut]
                results[idx] = fut.result()
        elapsed = time.monotonic() - t0

        print_report(results, str(fixture_dir), elapsed)

        if args.json_out:
            payload = [
                {
                    "suite": r.cell.suite,
                    "context": r.cell.context,
                    "source": r.cell.source,
                    "binding": r.cell.binding,
                    "use_folder": r.cell.use_folder,
                    "statements": list(r.cell.statements),
                    "classification": r.classification,
                    "subkind": r.subkind,
                    "detail": r.detail,
                    "dd_err": r.dd_err,
                    "ib_err": r.ib_err,
                }
                for r in results
            ]
            pathlib.Path(args.json_out).write_text(json.dumps(payload, indent=2), encoding="utf-8")

    has_critical_or_high = any(
        r.classification in ("WRONG_RESULT", "CRASH_OR_TIMEOUT", "SILENT_ACCEPT", "INTERNAL_LEAK")
        for r in results
    )
    return 1 if has_critical_or_high else 0


if __name__ == "__main__":
    sys.exit(main())
