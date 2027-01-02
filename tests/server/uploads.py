"""End-to-end tests for transactional Arrow IPC uploads (`POST`/`DELETE /v1/upload`, `iceblood_upload('NAME')`).

Usage: python3 tests/server/uploads.py /path/to/iceblood
"""
import atexit, concurrent.futures, datetime, decimal, http.client, io, json, os, random, re
import signal, socket, stat, struct, subprocess, sys, tempfile, threading, time
import pyarrow as pa
import pyarrow.flight as fl
import pyarrow.ipc as ipc

BIN = os.path.abspath(sys.argv[1])
failed = 0
known_txs = set()


def check(what, ok, got=""):
    global failed
    if not ok:
        failed += 1
    print(("ok    " if ok else "WRONG ") + what + ("" if ok else f": {str(got)[:600]}"), flush=True)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def ipc_bytes(table, compression=None, schema_only=False):
    sink = pa.BufferOutputStream()
    opts = ipc.IpcWriteOptions(compression=compression) if compression else ipc.IpcWriteOptions()
    with ipc.new_stream(sink, table.schema, options=opts) as w:
        if not schema_only:
            w.write_table(table)
    return sink.getvalue().to_pybytes()


def req(port, method, path, body=b"", headers=None, timeout=30):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    conn.request(method, path, body=body, headers=headers or {})
    r = conn.getresponse()
    data = r.read()
    hdrs = dict(r.getheaders())
    conn.close()
    # No error or non-begin answer may leak a transaction id or temp upload path.
    if path != "/v1/transaction":
        text = data.decode("latin-1") + str(hdrs)
        for tx in list(known_txs):
            assert tx not in text, f"transaction id leaked in {method} {path}"
    return r.status, hdrs, data


def req_expect_refused(port, method, path, content_length, headers=None):
    """Sends HEAD with Expect: 100-continue and verifies the server rejects BEFORE 100 Continue."""
    s = socket.create_connection(("127.0.0.1", port), timeout=10)
    try:
        hdrs = {"Host": f"127.0.0.1:{port}", "Content-Length": str(content_length), "Expect": "100-continue"}
        if headers:
            hdrs.update(headers)
        head = f"{method} {path} HTTP/1.1\r\n" + "".join(f"{k}: {v}\r\n" for k, v in hdrs.items()) + "\r\n"
        s.sendall(head.encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = s.recv(4096)
            if not chunk:
                break
            buf += chunk
        # Drain response body if any (server closes connection after pre-body refusal).
        s.settimeout(1.0)
        while True:
            try:
                chunk = s.recv(4096)
                if not chunk:
                    break
                buf += chunk
            except socket.timeout:
                break
        first_line = buf.split(b"\r\n", 1)[0].decode("latin-1")
        assert "100 Continue" not in first_line, f"unexpected 100 Continue: {first_line}"
        status = int(first_line.split()[1])
        body = buf.split(b"\r\n\r\n", 1)[1] if b"\r\n\r\n" in buf else b""
        err = json.loads(body.decode())["error"] if body else {}
        return status, err
    finally:
        s.close()


def err_of(data):
    try:
        return json.loads(data.decode()).get("error", {})
    except Exception:
        return {"raw": data.decode(errors="replace")}


def begin_tx(port, token=None):
    hdrs = {"Authorization": f"Bearer {token}"} if token else {}
    st, _, data = req(port, "POST", "/v1/transaction", b"", hdrs)
    assert st == 200, (st, data)
    tx = json.loads(data.decode())["id"]
    known_txs.add(tx)
    return tx


def end_tx(port, tx, commit=True, token=None):
    hdrs = {"Iceblood-Transaction": tx}
    if token:
        hdrs["Authorization"] = f"Bearer {token}"
    path = "/v1/transaction/commit" if commit else "/v1/transaction/rollback"
    return req(port, "POST", path, b"", hdrs)


def put_part(port, tx, name, n, payload, token=None):
    hdrs = {"Iceblood-Transaction": tx, "Content-Type": "application/vnd.apache.arrow.stream"}
    if token:
        hdrs["Authorization"] = f"Bearer {token}"
    return req(port, "POST", f"/v1/upload/{name}/{n}", payload, hdrs)


def del_upload(port, tx, name, token=None):
    hdrs = {"Iceblood-Transaction": tx}
    if token:
        hdrs["Authorization"] = f"Bearer {token}"
    return req(port, "DELETE", f"/v1/upload/{name}", b"", hdrs)


def sql(port, text, tx=None, token=None, want=200):
    hdrs = {"Content-Type": "text/plain"}
    if tx:
        hdrs["Iceblood-Transaction"] = tx
    if token:
        hdrs["Authorization"] = f"Bearer {token}"
    st, rh, data = req(port, "POST", "/v1/query", text.encode(), hdrs)
    if want is not None:
        assert st == want, (text, st, data[:300])
    if st == 200:
        return pa.ipc.open_stream(data).read_all()
    return st, err_of(data)


def schema_est(port, text, tx=None, token=None):
    hdrs = {"Content-Type": "text/plain"}
    if tx:
        hdrs["Iceblood-Transaction"] = tx
    if token:
        hdrs["Authorization"] = f"Bearer {token}"
    st, rh, data = req(port, "POST", "/v1/schema", text.encode(), hdrs)
    assert st == 200, (text, st, data[:300])
    low = {k.lower(): v for k, v in rh.items()}
    return int(low["iceblood-estimated-rows"]) if "iceblood-estimated-rows" in low else None


class Server:
    def __init__(self, folder, temp_dir, *extra, token=None, writes=True, pg=False, flight=False):
        self.port = free_port()
        self.pg_port = free_port() if pg else None
        self.flight_port = free_port() if flight else None
        self.temp_dir = temp_dir
        env = {k: v for k, v in os.environ.items() if k != "ICEBLOOD_TOKEN"}
        if token:
            env["ICEBLOOD_TOKEN"] = token
        args = [
            BIN, "serve", "--no-init", "--folder", folder, "--temp", temp_dir,
            "--listen", f"127.0.0.1:{self.port}",
        ]
        if writes:
            args.append("--allow-writes")
        if self.pg_port:
            args.extend(["--pg-listen", f"127.0.0.1:{self.pg_port}"])
        if self.flight_port:
            args.extend(["--flight-listen", f"127.0.0.1:{self.flight_port}"])
        args.extend(extra)
        self.log = tempfile.TemporaryFile()
        self.p = subprocess.Popen(args, env=env, stdout=self.log, stderr=self.log)
        end = time.monotonic() + 20
        hdrs = {"Authorization": f"Bearer {token}"} if token else {}
        while time.monotonic() < end:
            try:
                st, _, _ = req(self.port, "GET", "/v1/server", b"", hdrs, timeout=2)
                if st in (200, 401):
                    return
            except Exception:
                pass
            time.sleep(0.05)
        self.log.seek(0)
        raise RuntimeError("server did not start: " + self.log.read().decode(errors="replace"))

    def child_pids(self):
        out = subprocess.run(["pgrep", "-P", str(self.p.pid)], capture_output=True, text=True).stdout.split()
        pids = []
        for x in out:
            try:
                if open(f"/proc/{x}/stat").read().rsplit(")", 1)[1].split()[0] != "Z":
                    pids.append(int(x))
            except Exception:
                pass
        return pids

    def stop(self, sig=signal.SIGTERM):
        if self.p.poll() is None:
            self.p.send_signal(sig)
            try:
                self.p.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.p.kill()
                self.p.wait(timeout=5)
        self.log.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.stop()


def find_upload_files(temp_dir):
    found = []
    for root, dirs, files in os.walk(temp_dir):
        for f in files:
            p = os.path.join(root, f)
            if "/u-" in p:
                found.append(p)
    return found


def make_hostile_streams():
    """Hostile Arrow IPC streams adapted from tests/adbc/check_hostile.py."""
    def messages(batch):
        out = io.BytesIO()
        with pa.ipc.new_stream(out, batch.schema) as w:
            w.write_batch(batch)
        raw, parts, at = out.getvalue(), [], 0
        while struct.unpack_from("<I", raw, at + 4)[0]:
            size = 8 + struct.unpack_from("<I", raw, at + 4)[0] + (pa.ipc.read_message(raw[at:]).body or b"").__len__()
            parts.append(raw[at:at + size])
            at += size
        return parts, raw[at:]

    def words(ks, vals, kind=pa.string()):
        return pa.DictionaryArray.from_arrays(pa.array(ks, pa.int32()), pa.array(vals, kind), safe=False)

    def keys(*which):
        parts, end = messages(pa.record_batch([words(which, ["aa", "bb"])], names=["x"]))
        return b"".join(parts) + end

    def shared_dict():
        texts = ["ABCD"] * 14 + ["ABCDEFGH"]
        (schema, first, _, batch), end = messages(pa.record_batch(
            [words(range(15), texts), words(range(15), texts, pa.large_string())], names=["a", "b"]))
        one = struct.pack("<q", 1)
        offsets = struct.pack("<16i", *range(0, 60, 4), 64)
        first = first.replace(offsets, bytes(64)).replace("".join(texts).encode(), struct.pack("<8q", 0, *[3000] * 7))
        return schema.replace(one, bytes(8)) + first + batch + end

    def bad_text(kind, offsets, data):
        wide = "q" if kind == pa.large_string() else "i"
        arr = pa.Array.from_buffers(kind, len(offsets) - 1, [None, pa.py_buffer(struct.pack(f"<{len(offsets)}{wide}", *offsets)), pa.py_buffer(data)])
        parts, end = messages(pa.record_batch([arr], names=["w"]))
        return b"".join(parts) + end

    def claims_huge():
        out = io.BytesIO()
        b = pa.record_batch([pa.array(range(5000), pa.int64())], names=["x"])
        with pa.ipc.new_stream(out, b.schema, options=pa.ipc.IpcWriteOptions(compression="zstd")) as w:
            w.write_batch(b)
        raw = out.getvalue()
        whole = struct.pack("<q", 40_000)
        at = raw.rindex(whole)
        return raw[:at] + struct.pack("<q", 1 << 39) + raw[at + 8:]

    good = ipc_bytes(pa.table({"x": pa.array([1, 2, 3], type=pa.int64())}))
    return {
        "empty": b"",
        "missing_eos": good[:-8],
        "trailing_bytes": good + b"\x00",
        "dict_oob_far": keys(0, 50_000_000),
        "dict_oob_next": keys(0, 2),
        "dict_neg": keys(0, -1),
        "shared_dict": shared_dict(),
        "bad_utf8_cut": bad_text(pa.string(), [0, 2, 7], "aé€z".encode()),
        "bad_utf8_byte": bad_text(pa.string(), [0, 1, 2], b"a\xff"),
        "bad_large_utf8": bad_text(pa.large_string(), [0, 1, 2], b"a\xff"),
        "zstd_bomb_512g": claims_huge(),
    }


def run():
    root = tempfile.TemporaryDirectory()
    atexit.register(root.cleanup)
    lake = os.path.join(root.name, "lake")
    temp = os.path.join(root.name, "tmp")
    os.makedirs(lake)
    os.makedirs(temp)

    # 1. Server without --allow-writes: no uploads feature, 403 25006 before 100 Continue.
    with Server(lake, temp, writes=False) as ro:
        st, _, data = req(ro.port, "GET", "/v1/server")
        info = json.loads(data.decode())
        check("read-only /v1/server omits uploads feature and max_upload_bytes",
              st == 200 and "uploads" not in info.get("features", []) and "max_upload_bytes" not in info, info)
        st_e, err_e = req_expect_refused(ro.port, "POST", "/v1/upload/u/0", 128, {"Iceblood-Transaction": "0" * 32})
        check("read-only upload refused 403 25006 before 100 Continue",
              st_e == 403 and err_e.get("sqlstate") == "25006", (st_e, err_e))
        st_d, _, d_data = del_upload(ro.port, "0" * 32, "u")
        check("read-only delete refused 403 25006",
              st_d == 403 and err_of(d_data).get("sqlstate") == "25006", (st_d, d_data))

    # 2. Main server with --allow-writes: types, SQL uses, 50 parts, 5 reuse rounds, retries, hostile, concurrency.
    with Server(lake, temp, "--transactions", "12", "--queries", "4", "--workers", "2", "--max-upload-bytes", "50000000", "--max-uploads-total", "100000000") as srv:
        info = json.loads(req(srv.port, "GET", "/v1/server")[2].decode())
        check("writable /v1/server advertises uploads feature and max_upload_bytes",
              "uploads" in info.get("features", []) and info.get("max_upload_bytes") == 50_000_000, info)

        # 2a. Every Arrow type (including addition #4: time32 s/ms, date64, decimal32/64, binary_view,
        # timestamps s/ms/us/ns with/without tz, large_string, string_view, string dicts, lists & structs of them)
        # plus plain / lz4 / zstd, NULLs, empty part, and iceblood:type metadata.
        dict_arr_0 = pa.DictionaryArray.from_arrays(pa.array([0, 1, None, 0], type=pa.int32()), pa.array(["alpha", "beta"]))
        dict_arr_1 = pa.DictionaryArray.from_arrays(pa.array([0, 1], type=pa.int32()), pa.array(["gamma", "delta"]))
        json_field = pa.field("j", pa.string(), metadata={b"iceblood:type": b"JSON"})
        ts_fields = [
            ("i8", pa.int8()), ("i16", pa.int16()), ("i32", pa.int32()), ("i64", pa.int64()),
            ("u32", pa.uint32()), ("f32", pa.float32()), ("f64", pa.float64()), ("b", pa.bool_()),
            ("s", pa.string()), ("ls", pa.large_string()), ("sv", pa.string_view()),
            ("bin", pa.binary()), ("bv", pa.binary_view()),
            ("d32", pa.date32()), ("d64", pa.date64()),
            ("t32s", pa.time32("s")), ("t32ms", pa.time32("ms")), ("t64us", pa.time64("us")),
            ("ts_s", pa.timestamp("s")), ("ts_ms", pa.timestamp("ms")), ("ts_us", pa.timestamp("us")), ("ts_ns", pa.timestamp("ns")),
            ("tz_s", pa.timestamp("s", tz="UTC")), ("tz_ms", pa.timestamp("ms", tz="UTC")),
            ("tz_us", pa.timestamp("us", tz="UTC")), ("tz_ns", pa.timestamp("ns", tz="UTC")),
            ("dec32", pa.decimal32(7, 2)), ("dec64", pa.decimal64(15, 4)), ("dec128", pa.decimal128(24, 6)),
            ("sd", pa.dictionary(pa.int32(), pa.string())),
            ("lst", pa.list_(pa.struct([
                ("d", pa.date64()), ("t", pa.time32("ms")), ("sv", pa.string_view()),
                ("bv", pa.binary_view()), ("dec", pa.decimal32(6, 2)),
            ]))),
            ("mp", pa.map_(pa.string(), pa.int64())),
        ]
        schema_all = pa.schema([pa.field(n, t) for n, t in ts_fields] + [json_field])
        t_part0 = pa.table({
            "i8": pa.array([1, -2, None, 3], type=pa.int8()),
            "i16": pa.array([10, -20, None, 30], type=pa.int16()),
            "i32": pa.array([100, -200, None, 300], type=pa.int32()),
            "i64": pa.array([1, 2, 3, 4], type=pa.int64()),
            "u32": pa.array([1, 2, None, 4], type=pa.uint32()),
            "f32": pa.array([1.5, -2.25, None, 0.0], type=pa.float32()),
            "f64": pa.array([1.25, -2.5, None, 3.75], type=pa.float64()),
            "b": pa.array([True, False, None, True], type=pa.bool_()),
            "s": pa.array(["a", "é", None, ""], type=pa.string()),
            "ls": pa.array(["long_one", "two", None, "four"], type=pa.large_string()),
            "sv": pa.array(["short", "longer_than_twelve_bytes_view", None, ""], type=pa.string_view()),
            "bin": pa.array([b"\x00\x01", b"xy", None, b""], type=pa.binary()),
            "bv": pa.array([b"ab", b"0123456789abcdef_bv", None, b""], type=pa.binary_view()),
            "d32": pa.array([datetime.date(2024, 2, 29), datetime.date(1970, 1, 1), None, datetime.date(1969, 12, 31)], type=pa.date32()),
            "d64": pa.array([datetime.date(2024, 2, 29), datetime.date(1970, 1, 1), None, datetime.date(1969, 12, 31)], type=pa.date64()),
            "t32s": pa.array([0, 3661, None, 86399], type=pa.time32("s")),
            "t32ms": pa.array([0, 1234567, None, 86399999], type=pa.time32("ms")),
            "t64us": pa.array([0, 1234567890, None, 86399999999], type=pa.time64("us")),
            "ts_s": pa.array([datetime.datetime(2024, 1, 2, 3, 4, 5), None, datetime.datetime(1970, 1, 1, 0, 0, 0), datetime.datetime(2025, 6, 7, 8, 9, 10)], type=pa.timestamp("s")),
            "ts_ms": pa.array([datetime.datetime(2024, 1, 2, 3, 4, 5, 123000), None, datetime.datetime(1970, 1, 1), datetime.datetime(2025, 6, 7, 8, 9, 10, 456000)], type=pa.timestamp("ms")),
            "ts_us": pa.array([datetime.datetime(2024, 1, 2, 3, 4, 5, 123456), None, datetime.datetime(1970, 1, 1), datetime.datetime(2025, 6, 7, 8, 9, 10, 654321)], type=pa.timestamp("us")),
            "ts_ns": pa.array([1704164645123456789, None, 0, 1749283750000000001], type=pa.timestamp("ns")),
            "tz_s": pa.array([datetime.datetime(2024, 1, 2, 3, 4, 5, tzinfo=datetime.timezone.utc), None, datetime.datetime(1970, 1, 1, tzinfo=datetime.timezone.utc), datetime.datetime(2025, 6, 7, 8, 9, 10, tzinfo=datetime.timezone.utc)], type=pa.timestamp("s", tz="UTC")),
            "tz_ms": pa.array([datetime.datetime(2024, 1, 2, 3, 4, 5, 123000, tzinfo=datetime.timezone.utc), None, datetime.datetime(1970, 1, 1, tzinfo=datetime.timezone.utc), datetime.datetime(2025, 6, 7, 8, 9, 10, 456000, tzinfo=datetime.timezone.utc)], type=pa.timestamp("ms", tz="UTC")),
            "tz_us": pa.array([datetime.datetime(2024, 1, 2, 3, 4, 5, 123456, tzinfo=datetime.timezone.utc), None, datetime.datetime(1970, 1, 1, tzinfo=datetime.timezone.utc), datetime.datetime(2025, 6, 7, 8, 9, 10, 654321, tzinfo=datetime.timezone.utc)], type=pa.timestamp("us", tz="UTC")),
            "tz_ns": pa.array([1704164645123456789, None, 0, 1749283750000000001], type=pa.timestamp("ns", tz="UTC")),
            "dec32": pa.array([decimal.Decimal("12.34"), decimal.Decimal("-0.05"), None, decimal.Decimal("0.00")], type=pa.decimal32(7, 2)),
            "dec64": pa.array([decimal.Decimal("123456789.1234"), decimal.Decimal("-42.0001"), None, decimal.Decimal("0.0000")], type=pa.decimal64(15, 4)),
            "dec128": pa.array([decimal.Decimal("1234567890123456.123456"), None, decimal.Decimal("-1.000001"), decimal.Decimal("0.000000")], type=pa.decimal128(24, 6)),
            "sd": dict_arr_0,
            "lst": pa.array([
                [{"d": datetime.date(2024, 1, 2), "t": 1500, "sv": "hello_view_struct", "bv": b"0123456789abcdef", "dec": decimal.Decimal("9.99")}],
                [], None, [{"d": datetime.date(1970, 1, 1), "t": 0, "sv": "x", "bv": b"y", "dec": decimal.Decimal("-1.25")}],
            ], type=ts_fields[-2][1]),
            "mp": pa.array([[("k", 1)], [], None, [("a", 2), ("b", 3)]], type=pa.map_(pa.string(), pa.int64())),
            "j": pa.array(['{"a":1}', '[1,2]', None, '"hi"'], type=pa.string()),
        }, schema=schema_all)
        t_part1_empty = pa.Table.from_pydict({f.name: [] for f in schema_all}, schema=schema_all)
        t_part2 = pa.table({
            **{f.name: t_part0[f.name].slice(0, 2) for f in schema_all if f.name not in ("i64", "sd")},
            "i64": pa.array([5, 6], type=pa.int64()),
            "sd": dict_arr_1,
        }, schema=schema_all)

        tx = begin_tx(srv.port)
        # Check file permissions and numeric-only paths while upload is staged.
        st0, _, b0 = put_part(srv.port, tx, "all_types", 0, ipc_bytes(t_part0, compression=None))
        st1, _, b1 = put_part(srv.port, tx, "all_types", 1, ipc_bytes(t_part1_empty, compression="lz4"))
        st2, _, b2 = put_part(srv.port, tx, "all_types", 2, ipc_bytes(t_part2, compression="zstd"))
        check("plain/lz4/zstd parts + empty part accepted",
              st0 == 200 and json.loads(b0) == {"rows": 4, "parts": 1}
              and st1 == 200 and json.loads(b1) == {"rows": 0, "parts": 2}
              and st2 == 200 and json.loads(b2) == {"rows": 2, "parts": 3},
              (st0, b0, st1, b1, st2, b2))

        staged = find_upload_files(temp)
        modes_ok = len(staged) == 3 and all(
            (os.stat(f).st_mode & 0o777) == 0o600
            and (os.stat(os.path.dirname(f)).st_mode & 0o777) == 0o700
            and "all_types" not in f
            for f in staged
        )
        check("upload part files are 0600 inside 0700 dirs with numeric-only paths", modes_ok, staged)

        # Verify planner row estimate and decoded values across all types & independent per-part dicts.
        est = schema_est(srv.port, "SELECT * FROM iceblood_upload('all_types')", tx)
        check("planner knows exact upload row count (6)", est == 6, est)

        got = sql(srv.port, "SELECT * FROM iceblood_upload('all_types') ORDER BY i64", tx)
        ts_ns_vals = got["ts_ns"].cast(pa.int64()).to_pylist()[:4]
        tz_ns_vals = got["tz_ns"].cast(pa.int64()).to_pylist()[:4]
        check("all types + nested + per-part dicts round-trip accurately",
              got.num_rows == 6
              and got["d64"].to_pylist() == [datetime.date(2024, 2, 29), datetime.date(1970, 1, 1), None, datetime.date(1969, 12, 31), datetime.date(2024, 2, 29), datetime.date(1970, 1, 1)]
              and got["t32s"].to_pylist()[:4] == [datetime.time(0, 0), datetime.time(1, 1, 1), None, datetime.time(23, 59, 59)]
              and got["t32ms"].to_pylist()[:4] == [datetime.time(0, 0), datetime.time(0, 20, 34, 567000), None, datetime.time(23, 59, 59, 999000)]
              and got["ts_s"].to_pylist()[:4] == [datetime.datetime(2024, 1, 2, 3, 4, 5), None, datetime.datetime(1970, 1, 1, 0, 0, 0), datetime.datetime(2025, 6, 7, 8, 9, 10)]
              and got["ts_ms"].to_pylist()[:4] == [datetime.datetime(2024, 1, 2, 3, 4, 5, 123000), None, datetime.datetime(1970, 1, 1), datetime.datetime(2025, 6, 7, 8, 9, 10, 456000)]
              and got["ts_us"].to_pylist()[:4] == [datetime.datetime(2024, 1, 2, 3, 4, 5, 123456), None, datetime.datetime(1970, 1, 1), datetime.datetime(2025, 6, 7, 8, 9, 10, 654321)]
              and ts_ns_vals == [1704164645123456789, None, 0, 1749283750000000001]
              and tz_ns_vals == [1704164645123456789, None, 0, 1749283750000000001]
              and got["dec32"].to_pylist()[:4] == [decimal.Decimal("12.34"), decimal.Decimal("-0.05"), None, decimal.Decimal("0.00")]
              and got["dec64"].to_pylist()[:4] == [decimal.Decimal("123456789.1234"), decimal.Decimal("-42.0001"), None, decimal.Decimal("0.0000")]
              and got["bv"].to_pylist()[:4] == [b"ab", b"0123456789abcdef_bv", None, b""]
              and got["sv"].to_pylist()[:4] == ["short", "longer_than_twelve_bytes_view", None, ""]
              and got["ls"].to_pylist()[:4] == ["long_one", "two", None, "four"]
              and got["sd"].to_pylist() == ["alpha", "beta", None, "alpha", "gamma", "delta"]
              and got["lst"].to_pylist()[0][0]["sv"] == "hello_view_struct"
              and got["lst"].to_pylist()[0][0]["bv"] == b"0123456789abcdef",
              (got.num_rows, got.schema, ts_ns_vals, tz_ns_vals))

        # Non-midnight Date64 refused; unsupported Arrow types refused with 501 0A000 naming the type.
        bad_d64 = ipc_bytes(pa.table({"d": pa.array([86400000 + 1], type=pa.int64()).view(pa.date64())}))
        st_bd, _, bd_body = put_part(srv.port, tx, "bad_d64", 0, bad_d64)
        check("non-midnight Date64 refused 400", st_bd == 400, (st_bd, bd_body))

        # pyarrow leaves '' in the field of a null struct, which is no JSON.
        typed = pa.struct([json_field])
        st_nt, _, b_nt = put_part(srv.port, tx, "null_typed", 0, ipc_bytes(pa.table({"s": pa.array([None, {"j": "{}"}], typed)})))
        check("JSON inside of a null struct isn't checked", st_nt == 200, (st_nt, b_nt))
        st_bt, _, b_bt = put_part(srv.port, tx, "bad_typed", 0, ipc_bytes(pa.table({"s": pa.array([None, {"j": ""}], typed)})))
        check("bad JSON in a struct that is there refused 400", st_bt == 400, (st_bt, b_bt))

        f16_bytes = ipc_bytes(pa.table({"x": pa.array([1.0], type=pa.float16())}))
        st_f16, _, b_f16 = put_part(srv.port, tx, "unsup1", 0, f16_bytes)
        check("Float16 refused with 501 0A000 naming Float16",
              st_f16 == 501 and err_of(b_f16).get("sqlstate") == "0A000" and "Float16" in err_of(b_f16).get("message", ""),
              (st_f16, b_f16))

        dur_bytes = ipc_bytes(pa.table({"x": pa.array([5], type=pa.duration("us"))}))
        st_dur, _, b_dur = put_part(srv.port, tx, "unsup2", 0, dur_bytes)
        check("Duration refused with 501 0A000 naming Duration",
              st_dur == 501 and err_of(b_dur).get("sqlstate") == "0A000" and "Duration" in err_of(b_dur).get("message", ""),
              (st_dur, b_dur))

        # Schema-only stream (0 batches): CTAS creates empty table with right columns; INSERT adds 0 rows.
        schema_only = ipc_bytes(pa.table({"a": pa.array([1], type=pa.int64()), "b": pa.array(["x"], type=pa.string())}), schema_only=True)
        st_so, _, b_so = put_part(srv.port, tx, "empty_stream", 0, schema_only)
        check("schema-only stream accepted with 0 rows", st_so == 200 and json.loads(b_so) == {"rows": 0, "parts": 1}, (st_so, b_so))
        sql(srv.port, "CREATE TABLE empty_ctas AS SELECT * FROM iceblood_upload('empty_stream')", tx)
        sql(srv.port, "INSERT INTO empty_ctas SELECT * FROM iceblood_upload('empty_stream')", tx)
        ec = sql(srv.port, "SELECT * FROM empty_ctas", tx)
        check("schema-only CTAS & INSERT produce empty table with right columns",
              ec.num_rows == 0 and ec.schema.names == ["a", "b"], (ec.num_rows, ec.schema.names))

        # Temp table as target inside server transaction remains refused (addition #5).
        st_tmp, err_tmp = sql(srv.port, "CREATE TEMP TABLE tmp_t AS SELECT * FROM iceblood_upload('empty_stream')", tx, want=None)
        check("temp table target inside server transaction remains refused", st_tmp >= 400, (st_tmp, err_tmp))
        # That failed statement aborted tx; rollback and verify upload files removed.
        end_tx(srv.port, tx, commit=False)
        check("rollback removes all staged upload files", len(find_upload_files(temp)) == 0, find_upload_files(temp))

        # 2b. Final statement errors keep their SQLSTATE (42P07 existing table, 42P01 missing table).
        sql(srv.port, "CREATE TABLE existing_t (id BIGINT)")
        tx_e1 = begin_tx(srv.port)
        p_small = ipc_bytes(pa.table({"id": pa.array([1, 2], type=pa.int64())}))
        put_part(srv.port, tx_e1, "u", 0, p_small)
        st_42p07, err_42p07 = sql(srv.port, "CREATE TABLE existing_t AS SELECT * FROM iceblood_upload('u')", tx_e1, want=None)
        check("CREATE TABLE existing keeps SQLSTATE 42P07", err_42p07.get("sqlstate") == "42P07", (st_42p07, err_42p07))
        end_tx(srv.port, tx_e1, commit=False)

        tx_e2 = begin_tx(srv.port)
        put_part(srv.port, tx_e2, "u", 0, p_small)
        st_42p01, err_42p01 = sql(srv.port, "INSERT INTO missing_t SELECT * FROM iceblood_upload('u')", tx_e2, want=None)
        check("INSERT missing table keeps SQLSTATE 42P01", err_42p01.get("sqlstate") == "42P01", (st_42p01, err_42p01))
        end_tx(srv.port, tx_e2, commit=False)

        # 2c. 50 parts -> 1 snapshot, sensible data files, MERGE + self-join + views/macros refused; ROLLBACK leaves table unchanged.
        sql(srv.port, "CREATE TABLE fifty (id BIGINT, v VARCHAR)")
        tx50 = begin_tx(srv.port)
        for i in range(50):
            part = ipc_bytes(pa.table({"id": pa.array([i * 10 + j for j in range(10)], type=pa.int64()),
                                       "v": pa.array([f"r{i}_{j}" for j in range(10)], type=pa.string())}), compression="zstd")
            st_i, _, _ = put_part(srv.port, tx50, "big50", i, part)
            assert st_i == 200
        # Self-join, subquery, CTE, and 50-part INSERT in one tx -> 1 snapshot and sensible data files.
        sj = sql(srv.port, "WITH c AS (SELECT id FROM iceblood_upload('big50') WHERE id < 5) SELECT count(*) FROM c a JOIN iceblood_upload('big50') b ON a.id = b.id", tx50)
        check("self-join + CTE over upload", sj.column(0).to_pylist() == [5], sj.to_pydict())
        sql(srv.port, "INSERT INTO fifty SELECT * FROM iceblood_upload('big50')", tx50)
        st_c50, _, _ = end_tx(srv.port, tx50, commit=True)
        check("50-part INSERT commits cleanly", st_c50 == 200, st_c50)
        snaps = sql(srv.port, "SELECT count(*) FROM fifty.snapshots").column(0).to_pylist()[0]
        cnt = sql(srv.port, "SELECT count(*) FROM fifty").column(0).to_pylist()[0]
        dfiles = sum(len(fs) for _, _, fs in os.walk(os.path.join(lake, "fifty", "data")))
        check("50 parts produce 1 snapshot, 500 rows, sensible data files",
              snaps == 1 and cnt == 500 and dfiles <= 10,
              (snaps, cnt, dfiles))

        # MERGE using upload as source.
        tx_m = begin_tx(srv.port)
        upd_part = ipc_bytes(pa.table({"id": pa.array([0, 999], type=pa.int64()), "v": pa.array(["merged0", "inserted999"], type=pa.string())}))
        put_part(srv.port, tx_m, "m_src", 0, upd_part)
        sql(srv.port, "MERGE INTO fifty t USING iceblood_upload('m_src') s ON t.id = s.id WHEN MATCHED THEN UPDATE SET v = s.v WHEN NOT MATCHED THEN INSERT VALUES (s.id, s.v)", tx_m)
        assert end_tx(srv.port, tx_m, commit=True)[0] == 200
        cnt = sql(srv.port, "SELECT count(*) FROM fifty").column(0).to_pylist()[0]
        v0 = sql(srv.port, "SELECT v FROM fifty WHERE id = 0").column(0).to_pylist()[0]
        v999 = sql(srv.port, "SELECT v FROM fifty WHERE id = 999").column(0).to_pylist()[0]
        check("MERGE with upload as source updates and inserts cleanly",
              cnt == 501 and v0 == "merged0" and v999 == "inserted999",
              (cnt, v0, v999))

        # Refused in CREATE VIEW / CREATE MATERIALIZED VIEW / CREATE MACRO (outside tx).
        for ddl in [
            "CREATE VIEW bad_v AS SELECT * FROM iceblood_upload('big50')",
            "CREATE MATERIALIZED VIEW bad_mv AS SELECT * FROM iceblood_upload('big50')",
            "CREATE MACRO bad_m() AS TABLE SELECT * FROM iceblood_upload('big50')",
        ]:
            st_v, _ = sql(srv.port, ddl, want=None)
            check(f"refused: {ddl[:35]}", st_v >= 400, st_v)

        # ROLLBACK leaves table unchanged.
        tx_rb = begin_tx(srv.port)
        put_part(srv.port, tx_rb, "rb", 0, p_small)
        sql(srv.port, "INSERT INTO fifty SELECT id, 'rb' FROM iceblood_upload('rb')", tx_rb)
        end_tx(srv.port, tx_rb, commit=False)
        check("ROLLBACK leaves table at 501 rows", sql(srv.port, "SELECT count(*) FROM fifty").column(0).to_pylist()[0] == 501)

        # 2d. Retries, conflicts, schema mismatch, disconnect mid-body & disconnect after body before answer.
        tx_r = begin_tx(srv.port)
        p0 = ipc_bytes(pa.table({"a": pa.array([1, 2], type=pa.int64())}))
        p1 = ipc_bytes(pa.table({"a": pa.array([3, 4], type=pa.int64())}))
        p1_diff = ipc_bytes(pa.table({"a": pa.array([9, 9], type=pa.int64())}))
        p_bad_schema = ipc_bytes(pa.table({"b": pa.array([3, 4], type=pa.int64())}))
        p_bad_meta = ipc_bytes(pa.table({"a": pa.array(["1", "2"], type=pa.string())},
                                        schema=pa.schema([pa.field("a", pa.string(), metadata={b"iceblood:type": b"JSON"})])))
        assert put_part(srv.port, tx_r, "ret", 0, p0)[0] == 200
        # Repeat last accepted N=0 -> 200 idempotent.
        st_rep, _, b_rep = put_part(srv.port, tx_r, "ret", 0, p0)
        check("repeat last N with same bytes -> 200", st_rep == 200 and json.loads(b_rep) == {"rows": 2, "parts": 1}, (st_rep, b_rep))
        # Repeat N=0 with different bytes -> 409.
        check("repeat N with different bytes -> 409", put_part(srv.port, tx_r, "ret", 0, p1_diff)[0] == 409)
        # Gap N=2 -> 409.
        check("gap part N=2 -> 409", put_part(srv.port, tx_r, "ret", 2, p1)[0] == 409)
        # Schema mismatch -> 400 (name mismatch and iceblood:type mismatch).
        check("schema name mismatch -> 400", put_part(srv.port, tx_r, "ret", 1, p_bad_schema)[0] == 400)
        check("schema type/metadata mismatch -> 400", put_part(srv.port, tx_r, "ret", 1, p_bad_meta)[0] == 400)
        # Disconnect mid-body on part 1: send half the bytes and close socket.
        s_mid = socket.create_connection(("127.0.0.1", srv.port), timeout=5)
        s_mid.sendall(f"POST /v1/upload/ret/1 HTTP/1.1\r\nHost: 127.0.0.1\r\nIceblood-Transaction: {tx_r}\r\nContent-Length: {len(p1)}\r\n\r\n".encode() + p1[:len(p1) // 2])
        s_mid.close()
        time.sleep(0.15)
        # Disconnect AFTER full body sent before reading answer on part 1; then retry part 1 idempotently -> 200.
        s_after = socket.create_connection(("127.0.0.1", srv.port), timeout=5)
        s_after.sendall(f"POST /v1/upload/ret/1 HTTP/1.1\r\nHost: 127.0.0.1\r\nIceblood-Transaction: {tx_r}\r\nContent-Length: {len(p1)}\r\n\r\n".encode() + p1)
        s_after.close()
        time.sleep(0.25)
        st_after, _, b_after = put_part(srv.port, tx_r, "ret", 1, p1)
        check("retry after disconnect-before-answer succeeds with 200", st_after == 200 and json.loads(b_after) == {"rows": 2, "parts": 2}, (st_after, b_after))
        # Old part N=0 after N=1 accepted -> 409.
        check("old part N=0 after N=1 -> 409", put_part(srv.port, tx_r, "ret", 0, p0)[0] == 409)
        check("retry tx still reads exact 4 rows", sql(srv.port, "SELECT sum(a) FROM iceblood_upload('ret')", tx_r).column(0).to_pylist() == [10])
        end_tx(srv.port, tx_r, commit=False)

        # 2e. Damaged & hostile parts: never crash engine, earlier parts & tx intact.
        tx_h = begin_tx(srv.port)
        assert put_part(srv.port, tx_h, "good", 0, p0)[0] == 200
        hostile = make_hostile_streams()
        hostile_ok = True
        for hname, hbytes in hostile.items():
            st_h, _, _ = put_part(srv.port, tx_h, "bad", 0, hbytes)
            if not (400 <= st_h < 500):
                hostile_ok = False
                print(f"  hostile {hname} got {st_h}", flush=True)
        # Plus 30 seeded random-byte-flipped damaged parts across none/lz4/zstd.
        rng = random.Random(42)
        bases = [ipc_bytes(t_part0, c) for c in (None, "lz4", "zstd")]
        damaged_ok = True
        for i in range(30):
            raw = bytearray(bases[i % 3])
            for _ in range(rng.randint(1, 4)):
                raw[rng.randrange(len(raw))] ^= rng.randint(1, 255)
            st_d, _, _ = put_part(srv.port, tx_h, "dmg", 0, bytes(raw))
            if st_d == 200:
                # Valid mutation that still decoded cleanly; drop so next starts at 0.
                del_upload(srv.port, tx_h, "dmg")
            elif st_d >= 500:
                damaged_ok = False
                print(f"  damaged {i} got {st_d}", flush=True)
        check("hostile and damaged parts never crash engine and leave tx intact",
              hostile_ok and damaged_ok and sql(srv.port, "SELECT sum(a) FROM iceblood_upload('good')", tx_h).column(0).to_pylist() == [3])
        end_tx(srv.port, tx_h, commit=False)

        # 2f. Equal-query sharing (twins/broker) never shares upload queries across two transactions.
        tx_a, tx_b = begin_tx(srv.port), begin_tx(srv.port)
        put_part(srv.port, tx_a, "same_name", 0, ipc_bytes(pa.table({"x": pa.array([100, 200], type=pa.int64())})))
        put_part(srv.port, tx_b, "same_name", 0, ipc_bytes(pa.table({"x": pa.array([1, 2], type=pa.int64())})))
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
            fa = ex.submit(sql, srv.port, "SELECT sum(x) FROM iceblood_upload('same_name')", tx_a)
            fb = ex.submit(sql, srv.port, "SELECT sum(x) FROM iceblood_upload('same_name')", tx_b)
            check("equal-query sharing never mixes two transactions' uploads",
                  fa.result().column(0).to_pylist() == [300] and fb.result().column(0).to_pylist() == [3])
        end_tx(srv.port, tx_a, commit=False)
        end_tx(srv.port, tx_b, commit=False)

        # 2g. 8 concurrent uploading clients alongside short queries (no query turn taken).
        def upload_worker(idx):
            txw = begin_tx(srv.port)
            try:
                part = ipc_bytes(pa.table({"k": pa.array([idx * 1000 + j for j in range(500)], type=pa.int64())}), compression="zstd")
                for p in range(5):
                    assert put_part(srv.port, txw, f"w_{idx}", p, part)[0] == 200
                cnt_w = sql(srv.port, f"SELECT count(*) FROM iceblood_upload('w_{idx}')", txw).column(0).to_pylist()[0]
                return cnt_w == 2500
            finally:
                end_tx(srv.port, txw, commit=False)

        short_latencies = []
        stop_short = threading.Event()
        def short_querier():
            while not stop_short.is_set():
                t0 = time.monotonic()
                r = sql(srv.port, "SELECT 42").column(0).to_pylist()
                assert r == [42]
                short_latencies.append(time.monotonic() - t0)
                time.sleep(0.01)

        sq_t = threading.Thread(target=short_querier)
        sq_t.start()
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
            results = list(ex.map(upload_worker, range(8)))
        stop_short.set()
        sq_t.join()
        max_short = max(short_latencies) if short_latencies else 999
        check("8 concurrent uploaders beside short queries succeed with fast short latency",
              all(results) and len(short_latencies) > 0 and max_short < 2.0,
              (results, len(short_latencies), round(max_short, 3)))

    # 3. 5 reuse rounds in ONE transaction with tight --max-upload-bytes (proves byte counters reset on DELETE)
    # plus 16-name limit and --max-uploads-total.
    one_round_bytes = len(ipc_bytes(pa.table({"id": pa.array(list(range(200)), type=pa.int64()),
                                              "tag": pa.array([f"r0_{i}" for i in range(200)], type=pa.string())})))
    # Cap slightly above 1 round (~1.5x) so 5 rounds MUST reset counters on DELETE!
    per_tx_cap = int(one_round_bytes * 1.5)
    total_cap = int(one_round_bytes * 2.2)
    with Server(lake, temp, "--transactions", "4", "--max-upload-bytes", str(per_tx_cap), "--max-uploads-total", str(total_cap)) as lim:
        sql(lim.port, "CREATE TABLE rounds_t (r BIGINT, val VARCHAR)")
        tx = begin_tx(lim.port)
        expected_rows = 0
        for r_idx in range(5):
            # Alternate schemas across rounds to verify planner/cache never keeps earlier schema or row count!
            n_rows = 100 + r_idx * 20
            if r_idx % 2 == 0:
                tbl = pa.table({"id": pa.array(list(range(n_rows)), type=pa.int64()),
                                "tag": pa.array([f"even_{r_idx}_{i}" for i in range(n_rows)], type=pa.string())})
                stmt = f"INSERT INTO rounds_t SELECT {r_idx}, tag FROM iceblood_upload('u')"
            else:
                tbl = pa.table({"x": pa.array(list(range(n_rows)), type=pa.int64()),
                                "y": pa.array([float(i) for i in range(n_rows)], type=pa.float64()),
                                "label": pa.array([f"odd_{r_idx}_{i}" for i in range(n_rows)], type=pa.string())})
                stmt = f"INSERT INTO rounds_t SELECT {r_idx}, label FROM iceblood_upload('u')"
            payload = ipc_bytes(tbl)
            assert len(payload) <= per_tx_cap
            st_p, _, b_p = put_part(lim.port, tx, "u", 0, payload)
            assert st_p == 200 and json.loads(b_p) == {"rows": n_rows, "parts": 1}, (r_idx, st_p, b_p)
            # Check planner estimate reflects new row count, not previous round's.
            assert schema_est(lim.port, "SELECT * FROM iceblood_upload('u')", tx) == n_rows
            sql(lim.port, stmt, tx)
            expected_rows += n_rows
            st_del, _, _ = del_upload(lim.port, tx, "u")
            assert st_del == 204
            # Repeating DELETE returns 404.
            assert del_upload(lim.port, tx, "u")[0] == 404
        st_cm, _, _ = end_tx(lim.port, tx, commit=True)
        cnt_r = sql(lim.port, "SELECT count(*) FROM rounds_t").column(0).to_pylist()[0]
        check("5 upload->INSERT->DELETE rounds in 1 tx with alternating schemas reset counters & leave 0 files",
              st_cm == 200 and cnt_r == expected_rows and len(find_upload_files(temp)) == 0,
              (st_cm, cnt_r, expected_rows, find_upload_files(temp)))

        # Pre-body 413 54000 (--max-upload-bytes) and 503 53100 (--max-uploads-total) before 100 Continue.
        tx1, tx2, tx3 = begin_tx(lim.port), begin_tx(lim.port), begin_tx(lim.port)
        st_over, err_over = req_expect_refused(lim.port, "POST", "/v1/upload/big/0", per_tx_cap + 1, {"Iceblood-Transaction": tx1})
        check("over --max-upload-bytes refused 413 54000 before 100 Continue",
              st_over == 413 and err_over.get("sqlstate") == "54000", (st_over, err_over))
        p_one = ipc_bytes(pa.table({"id": pa.array(list(range(200)), type=pa.int64()),
                                    "tag": pa.array([f"r0_{i}" for i in range(200)], type=pa.string())}))
        assert put_part(lim.port, tx1, "a", 0, p_one)[0] == 200
        assert put_part(lim.port, tx2, "a", 0, p_one)[0] == 200
        st_tot, err_tot = req_expect_refused(lim.port, "POST", "/v1/upload/a/0", len(p_one), {"Iceblood-Transaction": tx3})
        check("over --max-uploads-total refused 503 53100 before 100 Continue",
              st_tot == 503 and err_tot.get("sqlstate") == "53100", (st_tot, err_tot))

        # Kill the engine holding tx1 -> counters immediately released so tx3 can now upload!
        kids = lim.child_pids()
        # Kill all engines holding tx1 -> reap_transactions notices within 2s and frees upload counters.
        end_tx(lim.port, tx2, commit=False)
        for pid in kids:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        time.sleep(2.5)
        # tx1 is now reaped; new txs can use full budget!
        tx4, tx5 = begin_tx(lim.port), begin_tx(lim.port)
        st4, _, b4 = put_part(lim.port, tx4, "a", 0, p_one)
        st5, _, b5 = put_part(lim.port, tx5, "a", 0, p_one)
        check("engine SIGKILL frees upload counters", st4 == 200 and st5 == 200, (st4, b4, st5, b5))
        end_tx(lim.port, tx4, commit=False)
        end_tx(lim.port, tx5, commit=False)

        # 16 names per tx limit.
        tx16 = begin_tx(lim.port)
        tiny = ipc_bytes(pa.table({"x": pa.array([1], type=pa.int64())}))
        for i in range(16):
            assert put_part(lim.port, tx16, f"n_{i}", 0, tiny)[0] == 200
        st_17, err_17 = req_expect_refused(lim.port, "POST", "/v1/upload/n_16/0", len(tiny), {"Iceblood-Transaction": tx16})
        check("17th upload name in one tx refused 413 54000", st_17 == 413 and err_17.get("sqlstate") == "54000", (st_17, err_17))
        end_tx(lim.port, tx16, commit=False)

    # 4. Transaction timeout cleanup, SIGTERM cleanup, and front SIGKILL (leave_home) cleanup.
    temp_to = os.path.join(root.name, "tmp_to")
    os.makedirs(temp_to)
    with Server(lake, temp_to, "--transactions", "2", "--transaction-timeout", "2", "--max-upload-bytes", "50000", "--max-uploads-total", "50000") as srv_to:
        tx_t = begin_tx(srv_to.port)
        bigish = ipc_bytes(pa.table({"x": pa.array(list(range(4000)), type=pa.int64())}))
        assert 30000 < len(bigish) < 50000
        assert put_part(srv_to.port, tx_t, "exp", 0, bigish)[0] == 200
        time.sleep(3.0)
        tx_t2 = begin_tx(srv_to.port)
        st_t2, _, _ = put_part(srv_to.port, tx_t2, "exp", 0, bigish)
        check("transaction timeout frees upload counters and files", st_t2 == 200, st_t2)
        # Leave upload staged and stop via SIGTERM -> server cleans temp files.
    time.sleep(0.3)
    check("server SIGTERM cleans upload files", len(find_upload_files(temp_to)) == 0, find_upload_files(temp_to))

    # Front SIGKILL -> engine's leave_home removes upload files.
    temp_kill = os.path.join(root.name, "tmp_kill")
    os.makedirs(temp_kill)
    srv_k = Server(lake, temp_kill, "--transactions", "2")
    tx_k = begin_tx(srv_k.port)
    assert put_part(srv_k.port, tx_k, "orphan", 0, ipc_bytes(pa.table({"x": pa.array([1, 2], type=pa.int64())})))[0] == 200
    assert len(find_upload_files(temp_kill)) == 1
    srv_k.stop(signal.SIGKILL)
    deadline = time.monotonic() + 8.0
    while time.monotonic() < deadline and len(find_upload_files(temp_kill)) > 0:
        time.sleep(0.2)
    check("front SIGKILL triggers engine leave_home cleanup of upload files",
          len(find_upload_files(temp_kill)) == 0, find_upload_files(temp_kill))

    # 5. Auth, scopes, per-caller limit across 2 txns, foreign tx = unknown, access rules + secure view,
    #    and iceblood_upload error parity across HTTP no-tx, MCP, Flight SQL, and PG wire.
    auth_lake = os.path.join(root.name, "auth_lake")
    auth_tmp = os.path.join(root.name, "auth_tmp")
    os.makedirs(auth_lake)
    os.makedirs(auth_tmp)
    subprocess.run([BIN, "--no-init", "--folder", auth_lake, """
        CREATE SCHEMA a; CREATE TABLE a.t (id BIGINT, owner VARCHAR);
        INSERT INTO a.t VALUES (1, 'alice'), (2, 'bob');
        CREATE SCHEMA b; CREATE TABLE b.t (id BIGINT, owner VARCHAR);
        CREATE SECURE VIEW a.v AS SELECT id, owner FROM a.t WHERE owner = current_user;
    """], check=True, capture_output=True)
    pw_out = subprocess.run([BIN, "auth", "hash-password"], input="alice-pass-123\n", capture_output=True, text=True, check=True)
    alice_pw = json.loads(pw_out.stdout)
    k_alice = "ak_alice_upload_0001"
    k_bob = "ak_bob_upload_000002"
    k_tx_only = "ak_txonly_upload_003"
    k_ro_only = "ak_roonly_upload_004"
    auth_cfg = {
        "api_keys": {
            k_alice: {"subject": "alice", "scopes": ["query:execute", "query:mutate", "transaction:manage"]},
            k_bob: {"subject": "bob", "scopes": ["query:execute", "query:mutate", "transaction:manage"]},
            k_tx_only: {"subject": "txonly", "scopes": ["query:execute", "transaction:manage"]},
            k_ro_only: {"subject": "roonly", "scopes": ["query:execute"]},
        },
        "users": {
            "alice": {**alice_pw, "scopes": ["query:execute", "query:mutate", "transaction:manage"]},
        },
        "access": [
            {"subject": "alice", "tables": ["iceberg.a.t", "iceberg.a.v"], "rights": ["select", "insert", "change"]},
            {"subject": "alice", "tables": ["iceberg.b.t"], "rights": ["select"]},
            {"subject": "bob", "tables": ["iceberg.b.t"], "rights": ["select", "insert"]},
        ],
    }
    cfg_path = os.path.join(root.name, "auth.json")
    with open(cfg_path, "w") as f:
        json.dump(auth_cfg, f)

    p_auth = ipc_bytes(pa.table({"id": pa.array([10, 11], type=pa.int64()), "owner": pa.array(["alice", "alice"], type=pa.string())}))
    caller_cap = int(len(p_auth) * 1.5)
    with Server(auth_lake, auth_tmp, "--auth-config", cfg_path, "--transactions", "4",
                "--max-upload-bytes", str(caller_cap), "--max-uploads-total", str(caller_cap * 4),
                pg=True, flight=True) as asrv:
        # Scope checks before 100 Continue.
        tx_a1 = begin_tx(asrv.port, k_alice)
        tx_txo = begin_tx(asrv.port, k_tx_only)
        st_txo, err_txo = req_expect_refused(asrv.port, "POST", "/v1/upload/u/0", len(p_auth),
                                             {"Authorization": f"Bearer {k_tx_only}", "Iceblood-Transaction": tx_txo})
        check("upload without query:mutate refused 403 42501 before 100 Continue",
              st_txo == 403 and err_txo.get("sqlstate") == "42501", (st_txo, err_txo))
        st_ro, err_ro = req_expect_refused(asrv.port, "POST", "/v1/upload/u/0", len(p_auth),
                                           {"Authorization": f"Bearer {k_ro_only}", "Iceblood-Transaction": tx_a1})
        check("upload with read-only scope refused 403 42501 before 100 Continue",
              st_ro == 403 and err_ro.get("sqlstate") == "42501", (st_ro, err_ro))

        # Foreign transaction looks identical to unknown transaction (404 25P01).
        st_for, err_for = req_expect_refused(asrv.port, "POST", "/v1/upload/u/0", len(p_auth),
                                             {"Authorization": f"Bearer {k_bob}", "Iceblood-Transaction": tx_a1})
        st_unk, err_unk = req_expect_refused(asrv.port, "POST", "/v1/upload/u/0", len(p_auth),
                                             {"Authorization": f"Bearer {k_bob}", "Iceblood-Transaction": "a" * 32})
        check("foreign tx upload looks identical to unknown tx (404 25P01)",
              st_for == 404 and err_for == err_unk and err_for.get("sqlstate") == "25P01", (st_for, err_for, err_unk))

        # Per-caller --max-upload-bytes spans TWO open transactions of alice, while bob still has own budget!
        assert put_part(asrv.port, tx_a1, "secret_up", 0, p_auth, k_alice)[0] == 200
        tx_a2 = begin_tx(asrv.port, k_alice)
        st_a2, err_a2 = req_expect_refused(asrv.port, "POST", "/v1/upload/u2/0", len(p_auth),
                                           {"Authorization": f"Bearer {k_alice}", "Iceblood-Transaction": tx_a2})
        check("per-caller --max-upload-bytes spans 2 open transactions of same caller",
              st_a2 == 413 and err_a2.get("sqlstate") == "54000", (st_a2, err_a2))
        tx_bob = begin_tx(asrv.port, k_bob)
        check("other caller bob has separate per-caller budget",
              put_part(asrv.port, tx_bob, "bob_up", 0, p_auth, k_bob)[0] == 200)
        end_tx(asrv.port, tx_a2, commit=False, token=k_alice)
        end_tx(asrv.port, tx_bob, commit=False, token=k_bob)

        # Access rules: alice can INSERT/MERGE into a.t, joins secure view a.v (sees only alice's rows), cannot write b.t.
        sv_rows = sql(asrv.port, "SELECT v.id, v.owner FROM a.v v LEFT JOIN iceblood_upload('secret_up') u ON v.id = u.id", tx_a1, k_alice)
        check("secure view row filter applies alongside iceblood_upload",
              sv_rows.to_pydict() == {"id": [1], "owner": ["alice"]}, sv_rows.to_pydict())
        sql(asrv.port, "INSERT INTO a.t SELECT * FROM iceblood_upload('secret_up')", tx_a1, k_alice)
        sql(asrv.port, "MERGE INTO a.t t USING iceblood_upload('secret_up') u ON t.id = u.id WHEN MATCHED AND u.id = 10 THEN UPDATE SET owner = 'alice_m'", tx_a1, k_alice)
        end_tx(asrv.port, tx_a1, commit=True, token=k_alice)
        check("alice INSERT + MERGE into a.t committed",
              sql(asrv.port, "SELECT count(*) FROM a.t WHERE owner LIKE 'alice%'", token=k_alice).column(0).to_pylist() == [3])

        tx_b_deny = begin_tx(asrv.port, k_alice)
        put_part(asrv.port, tx_b_deny, "u", 0, p_auth, k_alice)
        st_deny, err_deny = sql(asrv.port, "INSERT INTO b.t SELECT * FROM iceblood_upload('u')", tx_b_deny, k_alice, want=None)
        check("alice refused writing b.t from upload (403)", st_deny == 403, (st_deny, err_deny))
        end_tx(asrv.port, tx_b_deny, commit=False, token=k_alice)

        # iceblood_upload error parity across HTTP no-tx, MCP, Flight SQL, and PG wire (never reveals existing name).
        tx_live = begin_tx(asrv.port, k_alice)
        put_part(asrv.port, tx_live, "secret_up", 0, p_auth, k_alice)
        _, err_http_known = sql(asrv.port, "SELECT * FROM iceblood_upload('secret_up')", token=k_bob, want=None)
        _, err_http_other = sql(asrv.port, "SELECT * FROM iceblood_upload('no_such_x')", token=k_bob, want=None)
        check("HTTP no-tx gives identical error for live vs unknown upload name",
              err_http_known.get("message", "").replace("secret_up", "X") == err_http_other.get("message", "").replace("no_such_x", "X"),
              (err_http_known, err_http_other))

        # MCP
        def mcp_err(uname):
            payload = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                       "params": {"name": "query", "arguments": {"sql": f"SELECT * FROM iceblood_upload('{uname}')"}}}
            _, _, d = req(asrv.port, "POST", "/mcp", json.dumps(payload).encode(),
                          {"Authorization": f"Bearer {k_bob}", "Content-Type": "application/json", "Accept": "application/json"})
            return d.decode()
        m1, m2 = mcp_err("secret_up"), mcp_err("no_such_x")
        check("MCP refuses iceblood_upload without revealing names",
              "no upload" in m1 and m1.replace("secret_up", "X") == m2.replace("no_such_x", "X"), (m1, m2))

        # Flight SQL
        def fl_err(uname):
            fc = fl.FlightClient(f"grpc://127.0.0.1:{asrv.flight_port}", generic_options=[("grpc.use_local_subchannel_pool", 1)])
            opts = fl.FlightCallOptions(headers=[(b"authorization", f"Bearer {k_bob}".encode())])
            try:
                fc.get_flight_info(fl.FlightDescriptor.for_command(f"SELECT * FROM iceblood_upload('{uname}')".encode()), opts)
                return ""
            except Exception as e:
                return str(e)
            finally:
                fc.close()
        f1, f2 = fl_err("secret_up"), fl_err("no_such_x")
        check("Flight SQL refuses iceblood_upload without revealing names",
              "no upload" in f1 and f1.replace("secret_up", "X") == f2.replace("no_such_x", "X"), (f1, f2))

        # PG wire
        import hashlib, hmac, base64
        def pg_err(uname):
            sock = socket.create_connection(("127.0.0.1", asrv.pg_port), timeout=10)
            buf = bytearray()
            def rx(n):
                while len(buf) < n:
                    c = sock.recv(65536)
                    if not c: raise EOFError()
                    buf.extend(c)
                o = bytes(buf[:n]); del buf[:n]; return o
            def rmsg():
                h = rx(5); return chr(h[0]), rx(struct.unpack("!I", h[1:5])[0] - 4)
            def send(t, p=b""):
                sock.sendall(t.encode() + struct.pack("!I", len(p) + 4) + p)
            params = b"user\x00alice\x00database\x00iceberg\x00\x00"
            sock.sendall(struct.pack("!II", len(params) + 8, 196608) + params)
            while True:
                t, p = rmsg()
                if t == "R":
                    at = struct.unpack("!I", p[:4])[0]
                    if at == 10:
                        nonce = base64.b64encode(os.urandom(18)).decode()
                        cf_b = f"n=,r={nonce}"
                        cf = ("n,," + cf_b).encode()
                        send("p", b"SCRAM-SHA-256\x00" + struct.pack("!I", len(cf)) + cf)
                        _, p2 = rmsg()
                        sf = p2[4:].decode()
                        kv = dict(x.split("=", 1) for x in sf.split(","))
                        salted = hashlib.pbkdf2_hmac("sha256", b"alice-pass-123", base64.b64decode(kv["s"]), int(kv["i"]))
                        ck = hmac.new(salted, b"Client Key", hashlib.sha256).digest()
                        sk = hashlib.sha256(ck).digest()
                        cfnp = f"c=biws,r={kv['r']}"
                        sig = hmac.new(sk, f"{cf_b},{sf},{cfnp}".encode(), hashlib.sha256).digest()
                        proof = bytes(a ^ b for a, b in zip(ck, sig))
                        send("p", f"{cfnp},p={base64.b64encode(proof).decode()}".encode())
                elif t == "Z":
                    break
            send("Q", f"SELECT * FROM iceblood_upload('{uname}')\x00".encode())
            msg = ""
            while True:
                t, p = rmsg()
                if t == "E":
                    i = 0
                    while i < len(p) and p[i] != 0:
                        code = chr(p[i]); end = p.index(0, i + 1)
                        if code == "M": msg = p[i + 1:end].decode(errors="replace")
                        i = end + 1
                elif t == "Z":
                    break
            sock.close()
            return msg
        p1, p2 = pg_err("secret_up"), pg_err("no_such_x")
        check("PG wire refuses iceblood_upload without revealing names",
              "no upload" in p1 and p1.replace("secret_up", "X") == p2.replace("no_such_x", "X"), (p1, p2))
        end_tx(asrv.port, tx_live, commit=False, token=k_alice)
        end_tx(asrv.port, tx_txo, commit=False, token=k_tx_only)

    # 6. Memory-bounded streaming: --memory 200 with ~600 MB decoded upload (small Zstd on wire).
    mem_lake = os.path.join(root.name, "mem_lake")
    mem_tmp = os.path.join(root.name, "mem_tmp")
    os.makedirs(mem_lake)
    os.makedirs(mem_tmp)
    with Server(mem_lake, mem_tmp, "--memory", "200", "--workers", "2", "--transactions", "2") as msrv:
        sql(msrv.port, "CREATE TABLE big_stream (id BIGINT, pad VARCHAR)")
        # 1 part = 65536 rows * ~160 B string ~= 10.5 MB decoded, compresses to ~15 KB with Zstd!
        # 60 parts ~= 630 MB decoded (> 3x --memory 200), ~900 KB wire total.
        pad_str = "abcdefghij" * 16  # 160 bytes
        part_600 = ipc_bytes(pa.table({
            "id": pa.array(list(range(65536)), type=pa.int64()),
            "pad": pa.array([pad_str] * 65536, type=pa.string()),
        }), compression="zstd")
        txm = begin_tx(msrv.port)
        for i in range(60):
            st_m, _, b_m = put_part(msrv.port, txm, "huge600", i, part_600)
            assert st_m == 200, (i, st_m, b_m)
        sql(msrv.port, "INSERT INTO big_stream SELECT * FROM iceblood_upload('huge600')", txm)
        st_cm, _, _ = end_tx(msrv.port, txm, commit=True)
        cnt_m = sql(msrv.port, "SELECT count(*) FROM big_stream").column(0).to_pylist()[0]
        check("--memory 200 streams >600 MB decoded upload into table cleanly",
              st_cm == 200 and cnt_m == 60 * 65536, (st_cm, cnt_m, len(part_600)))

    if failed:
        print(f"FAILED: {failed} check(s) failed")
        sys.exit(1)
    print("all upload checks passed")


if __name__ == "__main__":
    run()
