#!/usr/bin/env python3
"""End-to-end test and randomized Parquet comparison suite for the C11 IB_ROW_SOURCE reader.

Compiles tests/row-sources/reader.c with -std=c11 -Wall -Wextra -Werror into a temporary
directory (never leaving compiled files in the repo), builds multi-row-group RSF1 fixtures
covering all bound Arrow types, verifies all misbehaviour switches and exact-once release
counters, and compares >= 2,000 seeded random SQL queries (local and HTTP, 1/4/8 workers,
arrow/flat/mixed batch modes, exact/may_keep/refuse filter modes, and small --memory)
against identical data in Parquet.

Usage:
    python3 tests/row-sources/check.py ICEBLOOD [--quick] [--queries 2400]
        [--seeds 20270201,20270202,20270203] [--asan] [--valgrind]
"""

import argparse
from collections import Counter
import csv
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import math
import os
from pathlib import Path
import random
import re
import shlex
import struct
import subprocess
import sys
import tempfile
import threading
import time

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
INCLUDE = REPO / "include"

# RSF1 type tags (must match tests/row-sources/reader.c)
T_BOOL = 1
T_INT8 = 2
T_INT16 = 3
T_INT32 = 4
T_INT64 = 5
T_UINT8 = 6
T_UINT16 = 7
T_UINT32 = 8
T_UINT64 = 9
T_FLOAT32 = 10
T_FLOAT64 = 11
T_DATE32 = 12
T_TIME64_US = 13
T_TIMESTAMP_US = 14
T_TIMESTAMPTZ_US = 15
T_TIMESTAMP_NS = 16
T_DECIMAL128 = 17
T_UTF8 = 18
T_BINARY = 19
T_FIXED_BINARY = 20
T_DICT_UTF8 = 21
T_LIST_I64 = 22
T_STRUCT_I64_UTF8 = 23
T_INTERVAL_MDN = 24
T_MAP_UTF8_I64 = 25
T_LIST_U64 = 26
T_TIME64_NS = 27
T_TIMESTAMPTZ_NS = 28
T_TIME32_S = 29
T_TIME32_MS = 30
T_TIMESTAMP_S = 31
T_TIMESTAMP_MS = 32
T_DATE64 = 33


def pack_bitmap(valids):
    n = len(valids)
    out = bytearray((n + 7) // 8)
    for i, ok in enumerate(valids):
        if ok:
            out[i >> 3] |= 1 << (i & 7)
    return bytes(out)


def wrap_nulls(vals, body):
    has_null = any(v is None for v in vals)
    if not has_null:
        return b"\x00" + body
    return b"\x01" + pack_bitmap([v is not None for v in vals]) + body


def encode_varbytes(vals):
    offs = bytearray()
    data = bytearray()
    pos = 0
    offs.extend(struct.pack("<I", 0))
    for v in vals:
        if v is not None:
            b = v.encode("utf-8") if isinstance(v, str) else v
            data.extend(b)
            pos += len(b)
        offs.extend(struct.pack("<I", pos))
    return wrap_nulls(vals, bytes(offs) + bytes(data))


def encode_col_chunk(tag, p1, p2, vals):
    if tag == T_BOOL:
        bits = pack_bitmap([bool(v) if v is not None else False for v in vals])
        return wrap_nulls(vals, bits)
    if tag == T_INT8:
        return wrap_nulls(vals, b"".join(struct.pack("<b", 0 if v is None else v) for v in vals))
    if tag == T_INT16:
        return wrap_nulls(vals, b"".join(struct.pack("<h", 0 if v is None else v) for v in vals))
    if tag in (T_INT32, T_DATE32, T_TIME32_S, T_TIME32_MS):
        return wrap_nulls(vals, b"".join(struct.pack("<i", 0 if v is None else v) for v in vals))
    if tag in (T_INT64, T_DATE64, T_TIME64_US, T_TIME64_NS, T_TIMESTAMP_S, T_TIMESTAMP_MS, T_TIMESTAMP_US, T_TIMESTAMPTZ_US, T_TIMESTAMP_NS, T_TIMESTAMPTZ_NS):
        return wrap_nulls(vals, b"".join(struct.pack("<q", 0 if v is None else v) for v in vals))
    if tag == T_UINT8:
        return wrap_nulls(vals, b"".join(struct.pack("<B", 0 if v is None else v) for v in vals))
    if tag == T_UINT16:
        return wrap_nulls(vals, b"".join(struct.pack("<H", 0 if v is None else v) for v in vals))
    if tag == T_UINT32:
        return wrap_nulls(vals, b"".join(struct.pack("<I", 0 if v is None else v) for v in vals))
    if tag == T_UINT64:
        return wrap_nulls(vals, b"".join(struct.pack("<Q", 0 if v is None else v) for v in vals))
    if tag == T_FLOAT32:
        return wrap_nulls(vals, b"".join(struct.pack("<f", 0.0 if v is None else v) for v in vals))
    if tag == T_FLOAT64:
        return wrap_nulls(vals, b"".join(struct.pack("<d", 0.0 if v is None else v) for v in vals))
    if tag == T_DECIMAL128:
        buf = bytearray()
        for v in vals:
            x = 0 if v is None else v
            buf.extend(int(x).to_bytes(16, "little", signed=True))
        return wrap_nulls(vals, bytes(buf))
    if tag == T_INTERVAL_MDN:
        buf = bytearray()
        for v in vals:
            m, d, ns = (0, 0, 0) if v is None else v
            buf.extend(struct.pack("<iiq", m, d, ns))
        return wrap_nulls(vals, bytes(buf))
    if tag in (T_UTF8, T_BINARY):
        return encode_varbytes(vals)
    if tag == T_FIXED_BINARY:
        zero = b"\x00" * p1
        return wrap_nulls(vals, b"".join(zero if v is None else v for v in vals))
    if tag == T_DICT_UTF8:
        dmap = {}
        dlist = []
        codes = []
        for v in vals:
            if v is None:
                codes.append(0)
            else:
                if v not in dmap:
                    dmap[v] = len(dlist)
                    dlist.append(v.encode("utf-8"))
                codes.append(dmap[v])
        if not dlist:
            dlist = [b""]
        doffs = bytearray()
        dbytes = bytearray()
        pos = 0
        doffs.extend(struct.pack("<I", 0))
        for b in dlist:
            dbytes.extend(b)
            pos += len(b)
            doffs.extend(struct.pack("<I", pos))
        body = (
            struct.pack("<I", len(dlist))
            + bytes(doffs)
            + bytes(dbytes)
            + b"".join(struct.pack("<I", c) for c in codes)
        )
        return wrap_nulls(vals, body)
    if tag in (T_LIST_I64, T_LIST_U64):
        offs = bytearray()
        items = []
        pos = 0
        offs.extend(struct.pack("<I", 0))
        for v in vals:
            if v is not None:
                items.extend(v)
                pos += len(v)
            offs.extend(struct.pack("<I", pos))
        fmt = "<q" if tag == T_LIST_I64 else "<Q"
        item_chunk = wrap_nulls(items, b"".join(struct.pack(fmt, 0 if x is None else x) for x in items))
        return wrap_nulls(vals, bytes(offs) + item_chunk)
    if tag == T_STRUCT_I64_UTF8:
        c0 = [None if v is None else v[0] for v in vals]
        c1 = [None if v is None else v[1] for v in vals]
        b0 = encode_col_chunk(T_INT64, 0, 0, c0)
        b1 = encode_col_chunk(T_UTF8, 0, 0, c1)
        body = struct.pack("<I", len(b0)) + b0 + struct.pack("<I", len(b1)) + b1
        return wrap_nulls(vals, body)
    if tag == T_MAP_UTF8_I64:
        offs = bytearray()
        keys = []
        mvals = []
        pos = 0
        offs.extend(struct.pack("<I", 0))
        for v in vals:
            if v is not None:
                for k, mv in v:
                    keys.append(k)
                    mvals.append(mv)
                pos += len(v)
            offs.extend(struct.pack("<I", pos))
        kb = encode_varbytes(keys)
        vb = encode_col_chunk(T_INT64, 0, 0, mvals)
        body = bytes(offs) + struct.pack("<I", len(kb)) + kb + struct.pack("<I", len(vb)) + vb
        return wrap_nulls(vals, body)
    raise ValueError(f"unsupported tag {tag}")


def write_rsf1(path: Path, schema, groups):
    """Writes an RSF1 file.
    schema: list of (name, tag, p1, p2, nullable)
    groups: list of list-of-column-value-lists (one per row group)
    """
    out = bytearray()
    group_meta = []
    total_rows = 0
    id_col = next((i for i, c in enumerate(schema) if c[0] == "id" and c[1] == T_INT64), None)

    for grp in groups:
        n_rows = len(grp[0]) if grp else 0
        total_rows += n_rows
        rg_off = len(out)
        spans = []
        rg_bytes = bytearray()
        for ci, (_, tag, p1, p2, _) in enumerate(schema):
            c_off = len(rg_bytes)
            chunk = encode_col_chunk(tag, p1, p2, grp[ci])
            rg_bytes.extend(chunk)
            spans.append((c_off, len(chunk)))
        out.extend(rg_bytes)
        has_bounds = 0
        min_id = 0
        max_id = 0
        if id_col is not None:
            non_null = [x for x in grp[id_col] if x is not None]
            if non_null:
                has_bounds = 1
                min_id = min(non_null)
                max_id = max(non_null)
        group_meta.append((rg_off, len(rg_bytes), n_rows, min_id, max_id, has_bounds, spans))

    footer = bytearray()
    footer.extend(struct.pack("<I", len(schema)))
    for name, tag, p1, p2, nullable in schema:
        nb = name.encode("utf-8")
        footer.extend(struct.pack("<BBBBH", tag, p1, p2, 1 if nullable else 0, len(nb)))
        footer.extend(nb)
    footer.extend(struct.pack("<I", len(group_meta)))
    for rg_off, rg_len, n_rows, min_id, max_id, has_bounds, spans in group_meta:
        footer.extend(struct.pack("<QIIqqB", rg_off, rg_len, n_rows, min_id, max_id, has_bounds))
        for c_off, c_len in spans:
            footer.extend(struct.pack("<II", c_off, c_len))

    out.extend(footer)
    out.extend(struct.pack("<QI4s", total_rows, len(footer), b"RSF1"))
    path.write_bytes(out)


ALL_TYPES_SCHEMA = [
    ("id", T_INT64, 0, 0, True),
    ("b_col", T_BOOL, 0, 0, True),
    ("i8_col", T_INT8, 0, 0, True),
    ("i16_col", T_INT16, 0, 0, True),
    ("i32_col", T_INT32, 0, 0, True),
    ("u8_col", T_UINT8, 0, 0, True),
    ("u16_col", T_UINT16, 0, 0, True),
    ("u32_col", T_UINT32, 0, 0, True),
    ("u64_col", T_UINT64, 0, 0, True),
    ("f32_col", T_FLOAT32, 0, 0, True),
    ("val", T_FLOAT64, 0, 0, True),
    ("day", T_DATE32, 0, 0, True),
    ("tm_s", T_TIME32_S, 0, 0, True),
    ("tm_ms", T_TIME32_MS, 0, 0, True),
    ("tm_us", T_TIME64_US, 0, 0, True),
    ("tm_ns", T_TIME64_NS, 0, 0, True),
    ("ts_s", T_TIMESTAMP_S, 0, 0, True),
    ("ts_ms", T_TIMESTAMP_MS, 0, 0, True),
    ("ts_us", T_TIMESTAMP_US, 0, 0, True),
    ("tstz_us", T_TIMESTAMPTZ_US, 0, 0, True),
    ("ts_ns", T_TIMESTAMP_NS, 0, 0, True),
    ("tstz_ns", T_TIMESTAMPTZ_NS, 0, 0, True),
    ("price", T_DECIMAL128, 10, 2, True),
    ("name", T_UTF8, 0, 0, True),
    ("raw_bin", T_BINARY, 0, 0, True),
    ("fix4", T_FIXED_BINARY, 4, 0, True),
    ("tag", T_DICT_UTF8, 0, 0, True),
    ("nums", T_LIST_I64, 0, 0, True),
    ("u64_list", T_LIST_U64, 0, 0, True),
    ("pair", T_STRUCT_I64_UTF8, 0, 0, True),
    ("iv", T_INTERVAL_MDN, 0, 0, True),
    ("kv", T_MAP_UTF8_I64, 0, 0, True),
    ("d64", T_DATE64, 0, 0, True),
]


def make_all_types_groups(n_rows=320, group_size=40):
    tags = ["alpha", "beta", "gamma", "delta"]
    groups = []
    for start in range(0, n_rows, group_size):
        end = min(start + group_size, n_rows)
        cols = [[] for _ in ALL_TYPES_SCHEMA]
        for i in range(start, end):
            # id (with boundaries and NULLs)
            if i == 0:
                rid = -9223372036854775808
            elif i == 1:
                rid = 9223372036854775807
            elif i % 19 == 0:
                rid = None
            else:
                rid = i
            cols[0].append(rid)
            cols[1].append(None if i % 13 == 0 else (i % 2 == 0))
            cols[2].append(None if i % 17 == 0 else (-128 if i == 2 else (127 if i == 3 else (i % 100) - 50)))
            cols[3].append(None if i % 17 == 1 else (-32768 if i == 4 else (32767 if i == 5 else (i * 37) % 1000 - 500)))
            cols[4].append(None if i % 17 == 2 else (-2147483648 if i == 6 else (2147483647 if i == 7 else i * 10 - 500)))
            cols[5].append(None if i % 17 == 3 else (255 if i == 8 else i % 256))
            cols[6].append(None if i % 17 == 4 else (65535 if i == 9 else (i * 101) % 65536))
            # u32_col with 0, 2^31, 2^32-1
            if i == 0:
                u32v = 0
            elif i == 1:
                u32v = 2147483648
            elif i == 2:
                u32v = 4294967295
            elif i % 23 == 0:
                u32v = None
            else:
                u32v = i * 1000000
            cols[7].append(u32v)
            # u64_col with 0, 2^63-1, 2^63, 2^64-1
            if i == 0:
                u64v = 0
            elif i == 1:
                u64v = (1 << 63) - 1
            elif i == 2:
                u64v = 1 << 63
            elif i == 3:
                u64v = (1 << 64) - 1
            elif i % 21 == 0:
                u64v = None
            elif i % 3 == 0:
                u64v = (1 << 63) + i * 97
            else:
                u64v = i * 1000
            cols[8].append(u64v)
            # f32_col and val (Float64) with multiple NaN, -0.0, +0.0, -Inf, +Inf and ties
            if i in (4, 44, 144):
                f32v, f64v = float("nan"), float("nan")
            elif i in (5, 45, 145):
                f32v, f64v = -0.0, -0.0
            elif i in (6, 46, 146):
                f32v, f64v = 0.0, 0.0
            elif i in (7, 47):
                f32v, f64v = float("inf"), float("inf")
            elif i in (8, 48):
                f32v, f64v = float("-inf"), float("-inf")
            elif i % 11 == 0:
                f32v, f64v = None, None
            else:
                f32v, f64v = float((i % 25) - 12) * 0.5, float((i % 25) - 12) * 0.25
            cols[9].append(f32v)
            cols[10].append(f64v)
            # day, times, timestamps
            cols[11].append(None if i % 15 == 0 else 19500 + (i % 90))
            cols[12].append(None if i % 15 == 7 else (i * 13) % 86_400)
            cols[13].append(None if i % 15 == 8 else (i * 1_250) % 86_400_000)
            cols[14].append(None if i % 15 == 1 else (i * 1_000_000) % 86_400_000_000)
            cols[15].append(None if i % 15 == 2 else (i * 1_000_000_123) % 86_400_000_000_000)
            base_s = 1_700_000_000 + i * 3_600
            base_us = base_s * 1_000_000
            cols[16].append(None if i % 15 == 9 else base_s)
            cols[17].append(None if i % 15 == 10 else base_s * 1_000 + (i % 1000))
            cols[18].append(None if i % 15 == 3 else base_us)
            cols[19].append(None if i % 15 == 4 else base_us + 500)
            cols[20].append(None if i % 15 == 5 else base_us * 1000 + (i % 1000))
            cols[21].append(None if i % 15 == 6 else base_us * 1000 + 777)
            cols[22].append(None if i % 13 == 1 else (i * 125 - 5000))
            # name (UTF-8: mix of empty, inline <= 12 bytes, and out-of-line > 12 bytes for string views)
            if i % 17 == 5:
                nm = None
            elif i % 10 == 0:
                nm = f"pre_{i}_mid_end_long_view_payload"
            elif i % 10 == 1:
                nm = f"row_{i}_sub"
            elif i % 10 == 2:
                nm = ""
            else:
                nm = f"row_{i}"
            cols[23].append(nm)
            cols[24].append(None if i % 19 == 2 else bytes([i % 251, (i * 7) % 251, 0, 255]))
            cols[25].append(None if i % 19 == 3 else struct.pack("<I", i))
            cols[26].append(None if i % 11 == 2 else tags[i % 4])
            cols[27].append(None if i % 13 == 3 else ([] if i % 5 == 0 else [i, None if i % 4 == 0 else i * 2]))
            cols[28].append(None if i % 13 == 4 else ([] if i % 5 == 1 else [0, (1 << 63) + i]))
            cols[29].append(None if i % 13 == 5 else (i, f"s_{i % 7}"))
            # Interval with deliberate 1 month == 30 days ties and sub-microsecond truncation
            if i % 13 == 6:
                iv_v = None
            elif i % 17 == 0:
                iv_v = (1, 0, 500) # 30 days + 0 us (500 ns truncates to 0)
            elif i % 17 == 1:
                iv_v = (0, 30, 0)  # 30 days + 0 us (ties with above!)
            else:
                iv_v = (i % 4, i % 10, (i % 6) * 1_000_000_000)
            cols[30].append(iv_v)
            cols[31].append(None if i % 13 == 7 else ([] if i % 4 == 0 else [("k1", i), (f"k{i % 3 + 2}", None if i % 2 == 0 else i * 3)]))
            # d64 (Date64 ms) with non-zero time-of-day so rows on the same day tie after flooring
            cols[32].append(None if i % 15 == 0 else (19500 + (i % 15)) * 86_400_000 + (i % 20) * 3_600_000)
        groups.append(cols)
    return groups


class RangeHandler(BaseHTTPRequestHandler):
    files = {}
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    def _get_body(self):
        return self.files.get(self.path)

    def do_HEAD(self):
        try:
            body = self._get_body()
            if body is None:
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.send_header("Connection", "close")
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Connection", "close")
            self.end_headers()
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self):
        try:
            body = self._get_body()
            if body is None:
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.send_header("Connection", "close")
                self.end_headers()
                return
            rng = self.headers.get("Range")
            if rng and rng.lower().startswith("bytes="):
                spec = rng[6:].strip()
                total = len(body)
                if spec.startswith("-"):
                    suf = min(int(spec[1:]), total)
                    lo = total - suf
                    hi = total - 1
                else:
                    a, b = spec.split("-", 1)
                    lo = int(a)
                    hi = min(int(b), total - 1) if b else total - 1
                chunk = body[lo : hi + 1] if lo <= hi and lo < total else b""
                if self.path.startswith("/slow_") and len(chunk) > 100:
                    time.sleep(0.025)
                self.send_response(206)
                self.send_header("Content-Range", f"bytes {lo}-{hi}/{total}")
                self.send_header("Content-Length", str(len(chunk)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(chunk)
                return
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass


def start_http_server(file_map):
    class H(RangeHandler):
        files = file_map

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    return srv, srv.server_address[1]


def build_reader(out_so: Path, asan: bool = False, ubsan_trap: bool = False):
    cc_env = os.environ.get("CC")
    if cc_env:
        cc = shlex.split(cc_env)
    else:
        for cand in ("clang", "cc", "gcc"):
            if subprocess.run(["which", cand], capture_output=True).returncode == 0:
                cc = [cand]
                break
        else:
            raise RuntimeError("no C compiler found")
    cmd = [
        *cc,
        "-std=c11",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-O2",
        "-g",
        "-fPIC",
        "-shared",
        "-I",
        str(INCLUDE),
        str(HERE / "reader.c"),
        "-o",
        str(out_so),
        "-lpthread",
        "-lm",
    ]
    if asan:
        cmd.insert(-2, "-fsanitize=address,undefined")
        cmd.insert(-2, "-fno-omit-frame-pointer")
    elif ubsan_trap:
        cmd.insert(-2, "-fsanitize=undefined")
        cmd.insert(-2, "-fsanitize-trap=undefined")
        cmd.insert(-2, "-fno-omit-frame-pointer")
    subprocess.run(cmd, check=True)
    return cc[0]


def find_asan_preload(cc_bin: str) -> str:
    p = subprocess.run([cc_bin, "-print-file-name=libclang_rt.asan-x86_64.so"], capture_output=True, text=True)
    cand = p.stdout.strip()
    if cand and os.path.exists(cand):
        return cand
    p2 = subprocess.run([cc_bin, "-print-file-name=libasan.so"], capture_output=True, text=True)
    cand2 = p2.stdout.strip()
    if cand2 and os.path.exists(cand2):
        return cand2
    for root in ("/usr/lib/llvm-18/lib/clang", "/usr/lib/llvm-17/lib/clang", "/usr/lib/llvm-16/lib/clang", "/usr/lib/clang", "/usr/lib"):
        if os.path.isdir(root):
            for dirpath, _, filenames in os.walk(root):
                for fn in filenames:
                    if ("libclang_rt.asan" in fn or fn.startswith("libasan.so")) and fn.endswith(".so"):
                        return os.path.join(dirpath, fn)
    return ""


READS_RE = re.compile(
    r"reads\(pulled=(\d+) done=(\d+) live_bufs=(\d+) bad_into=(\d+) overflow=(\d+) cancelled=(\d+)\)"
)


def run_cli(binary, sql, extensions=(), workers=4, memory=None, mode="csv", extra_args=(),
            valgrind=False, env_extra=None, check_lifecycle=True, expect_error=None,
            min_cancelled_reads=0, timeout=60):
    cmd = []
    if valgrind:
        cmd.extend(["valgrind", "--error-exitcode=99", "--quiet", "--leak-check=no", "--trace-children=yes"])
    cmd.extend([binary, "--no-init", "--workers", str(workers), "--mode", mode])
    if memory is not None:
        cmd.extend(["--memory", str(memory)])
    for ext in extensions:
        cmd.extend(["--extension", ext])
    cmd.extend(extra_args)
    if sql is not None:
        cmd.append(sql)
    env = os.environ.copy()
    if valgrind and "GLIBC_TUNABLES" not in env:
        env["GLIBC_TUNABLES"] = "glibc.malloc.hugetlb=1"
    if env_extra:
        env.update(env_extra)
    p = subprocess.run(cmd, text=True, capture_output=True, env=env, timeout=timeout)
    detail = f"cmd={cmd!r}\nexit={p.returncode}\nstderr:\n{p.stderr}\nstdout:\n{p.stdout[:800]}"
    if expect_error is not None:
        if p.returncode == 0 or expect_error.lower() not in p.stderr.lower():
            raise AssertionError(f"expected error containing {expect_error!r}\n{detail}")
    else:
        if p.returncode != 0:
            raise AssertionError(f"unexpected failure\n{detail}")
    if check_lifecycle and extensions:
        if "rsf close: 0 live jobs, 0 live schemas, 0 live arrays, 0 live batches, 0 double_closes" not in p.stderr:
            raise AssertionError(f"lifecycle leak or missing close\n{detail}")
        m = READS_RE.search(p.stderr)
        if not m:
            raise AssertionError(f"missing reads(...) lifecycle summary\n{detail}")
        pulled, done, live_bufs, bad_into, overflow, cancelled = (int(x) for x in m.groups())
        if pulled != done or live_bufs != 0 or bad_into != 0 or overflow != 0:
            raise AssertionError(
                f"read lifecycle invariant violated: pulled={pulled} done={done} "
                f"live_bufs={live_bufs} bad_into={bad_into} overflow={overflow}\n{detail}"
            )
        if cancelled < min_cancelled_reads:
            raise AssertionError(
                f"expected at least {min_cancelled_reads} cancelled reads, got {cancelled}\n{detail}"
            )
    # Also check order pushdown counters if present
    m_ord = re.search(r"order\(pushes=(-?\d+) rows=(-?\d+)\)", p.stderr)
    if m_ord:
        p.order_pushes = int(m_ord.group(1))
        p.rows_emitted = int(m_ord.group(2))
    else:
        p.order_pushes = 0
        p.rows_emitted = 0
    return p


def rand_predicate(rng: random.Random, alias: str) -> str:
    p = f"{alias}." if alias else ""
    k = rng.randrange(18)
    if k == 0:
        cut = rng.randrange(300)
        op = rng.choice(["=", "<>", "<", "<=", ">", ">="])
        return f"{p}id {op} {cut}"
    if k == 1:
        a, b, c = rng.randrange(300), rng.randrange(300), rng.randrange(300)
        return f"{p}id in ({a}, {b}, {c})" if rng.randrange(2) == 0 else f"{p}id in ({a}, {b}, null)"
    if k == 2:
        return f"{p}id is null or {p}id = 9223372036854775807 or {p}id = -9223372036854775808"
    if k == 3:
        t1, t2 = rng.choice(["alpha", "beta", "gamma", "delta"]), rng.choice(["alpha", "beta", "gamma", "delta"])
        return f"{p}tag = '{t1}'" if rng.randrange(2) == 0 else f"{p}tag in ('{t1}', '{t2}')"
    if k == 4:
        return rng.choice([
            f"{p}val = 0.0",
            f"{p}val > 5.0",
            f"{p}val < -5.0 or isnan({p}val)",
            f"{p}val is null or {p}val >= 0.0",
        ])
    if k == 5:
        return rng.choice([
            f"starts_with({p}name, 'pre_')",
            f"contains({p}name, '_sub')",
            f"{p}name like 'row_1%'",
            f"{p}name = '' or {p}name is null",
        ])
    if k == 6:
        return f"{p}name collate nocase = 'pre_10_mid_end' or {p}name like '%_mid_%'"
    if k == 7:
        d = rng.randrange(90)
        mo = 6 + d // 30
        da = 1 + d % 28
        return f"{p}day >= date '2023-0{mo}-{da:02d}'"
    if k == 8:
        cut = rng.randrange(250) - 50
        return f"{p}price >= {cut}.00 and {p}price is not null"
    if k == 9:
        return rng.choice([
            f"{p}u32_col = 4294967295 or {p}u32_col = 2147483648 or {p}u32_col = 0",
            f"{p}u32_col > 100000",
            f"{p}u32_col is not null and {p}u32_col <= 2147483648",
        ])
    if k == 10:
        return rng.choice([
            f"{p}u64_col >= 9223372036854775808",
            f"{p}u64_col = 18446744073709551615 or {p}u64_col = 0",
            f"{p}u64_col < 9223372036854775808 and {p}u64_col > 50000",
            f"{p}u64_col is null or {p}u64_col >= 9223372036854775807",
        ])
    if k == 11:
        return f"{p}b_col = {rng.choice(['true', 'false'])} or {p}i8_col = -128"
    if k == 12:
        return f"{p}i16_col >= 0 and {p}u16_col < 60000"
    if k == 13:
        return f"{p}nums is not null and len({p}nums) > 0"
    if k == 14:
        return f"{p}u64_list is not null and list_max({p}u64_list) >= 9223372036854775808"
    if k == 15:
        return f"{p}pair is not null and {p}pair.a >= 50"
    if k == 16:
        cut = rng.randrange(200)
        return f"{p}id between {cut} and {cut + 80}"
    return "true"


def gen_random_query(rng: random.Random, rs_expr: str, pq_expr: str):
    kind = rng.randrange(10)
    p1 = rand_predicate(rng, "a")
    p2 = rand_predicate(rng, "b")
    p0 = rand_predicate(rng, "")
    lim1 = 1 + rng.randrange(15)
    lim2 = 1 + rng.randrange(10)
    off1 = rng.randrange(6)
    mult = 1 + rng.randrange(9)

    if kind == 0:
        sub = rng.randrange(4)
        if sub == 0:
            tpl = f"select a.id, a.tag from __S__ a where ({p1}) and a.id in (select b.id * {mult} from __S__ b where ({p2}) and b.id between 0 and 100) order by a.id nulls last, a.tag nulls last"
        elif sub == 1:
            tpl = f"select a.id, a.u32_col from __S__ a where ({p1}) and a.id not in (select b.id from __S__ b where b.id is not null and ({p2})) order by a.id nulls last, a.u32_col nulls last limit {lim1}"
        elif sub == 2:
            tpl = f"select a.id, a.u64_col from __S__ a where ({p1}) and exists (select 1 from __S__ b where b.tag = a.tag and ({p2})) order by a.id nulls last, a.u64_col nulls last limit {lim1}"
        else:
            tpl = f"select a.id, a.price from __S__ a where ({p1}) and not exists (select 1 from __S__ b where b.id = a.id and ({p2})) order by a.id nulls last, a.price nulls last limit {lim1}"
    elif kind == 1:
        sub = rng.randrange(3)
        if sub == 0:
            tpl = f"with t as not materialized (select * from __S__) select (select count(*) from (select id from t where ({p0}) limit {lim1})), (select count(*) from t), (select count(*) from t where tag = 'beta')"
        elif sub == 1:
            tpl = f"with t as not materialized (select * from __S__) select (select count(*) from (select id from t limit {lim1})), (select count(*) from (select id from t where u64_col >= 9223372036854775808 limit {lim2})), (select min(u64_col) from t)"
        else:
            tpl = f"with t as not materialized (select * from __S__) select a.id, b.tag from (select id, tag from t where ({p0}) order by id nulls last, tag nulls last limit {lim1}) a left join (select id, tag from t where tag is not null order by id nulls last limit {lim2}) b on a.id = b.id order by a.id nulls last, b.tag nulls last"
    elif kind == 2:
        if rng.randrange(2) == 0:
            return (
                f"select count(*), count(id), min(u64_col), max(u64_col) from (select id, tag, u64_col from ({rs_expr}) a where ({p1}) union all select id, tag, u64_col from ({pq_expr}) b where ({p2}))",
                f"select count(*), count(id), min(u64_col), max(u64_col) from (select id, tag, u64_col from ({pq_expr}) a where ({p1}) union all select id, tag, u64_col from ({pq_expr}) b where ({p2}))",
            )
        return (
            f"select tag, count(*), sum(price) from (select id, tag, price from ({pq_expr}) a where ({p1}) union all select id, tag, price from ({rs_expr}) b where ({p2})) group by tag order by tag nulls last",
            f"select tag, count(*), sum(price) from (select id, tag, price from ({pq_expr}) a where ({p1}) union all select id, tag, price from ({pq_expr}) b where ({p2})) group by tag order by tag nulls last",
        )
    elif kind == 3:
        if rng.randrange(2) == 0:
            tpl = f"select a.id, (select count(*) from __S__ b where b.tag = a.tag and b.id < a.id and b.id > 0) c from __S__ a where ({p1}) order by a.id nulls last, c limit {lim1}"
        else:
            tpl = f"select a.id, (select max(b.u64_col) from __S__ b where b.tag = a.tag and ({p2})) m from __S__ a where ({p1}) order by a.id nulls last, m nulls last limit {lim1}"
    elif kind == 4:
        k = 1 + rng.randrange(4)
        tpl = f"select id, tag, r from (select id, tag, row_number() over (partition by tag order by id nulls last, name nulls last) r from __S__ where ({p0})) where r <= {k} order by tag nulls last, r"
    elif kind == 5:
        start_id = 10 + rng.randrange(40)
        tpl = f"with recursive r(step, id) as (select 0, id from __S__ where id = {start_id} union all select r.step + 1, s.id from r join __S__ s on s.id = r.id + 1 where r.step < 3) select step, id from r order by step, id"
    elif kind == 6:
        sub = rng.randrange(3)
        if sub == 0:
            tpl = f"select a.tag, count(*), sum(b.u32_col) from (select id, tag from __S__ where ({p0}) order by id nulls last, tag nulls last limit {lim1}) a join __S__ b on a.id = b.id group by a.tag order by a.tag nulls last"
        elif sub == 1:
            tpl = f"select count(*), min(u64_col), max(u64_col) from (select u64_col from __S__ where ({p0}) order by u64_col desc nulls last limit {lim1} offset {off1})"
        else:
            tpl = f"select count(*) from (select id from __S__ where ({p0}) limit {lim1})"
    elif kind == 7:
        tpl = f"select id, b_col, i8_col, i16_col, i32_col, u8_col, u16_col, u32_col, u64_col, f32_col, val, day, tm_s, tm_ms, tm_us, ts_s, ts_ms, ts_us, price, name, tag, len(nums), len(u64_list), pair.a from __S__ where ({p0}) order by id nulls last, name nulls last, u64_col nulls last limit {lim1} offset {off1}"
    elif kind == 8:
        return (
            f"select a.id, b.tag, a.u64_col from ({rs_expr}) a left join ({pq_expr}) b on a.id = b.id and ({p2}) where ({p1}) order by a.id nulls last, b.tag nulls last, a.u64_col nulls last limit {lim1}",
            f"select a.id, b.tag, a.u64_col from ({pq_expr}) a left join ({pq_expr}) b on a.id = b.id and ({p2}) where ({p1}) order by a.id nulls last, b.tag nulls last, a.u64_col nulls last limit {lim1}",
        )
    else:
        tpl = f"select tag, count(*), count(val), sum(price), min(u32_col), max(u64_col) from __S__ where ({p0}) group by tag having count(*) >= 1 order by tag nulls last"

    return tpl.replace("__S__", f"({rs_expr})"), tpl.replace("__S__", f"({pq_expr})")


def run_batch_compare(binary, so_path, pairs, workers, memory, valgrind, env_extra):
    """Runs a batch of (rs_sql, pq_sql) pairs in one iceblood invocation each; bisects on diff."""
    sep_tpl = "select '__RS_SEP_{i}__'"
    rs_script = ";\n".join(f"{sep_tpl.format(i=i)};\n{rs_q}" for i, (rs_q, _) in enumerate(pairs))
    pq_script = ";\n".join(f"{sep_tpl.format(i=i)};\n{pq_q}" for i, (_, pq_q) in enumerate(pairs))

    p_pq = run_cli(binary, pq_script, extensions=(), workers=2, memory=None, mode="csv",
                   valgrind=False, env_extra=None, check_lifecycle=False, timeout=180)
    p_rs = run_cli(binary, rs_script, extensions=(str(so_path),), workers=workers, memory=memory, mode="csv",
                   valgrind=valgrind, env_extra=env_extra, check_lifecycle=True, timeout=300)

    if p_rs.stdout == p_pq.stdout:
        return

    # Pinpoint the exact failing query
    marker = re.compile(r"__RS_SEP_(\d+)__\n")
    rs_parts = marker.split(p_rs.stdout)
    pq_parts = marker.split(p_pq.stdout)
    for i, (rs_q, pq_q) in enumerate(pairs):
        rs_s = rs_parts[2 * i + 2] if 2 * i + 2 < len(rs_parts) else "<missing>"
        pq_s = pq_parts[2 * i + 2] if 2 * i + 2 < len(pq_parts) else "<missing>"
        if rs_s != pq_s:
            raise AssertionError(
                f"MISMATCH in batch query {i} (workers={workers}, memory={memory}):\n"
                f"RS SQL: {rs_q}\nPQ SQL: {pq_q}\n"
                f"RS OUT:\n{rs_s[:600]}\nPQ OUT:\n{pq_s[:600]}"
            )
    raise AssertionError("batch outputs differed without locating index")


TOPN_KEY_COLS = [
    ("id", "plain"),
    ("b_col", "plain"),
    ("i8_col", "plain"),
    ("i16_col", "plain"),
    ("i32_col", "plain"),
    ("u8_col", "plain"),
    ("u16_col", "plain"),
    ("u32_col", "plain"),
    ("u64_col", "plain"),
    ("f32_col", "float"),
    ("val", "float"),
    ("day", "plain"),
    ("d64", "plain"),
    ("tm_s", "plain"),
    ("tm_ms", "plain"),
    ("tm_us", "plain"),
    ("tm_ns", "plain"),
    ("ts_s", "plain"),
    ("ts_ms", "plain"),
    ("ts_us", "plain"),
    ("tstz_us", "plain"),
    ("ts_ns", "plain"),
    ("tstz_ns", "plain"),
    ("price", "plain"),
    ("name", "plain"),
    ("raw_bin", "plain"),
    ("fix4", "plain"),
    ("tag", "plain"),
    ("iv", "interval"),
]


def parse_csv_rows(text: str):
    """Parses iceblood --mode csv output into a list of row tuples (skipping header)."""
    if not text.strip():
        return []
    rows = list(csv.reader(io.StringIO(text)))
    return [tuple(r) for r in rows[1:]] if len(rows) >= 1 else []


INTERVAL_PART_RE = re.compile(r"([+-]?\d+)\s+(year|years|mon|mons|month|months|day|days)")
INTERVAL_TIME_RE = re.compile(r"([+-]?)(\d+):(\d{2}):(\d{2})(?:\.(\d+))?")


def norm_interval_us(s: str):
    """Normalizes an Iceblood/DuckDB interval string to total microseconds (1 month = 30 days)."""
    if s == "" or s.upper() == "NULL":
        return None
    months = 0
    days = 0
    for num_s, unit in INTERVAL_PART_RE.findall(s):
        v = int(num_s)
        if unit.startswith("year"):
            months += v * 12
        elif unit.startswith("mon"):
            months += v
        elif unit.startswith("day"):
            days += v
    micros = 0
    m = INTERVAL_TIME_RE.search(s)
    if m:
        sign = -1 if m.group(1) == "-" else 1
        hh, mm, ss = int(m.group(2)), int(m.group(3)), int(m.group(4))
        frac = m.group(5) or ""
        frac_us = int((frac + "000000")[:6])
        micros = sign * (((hh * 3600) + (mm * 60) + ss) * 1_000_000 + frac_us)
    return (months * 30 + days) * 86_400_000_000 + micros


def norm_key_cell(val: str, kind: str):
    if val == "" or val == "NULL":
        return None
    if kind == "float":
        low = val.lower()
        if "nan" in low:
            return "NaN"
        try:
            f = float(val)
            if math.isnan(f):
                return "NaN"
            if f == 0.0:
                return 0.0
            return f
        except ValueError:
            return val
    if kind == "interval":
        return norm_interval_us(val)
    return val


def norm_key_tuple(row, key_kinds):
    return tuple(norm_key_cell(row[i], key_kinds[i]) for i in range(len(key_kinds)))


def run_batch_tie_aware(binary, so_path, items, pq_path, workers, memory, valgrind, env_extra, pool_cache):
    """Runs a batch of (rs_sql, pq_sql, pool_sql, key_kinds) queries with tie-aware comparison."""
    sep_tpl = "select '__RS_TOPN_{i}__'"
    rs_script = ";\n".join(f"{sep_tpl.format(i=i)};\n{it[0]}" for i, it in enumerate(items))
    pq_script = ";\n".join(f"{sep_tpl.format(i=i)};\n{it[1]}" for i, it in enumerate(items))

    p_pq = run_cli(binary, pq_script, extensions=(), workers=2, memory=None, mode="csv",
                   valgrind=False, env_extra=None, check_lifecycle=False, timeout=180)
    p_rs = run_cli(binary, rs_script, extensions=(str(so_path),), workers=workers, memory=memory, mode="csv",
                   valgrind=valgrind, env_extra=env_extra, check_lifecycle=True, timeout=300)

    if p_rs.stdout == p_pq.stdout:
        return

    marker = re.compile(r"(?m)^'__RS_TOPN_(\d+)__'\n__RS_TOPN_\1__\n")
    rs_parts = marker.split(p_rs.stdout)
    pq_parts = marker.split(p_pq.stdout)
    for i, (rs_sql, pq_sql, pool_sql, key_kinds) in enumerate(items):
        rs_s = rs_parts[2 * i + 2] if 2 * i + 2 < len(rs_parts) else "<missing>"
        pq_s = pq_parts[2 * i + 2] if 2 * i + 2 < len(pq_parts) else "<missing>"
        if rs_s == pq_s:
            continue
        rs_rows = parse_csv_rows(rs_s)
        pq_rows = parse_csv_rows(pq_s)
        if not key_kinds:
            raise AssertionError(
                f"TOPN EXACT MISMATCH item {i} (workers={workers}):\nRS SQL: {rs_sql}\nPQ SQL: {pq_sql}\n"
                f"RS OUT:\n{rs_s[:600]}\nPQ OUT:\n{pq_s[:600]}"
            )
        if len(rs_rows) != len(pq_rows):
            raise AssertionError(
                f"TOPN ROW COUNT MISMATCH item {i} (rs={len(rs_rows)} pq={len(pq_rows)}):\n"
                f"RS SQL: {rs_sql}\nPQ SQL: {pq_sql}"
            )
        rs_keys = [norm_key_tuple(r, key_kinds) for r in rs_rows]
        pq_keys = [norm_key_tuple(r, key_kinds) for r in pq_rows]
        if rs_keys != pq_keys:
            raise AssertionError(
                f"TOPN SORTED KEYS MISMATCH item {i} (workers={workers}):\nRS SQL: {rs_sql}\nPQ SQL: {pq_sql}\n"
                f"RS KEYS: {rs_keys[:10]}\nPQ KEYS: {pq_keys[:10]}"
            )
        # Verify every returned row exists in the reference pool with valid multiplicity.
        if pool_sql not in pool_cache:
            p_pool = run_cli(binary, pool_sql, extensions=(), workers=2, mode="csv",
                             check_lifecycle=False, timeout=60)
            pool_cache[pool_sql] = Counter(parse_csv_rows(p_pool.stdout))
        pool_cnt = pool_cache[pool_sql]
        rs_cnt = Counter(rs_rows)
        for row, cnt in rs_cnt.items():
            if cnt > pool_cnt.get(row, 0):
                raise AssertionError(
                    f"TOPN PHANTOM/DUPLICATE ROW item {i}: row={row!r} count={cnt} > ref={pool_cnt.get(row, 0)}\n"
                    f"RS SQL: {rs_sql}\nPOOL SQL: {pool_sql}"
                )


def run_duckdb_oracle_checks(binary, so_path, rsf_path, pq_path, env_extra, valgrind):
    """Validates SQL semantics directly against DuckDB 2.0.1 on the same Parquet file."""
    try:
        import duckdb  # type: ignore
    except ImportError:
        return 0

    con = duckdb.connect(":memory:")
    duck_cases = [
        # (sql_template_with_TBL, key_kinds, allow_ties)
        ("select val, id from TBL order by val desc nulls first, id asc nulls last limit 10 offset 1", ["float", "plain"], False),
        ("select val, id from TBL order by val asc nulls last, id asc nulls last limit 10", ["float", "plain"], False),
        ("select f32_col, id from TBL order by f32_col desc nulls last, id asc nulls last limit 12", ["float", "plain"], False),
        ("select u64_col, id from TBL order by u64_col desc nulls last, id asc nulls last limit 8", ["plain", "plain"], False),
        ("select price, id from TBL order by price asc nulls first, id asc nulls last limit 8 offset 2", ["plain", "plain"], False),
        ("select d64, id from TBL order by d64 asc nulls last, id asc nulls last limit 15", ["plain", "plain"], False),
        ("select iv, id from TBL order by iv asc nulls last limit 12 offset 3", ["interval"], True),
        ("select tag, id from TBL order by tag asc nulls last limit 15 offset 5", ["plain"], True),
        ("select tag, id from TBL order by tag desc nulls first, id % 13 asc, id asc nulls last limit 10", ["plain", "plain"], False),
        ("select name from TBL where tag = 'alpha' order by id desc nulls last limit 7 offset 2", None, False),
        ("select id from TBL order by id limit 0", None, False),
        ("select id from TBL order by id asc nulls last limit 5 percent", None, False),
        ("select distinct tag from TBL order by tag desc nulls last limit 3", None, False),
        ("select tag, count(*) from TBL group by tag order by tag asc nulls last limit 3", None, False),
        ("select id, tag from TBL qualify rank() over (order by tag asc nulls last) <= 5 order by tag asc nulls last, id asc nulls last", None, False),
        ("select id, tag from TBL qualify row_number() over (partition by tag order by id asc nulls last) <= 2 order by tag asc nulls last, id asc nulls last", None, False),
        ("select a.id, b.tag from TBL a join TBL b on a.id = b.id order by a.id asc nulls last limit 8", None, False),
        ("select a.id, b.tag from TBL a left join TBL b on a.id = b.id and b.tag = 'beta' order by a.id asc nulls last limit 8", None, False),
        ("select id from TBL where tag = 'alpha' union select id from TBL where tag = 'beta' order by id asc nulls last limit 10", None, False),
        ("select id from TBL where tag = 'alpha' union all select id from TBL where tag = 'beta' order by id asc nulls last limit 10", None, False),
        ("select id from (select id, tag from TBL order by id desc nulls last limit 20) order by tag asc nulls last, id asc nulls last limit 6", None, False),
        ("select id from TBL order by id asc nulls last limit 10 offset 9223372036854775800", None, False),
        ("select tag, id from TBL order by tag collate nocase asc nulls last, id asc nulls last limit 10", None, False),
        ("select b_col, id from TBL order by b_col desc nulls first limit 10 offset 2", ["plain"], True),
    ]
    checked = 0
    for mode_o in ("per_worker", "scan_wide"):
        rs_tbl = f"read_rsf('{rsf_path}', mode := 'flat', order_mode := '{mode_o}')"
        pq_tbl = f"read_parquet('{pq_path}')"
        sep_tpl = "select '__DK_{i}__'"
        rs_script = ";\n".join(f"{sep_tpl.format(i=i)};\n{q.replace('TBL', rs_tbl)}" for i, (q, _, _) in enumerate(duck_cases))
        p_rs = run_cli(binary, rs_script, extensions=(str(so_path),), workers=4, mode="csv",
                       valgrind=valgrind, env_extra=env_extra, check_lifecycle=True, timeout=180)
        parts = re.compile(r"(?m)^'__DK_(\d+)__'\n__DK_\1__\n").split(p_rs.stdout)
        for i, (q, key_kinds, allow_ties) in enumerate(duck_cases):
            rs_rows = parse_csv_rows(parts[2 * i + 2])
            dk_q = q.replace("TBL", pq_tbl)
            dk_raw = con.execute(dk_q).fetchall()
            assert len(rs_rows) == len(dk_raw), (
                f"DuckDB 2.0.1 row count mismatch ({mode_o}) q=[{q}]: rs={len(rs_rows)} duck={len(dk_raw)}"
            )
            if allow_ties and key_kinds:
                # Compare normalized first key column against DuckDB 2.0.1
                for r_i, (rs_r, dk_r) in enumerate(zip(rs_rows, dk_raw)):
                    k0_rs = norm_key_cell(rs_r[0], key_kinds[0])
                    dk_v = dk_r[0]
                    if dk_v is None:
                        k0_dk = None
                    elif key_kinds[0] == "float":
                        k0_dk = "NaN" if math.isnan(float(dk_v)) else (0.0 if float(dk_v) == 0.0 else float(dk_v))
                    elif key_kinds[0] == "interval":
                        # duckdb returns relativedelta or timedelta
                        m_dk = getattr(dk_v, "months", 0) + getattr(dk_v, "years", 0) * 12
                        d_dk = getattr(dk_v, "days", 0)
                        us_dk = getattr(dk_v, "microseconds", 0) + getattr(dk_v, "seconds", 0) * 1_000_000
                        if hasattr(dk_v, "hours"):
                            us_dk += (dk_v.hours * 3600 + dk_v.minutes * 60) * 1_000_000
                        k0_dk = (m_dk * 30 + d_dk) * 86_400_000_000 + us_dk
                    elif isinstance(dk_v, bool):
                        k0_dk = "true" if dk_v else "false"
                    else:
                        k0_dk = str(dk_v)
                    assert k0_rs == k0_dk, (
                        f"DuckDB 2.0.1 tie key mismatch ({mode_o}) row {r_i} q=[{q}]: rs={k0_rs!r} duck={k0_dk!r}"
                    )
            else:
                # Verify exact agreement with Iceblood Parquet as well as DuckDB row count & non-null values
                for r_i, (rs_r, dk_r) in enumerate(zip(rs_rows, dk_raw)):
                    for c_i, (rv, dv) in enumerate(zip(rs_r, dk_r)):
                        if dv is None:
                            assert rv in ("", "NULL"), f"DuckDB NULL mismatch q=[{q}] row {r_i} col {c_i}: rs={rv!r}"
                        elif isinstance(dv, float):
                            if math.isnan(dv):
                                assert "nan" in rv.lower(), f"DuckDB NaN mismatch q=[{q}] row {r_i}: rs={rv!r}"
                            elif math.isinf(dv):
                                assert float(rv) == dv, f"DuckDB Inf mismatch q=[{q}] row {r_i}: rs={rv!r} duck={dv!r}"
                            else:
                                assert abs(float(rv) - dv) <= 1e-5 * max(1.0, abs(dv)), (
                                    f"DuckDB float mismatch q=[{q}] row {r_i}: rs={rv!r} duck={dv!r}"
                                )
                        elif isinstance(dv, bool):
                            assert rv.lower() == ("true" if dv else "false")
                        elif isinstance(dv, int):
                            assert int(rv) == dv, f"DuckDB int mismatch q=[{q}] row {r_i}: rs={rv!r} duck={dv!r}"
            checked += 1
    con.close()
    return checked


def gen_random_topn_query(rng: random.Random, rs_expr: str, pq_expr: str):
    """Generates a randomized ordered-LIMIT or negative-shape query with tie-aware metadata."""
    shape = rng.randrange(12)
    n_keys = 1 + rng.randrange(3)
    chosen_keys = rng.sample(TOPN_KEY_COLS, n_keys)
    order_parts = []
    for cname, _ in chosen_keys:
        d = rng.choice(["asc", "desc"])
        nl = rng.choice(["nulls first", "nulls last"])
        order_parts.append(f"{cname} {d} {nl}")
    lim = 1 + rng.randrange(20)
    off = rng.choice([0, 0, 1, 3, 7, 15])
    off_sql = f" offset {off}" if off > 0 else ""

    # Exact-eligible predicates vs non-exact predicates
    pred_kind = rng.randrange(6)
    if pred_kind == 0:
        where_sql = ""
    elif pred_kind == 1:
        t = rng.choice(["alpha", "beta", "gamma", "delta"])
        where_sql = f" where tag = '{t}'"
    elif pred_kind == 2:
        cut = rng.randrange(220)
        where_sql = f" where id >= {cut}"
    elif pred_kind == 3:
        where_sql = " where b_col = true"
    elif pred_kind == 4:
        where_sql = " where val > 0.0" # float filter -> residual kept, order NOT pushed
    else:
        where_sql = f" where ({rand_predicate(rng, '')})"

    if shape <= 4:
        # Standard direct ORDER BY (1..3 keys) with many ties + payload columns
        key_sel = ", ".join(c for c, _ in chosen_keys)
        key_kinds = [k for _, k in chosen_keys]
        payload = rng.choice(["id, name", "id, tag, u64_col", "name, price"])
        sel_list = f"{key_sel}, {payload}"
        ord_sql = ", ".join(order_parts)
        q_tpl = f"select {sel_list} from __S__{where_sql} order by {ord_sql} limit {lim}{off_sql}"
        pool_sql = f"select {sel_list} from ({pq_expr}){where_sql}"
        return q_tpl.replace("__S__", f"({rs_expr})"), q_tpl.replace("__S__", f"({pq_expr})"), pool_sql, key_kinds
    if shape == 5:
        # Prefix pushdown: eligible column prefix followed by an expression key!
        c0, k0 = chosen_keys[0]
        d0 = rng.choice(["asc", "desc"])
        nl0 = rng.choice(["nulls first", "nulls last"])
        q_tpl = f"select {c0}, id, name from __S__{where_sql} order by {c0} {d0} {nl0}, id % 13 desc nulls last, id asc nulls last limit {lim}{off_sql}"
        pool_sql = f"select {c0}, id, name from ({pq_expr}){where_sql}"
        return q_tpl.replace("__S__", f"({rs_expr})"), q_tpl.replace("__S__", f"({pq_expr})"), pool_sql, [k0, "plain"]
    if shape == 6:
        # Non-projected ORDER BY key (key column omitted from final SELECT)
        c0, k0 = chosen_keys[0]
        d0 = rng.choice(["asc", "desc"])
        nl0 = rng.choice(["nulls first", "nulls last"])
        # id is NULL in several rows, so the selected columns come last to leave one right answer.
        q_tpl = f"select name, price from __S__{where_sql} order by {c0} {d0} {nl0}, id asc nulls last, name, price limit {lim}{off_sql}"
        return q_tpl.replace("__S__", f"({rs_expr})"), q_tpl.replace("__S__", f"({pq_expr})"), "", None
    if shape == 7:
        # Negative shape: SELECT DISTINCT / GROUP BY / aggregates
        if rng.randrange(2) == 0:
            # Equal values may differ as text (0.0 and -0.0, 30 days and 1 month), and any may stand for the group.
            c0, k0 = chosen_keys[0]
            q_tpl = f"select distinct {c0} from __S__{where_sql} order by {c0} desc nulls last limit {lim}{off_sql}"
            pool_sql = f"select {c0} from ({pq_expr}){where_sql}"
            return q_tpl.replace("__S__", f"({rs_expr})"), q_tpl.replace("__S__", f"({pq_expr})"), pool_sql, [k0]
        else:
            q_tpl = f"select tag, count(*), min(id), max(u64_col) from __S__{where_sql} group by tag order by tag asc nulls last limit {lim}"
        return q_tpl.replace("__S__", f"({rs_expr})"), q_tpl.replace("__S__", f"({pq_expr})"), "", None
    if shape == 8:
        # Negative shape: INNER / LEFT / SEMI / ANTI join
        jkind = rng.randrange(4)
        if jkind == 0:
            q_tpl = f"select a.tag, a.id, b.price from __S__ a join __S__ b on a.id = b.id{where_sql.replace(' where ', ' where a.').replace(' and ', ' and a.') if where_sql and ' and ' not in where_sql and ' or ' not in where_sql and '(' not in where_sql else ''} order by a.tag asc nulls last, a.id asc nulls last limit {lim}{off_sql}"
        elif jkind == 1:
            q_tpl = f"select a.tag, a.id, b.price from __S__ a left join __S__ b on a.id = b.id and b.tag = 'beta' order by b.price desc nulls last, a.id asc nulls last, a.tag limit {lim}{off_sql}"
        elif jkind == 2:
            q_tpl = f"select id, tag from __S__ where id in (select id from __S__ where tag = 'gamma') order by tag asc nulls last, id asc nulls last limit {lim}"
        else:
            q_tpl = f"select id, tag from __S__ where id not in (select id from __S__ where id is not null and tag = 'delta') order by tag desc nulls last, id asc nulls last limit {lim}"
        return q_tpl.replace("__S__", f"({rs_expr})"), q_tpl.replace("__S__", f"({pq_expr})"), "", None
    if shape == 9:
        # Negative shape: Window / QUALIFY (including rank() <= k SQL WITH TIES!)
        if rng.randrange(2) == 0:
            q_tpl = f"select tag, id from __S__ qualify rank() over (order by tag asc nulls last) <= {lim} order by tag asc nulls last, id asc nulls last"
        else:
            q_tpl = f"select tag, id, sum(i32_col) over (partition by tag) s from __S__ order by tag asc nulls last, id asc nulls last limit {lim}{off_sql}"
        return q_tpl.replace("__S__", f"({rs_expr})"), q_tpl.replace("__S__", f"({pq_expr})"), "", None
    if shape == 10:
        # Negative shape: UNION / UNION ALL / subquery with own LIMIT
        sub = rng.randrange(3)
        if sub == 0:
            q_tpl = f"select id, tag from __S__ where tag = 'alpha' union all select id, tag from __S__ where tag = 'beta' order by tag asc nulls last, id asc nulls last limit {lim}{off_sql}"
        elif sub == 1:
            q_tpl = f"select id, tag from __S__ where tag = 'alpha' union select id, tag from __S__ where tag = 'beta' order by id desc nulls last, tag limit {lim}"
        else:
            q_tpl = f"select id, tag from (select id, tag, price from __S__ order by price desc nulls last, id asc nulls last, tag limit {lim + 10}) order by tag asc nulls last, id asc nulls last limit {lim}"
        return q_tpl.replace("__S__", f"({rs_expr})"), q_tpl.replace("__S__", f"({pq_expr})"), "", None
    # shape == 11: LIMIT 0 / PERCENT / huge n+m overflow / COLLATE
    edge = rng.randrange(4)
    if edge == 0:
        q_tpl = "select id, tag from __S__ order by tag asc nulls last, id asc nulls last limit 0"
    elif edge == 1:
        pct = rng.choice([1, 5, 15, 50])
        q_tpl = f"select id, tag from __S__ order by id asc nulls last, tag limit {pct} percent"
    elif edge == 2:
        q_tpl = "select id, tag from __S__ order by id asc nulls last limit 10 offset 9223372036854775800"
    else:
        q_tpl = f"select tag, id from __S__ order by tag collate nocase desc nulls last, id asc nulls last limit {lim}"
    return q_tpl.replace("__S__", f"({rs_expr})"), q_tpl.replace("__S__", f"({pq_expr})"), "", None


def run_topn_checks(binary, so_path, rsf_path, pq_path, http_url, quick, seeds, env_extra, valgrind):
    """Runs EXPLAIN push/no-push checks, pruning counters, DuckDB 2.0.1 oracle, and randomized tie-aware Top-N tests."""
    # A. Positive EXPLAIN + real pruning count verification
    pos_cases = [
        (f"select id, name from read_rsf('{rsf_path}', order_mode := 'scan_wide') order by id desc nulls first limit 5 offset 3",
         "order=[id DESC NULLS FIRST] top=8", 8),
        (f"select name from read_rsf('{rsf_path}', order_mode := 'scan_wide') where tag = 'alpha' order by id asc nulls last limit 4",
         "order=[id ASC NULLS LAST] top=4", 4),
        (f"select id, tag from read_rsf('{rsf_path}', order_mode := 'scan_wide') order by tag asc, id % 13 desc limit 6",
         "order_prefix=[tag ASC NULLS LAST] top=6", None),
        (f"select id, iv from read_rsf('{rsf_path}', order_mode := 'scan_wide') order by iv asc nulls last limit 5",
         "order=[iv ASC NULLS LAST] top=5", 5),
        (f"select id, d64 from read_rsf('{rsf_path}', order_mode := 'scan_wide') order by d64 desc nulls last limit 5",
         "order=[d64 DESC NULLS LAST] top=5", 5),
    ]
    # Batch positive EXPLAIN checks in one invocation for speed (especially under Valgrind)
    ex_sep = "select '__EX_POS_{i}__'"
    pos_ex_script = ";\n".join(f"{ex_sep.format(i=i)};\nexplain {q}" for i, (q, _, _) in enumerate(pos_cases))
    p_ex_all = run_cli(binary, pos_ex_script, extensions=(str(so_path),), workers=4,
                       env_extra=env_extra, valgrind=valgrind, timeout=120)
    ex_parts = re.compile(r"(?m)^'__EX_POS_(\d+)__'\n__EX_POS_\1__\n").split(p_ex_all.stdout)
    for i, (q, needle, max_emit) in enumerate(pos_cases):
        ex_out = ex_parts[2 * i + 2] if 2 * i + 2 < len(ex_parts) else "<missing>"
        assert needle in ex_out, f"expected {needle!r} in EXPLAIN:\n{ex_out}"
        p_run = run_cli(binary, q, extensions=(str(so_path),), workers=4,
                        env_extra=env_extra, valgrind=valgrind)
        assert p_run.order_pushes >= 1, f"expected order_pushes >= 1 for {q}"
        if max_emit is not None:
            assert p_run.rows_emitted <= max_emit, (
                f"scan_wide emitted {p_run.rows_emitted} rows > top {max_emit} for {q}"
            )

    # Verify per_worker pruning emits strictly fewer rows than full table (320) across 4 workers
    p_pw = run_cli(
        binary,
        f"select id, name from read_rsf('{rsf_path}', order_mode := 'per_worker') order by id desc nulls last limit 5",
        extensions=(str(so_path),), workers=4, env_extra=env_extra, valgrind=valgrind,
    )
    assert p_pw.order_pushes >= 1 and p_pw.rows_emitted <= 20, (
        f"per_worker pruning expected <= 20 rows (4 workers * 5), got {p_pw.rows_emitted}"
    )

    # B. Negative EXPLAIN checks: MUST NOT push order (batched in one invocation)
    neg_sqls = [
        f"select id from read_rsf('{rsf_path}', filter_mode := 'may_keep') where tag = 'alpha' order by id limit 5",
        f"select id from read_rsf('{rsf_path}', filter_mode := 'refuse') where tag = 'alpha' order by id limit 5",
        f"select id from read_rsf('{rsf_path}') where val > 1.0 order by id limit 5",
        f"select distinct tag from read_rsf('{rsf_path}') order by tag limit 3",
        f"select distinct on (tag) tag, id from read_rsf('{rsf_path}') order by tag, id limit 3",
        f"select tag, count(*) from read_rsf('{rsf_path}') group by tag order by tag limit 3",
        f"select a.id from read_rsf('{rsf_path}') a join read_rsf('{rsf_path}') b on a.id = b.id order by a.id limit 5",
        f"select a.id, b.price from read_rsf('{rsf_path}') a left join read_rsf('{rsf_path}') b on a.id = b.id order by b.price limit 5",
        f"select id from read_rsf('{rsf_path}') where id in (select id from read_rsf('{rsf_path}') where tag = 'beta') order by id limit 5",
        f"select id from read_rsf('{rsf_path}') where id not in (select id from read_rsf('{rsf_path}') where id is not null and tag = 'beta') order by id limit 5",
        f"select id from read_rsf('{rsf_path}') union all select id from read_rsf('{rsf_path}') order by id limit 5",
        f"select id from read_rsf('{rsf_path}') union select id from read_rsf('{rsf_path}') order by id limit 5",
        f"select id, row_number() over (order by id) rn from read_rsf('{rsf_path}') order by id limit 5",
        f"select id from read_rsf('{rsf_path}') qualify rank() over (order by tag) <= 5",
        f"select id from read_rsf('{rsf_path}') order by id limit 0",
        f"select id from read_rsf('{rsf_path}') order by id limit 10 percent",
        f"select id from read_rsf('{rsf_path}') order by id limit 10 offset 9223372036854775800",
        f"select id from read_rsf('{rsf_path}') order by id % 17 limit 5",
        f"select tag from read_rsf('{rsf_path}') order by tag collate nocase limit 5",
        f"select id from read_rsf('{rsf_path}') using sample 20 percent (bernoulli, 42) order by id limit 5",
    ]
    neg_sep = "select '__EX_NEG_{i}__'"
    neg_ex_script = ";\n".join(f"{neg_sep.format(i=i)};\nexplain {q}" for i, q in enumerate(neg_sqls))
    p_neg_all = run_cli(binary, neg_ex_script, extensions=(str(so_path),), workers=4,
                        env_extra=env_extra, valgrind=valgrind, timeout=180)
    neg_parts = re.compile(r"(?m)^'__EX_NEG_(\d+)__'\n__EX_NEG_\1__\n").split(p_neg_all.stdout)
    for i, q in enumerate(neg_sqls):
        neg_out = neg_parts[2 * i + 2] if 2 * i + 2 < len(neg_parts) else "<missing>"
        assert "order=[" not in neg_out and "order_prefix=[" not in neg_out, (
            f"unexpected order pushdown in EXPLAIN for negative shape:\nSQL: {q}\n{neg_out}"
        )

    # C. DuckDB 2.0.1 SQL expectation checks
    duckdb_checks = run_duckdb_oracle_checks(binary, so_path, rsf_path, pq_path, env_extra, valgrind)

    # D. Seeded randomized tie-aware Top-N comparison against Parquet
    seed_list = [int(s.strip()) for s in seeds.split(",") if s.strip()]
    if quick:
        seed_list = [seed_list[0]]
        total_topn = 60
        batch_sz = 30
    else:
        total_topn = 600
        batch_sz = 40
    per_seed = (total_topn + len(seed_list) - 1) // len(seed_list)
    pq_expr = f"select * from read_parquet('{pq_path}')"
    pool_cache = {}
    executed = 0

    for seed in seed_list:
        rng = random.Random(seed ^ 0x544F504E)
        done_s = 0
        while done_s < per_seed:
            take = min(batch_sz, per_seed - done_s)
            workers = rng.choice([1, 4, 8])
            mem = 64 if rng.randrange(3) == 0 else None
            items = []
            for _ in range(take):
                src_url = http_url if rng.randrange(3) == 0 else str(rsf_path)
                mode_s = rng.choice(["arrow", "flat", "views", "mixed"])
                fmode_s = rng.choice(["exact", "exact", "may_keep", "refuse"])
                omode_s = rng.choice(["per_worker", "scan_wide", "unsorted", "ignore"])
                br = rng.choice([None, "17", "64"])
                opts = [
                    f"mode := '{mode_s}'",
                    f"filter_mode := '{fmode_s}'",
                    f"order_mode := '{omode_s}'",
                ]
                if br is not None:
                    opts.append(f"batch_rows := '{br}'")
                if mode_s == "mixed":
                    opts.append(f"seed := '{rng.randrange(1 << 32)}'")
                rs_expr = f"select * from read_rsf('{src_url}', {', '.join(opts)})"
                items.append(gen_random_topn_query(rng, rs_expr, pq_expr))
            run_batch_tie_aware(binary, so_path, items, pq_path, workers, mem, valgrind, env_extra, pool_cache)
            done_s += take
            executed += take
        print(f"ok topn seed={seed} queries={done_s} mismatches=0", flush=True)

    return {"topn_queries": executed, "duckdb_checks": duckdb_checks}


FG_SCHEMA = [
    ("k_hi", T_INT64, 0, 0, True),
    ("k_med", T_INT64, 0, 0, True),
    ("k_straddle", T_INT64, 0, 0, True),
    ("k_huge", T_INT64, 0, 0, True),
    ("b_col", T_BOOL, 0, 0, True),
    ("i8_col", T_INT8, 0, 0, True),
    ("val", T_FLOAT64, 0, 0, True),
    ("f32_col", T_FLOAT32, 0, 0, True),
    ("tag", T_DICT_UTF8, 0, 0, True),
    ("name", T_UTF8, 0, 0, True),
    ("u64_col", T_UINT64, 0, 0, True),
    ("price", T_DECIMAL128, 18, 2, True),
    ("day", T_DATE32, 0, 0, True),
    ("d64", T_DATE64, 0, 0, True),
    ("ts_us", T_TIMESTAMP_US, 0, 0, True),
    ("ts_ns", T_TIMESTAMP_NS, 0, 0, True),
    ("tm_us", T_TIME64_US, 0, 0, True),
    ("iv", T_INTERVAL_MDN, 0, 0, True),
    ("raw_bin", T_BINARY, 0, 0, True),
    ("payload_i64", T_INT64, 0, 0, True),
    ("flt_tag", T_DICT_UTF8, 0, 0, True),
]

FG_KEY_COLS = [
    ("k_hi", "plain"),
    ("k_med", "plain"),
    ("k_straddle", "plain"),
    ("k_huge", "plain"),
    ("b_col", "plain"),
    ("i8_col", "plain"),
    ("val", "float"),
    ("f32_col", "float"),
    ("tag", "plain"),
    ("name", "plain"),
    ("u64_col", "plain"),
    ("price", "plain"),
    ("day", "plain"),
    ("d64", "plain"),
    ("ts_us", "plain"),
    ("ts_ns", "plain"),
    ("tm_us", "plain"),
    ("iv", "interval"),
    ("raw_bin", "plain"),
]


def make_fg_groups(total_rows=40000, rg_rows=2000):
    """Builds a 40,000-row multi-row-group dataset exercising Attempt 1, Attempt 2 retry, and fallback."""
    rng = random.Random(20270301)
    # Permute global row indices so groups span all row groups (not pre-sorted).
    perm = list(range(total_rows))
    rng.shuffle(perm)
    flt_tags = ["alpha", "beta", "gamma", "delta"]
    groups = []
    for base in range(0, total_rows, rg_rows):
        chunk = perm[base:base + rg_rows]
        cols = [[] for _ in FG_SCHEMA]
        for idx in chunk:
            # k_hi: ~4000 groups (~10 rows each) + NULLs -> Attempt 1 success
            cols[0].append(None if idx % 257 == 0 else (idx % 4000) - 500)
            # k_med: ~500 groups (~80 rows each) + NULLs -> want=26 triggers Attempt 2 retry (top~4320 <= max=5000)!
            cols[1].append(None if idx % 199 == 0 else (idx % 500))
            # k_straddle: groups of 450 rows, with group 4 spanning [1800..2300) straddling N1=2048!
            if idx < 1800:
                cols[2].append(idx // 450)
            elif idx < 2300:
                cols[2].append(4)
            elif idx % 401 == 0:
                cols[2].append(None)
            else:
                cols[2].append(5 + (idx - 2300) // 450)
            # k_huge: only 2 non-null values + NULL (~6666 rows each -> fallback!)
            cols[3].append(None if idx % 3 == 0 else (idx % 2))
            # b_col: Bool (statically skipped)
            cols[4].append(None if idx % 7 == 0 else bool(idx & 1))
            # i8_col: Int8 (-128..127 + NULL)
            cols[5].append(None if idx % 131 == 0 else ((idx % 256) - 128))
            # val: Float64 with -0.0, +0.0, NaN, -Inf, +Inf, NULL + ~40 finite values
            m = idx % 48
            if m == 0:
                cols[6].append(None)
            elif m == 1:
                cols[6].append(-0.0)
            elif m == 2:
                cols[6].append(0.0)
            elif m == 3:
                cols[6].append(float("nan"))
            elif m == 4:
                cols[6].append(float("-inf"))
            elif m == 5:
                cols[6].append(float("inf"))
            else:
                cols[6].append((m - 24) * 1.25)
            # f32_col: Float32 with -0.0, +0.0, NaN, NULL
            mf = idx % 40
            if mf == 0:
                cols[7].append(None)
            elif mf == 1:
                cols[7].append(-0.0)
            elif mf == 2:
                cols[7].append(0.0)
            elif mf == 3:
                cols[7].append(float("nan"))
            else:
                cols[7].append(float(mf - 20) * 0.5)
            # tag: Dict Utf8 (~200 groups + empty + NULL)
            if idx % 173 == 0:
                cols[8].append(None)
            elif idx % 200 == 0:
                cols[8].append("")
            else:
                cols[8].append(f"t_{idx % 200:03d}")
            # name: Plain Utf8 (~500 groups + NULL)
            cols[9].append(None if idx % 211 == 0 else f"nm_{idx % 500:04d}")
            # u64_col: values across 2^63 + u64::MAX + 0 + NULL
            if idx % 163 == 0:
                cols[10].append(None)
            elif idx % 300 == 0:
                cols[10].append((1 << 64) - 1)
            elif idx % 300 == 1:
                cols[10].append(0)
            elif idx % 2 == 0:
                cols[10].append((1 << 63) + (idx % 300))
            else:
                cols[10].append(idx % 300)
            # price: Decimal128(18, 2)
            cols[11].append(None if idx % 149 == 0 else ((idx % 300) - 150) * 125)
            # day: Date32
            cols[12].append(None if idx % 157 == 0 else 19000 + (idx % 400))
            # d64: Date64 (multiple distinct ms timestamps on the SAME UTC day!)
            if idx % 167 == 0:
                cols[13].append(None)
            else:
                d_num = 19000 + (idx % 300)
                intra_ms = (idx % 7) * 3_600_000 + 12345
                cols[13].append(d_num * 86_400_000 + intra_ms)
            # ts_us / ts_ns / tm_us
            cols[14].append(None if idx % 179 == 0 else 1_700_000_000_000_000 + (idx % 350) * 1_000_000)
            cols[15].append(None if idx % 181 == 0 else 1_700_000_000_000_000_000 + (idx % 350) * 1_000_000_000)
            cols[16].append(None if idx % 191 == 0 else (idx % 350) * 60_000_000)
            # iv: IntervalMonthDayNano mixing equivalent forms (1 month vs 30 days, 1 day vs 24h)
            if idx % 193 == 0:
                cols[17].append(None)
            else:
                iv_b = idx % 200
                if iv_b == 1:
                    cols[17].append((1, 0, 0) if idx % 2 == 0 else (0, 30, 0))
                elif iv_b == 2:
                    cols[17].append((2, 0, 0) if idx % 2 == 0 else (0, 60, 0))
                elif iv_b == 3:
                    cols[17].append((0, 1, 0) if idx % 2 == 0 else (0, 0, 86_400_000_000_000))
                else:
                    cols[17].append((iv_b // 30, iv_b % 30, (iv_b % 5) * 1_000_000_000))
            # raw_bin
            cols[18].append(None if idx % 197 == 0 else bytes([0, idx % 200, (idx // 200) % 256, 255]))
            # payload_i64
            cols[19].append(None if idx % 11 == 0 else ((idx * 37) % 1000) - 500)
            # flt_tag
            cols[20].append(flt_tags[idx % 4])
        groups.append(cols)
    return groups


def norm_fg_row(row, key_kinds):
    """Normalizes key columns (first len(key_kinds) cells) for representative-insensitive comparison
    (-0.0 vs 0.0, 1 month vs 30 days) while keeping aggregate columns exact."""
    out = []
    for i, cell in enumerate(row):
        if i < len(key_kinds):
            out.append(norm_key_cell(cell, key_kinds[i]))
        else:
            out.append(cell)
    return tuple(out)


def gen_random_fg_query(rng: random.Random, rs_expr: str, pq_expr: str):
    """Generates a randomized GROUP BY / DISTINCT .. ORDER BY (group keys) LIMIT query."""
    shape = rng.randrange(10)
    n_keys = 1 + rng.randrange(3)
    chosen = rng.sample(FG_KEY_COLS, n_keys)
    k_names = [c for c, _ in chosen]
    k_kinds = [k for _, k in chosen]
    ord_dirs = [(rng.choice(["asc", "desc"]), rng.choice(["nulls first", "nulls last"])) for _ in chosen]

    lim = rng.choice([1, 3, 5, 10, 15, 25, 40])
    off = rng.choice([0, 0, 1, 3, 8])
    off_sql = f" offset {off}" if off > 0 else ""

    pred_kind = rng.randrange(5)
    if pred_kind == 0:
        where_sql = ""
    elif pred_kind == 1:
        where_sql = f" where flt_tag = '{rng.choice(['alpha', 'beta', 'gamma', 'delta'])}'"
    elif pred_kind == 2:
        where_sql = f" where k_hi >= {rng.choice([-400, 0, 500, 1200])}"
    elif pred_kind == 3:
        where_sql = " where flt_tag in ('alpha', 'gamma')"
    else:
        # Residual non-exact float predicate -> must NOT push first_groups, still exact!
        where_sql = " where val > -5.0"

    aggs = [
        "count(*) as c",
        "count(payload_i64) as cn",
        "sum(payload_i64) as s",
        "min(payload_i64) as mn",
        "max(payload_i64) as mx",
    ]
    agg_sql = ", ".join(rng.sample(aggs, 1 + rng.randrange(3)))
    if rng.randrange(4) == 0:
        agg_sql += ", count(distinct flt_tag) as cd"
    if rng.randrange(4) == 0:
        agg_sql += ", count(*) filter (where payload_i64 > 0) as cf"

    grp_sql = ", ".join(k_names)
    full_ord_sql = ", ".join(f"{c} {d} {nl}" for c, (d, nl) in zip(k_names, ord_dirs))

    if shape <= 4:
        # Full GROUP BY keys in ORDER BY (unique groups -> exact row-by-row match!)
        having_sql = ""
        if shape == 4:
            having_sql = f" having count(*) >= {rng.choice([2, 5, 10, 50])}"
        q_tpl = f"select {grp_sql}, {agg_sql} from __S__{where_sql} group by {grp_sql}{having_sql} order by {full_ord_sql} limit {lim}{off_sql}"
        return q_tpl.replace("__S__", f"({rs_expr})"), q_tpl.replace("__S__", f"({pq_expr})"), "", k_kinds, False

    if shape == 5:
        # SELECT DISTINCT k.. ORDER BY k.. LIMIT n [OFFSET m]
        q_tpl = f"select distinct {grp_sql} from __S__{where_sql} order by {full_ord_sql} limit {lim}{off_sql}"
        return q_tpl.replace("__S__", f"({rs_expr})"), q_tpl.replace("__S__", f"({pq_expr})"), "", k_kinds, False

    if shape == 6 and n_keys >= 2:
        # Subset of GROUP BY keys in ORDER BY (ties among extra group keys -> tie-aware check!)
        sub_n = 1 + rng.randrange(n_keys - 1)
        sub_ord = ", ".join(f"{c} {d} {nl}" for c, (d, nl) in zip(k_names[:sub_n], ord_dirs[:sub_n]))
        q_tpl = f"select {grp_sql}, {agg_sql} from __S__{where_sql} group by {grp_sql} order by {sub_ord} limit {lim}{off_sql}"
        pool_sql = f"select {grp_sql}, {agg_sql} from ({pq_expr}){where_sql} group by {grp_sql}"
        return q_tpl.replace("__S__", f"({rs_expr})"), q_tpl.replace("__S__", f"({pq_expr})"), pool_sql, k_kinds[:sub_n], True

    if shape == 7:
        # CTE NOT MATERIALIZED with Project below Aggregate
        q_tpl = (
            f"with t as not materialized (select {grp_sql}, payload_i64 + 1 as p1, flt_tag from __S__{where_sql}) "
            f"select {grp_sql}, count(*), sum(p1) from t group by {grp_sql} order by {full_ord_sql} limit {lim}{off_sql}"
        )
        return q_tpl.replace("__S__", f"({rs_expr})"), q_tpl.replace("__S__", f"({pq_expr})"), "", k_kinds, False

    if shape == 8:
        # Negative shape: ROLLUP / GROUPING SETS / ORDER BY aggregate
        neg_k = rng.randrange(3)
        c0, k0 = chosen[0]
        if neg_k == 0 and n_keys >= 2:
            c1, k1 = chosen[1]
            q_tpl = f"select {c0}, {c1}, count(*) from __S__{where_sql} group by rollup({c0}, {c1}) order by {c0} asc nulls last, {c1} asc nulls last limit {lim}"
            return q_tpl.replace("__S__", f"({rs_expr})"), q_tpl.replace("__S__", f"({pq_expr})"), "", [k0, k1], False
        elif neg_k == 1:
            q_tpl = f"select {c0}, count(*) c from __S__{where_sql} group by {c0} order by c desc, {c0} asc nulls last limit {lim}"
            return q_tpl.replace("__S__", f"({rs_expr})"), q_tpl.replace("__S__", f"({pq_expr})"), "", [k0], False
        else:
            q_tpl = f"select {c0}, count(*) c, sum(count(*)) over () from __S__{where_sql} group by {c0} order by {c0} asc nulls last limit {lim}"
            return q_tpl.replace("__S__", f"({rs_expr})"), q_tpl.replace("__S__", f"({pq_expr})"), "", [k0], False

    # shape == 9: Focus specifically on straddle / huge / float / interval / Date64
    special = rng.choice([("k_straddle", "plain"), ("k_huge", "plain"), ("val", "float"), ("iv", "interval"), ("d64", "plain")])
    sc, sk = special
    d0, nl0 = rng.choice(["asc", "desc"]), rng.choice(["nulls first", "nulls last"])
    q_tpl = f"select {sc}, count(*), sum(payload_i64), count(distinct flt_tag) from __S__{where_sql} group by {sc} order by {sc} {d0} {nl0} limit {lim}{off_sql}"
    return q_tpl.replace("__S__", f"({rs_expr})"), q_tpl.replace("__S__", f"({pq_expr})"), "", [sk], False


def run_fg_batch(binary, so_path, items, workers, memory, valgrind, env_extra, pool_cache):
    """Runs a batch of first-groups queries comparing row source vs Parquet (normalizing equal-value representatives)."""
    sep_tpl = "select '__RS_FG_{i}__'"
    rs_script = ";\n".join(f"{sep_tpl.format(i=i)};\n{it[0]}" for i, it in enumerate(items))
    pq_script = ";\n".join(f"{sep_tpl.format(i=i)};\n{it[1]}" for i, it in enumerate(items))

    p_pq = run_cli(binary, pq_script, extensions=(), workers=2, memory=None, mode="csv",
                   valgrind=False, env_extra=None, check_lifecycle=False, timeout=180)
    p_rs = run_cli(binary, rs_script, extensions=(str(so_path),), workers=workers, memory=memory, mode="csv",
                   valgrind=valgrind, env_extra=env_extra, check_lifecycle=True, timeout=300)

    if p_rs.stdout == p_pq.stdout:
        return

    marker = re.compile(r"(?m)^'__RS_FG_(\d+)__'\n__RS_FG_\1__\n")
    rs_parts = marker.split(p_rs.stdout)
    pq_parts = marker.split(p_pq.stdout)
    for i, (rs_sql, pq_sql, pool_sql, key_kinds, allow_ties) in enumerate(items):
        rs_s = rs_parts[2 * i + 2] if 2 * i + 2 < len(rs_parts) else "<missing>"
        pq_s = pq_parts[2 * i + 2] if 2 * i + 2 < len(pq_parts) else "<missing>"
        if rs_s == pq_s:
            continue
        rs_rows = parse_csv_rows(rs_s)
        pq_rows = parse_csv_rows(pq_s)
        if len(rs_rows) != len(pq_rows):
            raise AssertionError(
                f"FG ROW COUNT MISMATCH item {i} (rs={len(rs_rows)} pq={len(pq_rows)}, workers={workers}):\n"
                f"RS SQL: {rs_sql}\nPQ SQL: {pq_sql}"
            )
        if not allow_ties:
            rs_norm = [norm_fg_row(r, key_kinds) for r in rs_rows]
            pq_norm = [norm_fg_row(r, key_kinds) for r in pq_rows]
            if rs_norm != pq_norm:
                raise AssertionError(
                    f"FG EXACT MISMATCH item {i} (workers={workers}):\nRS SQL: {rs_sql}\nPQ SQL: {pq_sql}\n"
                    f"RS: {rs_norm[:10]}\nPQ: {pq_norm[:10]}"
                )
        else:
            rs_keys = [norm_key_tuple(r, key_kinds) for r in rs_rows]
            pq_keys = [norm_key_tuple(r, key_kinds) for r in pq_rows]
            if rs_keys != pq_keys:
                raise AssertionError(
                    f"FG SUBSET-KEY MISMATCH item {i} (workers={workers}):\nRS SQL: {rs_sql}\nPQ SQL: {pq_sql}\n"
                    f"RS KEYS: {rs_keys[:10]}\nPQ KEYS: {pq_keys[:10]}"
                )
            if pool_sql not in pool_cache:
                p_pool = run_cli(binary, pool_sql, extensions=(), workers=2, mode="csv",
                                 check_lifecycle=False, timeout=60)
                pool_cache[pool_sql] = Counter(norm_fg_row(r, key_kinds) for r in parse_csv_rows(p_pool.stdout))
            pool_cnt = pool_cache[pool_sql]
            rs_cnt = Counter(norm_fg_row(r, key_kinds) for r in rs_rows)
            for row, cnt in rs_cnt.items():
                if cnt > pool_cnt.get(row, 0):
                    raise AssertionError(
                        f"FG PHANTOM GROUP item {i}: row={row!r} count={cnt} > ref={pool_cnt.get(row, 0)}\nRS SQL: {rs_sql}"
                    )


def run_first_groups_checks(binary, so_path, tmp_dir, srv_files, port, quick, seeds, env_extra, valgrind):
    """Tests row-source first-groups-by-key pushdown (EXPLAIN, EXPLAIN ANALYZE, DuckDB 2.0.1, randomized)."""
    fg_rsf = tmp_dir / "fg_groups.rsf1"
    fg_pq = tmp_dir / "fg_groups.parquet"
    write_rsf1(fg_rsf, FG_SCHEMA, make_fg_groups(40000, 2000))
    run_cli(
        binary,
        f"copy (select * from read_rsf('{fg_rsf}', mode := 'arrow')) to '{fg_pq}' (format parquet)",
        extensions=(str(so_path),), workers=4, env_extra=env_extra, valgrind=valgrind,
    )
    srv_files["/fg_groups.rsf1"] = fg_rsf.read_bytes()
    fg_http = f"http://127.0.0.1:{port}/fg_groups.rsf1"

    rs_sw = f"read_rsf('{fg_rsf}', mode := 'flat', order_mode := 'scan_wide')"
    # A. Positive EXPLAIN checks
    pos_ex = [
        (f"select k_hi, count(*) from {rs_sw} group by k_hi order by k_hi asc nulls last limit 10 offset 2",
         "first_groups=[k_hi ASC NULLS LAST] want=12 initial_top=2048"),
        (f"select k_med, tag, count(*) from {rs_sw} group by k_med, tag order by k_med desc nulls first, tag asc nulls last limit 8",
         "first_groups=[k_med DESC NULLS FIRST, tag ASC NULLS LAST] want=8 initial_top=2048"),
        (f"select k_med, tag, count(*) from {rs_sw} group by k_med, tag order by k_med asc nulls last limit 8",
         "first_groups=[k_med ASC NULLS LAST] want=8 initial_top=2048"),
        (f"select k_hi, count(*) from {rs_sw} group by k_hi having count(*) >= 5 order by k_hi asc nulls last limit 10",
         "first_groups=[k_hi ASC NULLS LAST] want=10 initial_top=2048"),
        (f"select distinct k_hi from {rs_sw} order by k_hi desc nulls last limit 10",
         "first_groups=[k_hi DESC NULLS LAST] want=10 initial_top=2048"),
        (f"select iv, count(*) from {rs_sw} group by iv order by iv asc nulls last limit 10",
         "first_groups=[iv ASC NULLS LAST] want=10 initial_top=2048"),
        (f"select val, count(*) from {rs_sw} group by val order by val desc nulls first limit 10",
         "first_groups=[val DESC NULLS FIRST] want=10 initial_top=2048"),
        (f"select d64, count(*) from {rs_sw} group by d64 order by d64 asc nulls last limit 10",
         "first_groups=[d64 ASC NULLS LAST] want=10 initial_top=2048"),
        (f"select k_hi, count(*) from {rs_sw} where flt_tag = 'alpha' group by k_hi order by k_hi asc nulls last limit 10",
         "first_groups=[k_hi ASC NULLS LAST] want=10 initial_top=2048"),
    ]
    ex_script = ";\n".join(f"select '__FG_EX_{i}__';\nexplain {q}" for i, (q, _) in enumerate(pos_ex))
    p_ex = run_cli(binary, ex_script, extensions=(str(so_path),), workers=4, env_extra=env_extra, valgrind=valgrind, timeout=180)
    parts = re.compile(r"(?m)^'__FG_EX_(\d+)__'\n__FG_EX_\1__\n").split(p_ex.stdout)
    for i, (q, needle) in enumerate(pos_ex):
        out = parts[2 * i + 2]
        assert needle in out, f"expected {needle!r} in EXPLAIN for {q}:\n{out}"

    # B. Negative EXPLAIN checks (MUST NOT push first_groups)
    neg_ex = [
        f"select b_col, count(*) from {rs_sw} group by b_col order by b_col limit 5",
        f"select i8_col, count(*) from {rs_sw} group by i8_col order by i8_col limit 40",
        f"select k_hi, count(*) from read_rsf('{fg_rsf}', filter_mode := 'may_keep') where flt_tag = 'alpha' group by k_hi order by k_hi limit 10",
        f"select k_hi, count(*) from read_rsf('{fg_rsf}', filter_mode := 'refuse') where flt_tag = 'alpha' group by k_hi order by k_hi limit 10",
        f"select k_hi, count(*) from {rs_sw} where val > 0.0 group by k_hi order by k_hi limit 10",
        f"select k_hi, tag, count(*) from {rs_sw} group by rollup(k_hi, tag) order by k_hi nulls last, tag nulls last limit 10",
        f"select k_hi, count(*) c from {rs_sw} group by k_hi order by c desc limit 10",
        f"select k_hi, count(*) from {rs_sw} group by k_hi order by k_hi + 1 limit 10",
        f"select tag, count(*) from {rs_sw} group by tag order by tag collate nocase limit 10",
        f"select k_hi, count(*), sum(count(*)) over () from {rs_sw} group by k_hi order by k_hi limit 10",
        f"select a.k_hi, count(*) from {rs_sw} a join {rs_sw} b on a.k_hi = b.k_hi group by a.k_hi order by a.k_hi limit 10",
        f"select k_hi, count(*) from {rs_sw} group by k_hi union all select k_hi, count(*) from {rs_sw} group by k_hi order by k_hi limit 10",
        f"select k_hi, count(*) from {rs_sw} group by k_hi order by k_hi limit 0",
        f"select k_hi, count(*) from {rs_sw} group by k_hi order by k_hi limit 5 percent",
        f"select k_hi, count(*) from {rs_sw} group by k_hi order by k_hi limit 10 offset 9223372036854775800",
    ]
    neg_script = ";\n".join(f"select '__FG_NEG_{i}__';\nexplain {q}" for i, q in enumerate(neg_ex))
    p_neg = run_cli(binary, neg_script, extensions=(str(so_path),), workers=4, env_extra=env_extra, valgrind=valgrind, timeout=180)
    nparts = re.compile(r"(?m)^'__FG_NEG_(\d+)__'\n__FG_NEG_\1__\n").split(p_neg.stdout)
    for i, q in enumerate(neg_ex):
        out = nparts[2 * i + 2]
        assert "first_groups=[" not in out, f"unexpected first_groups in EXPLAIN for {q}:\n{out}"

    # Verify --without bar disables first_groups in EXPLAIN too
    p_nobar = run_cli(binary, f"explain select k_hi, count(*) from {rs_sw} group by k_hi order by k_hi limit 10",
                      extensions=(str(so_path),), extra_args=("--without", "bar"), workers=4,
                      env_extra=env_extra, valgrind=valgrind)
    assert "first_groups=[" not in p_nobar.stdout

    # C. EXPLAIN ANALYZE checks: Attempt 1, Attempt 1 (all rows), Attempt 2 retry, and fallback (batched).
    ea_cases = [
        (f"explain analyze select k_hi, count(*) from {rs_sw} group by k_hi order by k_hi asc nulls last limit 10",
         ["first groups (row source): attempt 1"], ["attempt 2", "falling back"]),
        (f"explain analyze select k_hi, count(*) from {rs_sw} where k_hi = 10 group by k_hi order by k_hi asc nulls last limit 10",
         ["first groups (row source): attempt 1", "(all rows)"], ["falling back"]),
        (f"explain analyze select k_med, count(*) from {rs_sw} group by k_med order by k_med asc nulls last limit 26",
         ["first groups (row source): attempt 1", "retrying top=", "first groups (row source): attempt 2"], ["falling back"]),
        (f"explain analyze select k_huge, count(*) from {rs_sw} group by k_huge order by k_huge asc nulls last limit 5",
         ["first groups (row source): attempt 1", "0 complete groups", "falling back to full scan"], []),
    ]
    ea_script = ";\n".join(f"select '__FG_EA_{i}__';\n{q}" for i, (q, _, _) in enumerate(ea_cases))
    p_ea_all = run_cli(binary, ea_script, extensions=(str(so_path),), workers=4, env_extra=env_extra, valgrind=valgrind, timeout=180)
    eaparts = re.compile(r"(?m)^'__FG_EA_(\d+)__'\n__FG_EA_\1__\n").split(p_ea_all.stdout)
    for i, (q, must_have, must_not) in enumerate(ea_cases):
        ea_out = eaparts[2 * i + 2]
        for s in must_have:
            assert s in ea_out, f"missing {s!r} in EXPLAIN ANALYZE for {q}:\n{ea_out}"
        for s in must_not:
            assert s not in ea_out, f"unexpected {s!r} in EXPLAIN ANALYZE for {q}:\n{ea_out}"

    # D. DuckDB 2.0.1 oracle checks on fg_groups.parquet
    duckdb_fg = 0
    try:
        import duckdb  # type: ignore
        con = duckdb.connect(":memory:")
        dk_cases = [
            ("select k_hi, count(*), sum(payload_i64) from TBL group by k_hi order by k_hi asc nulls last limit 12 offset 3", ["plain"]),
            ("select k_straddle, count(*), sum(payload_i64) from TBL group by k_straddle order by k_straddle asc nulls last limit 10", ["plain"]),
            ("select k_huge, count(*), sum(payload_i64) from TBL group by k_huge order by k_huge asc nulls last limit 5", ["plain"]),
            ("select val, count(*), sum(payload_i64) from TBL group by val order by val desc nulls first limit 12", ["float"]),
            ("select iv, count(*), sum(payload_i64) from TBL group by iv order by iv asc nulls last limit 12", ["interval"]),
            ("select d64, count(*), min(payload_i64) from TBL group by d64 order by d64 desc nulls last limit 12", ["plain"]),
            ("select u64_col, count(*), max(payload_i64) from TBL group by u64_col order by u64_col desc nulls last limit 12", ["plain"]),
            ("select k_hi, count(*) from TBL group by k_hi having count(*) >= 8 order by k_hi asc nulls last limit 10", ["plain"]),
            ("select distinct iv from TBL order by iv asc nulls last limit 15 offset 2", ["interval"]),
            ("select k_hi, count(distinct flt_tag), count(*) filter (where payload_i64 > 0) from TBL where flt_tag in ('alpha', 'beta') group by k_hi order by k_hi asc nulls last limit 12", ["plain"]),
        ]
        pq_tbl = f"read_parquet('{fg_pq}')"
        for mode_o in ("per_worker", "scan_wide"):
            rs_tbl = f"read_rsf('{fg_rsf}', mode := 'flat', order_mode := '{mode_o}')"
            dk_script = ";\n".join(f"select '__DK_FG_{i}__';\n{q.replace('TBL', rs_tbl)}" for i, (q, _) in enumerate(dk_cases))
            p_dk = run_cli(binary, dk_script, extensions=(str(so_path),), workers=4, mode="csv",
                           valgrind=valgrind, env_extra=env_extra, check_lifecycle=True, timeout=180)
            dparts = re.compile(r"(?m)^'__DK_FG_(\d+)__'\n__DK_FG_\1__\n").split(p_dk.stdout)
            for i, (q, kk) in enumerate(dk_cases):
                rs_rows = parse_csv_rows(dparts[2 * i + 2])
                dk_raw = con.execute(q.replace("TBL", pq_tbl)).fetchall()
                assert len(rs_rows) == len(dk_raw), f"DuckDB FG row count mismatch ({mode_o}) q=[{q}]: rs={len(rs_rows)} duck={len(dk_raw)}"
                for r_i, (rs_r, dk_r) in enumerate(zip(rs_rows, dk_raw)):
                    k0_rs = norm_key_cell(rs_r[0], kk[0])
                    dk_v = dk_r[0]
                    if dk_v is None:
                        k0_dk = None
                    elif kk[0] == "float":
                        k0_dk = "NaN" if math.isnan(float(dk_v)) else (0.0 if float(dk_v) == 0.0 else float(dk_v))
                    elif kk[0] == "interval":
                        m_dk = getattr(dk_v, "months", 0) + getattr(dk_v, "years", 0) * 12
                        d_dk = getattr(dk_v, "days", 0)
                        us_dk = getattr(dk_v, "microseconds", 0) + getattr(dk_v, "seconds", 0) * 1_000_000
                        if hasattr(dk_v, "hours"):
                            us_dk += (dk_v.hours * 3600 + dk_v.minutes * 60) * 1_000_000
                        k0_dk = (m_dk * 30 + d_dk) * 86_400_000_000 + us_dk
                    else:
                        k0_dk = str(dk_v)
                    assert k0_rs == k0_dk, f"DuckDB FG key mismatch ({mode_o}) row {r_i} q=[{q}]: rs={k0_rs!r} duck={k0_dk!r}"
                    for c_i in range(1, len(dk_r)):
                        dv = dk_r[c_i]
                        rv = rs_r[c_i]
                        if dv is None:
                            assert rv in ("", "NULL")
                        elif isinstance(dv, int):
                            assert int(rv) == dv, f"DuckDB FG agg mismatch ({mode_o}) row {r_i} col {c_i} q=[{q}]: rs={rv!r} duck={dv!r}"
                duckdb_fg += 1
        con.close()
    except ImportError:
        pass

    # E. Seeded randomized GROUP BY .. ORDER BY .. LIMIT comparison against Parquet
    seed_list = [int(s.strip()) for s in seeds.split(",") if s.strip()]
    if quick:
        seed_list = [seed_list[0]]
        total_fg = 20
        batch_sz = 20
    else:
        total_fg = 420
        batch_sz = 35
    per_seed = (total_fg + len(seed_list) - 1) // len(seed_list)
    pq_expr = f"select * from read_parquet('{fg_pq}')"
    pool_cache = {}
    executed = 0

    for seed in seed_list:
        rng = random.Random(seed ^ 0x46475250)
        done_s = 0
        while done_s < per_seed:
            take = min(batch_sz, per_seed - done_s)
            workers = rng.choice([1, 4, 8])
            mem = 64 if rng.randrange(3) == 0 else None
            items = []
            for _ in range(take):
                src_url = fg_http if rng.randrange(3) == 0 else str(fg_rsf)
                mode_s = rng.choice(["arrow", "flat", "views", "mixed"])
                fmode_s = rng.choice(["exact", "exact", "may_keep", "refuse"])
                omode_s = rng.choice(["per_worker", "scan_wide", "unsorted", "ignore"])
                opts = [
                    f"mode := '{mode_s}'",
                    f"filter_mode := '{fmode_s}'",
                    f"order_mode := '{omode_s}'",
                ]
                if mode_s == "mixed":
                    opts.append(f"seed := '{rng.randrange(1 << 32)}'")
                rs_expr = f"select * from read_rsf('{src_url}', {', '.join(opts)})"
                items.append(gen_random_fg_query(rng, rs_expr, pq_expr))
            run_fg_batch(binary, so_path, items, workers, mem, valgrind, env_extra, pool_cache)
            done_s += take
            executed += take
        print(f"ok first_groups seed={seed} queries={done_s} mismatches=0", flush=True)

    return {"fg_queries": executed, "fg_duckdb_checks": duckdb_fg}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("binary", help="Path to iceblood binary")
    ap.add_argument("--quick", action="store_true", help="Fast subset (< 20s) for tests/quick.sh")
    ap.add_argument("--queries", type=int, default=2400, help="Total random comparison queries")
    ap.add_argument("--seeds", type=str, default="20270201,20270202,20270203", help="Comma-separated PRNG seeds")
    ap.add_argument("--asan", action="store_true", help="Compile reader.c with -fsanitize=address,undefined")
    ap.add_argument("--ubsan", action="store_true", help="Compile reader.c with -fsanitize=undefined -fsanitize-trap=undefined")
    ap.add_argument("--valgrind", action="store_true", help="Run reader queries under valgrind")
    args = ap.parse_args()

    binary = str(Path(args.binary).resolve())
    t0 = time.monotonic()

    with tempfile.TemporaryDirectory(prefix="iceblood-rsf-") as td:
        tmp = Path(td)
        so_path = tmp / "librsf.so"
        cc_bin = build_reader(so_path, asan=args.asan, ubsan_trap=(args.ubsan or args.valgrind))
        env_extra = {}
        if args.asan:
            preload = find_asan_preload(cc_bin)
            if preload:
                env_extra["LD_PRELOAD"] = preload
            env_extra["ASAN_OPTIONS"] = "detect_leaks=0:halt_on_error=1:abort_on_error=1"
            env_extra["UBSAN_OPTIONS"] = "print_stacktrace=1:halt_on_error=1"

        # 1. Build multi-row-group RSF1 fixture with all bound Arrow types + Parquet twin.
        rsf_path = tmp / "all_types.rsf1"
        pq_path = tmp / "all_types.parquet"
        write_rsf1(rsf_path, ALL_TYPES_SCHEMA, make_all_types_groups(320, 40))

        # Copy via C reader -> Parquet reference file
        run_cli(
            binary,
            f"copy (select * from read_rsf('{rsf_path}', mode := 'arrow')) to '{pq_path}' (format parquet)",
            extensions=(str(so_path),),
            workers=4,
            env_extra=env_extra,
            valgrind=args.valgrind,
        )

        # Start loopback HTTP range server for the exact same RSF1 file (+ delayed route for cancel-inflight)
        rsf_bytes = rsf_path.read_bytes()
        srv_files = {"/all_types.rsf1": rsf_bytes, "/slow_all_types.rsf1": rsf_bytes}
        srv, port = start_http_server(srv_files)
        http_url = f"http://127.0.0.1:{port}/all_types.rsf1"
        slow_http_url = f"http://127.0.0.1:{port}/slow_all_types.rsf1"

        try:
            # 2. Startup / safety / conflict / parallel / serial checks
            run_cli(binary, "select 1", extensions=(str(so_path),), extra_args=("--safe-mode",),
                    check_lifecycle=False, expect_error="--safe-mode disables --extension")
            for subcmd in ("serve", "mcp", "notebook", "tables", "fetch"):
                run_cli(binary, None, extensions=(str(so_path),), extra_args=(subcmd,),
                        check_lifecycle=False, expect_error="--extension requires local SQL")
            run_cli(binary, "select 1", extensions=(f"{so_path}=conflict-parquet",),
                    check_lifecycle=False, expect_error="conflicts with a built-in")
            run_cli(binary, "select 1", extensions=(f"{so_path}=dup",),
                    check_lifecycle=False, expect_error="duplicate extension row source")
            run_cli(binary, "select 1", extensions=(str(so_path), f"{so_path}=alt"),
                    check_lifecycle=False, expect_error="duplicate extension row source")
            run_cli(binary, "select 1", extensions=(f"{so_path}=bad-size",),
                    check_lifecycle=False, expect_error="invalid ib_row_source size")
            run_cli(binary, "select 1", extensions=(f"{so_path}=missing-cb",),
                    check_lifecycle=False, expect_error="missing required ib_row_source callback")

            # Serial (no IB_PARALLEL) only invokes worker 0 even with --workers 8
            p_ser = run_cli(
                binary,
                f"select count(*), min(u64_col), max(u64_col) from read_rsf('{rsf_path}', mode := 'flat')",
                extensions=(f"{so_path}=serial",),
                workers=8,
                env_extra=env_extra,
                valgrind=args.valgrind,
            )
            assert "workers_mask=1," in p_ser.stderr, f"expected workers_mask=1 in {p_ser.stderr}"

            # Parallel (IB_PARALLEL) runs across workers with --workers 8 on 8 row groups
            p_par = run_cli(
                binary,
                f"select count(*), sum(i32_col), count(distinct tag) from read_rsf('{rsf_path}', mode := 'mixed')",
                extensions=(str(so_path),),
                workers=8,
                env_extra=env_extra,
                valgrind=args.valgrind,
            )
            assert "320," in p_par.stdout or "320\n" in p_par.stdout

            # Ground-truth check on all 32 Arrow types across arrow, flat, views, and per-col random mixed + sliced dict reuse
            all_cols_sel = (
                "select count(*), count(b_col), count(i8_col), count(i16_col), count(i32_col), count(u8_col), "
                "count(u16_col), max(u32_col), min(u64_col), max(u64_col), count(f32_col), count(val), "
                "count(day), count(tm_s), count(tm_ms), count(tm_us), count(tm_ns), count(ts_s), count(ts_ms), "
                "count(ts_us), count(tstz_us), count(ts_ns), count(tstz_ns), sum(price), count(name), "
                "count(raw_bin), count(fix4), count(distinct tag), count(nums), count(u64_list), count(pair), "
                "count(iv), count(kv), count(d64)"
            )
            p_all_pq = run_cli(binary, f"{all_cols_sel} from read_parquet('{pq_path}')", workers=2)
            for mode_opt in (
                "mode := 'arrow'",
                "mode := 'flat', batch_rows := '17'",
                "mode := 'flat', batch_rows := '17', dict_id := 'zero'",
                "mode := 'views', batch_rows := '17'",
                "mode := 'mixed', batch_rows := '17', seed := '99'",
                "mode := 'flat', read_into := 'null'",
            ):
                p_all_rs = run_cli(
                    binary,
                    f"{all_cols_sel} from read_rsf('{rsf_path}', {mode_opt})",
                    extensions=(str(so_path),),
                    workers=4,
                    env_extra=env_extra,
                    valgrind=args.valgrind,
                )
                assert p_all_rs.stdout == p_all_pq.stdout, (
                    f"all-types mismatch ({mode_opt}):\nRS={p_all_rs.stdout}\nPQ={p_all_pq.stdout}"
                )

            # EXPLAIN ANALYZE propagates estimated_rows (320, never 0) without replacing COUNT(*)
            p_exp = run_cli(
                binary,
                f"explain analyze select count(*) from read_rsf('{rsf_path}', mode := 'flat')",
                extensions=(str(so_path),),
                workers=4,
                env_extra=env_extra,
                valgrind=args.valgrind,
            )
            assert re.search(r"scan files\s+320\s+320\b", p_exp.stdout), (
                f"expected 'scan files  320  320' in EXPLAIN ANALYZE:\n{p_exp.stdout}"
            )
            assert "0 of 0 files" not in p_exp.stdout and "remote object storage" not in p_exp.stdout, (
                f"unexpected Parquet/remote wording in row-source EXPLAIN ANALYZE:\n{p_exp.stdout}"
            )
            assert re.search(r"read 320 rows in \d+ batches, \d+ reads \(", p_exp.stdout), (
                f"missing row-source batches/reads/bytes in EXPLAIN ANALYZE:\n{p_exp.stdout}"
            )
            assert "in library)" in p_exp.stdout, (
                f"missing library time in row-source EXPLAIN ANALYZE:\n{p_exp.stdout}"
            )

            # High-cardinality strings (> 2 MiB COPIED_TEXTS) trigger drop_outgrown mid-scan;
            # verify reused worker-local dict (offsets == NULL) AND dict_id == 0 both survive cleanly.
            drop_rsf = tmp / "drop_dict.rsf1"
            drop_schema = [
                ("id", T_INT64, 0, 0, True),
                ("big", T_UTF8, 0, 0, True),
                ("tag", T_DICT_UTF8, 0, 0, True),
            ]
            drop_n = 12000
            drop_tags = [f"dict_entry_{k:03d}_payload_string" for k in range(32)]
            drop_cols = [
                list(range(drop_n)),
                [f"row_{i:06d}_" + ("x" * 240) for i in range(drop_n)],
                [drop_tags[i % 32] for i in range(drop_n)],
            ]
            write_rsf1(drop_rsf, drop_schema, [drop_cols])
            for dopt in (
                "mode := 'flat', batch_rows := '2000'",
                "mode := 'flat', batch_rows := '2000', dict_id := 'zero'",
                "mode := 'views', batch_rows := '2000'",
                "mode := 'views', batch_rows := '2000', dict_id := 'zero'",
            ):
                p_drop = run_cli(
                    binary,
                    f"select count(*), sum(length(big)), count(distinct tag), min(tag), max(tag) from read_rsf('{drop_rsf}', {dopt})",
                    extensions=(str(so_path),),
                    workers=1,
                    memory=16,
                    env_extra=env_extra,
                    valgrind=args.valgrind,
                )
                exp_len = drop_n * (len("row_000000_") + 240)
                exp_line = f"{drop_n},{exp_len},32,{drop_tags[0]},{drop_tags[-1]}"
                assert exp_line in p_drop.stdout, f"drop_outgrown dict mismatch ({dopt}): want {exp_line}, got:\n{p_drop.stdout}"

            # 3. Misbehaviour switches (EVERY one must fail cleanly AND satisfy all release + read invariants!)
            misbehaviours = [
                ("id", "arrow", "wrong_count", "length", None, None),
                ("id", "arrow", "wrong_null_count", "null_count", None, None),
                ("name", "flat", "bad_offsets_flat", "non-monotonic offsets", None, None),
                ("name", "arrow", "bad_offsets_arrow", "non-monotonic offsets", None, None),
                ("tag", "flat", "bad_dict_code_flat", "dict_len", None, None),
                ("tag", "flat", "bad_dict_offsets_flat", "non-monotonic dict_offsets", None, None),
                ("tag", "arrow", "bad_dict_code_arrow", "DictIndexOutOfBounds", None, None),
                ("id", "arrow", "no_buffers", "buffers", None, None),
                ("id", "arrow", "wait_open", "Wait with no pending reads", None, None),
                ("id", "arrow", "wait_scan", "Wait", None, None),
                ("id", "arrow", "err_open", "injected open error", None, None),
                ("id", "arrow", "err_describe", "injected describe error", None, None),
                ("id", "arrow", "err_scan", "injected scan error", None, None),
                ("id", "arrow", "err_step_open", "injected step_open error", None, None),
                ("id", "arrow", "err_step_scan", "injected step_scan error", None, None),
                ("id", "arrow", "err_next_read", "injected next_read error", None, None),
                ("id", "arrow", "bad_limit", "limit_applied", None, None),
                ("name", "views", "bad_view_index", "buffer_index", None, None),
                ("name", "views", "bad_view_offset", "exceeds buffer", None, None),
                ("name", "views", "bad_view_neg_len", "negative length", None, None),
                ("tag", "flat", "unknown_dict_ref", "unknown dict_id", None, None),
                ("tag", "views", "bad_dict_view_index", "buffer_index", None, None),
                ("tag", "views", "bad_dict_view_offset", "exceeds buffer", None, None),
                ("tag", "views", "bad_dict_view_neg_len", "negative length", None, None),
                ("tag", "views", "bad_dict_view_code", "dict_len", None, None),
                ("tag", "views", "unknown_dict_view_ref", "unknown dict_id", None, None),
                ("id", "flat", "small_into", "read failed", str(rsf_path), None),
                ("id", "flat", "small_into", "read failed", http_url, None),
                ("id", "flat", "short_read", "short read delivered 8 bytes", str(rsf_path), None),
                ("id", "flat", "short_read", "read failed", http_url, None),
                ("id", "flat", "cancel_inflight", "injected error while reads in flight", slow_http_url, 1),
                ("id", "flat", "bad_order_limit", "limit_applied", None, None),
            ]
            for col, mode_s, bad_s, err_sub, url_override, min_canc in misbehaviours:
                u = url_override if url_override is not None else str(rsf_path)
                if bad_s == "bad_limit":
                    extra_where = " where id >= 10 limit 5"
                elif bad_s == "bad_order_limit":
                    extra_where = " order by id limit 5"
                else:
                    extra_where = ""
                sql = f"select {col} from read_rsf('{u}', mode := '{mode_s}', bad := '{bad_s}'){extra_where}"
                w = 1 if bad_s == "wait_scan" else (4 if bad_s == "cancel_inflight" else 2)
                run_cli(
                    binary,
                    sql,
                    extensions=(str(so_path),),
                    workers=w,
                    env_extra=env_extra,
                    valgrind=args.valgrind,
                    check_lifecycle=True,
                    expect_error=err_sub,
                    min_cancelled_reads=(min_canc or 0),
                    timeout=30,
                )

            # 3b. Ordered LIMIT (top-N): EXPLAIN push/no-push shapes, real pruning verification,
            #     DuckDB 2.0.1 SQL expectation checks, and tie-aware randomized Top-N comparison.
            topn_stats = run_topn_checks(
                binary, so_path, rsf_path, pq_path, http_url,
                quick=args.quick, seeds=args.seeds, env_extra=env_extra, valgrind=args.valgrind,
            )

            # 3c. First-groups-by-key pushdown over IB_RS_ORDER_LIMIT: EXPLAIN, EXPLAIN ANALYZE,
            #     DuckDB 2.0.1 oracle, and randomized GROUP BY / DISTINCT .. ORDER BY .. LIMIT tests.
            fg_stats = run_first_groups_checks(
                binary, so_path, tmp, srv_files, port,
                quick=args.quick, seeds=args.seeds, env_extra=env_extra, valgrind=args.valgrind,
            )

            # 4. Seeded random SQL comparison against Parquet (local + HTTP, 1/4/8 workers, small --memory)
            seeds = [int(s.strip()) for s in args.seeds.split(",") if s.strip()]
            if args.quick:
                seeds = [seeds[0]]
                total_queries = 40
                batch_sz = 40
            else:
                total_queries = args.queries
                batch_sz = 50

            per_seed = (total_queries + len(seeds) - 1) // len(seeds)
            pq_expr = f"select * from read_parquet('{pq_path}')"
            executed = 0

            for seed in seeds:
                rng = random.Random(seed)
                t_seed = time.monotonic()
                seed_done = 0
                while seed_done < per_seed:
                    take = min(batch_sz, per_seed - seed_done)
                    workers = rng.choice([1, 4, 8])
                    mem = 64 if rng.randrange(3) == 0 else None
                    pairs = []
                    for _ in range(take):
                        src_url = http_url if rng.randrange(3) == 0 else str(rsf_path)
                        mode_s = rng.choice(["arrow", "flat", "views", "mixed"])
                        fmode_s = rng.choice(["exact", "may_keep", "refuse"])
                        omode_s = rng.choice(["per_worker", "scan_wide", "unsorted", "ignore"])
                        into_s = "null" if rng.randrange(4) == 0 else "into"
                        br = rng.choice([None, "17", "64"])
                        opts = [f"mode := '{mode_s}'", f"filter_mode := '{fmode_s}'", f"order_mode := '{omode_s}'", f"read_into := '{into_s}'"]
                        if rng.randrange(4) == 0:
                            opts.append("dict_id := 'zero'")
                        if br is not None:
                            opts.append(f"batch_rows := '{br}'")
                        if mode_s == "mixed":
                            opts.append(f"seed := '{rng.randrange(1 << 32)}'")
                        rs_expr = f"select * from read_rsf('{src_url}', {', '.join(opts)})"
                        pairs.append(gen_random_query(rng, rs_expr, pq_expr))
                    run_batch_compare(binary, so_path, pairs, workers, mem, args.valgrind, env_extra)
                    seed_done += take
                    executed += take
                dt_s = time.monotonic() - t_seed
                print(f"ok seed={seed} queries={seed_done} mismatches=0 elapsed={dt_s:.1f}s", flush=True)

            elapsed = time.monotonic() - t0
            print(
                f"ALL PASSED: queries={executed} topn_queries={topn_stats['topn_queries']} "
                f"fg_queries={fg_stats['fg_queries']} "
                f"duckdb_checks={topn_stats['duckdb_checks'] + fg_stats['fg_duckdb_checks']} "
                f"seeds={seeds} mismatches=0 "
                f"misbehaviours={len(misbehaviours)} asan={args.asan} ubsan={args.ubsan} "
                f"valgrind={args.valgrind} elapsed={elapsed:.1f}s",
                flush=True,
            )
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    main()
