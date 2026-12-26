"""Verifies that MERGE over an object store does not request target data files ruled out by constant keys,
matches a Python reference model on random and edge-case MERGEs, and optionally compares TPC-H request counts.

Usage:
    python tests/file-skipping/merge_requests.py ICEBLOOD [SEED [ROUNDS]] [--tpch-compare BASELINE]
"""
import argparse
import collections
import datetime as dt
import decimal
import http.client
import math
import os
import random
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

import boto3
import duckdb
import pyarrow as pa
from pyiceberg.catalog.rest import RestCatalog
from pyiceberg.partitioning import PartitionField, PartitionSpec
from pyiceberg.schema import Schema
from pyiceberg.transforms import DayTransform, IdentityTransform, TruncateTransform
from pyiceberg.types import (
    DateType,
    DecimalType,
    DoubleType,
    IntegerType,
    LongType,
    NestedField,
    StringType,
    TimestampType,
)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
REST_CATALOG = os.path.join(ROOT, "tests", "writes", "rest_catalog.py")
DAYS = ["2026-01-01", "2026-01-02", "2026-01-03", "2026-01-04", "2026-01-05", "2026-01-06"]


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_up(port):
    for _ in range(200):
        try:
            socket.create_connection(("127.0.0.1", port), 1).close()
            return
        except OSError:
            time.sleep(0.05)
    raise SystemExit(f"port {port} did not open")


class LoggingS3Proxy:
    """HTTP proxy in front of moto that logs every request's method, path, and status."""

    def __init__(self, target_port):
        self.target_port = target_port
        self.lock = threading.Lock()
        self.gets = collections.Counter()
        self.all_requests = []
        proxy = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            disable_nagle_algorithm = True

            def log_message(self, *args):
                pass

            def _forward(self):
                if self.headers.get("Expect", "").lower() == "100-continue":
                    self.send_response_only(100, "Continue")
                    self.end_headers()
                if "chunked" in self.headers.get("Transfer-Encoding", "").lower():
                    chunks = []
                    while True:
                        line = self.rfile.readline().strip()
                        size = int(line.split(b";", 1)[0], 16)
                        if size == 0:
                            self.rfile.readline()
                            break
                        chunks.append(self.rfile.read(size))
                        self.rfile.readline()
                    body = b"".join(chunks)
                else:
                    length = int(self.headers.get("Content-Length") or 0)
                    body = self.rfile.read(length) if length else None
                headers = {
                    k: v
                    for k, v in self.headers.items()
                    if k.lower() not in ("host", "connection", "expect", "transfer-encoding")
                }
                if body is not None:
                    headers["Content-Length"] = str(len(body))
                headers["Host"] = f"127.0.0.1:{proxy.target_port}"
                conn = http.client.HTTPConnection("127.0.0.1", proxy.target_port, timeout=30)
                try:
                    conn.request(self.command, self.path, body=body, headers=headers)
                    resp = conn.getresponse()
                    data = resp.read()
                    status = resp.status
                    resp_headers = resp.getheaders()
                finally:
                    conn.close()
                path_only = urlsplit(self.path).path
                with proxy.lock:
                    proxy.all_requests.append((self.command, path_only, status))
                    if self.command == "GET":
                        proxy.gets[path_only] += 1
                self.send_response(status)
                has_len = False
                for k, v in resp_headers:
                    lk = k.lower()
                    if lk in ("transfer-encoding", "connection"):
                        continue
                    if lk == "content-length":
                        has_len = True
                    self.send_header(k, v)
                if not has_len:
                    self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                if data and self.command != "HEAD":
                    self.wfile.write(data)

            do_GET = do_PUT = do_POST = do_DELETE = do_HEAD = _forward

        class QuietServer(ThreadingHTTPServer):
            def handle_error(self, request, client_address):
                pass

        self.port = free_port()
        self.server = QuietServer(("127.0.0.1", self.port), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def clear(self):
        with self.lock:
            self.gets.clear()
            self.all_requests.clear()

    def parquet_gets(self):
        with self.lock:
            return {p: c for p, c in self.gets.items() if p.endswith(".parquet")}

    def total_gets(self):
        with self.lock:
            return sum(self.gets.values())

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def key_path(url):
    p = urlsplit(url)
    return f"/{p.netloc}{p.path}" if p.scheme == "s3" else p.path


def sql_lit(x):
    if x is None:
        return "NULL"
    if isinstance(x, bool):
        return "TRUE" if x else "FALSE"
    if isinstance(x, int):
        return f"CAST({x} AS BIGINT)"
    if isinstance(x, float):
        if math.isnan(x):
            return "CAST('NaN' AS DOUBLE)"
        if x == 0.0 and math.copysign(1.0, x) < 0:
            return "CAST(-0.0 AS DOUBLE)"
        return f"CAST({repr(x)} AS DOUBLE)"
    if isinstance(x, decimal.Decimal):
        return f"CAST({x} AS DECIMAL(12, 4))"
    if isinstance(x, dt.datetime):
        return f"CAST('{x.isoformat(sep=' ')}' AS TIMESTAMP)"
    if isinstance(x, dt.date):
        return f"CAST('{x.isoformat()}' AS DATE)"
    escaped = str(x).replace("'", "''")
    return f"'{escaped}'"


def values_sql(rows, cols):
    body = ", ".join("(" + ", ".join(sql_lit(v) for v in r) + ")" for r in rows)
    return f"(SELECT * FROM (VALUES {body}) AS s({', '.join(cols)}))"


def union_all_sql(rows, cols):
    parts = [
        "SELECT " + ", ".join(f"{sql_lit(v)} AS {c}" for v, c in zip(r, cols))
        for r in rows
    ]
    return "(" + " UNION ALL ".join(parts) + ")"


def model_merge(target_rows, source_rows, key_idx, matched_act, insert_unmatched, nbs_act):
    """Reference MERGE model assuming unique source keys matching at most one target row per key."""
    src_by_key = {}
    for r in source_rows:
        k = tuple(r[i] for i in key_idx)
        if any(v is None for v in k):
            continue
        src_by_key[k] = r
    matched_src = set()
    out = []
    for r in target_rows:
        k = tuple(r[i] for i in key_idx)
        if not any(v is None for v in k) and k in src_by_key:
            matched_src.add(k)
            sr = src_by_key[k]
            if matched_act == "update":
                out.append(sr)
            elif matched_act == "delete":
                pass
            else:
                out.append(r)
        else:
            if nbs_act == "delete":
                pass
            elif nbs_act == "update":
                nr = list(r)
                nr[1] = -999
                out.append(tuple(nr))
            else:
                out.append(r)
    if insert_unmatched:
        for r in source_rows:
            k = tuple(r[i] for i in key_idx)
            if any(v is None for v in k) or k not in matched_src:
                out.append(r)
    return sorted(out, key=lambda r: tuple((x is None, str(x) if isinstance(x, (dt.date, dt.datetime)) else x) for x in r))


def read_rows(t, cols):
    res = []
    for r in t.refresh().scan().to_arrow().to_pylist():
        res.append(tuple(r[c] for c in cols))
    return sorted(res, key=lambda r: tuple((x is None, str(x) if isinstance(x, (dt.date, dt.datetime)) else x) for x in r))


def make_table(cat, name, file_groups, partitioned=False):
    fields = [NestedField(1, "id", LongType()), NestedField(2, "v", LongType())]
    spec = PartitionSpec()
    if partitioned:
        fields.append(NestedField(3, "d", DateType()))
        spec = PartitionSpec(PartitionField(3, 1000, IdentityTransform(), "d"))
    t = cat.create_table(("default", name), Schema(*fields), partition_spec=spec)
    file_ranges = {}
    for idx, rows in enumerate(file_groups):
        cols = {
            "id": pa.array([r[0] for r in rows], pa.int64()),
            "v": pa.array([r[1] for r in rows], pa.int64()),
        }
        if partitioned:
            cols["d"] = pa.array([r[2] for r in rows], pa.date32())
        before = {x.file.file_path for x in t.scan().plan_files()}
        t.append(pa.table(cols))
        after = {x.file.file_path for x in t.scan().plan_files()}
        new_files = list(after - before)
        assert len(new_files) == 1
        ids = [r[0] for r in rows if r[0] is not None]
        ds = [r[2] for r in rows if r[2] is not None] if partitioned else []
        file_ranges[key_path(new_files[0])] = (
            min(ids) if ids else None,
            max(ids) if ids else None,
            min(ds) if ds else None,
            max(ds) if ds else None,
        )
    return t, file_ranges


def run_ice(binary, env, sql):
    r = subprocess.run([binary, "--no-init", sql], capture_output=True, text=True, env=env)
    if r.returncode:
        raise AssertionError(f"iceblood failed ({r.returncode}): {(r.stderr or r.stdout).strip()[:400]}\nSQL: {sql}")
    return r.stdout


def test_random_rounds(binary, env, cat, proxy, seed, rounds):
    rng = random.Random(seed)
    t_counter = 0
    for rnd in range(rounds):
        t_counter += 1
        mode = rnd % 7
        partitioned = mode in (2, 3, 6)
        n_files = rng.randint(4, 6)
        groups = []
        all_rows = []
        for fi in range(n_files):
            base = fi * 20
            day = dt.date.fromisoformat(DAYS[fi])
            rows = []
            for off in range(1, 6):
                row = (base + off, (base + off) * 10, day) if partitioned else (base + off, (base + off) * 10)
                rows.append(row)
                all_rows.append(row)
            groups.append(rows)
        tname = f"m_rnd_{t_counter}"
        t, file_ranges = make_table(cat, tname, groups, partitioned=partitioned)
        cols = ["id", "v", "d"] if partitioned else ["id", "v"]
        key_idx = [0, 2] if partitioned else [0]

        # Pick batch keys according to mode
        if mode == 0:  # one key range
            fi = rng.randrange(n_files)
            chosen_files = [fi]
        elif mode == 1:  # keys with a gap
            chosen_files = [0, n_files - 1]
        elif mode == 2:  # partitioned one day
            fi = rng.randrange(n_files)
            chosen_files = [fi]
        elif mode == 3:  # partitioned late days (gap in days)
            chosen_files = [0, n_files - 1]
        elif mode == 4:  # UNION ALL source
            chosen_files = [rng.randrange(n_files)]
        elif mode == 5:  # source from a real table
            chosen_files = [rng.randrange(n_files)]
        else:  # NOT MATCHED BY SOURCE
            chosen_files = [rng.randrange(n_files)]

        batch = []
        used_keys = set()
        for fi in chosen_files:
            base = fi * 20
            day = dt.date.fromisoformat(DAYS[fi])
            k_hit = base + rng.randint(1, 5)
            k_miss = base + 9  # inside gap between files (base+6..base+19) or at top
            for k in (k_hit, k_miss):
                key = (k, day) if partitioned else (k,)
                if key in used_keys:
                    continue
                used_keys.add(key)
                nv = rng.randint(1000, 9999)
                batch.append((k, nv, day) if partitioned else (k, nv))

        nbs_act = None
        if mode == 6:
            nbs_act = rng.choice(["delete", "update"])
        matched_act = rng.choice(["update", "delete"])
        insert_unmatched = rng.choice([True, False]) if nbs_act is None else rng.choice([True, False])
        if matched_act == "delete" and not insert_unmatched and nbs_act is None:
            insert_unmatched = True

        src_is_const = mode != 5
        if mode == 4:
            src_sql = f"{union_all_sql(batch, cols)} AS s"
        elif mode == 5:
            sname = f"m_src_{t_counter}"
            make_table(cat, sname, [batch], partitioned=partitioned)
            src_sql = f"{sname} AS s"
        else:
            src_sql = f"{values_sql(batch, cols)} AS s"

        on_sql = "t.id = s.id AND t.d = s.d" if partitioned else "t.id = s.id"
        whens = []
        if matched_act == "update":
            whens.append("WHEN MATCHED THEN UPDATE SET v = s.v")
        else:
            whens.append("WHEN MATCHED THEN DELETE")
        if insert_unmatched:
            whens.append(f"WHEN NOT MATCHED THEN INSERT ({', '.join(cols)}) VALUES ({', '.join('s.' + c for c in cols)})")
        if nbs_act == "delete":
            whens.append("WHEN NOT MATCHED BY SOURCE THEN DELETE")
        elif nbs_act == "update":
            whens.append("WHEN NOT MATCHED BY SOURCE THEN UPDATE SET v = -999")

        sql = f"MERGE INTO {tname} AS t USING {src_sql} ON {on_sql} {' '.join(whens)}"
        proxy.clear()
        run_ice(binary, env, sql)
        got_gets = proxy.parquet_gets()

        expected = model_merge(all_rows, batch, key_idx, matched_act, insert_unmatched, nbs_act)
        actual = read_rows(t, cols)
        assert actual == expected, f"round {rnd} mode {mode}: mismatch\nactual={actual}\nexpected={expected}"

        # When source is constant and there is no NOT MATCHED BY SOURCE, ruled-out files must get 0 GETs.
        if src_is_const and nbs_act is None:
            src_ids = [r[0] for r in batch]
            src_days = [r[2] for r in batch] if partitioned else []
            for fpath, (id_lo, id_hi, d_lo, d_hi) in file_ranges.items():
                id_hit = any(id_lo <= x <= id_hi for x in src_ids)
                day_hit = (not partitioned) or any(d_lo <= d <= d_hi for d in src_days)
                if not (id_hit and day_hit):
                    assert fpath not in got_gets, (
                        f"round {rnd} mode {mode}: ruled-out file {fpath} got {got_gets[fpath]} GET(s)\n"
                        f"bounds={(id_lo, id_hi, d_lo, d_hi)} batch={batch}\nSQL: {sql}"
                    )


def test_edge_cases(binary, env, cat, proxy):
    # 1. Null keys & IS NOT DISTINCT FROM (NULL matches NULL, non-null matches non-null).
    t = cat.create_table(("default", "e_nulls"), Schema(NestedField(1, "id", LongType()), NestedField(2, "v", LongType())))
    t.append(pa.table({"id": pa.array([None, 1, 2], pa.int64()), "v": pa.array([10, 20, 30], pa.int64())}))
    t.append(pa.table({"id": pa.array([21, 22, 23], pa.int64()), "v": pa.array([210, 220, 230], pa.int64())}))
    run_ice(
        binary,
        env,
        "MERGE INTO e_nulls AS t USING (VALUES (CAST(NULL AS BIGINT), CAST(999 AS BIGINT)), (CAST(22 AS BIGINT), CAST(888 AS BIGINT))) AS s(id, v) "
        "ON t.id IS NOT DISTINCT FROM s.id WHEN MATCHED THEN UPDATE SET v = s.v WHEN NOT MATCHED THEN INSERT (id, v) VALUES (s.id, s.v)",
    )
    assert read_rows(t, ["id", "v"]) == [(1, 20), (2, 30), (21, 210), (22, 888), (23, 230), (None, 999)]

    # 2. Type mismatches: INT key against BIGINT column, DECIMAL(10,2) vs DECIMAL(12,4), VARCHAR against BIGINT.
    t_int = cat.create_table(("default", "e_types"), Schema(NestedField(1, "id", LongType()), NestedField(2, "dec", DecimalType(10, 2)), NestedField(3, "v", LongType())))
    t_int.append(pa.table({"id": pa.array([1, 2], pa.int64()), "dec": pa.array([decimal.Decimal("1.50"), decimal.Decimal("2.50")], pa.decimal128(10, 2)), "v": pa.array([10, 20], pa.int64())}))
    t_int.append(pa.table({"id": pa.array([21, 22], pa.int64()), "dec": pa.array([decimal.Decimal("21.50"), decimal.Decimal("22.50")], pa.decimal128(10, 2)), "v": pa.array([210, 220], pa.int64())}))
    run_ice(
        binary,
        env,
        "MERGE INTO e_types AS t USING (VALUES (CAST(22 AS INTEGER), CAST(22.5000 AS DECIMAL(12, 4)), CAST(999 AS BIGINT))) AS s(id, dec, v) "
        "ON t.id = s.id AND t.dec = s.dec WHEN MATCHED THEN UPDATE SET v = s.v",
    )
    assert [r[2] for r in read_rows(t_int, ["id", "dec", "v"])] == [10, 20, 210, 999]
    run_ice(
        binary,
        env,
        "MERGE INTO e_types AS t USING (VALUES ('2', CAST(777 AS BIGINT))) AS s(id, v) "
        "ON t.id = CAST(s.id AS BIGINT) WHEN MATCHED THEN UPDATE SET v = s.v",
    )
    assert [r[2] for r in read_rows(t_int, ["id", "dec", "v"])] == [10, 777, 210, 999]

    # 3. Schema evolution: column widened from INT to BIGINT.
    t_evo = cat.create_table(("default", "e_widen"), Schema(NestedField(1, "id", IntegerType()), NestedField(2, "v", LongType())))
    t_evo.append(pa.table({"id": pa.array([1, 2, 3], pa.int32()), "v": pa.array([10, 20, 30], pa.int64())}))
    with t_evo.update_schema() as u:
        u.update_column("id", field_type=LongType())
    t_evo.append(pa.table({"id": pa.array([21, 22, 23], pa.int64()), "v": pa.array([210, 220, 230], pa.int64())}))
    run_ice(
        binary,
        env,
        "MERGE INTO e_widen AS t USING (VALUES (CAST(2 AS BIGINT), CAST(555 AS BIGINT))) AS s(id, v) "
        "ON t.id = s.id WHEN MATCHED THEN UPDATE SET v = s.v",
    )
    assert read_rows(t_evo, ["id", "v"]) == [(1, 10), (2, 555), (3, 30), (21, 210), (22, 220), (23, 230)]

    # 4. Float/Double keys with NaN and -0.0 (matching +0.0).
    t_flt = cat.create_table(("default", "e_float"), Schema(NestedField(1, "k", DoubleType()), NestedField(2, "v", LongType())))
    t_flt.append(pa.table({"k": pa.array([-10.0, 0.0, 5.0], pa.float64()), "v": pa.array([1, 2, 3], pa.int64())}))
    t_flt.append(pa.table({"k": pa.array([10.0, float("nan")], pa.float64()), "v": pa.array([4, 5], pa.int64())}))
    run_ice(
        binary,
        env,
        "MERGE INTO e_float AS t USING (VALUES (CAST(-0.0 AS DOUBLE), CAST(200 AS BIGINT)), (CAST('NaN' AS DOUBLE), CAST(500 AS BIGINT))) AS s(k, v) "
        "ON t.k = s.k WHEN MATCHED THEN UPDATE SET v = s.v WHEN NOT MATCHED THEN INSERT (k, v) VALUES (s.k, s.v)",
    )
    got_flt = t_flt.refresh().scan().to_arrow().to_pylist()
    zero_vals = [r["v"] for r in got_flt if r["k"] == 0.0]
    nan_vals = sorted(r["v"] for r in got_flt if isinstance(r["k"], float) and math.isnan(r["k"]))
    assert zero_vals == [200], got_flt
    assert nan_vals == [500], got_flt

    # 5. Truncated text bounds (long strings with shared 20-char prefix).
    t_txt = cat.create_table(("default", "e_text"), Schema(NestedField(1, "k", StringType()), NestedField(2, "v", LongType())))
    p = "aaaaaaaaaaaaaaaaaaaa"
    t_txt.append(pa.table({"k": pa.array([p + "1", p + "2"], pa.string()), "v": pa.array([1, 2], pa.int64())}))
    t_txt.append(pa.table({"k": pa.array([p + "8", p + "9"], pa.string()), "v": pa.array([8, 9], pa.int64())}))
    run_ice(
        binary,
        env,
        f"MERGE INTO e_text AS t USING (VALUES ('{p}9', CAST(900 AS BIGINT))) AS s(k, v) "
        "ON t.k = s.k WHEN MATCHED THEN UPDATE SET v = s.v",
    )
    assert read_rows(t_txt, ["k", "v"]) == [(p + "1", 1), (p + "2", 2), (p + "8", 8), (p + "9", 900)]

    # 6. Files without statistics (write.metadata.metrics.default = none).
    t_nostat = cat.create_table(
        ("default", "e_nostats"),
        Schema(NestedField(1, "id", LongType()), NestedField(2, "v", LongType())),
        properties={"write.metadata.metrics.default": "none"},
    )
    t_nostat.append(pa.table({"id": pa.array([1, 2, 3], pa.int64()), "v": pa.array([10, 20, 30], pa.int64())}))
    t_nostat.append(pa.table({"id": pa.array([21, 22, 23], pa.int64()), "v": pa.array([210, 220, 230], pa.int64())}))
    run_ice(
        binary,
        env,
        "MERGE INTO e_nostats AS t USING (VALUES (CAST(22 AS BIGINT), CAST(999 AS BIGINT))) AS s(id, v) "
        "ON t.id = s.id WHEN MATCHED THEN UPDATE SET v = s.v",
    )
    assert read_rows(t_nostat, ["id", "v"]) == [(1, 10), (2, 20), (3, 30), (21, 210), (22, 999), (23, 230)]

    # 7. Partition transforms (day(ts), truncate(4, tag)) and evolved partition spec.
    t_part = cat.create_table(
        ("default", "e_part_evo"),
        Schema(NestedField(1, "id", LongType()), NestedField(2, "ts", TimestampType()), NestedField(3, "tag", StringType()), NestedField(4, "v", LongType())),
    )
    ts1 = dt.datetime(2026, 1, 1, 12, 0, 0)
    ts2 = dt.datetime(2026, 1, 4, 12, 0, 0)
    t_part.append(pa.table({"id": pa.array([1], pa.int64()), "ts": pa.array([ts1], pa.timestamp("us")), "tag": pa.array(["alpha_1"], pa.string()), "v": pa.array([10], pa.int64())}))
    with t_part.update_spec() as u:
        u.add_field("ts", DayTransform(), "ts_day")
        u.add_field("tag", TruncateTransform(4), "tag_t")
    t_part.append(pa.table({"id": pa.array([2], pa.int64()), "ts": pa.array([ts2], pa.timestamp("us")), "tag": pa.array(["beta_2"], pa.string()), "v": pa.array([20], pa.int64())}))
    run_ice(
        binary,
        env,
        "MERGE INTO e_part_evo AS t USING (VALUES (CAST(1 AS BIGINT), CAST('2026-01-01 12:00:00' AS TIMESTAMP), 'alpha_1', CAST(111 AS BIGINT)), "
        "(CAST(2 AS BIGINT), CAST('2026-01-04 12:00:00' AS TIMESTAMP), 'beta_2', CAST(222 AS BIGINT))) AS s(id, ts, tag, v) "
        "ON t.id = s.id AND t.ts = s.ts AND t.tag = s.tag WHEN MATCHED THEN UPDATE SET v = s.v",
    )
    assert [(r[0], r[3]) for r in read_rows(t_part, ["id", "ts", "tag", "v"])] == [(1, 111), (2, 222)]


    # 8. Collations (case-insensitive comparison must not skip matching files).
    t_col = cat.create_table(("default", "e_coll"), Schema(NestedField(1, "k", StringType()), NestedField(2, "v", LongType())))
    t_col.append(pa.table({"k": pa.array(["Alpha", "Beta"], pa.string()), "v": pa.array([1, 2], pa.int64())}))
    t_col.append(pa.table({"k": pa.array(["Gamma", "Delta"], pa.string()), "v": pa.array([3, 4], pa.int64())}))
    run_ice(
        binary,
        env,
        "MERGE INTO e_coll AS t USING (VALUES ('alpha', CAST(100 AS BIGINT)), ('gamma', CAST(300 AS BIGINT))) AS s(k, v) "
        "ON t.k COLLATE nocase = s.k COLLATE nocase WHEN MATCHED THEN UPDATE SET v = s.v",
    )
    assert read_rows(t_col, ["k", "v"]) == [("Alpha", 100), ("Beta", 2), ("Delta", 4), ("Gamma", 300)]


def test_tpch_requests(binary, baseline, env, cat, proxy):
    con = duckdb.connect()
    con.execute("INSTALL tpch; LOAD tpch; CALL dbgen(sf=0.01)")
    tables = ["nation", "region", "part", "supplier", "partsupp", "customer", "orders", "lineitem"]
    for tbl in tables:
        arrow_tbl = con.sql(f"SELECT * FROM {tbl}").to_arrow_table()
        ice_t = cat.create_table(("default", tbl), schema=arrow_tbl.schema)
        ice_t.append(arrow_tbl)

    queries = con.execute("SELECT query_nr, query FROM tpch_queries() ORDER BY 1").fetchall()
    assert len(queries) == 22, f"expected 22 TPC-H queries, got {len(queries)}"
    file_diffs = []
    req_diffs = []
    for qnr, sql in queries:
        sql = sql.strip().rstrip(";")
        # Run baseline twice to observe any loopback timing variance in request coalescing.
        base_counts = []
        base_files = None
        for _ in range(3):
            proxy.clear()
            run_ice(baseline, env, sql)
            base_counts.append(proxy.total_gets())
            base_files = sorted(proxy.parquet_gets().keys())
        new_counts = []
        new_files = None
        for _ in range(3):
            proxy.clear()
            run_ice(binary, env, sql)
            new_counts.append(proxy.total_gets())
            new_files = sorted(proxy.parquet_gets().keys())
        if base_files != new_files:
            file_diffs.append((f"q{qnr:02d}", base_files, new_files))
        if min(new_counts) > max(base_counts) or max(new_counts) < min(base_counts):
            req_diffs.append((f"q{qnr:02d}", base_counts, new_counts))
    assert not file_diffs, f"TPC-H requested file set changed: {file_diffs}"
    assert not req_diffs, f"TPC-H request count changed: {req_diffs}"
    print(f"ok    TPC-H SF0.01 ({len(queries)} queries): requested files and GET counts match baseline")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("binary")
    ap.add_argument("seed", nargs="?", type=int, default=1)
    ap.add_argument("rounds", nargs="?", type=int, default=24)
    ap.add_argument("--tpch-compare", dest="baseline", default=None)
    args = ap.parse_args()

    binary = os.path.abspath(args.binary)
    mp = free_port()
    moto = subprocess.Popen([sys.executable, "-m", "moto.server", "-p", str(mp)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    wait_up(mp)
    proxy = LoggingS3Proxy(mp)
    s3_url = f"http://127.0.0.1:{proxy.port}"
    boto3.client("s3", endpoint_url=s3_url, region_name="us-east-1", aws_access_key_id="test", aws_secret_access_key="test").create_bucket(Bucket="bucket")
    cp = free_port()
    uri = f"http://127.0.0.1:{cp}"
    env = dict(
        os.environ,
        AWS_ACCESS_KEY_ID="test",
        AWS_SECRET_ACCESS_KEY="test",
        AWS_REGION="us-east-1",
        NO_PROXY="127.0.0.1",
        no_proxy="127.0.0.1",
        ICEBERG_CATALOG_URI=uri,
    )
    cat_proc = subprocess.Popen([sys.executable, REST_CATALOG, str(cp), s3_url, "bucket"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
    wait_up(cp)
    try:
        cat = RestCatalog("c", uri=uri, **{"s3.endpoint": s3_url, "s3.access-key-id": "test", "s3.secret-access-key": "test", "s3.region": "us-east-1"})
        try:
            cat.create_namespace("default")
        except Exception:
            pass
        test_random_rounds(binary, env, cat, proxy, args.seed, args.rounds)
        print(f"ok    random MERGE rounds ({args.rounds}, seed={args.seed})")
        test_edge_cases(binary, env, cat, proxy)
        print("ok    edge cases (nulls, IS NOT DISTINCT FROM, types, schema evolution, NaN/-0.0, text bounds, no stats, evolved partitions)")
        if args.baseline:
            test_tpch_requests(binary, os.path.abspath(args.baseline), env, cat, proxy)
    finally:
        cat_proc.kill()
        proxy.close()
        moto.kill()


if __name__ == "__main__":
    main()
