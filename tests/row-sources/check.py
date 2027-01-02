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
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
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
    if tag in (T_INT64, T_TIME64_US, T_TIME64_NS, T_TIMESTAMP_S, T_TIMESTAMP_MS, T_TIMESTAMP_US, T_TIMESTAMPTZ_US, T_TIMESTAMP_NS, T_TIMESTAMPTZ_NS):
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
            # f32_col and val (Float64) with NaN, -0.0, +0.0, -Inf, +Inf
            if i == 4:
                f32v, f64v = float("nan"), float("nan")
            elif i == 5:
                f32v, f64v = -0.0, -0.0
            elif i == 6:
                f32v, f64v = 0.0, 0.0
            elif i == 7:
                f32v, f64v = float("inf"), float("inf")
            elif i == 8:
                f32v, f64v = float("-inf"), float("-inf")
            elif i % 11 == 0:
                f32v, f64v = None, None
            else:
                f32v, f64v = float(i - 50) * 0.5, float(i - 50) * 0.25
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
            cols[30].append(None if i % 13 == 6 else (i % 12, i % 28, (i % 60) * 1_000_000_000))
            cols[31].append(None if i % 13 == 7 else ([] if i % 4 == 0 else [("k1", i), (f"k{i % 3 + 2}", None if i % 2 == 0 else i * 3)]))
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
        srv, port = start_http_server({"/all_types.rsf1": rsf_bytes, "/slow_all_types.rsf1": rsf_bytes})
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
                "count(iv), count(kv)"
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
            ]
            for col, mode_s, bad_s, err_sub, url_override, min_canc in misbehaviours:
                u = url_override if url_override is not None else str(rsf_path)
                extra_where = " where id >= 10 limit 5" if bad_s == "bad_limit" else ""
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
                        into_s = "null" if rng.randrange(4) == 0 else "into"
                        br = rng.choice([None, "17", "64"])
                        opts = [f"mode := '{mode_s}'", f"filter_mode := '{fmode_s}'", f"read_into := '{into_s}'"]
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
                f"ALL PASSED: queries={executed} seeds={seeds} mismatches=0 "
                f"misbehaviours={len(misbehaviours)} asan={args.asan} ubsan={args.ubsan} valgrind={args.valgrind} elapsed={elapsed:.1f}s",
                flush=True,
            )
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    main()
