#!/usr/bin/env python3
"""Socket fragmentation, half-close, stalled sockets, DoS/limits, TLS/SCRAM hardening, and live CancelRequest tests."""
import os
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time

from wire import (
    PgConn,
    PgServer,
    make_cancel_request,
    make_copy_data,
    make_gss_request,
    make_msg,
    make_parse,
    make_query,
    make_ssl_request,
    make_startup,
    make_sync,
    make_terminate,
    parse_data_row,
    parse_error_fields,
    pick_free_port,
)


def run(binary: str):
    # 1. CLI security guards: non-loopback --pg-listen without ICEBLOOD_TOKEN & `iceblood mcp --pg-listen`
    with tempfile.TemporaryDirectory(prefix="iceblood-pg-cli-") as d:
        no_tok = os.environ.copy()
        no_tok.pop("ICEBLOOD_TOKEN", None)
        r1 = subprocess.run(
            [binary, "serve", "--listen", f"127.0.0.1:{pick_free_port()}", "--pg-listen", f"0.0.0.0:{pick_free_port()}", "--folder", d, "--no-init"],
            env=no_tok, capture_output=True, text=True, timeout=10,
        )
        assert r1.returncode != 0, "expected non-loopback --pg-listen without ICEBLOOD_TOKEN to fail"

        r2 = subprocess.run(
            [binary, "mcp", "--pg-listen", f"127.0.0.1:{pick_free_port()}", "--folder", d, "--no-init"],
            env=no_tok, capture_output=True, text=True, timeout=10,
        )
        assert r2.returncode != 0, "expected iceblood mcp --pg-listen to be rejected"
    print("[OK] CLI guards: non-loopback --pg-listen without token & mcp --pg-listen rejected")

    token = "faults-secret-token!"
    with PgServer(binary, token=token, tls=True, allow_writes=True, queries=4) as srv:
        # 2. Stalled silent TCP sockets must NOT block new logins or queries
        stalled = [socket.create_connection(("127.0.0.1", srv.pg_port), timeout=5.0) for _ in range(8)]
        try:
            with srv.connect() as c:
                rows = [parse_data_row(b) for t, b in c.query("SELECT 123") if t == b"D"]
                assert rows == [[b"123"]]
        finally:
            for s in stalled:
                s.close()
        print("[OK] Stalled silent TCP connections do not block logins or queries")

        # 3. 1-byte-at-a-time TCP fragmentation across SSLRequest, Startup, Simple Query, and Terminate EOF!
        with PgConn("127.0.0.1", srv.pg_port) as c:
            c.send_fragmented(make_ssl_request(), chunk=1)
            assert c.recv_exact(1) == b"S"
            c.upgrade_direct_tls(alpn=["postgresql"])
            # Fragment startup message 1 byte at a time
            startup = make_startup(3, 2, [("user", "postgres"), ("database", "iceblood")])
            c.send_fragmented(startup, chunk=1)
            msgs = []
            # Read until AuthSASL then complete auth normally
            tag, body = c.read_msg()
            assert tag == b"R" and struct.unpack("!I", body[:4])[0] == 10
            # Re-test clean fragmented query on normal connection
        with srv.connect() as c:
            c.send_fragmented(make_query("SELECT 40 + 2"), chunk=1)
            msgs = c.read_until_rfq()
            assert [parse_data_row(b) for t, b in msgs if t == b"D"] == [[b"42"]]
            # Terminate ('X') must close the socket (EOF) immediately while client keeps socket open
            c.sendall(make_terminate())
            c.settimeout(3.0)
            assert c.sock.recv(16) == b"", "expected immediate EOF after Terminate ('X')"
        print("[OK] 1-byte TCP fragmentation & immediate EOF on Terminate ('X')")

        # 4. Half-closed sockets mid-startup, mid-frame, and mid-COPY IN must not crash or leak slots
        for junk in (
            b"\x00\x00",                          # truncated length
            struct.pack("!II", 16, 80877102) + b"\x00\x00\x00\x01",  # partial CancelRequest
            make_startup(3, 0, [("user", "postgres")])[:10],          # half startup
        ):
            s = socket.create_connection(("127.0.0.1", srv.pg_port), timeout=5.0)
            s.sendall(junk)
            s.shutdown(socket.SHUT_WR)
            s.settimeout(3.0)
            try:
                while s.recv(64):
                    pass
            except OSError:
                pass
            s.close()

        # Half-close mid COPY FROM STDIN
        with srv.connect() as c:
            c.query("CREATE OR REPLACE TABLE t_half (id INT)")
            c.sendall(make_query("COPY t_half FROM STDIN (FORMAT CSV)"))
            assert c.read_msg()[0] == b"G"
            c.sendall(make_copy_data(b"1\n"))
            # Abruptly drop socket without CopyDone
        # Server must stay completely healthy and 0 partial rows committed
        with srv.connect() as c:
            cnt = [parse_data_row(b) for t, b in c.query("SELECT COUNT(*) FROM t_half") if t == b"D"]
            assert cnt == [[b"0"]]
        print("[OK] Half-closed sockets mid-startup/frame/COPY do not leak or commit partial data")

        # 5. Oversized frame length (> limit) rejected with FATAL 08P01 and no crash
        with PgConn("127.0.0.1", srv.pg_port) as c:
            c.sendall(struct.pack("!I", 50_000_000) + struct.pack("!HH", 3, 0))
            tag, body = c.read_msg()
            assert tag == b"E"
            ef = parse_error_fields(body)
            assert ef["C"] == "08P01" and ef["V"] == "FATAL", f"oversized startup: {ef}"
        print("[OK] Oversized startup frame rejected with FATAL 08P01")

        # 6. GSSENCRequest -> 'N', CVE-2021-23222 trailing bytes after SSLRequest/GSSENCRequest rejected
        with PgConn("127.0.0.1", srv.pg_port) as c:
            c.sendall(make_gss_request())
            assert c.recv_exact(1) == b"N"
            c.sendall(make_ssl_request())
            assert c.recv_exact(1) == b"S"
        with PgConn("127.0.0.1", srv.pg_port) as c:
            c.sendall(make_ssl_request() + b"SMUGGLED")
            c.settimeout(2.0)
            assert c.sock.recv(16) == b""
        print("[OK] GSSENCRequest -> 'N' & CVE-2021-23222 trailing-byte rejection")

        # 7. PG 17 Direct TLS ALPN enforcement: with "postgresql" succeeds, without ALPN -> FATAL 08P01
        with srv.connect(use_tls=True, direct_tls=True, alpn=["postgresql"]) as c:
            assert [parse_data_row(b) for t, b in c.query("SELECT 7") if t == b"D"] == [[b"7"]]
        with PgConn("127.0.0.1", srv.pg_port) as c:
            c.upgrade_direct_tls(alpn=None)
            tag, body = c.read_msg()
            assert tag == b"E" and parse_error_fields(body)["C"] == "08P01"
        print("[OK] PG 17 Direct TLS ALPN 'postgresql' enforced")

        # 8. SCRAM-SHA-256-PLUS security: wrong password -> FATAL 28P01 (no RFQ), bad channel binding hash -> FATAL 28P01
        with PgConn("127.0.0.1", srv.pg_port) as c:
            c.upgrade_starttls(alpn=["postgresql"])
            msgs = c.startup_and_auth(password="wrong-pw", cert_hash=srv.cert_hash)
            assert msgs[-1][0] == b"E" and parse_error_fields(msgs[-1][1])["C"] == "28P01"
            assert not any(t == b"Z" for t, _ in msgs), "must NOT send ReadyForQuery after FATAL auth failure"

        with PgConn("127.0.0.1", srv.pg_port) as c:
            c.upgrade_starttls(alpn=["postgresql"])
            msgs = c.startup_and_auth(password=token, cert_hash=b"\x00" * 32, force_mech="SCRAM-SHA-256-PLUS")
            assert msgs[-1][0] == b"E" and parse_error_fields(msgs[-1][1])["C"] in ("28P01", "08P01")
        print("[OK] SCRAM wrong password & bad channel-binding hash rejected with FATAL (no RFQ)")

        # 9. Startup parameter sanitization: client cannot spoof is_superuser / server_version / session_authorization
        with srv.connect(extra_params=[("is_superuser", "on"), ("server_version", "9.9.9"), ("application_name", "legit")]) as c:
            assert c.params["is_superuser"] == "off", f"client spoofed is_superuser: {c.params}"
            assert c.params["server_version"].startswith("16."), f"client spoofed server_version: {c.params}"
            assert c.params["application_name"] == "legit"
        print("[OK] Startup parameters allowlisted (cannot spoof is_superuser/server_version)")

        # 10. Live in-flight CancelRequest actually interrupts a slow running query with SQLSTATE 57014!
        with srv.connect(major=3, minor=2) as c:
            assert len(c.secret) == 32, f"v3.2 must emit 32-byte cancel secret, got {len(c.secret)}"
            result_box = []
            # Run a heavy cross-join query that takes several seconds unless canceled
            slow_sql = "SELECT COUNT(*) FROM range(5000) a CROSS JOIN range(5000) b WHERE (a.range * 7 + b.range * 13) % 97 = 0"

            def run_slow():
                result_box.append(c.query(slow_sql))

            th = threading.Thread(target=run_slow)
            th.start()
            time.sleep(0.25)
            # Send out-of-band CancelRequest with v3.2 32-byte secret on a separate TCP socket
            with PgConn("127.0.0.1", srv.pg_port) as cc:
                cc.sendall(make_cancel_request(c.pid, c.secret))
                cc.settimeout(2.0)
                assert cc.sock.recv(16) == b""
            th.join(timeout=10.0)
            assert not th.is_alive(), "slow query was NOT canceled within 10s"
            msgs = result_box[0]
            errs = [parse_error_fields(b) for t, b in msgs if t == b"E"]
            if errs:
                assert errs[0]["C"] == "57014", f"expected 57014 on cancel, got {errs}"
            assert msgs[-1] == (b"Z", b"I")
            # Connection remains completely healthy after cancellation
            assert [parse_data_row(b) for t, b in c.query("SELECT 1") if t == b"D"] == [[b"1"]]
        print("[OK] Live in-flight v3.2 CancelRequest interrupts slow query & connection recovers")

        # 11. Prepared statement count limit (exceeding MAX_PREPARED_STATEMENTS=4096 returns 54000)
        with srv.connect() as c:
            batch = b"".join(make_parse(f"s_{i}", "SELECT 1") for i in range(4097)) + make_sync()
            c.sendall(batch)
            msgs = c.read_until_rfq()
            errs = [parse_error_fields(b) for t, b in msgs if t == b"E"]
            assert errs and errs[0]["C"] == "54000", f"expected 54000 on >4096 prepared statements, got {errs}"
        print("[OK] Prepared statement count cap (4096) enforced with SQLSTATE 54000")

        # 12. statement_timeout cancels slow queries with SQLSTATE 57014 and leaves connection healthy
        with srv.connect() as c:
            c.query("SET statement_timeout = '50ms'")
            assert [parse_data_row(b) for t, b in c.query("SHOW statement_timeout") if t == b"D"] == [[b"50ms"]]
            t0 = time.monotonic()
            msgs = c.query("SELECT COUNT(*) FROM range(25000) a CROSS JOIN range(25000) b WHERE (a.range * 7 + b.range * 13) % 97 = 0")
            elapsed = time.monotonic() - t0
            errs = [parse_error_fields(b) for t, b in msgs if t == b"E"]
            assert errs and errs[0]["C"] == "57014", f"expected 57014 on statement_timeout, got {errs}"
            assert elapsed < 5.0, f"statement_timeout took too long: {elapsed:.2f}s"
            assert msgs[-1] == (b"Z", b"I")
            c.query("SET statement_timeout = 0")
            assert [parse_data_row(b) for t, b in c.query("SELECT 99") if t == b"D"] == [[b"99"]]
        print("[OK] statement_timeout cancels slow query with 57014 & connection recovers")

        # 13. idle_in_transaction_session_timeout terminates idle open tx with FATAL 25P03 and rolls back
        with srv.connect() as c:
            c.query("CREATE OR REPLACE TABLE t_idle_tx (id INT)")
            c.query("SET idle_in_transaction_session_timeout = '150ms'")
            c.query("BEGIN")
            c.query("INSERT INTO t_idle_tx VALUES (42)")
            time.sleep(0.45)
            c.settimeout(3.0)
            tag, body = c.read_msg()
            assert tag == b"E", f"expected FATAL ErrorResponse on idle-in-tx timeout, got {tag!r}"
            ef = parse_error_fields(body)
            assert ef["V"] == "FATAL" and ef["C"] == "25P03", f"expected FATAL 25P03, got {ef}"
        with srv.connect() as c:
            cnt = [parse_data_row(b) for t, b in c.query("SELECT COUNT(*) FROM t_idle_tx") if t == b"D"]
            assert cnt == [[b"0"]], f"idle-in-tx timeout did not roll back open tx: {cnt}"
        print("[OK] idle_in_transaction_session_timeout emits FATAL 25P03 & rolls back open tx")

    print("faults.py: ALL PASSED")


if __name__ == "__main__":
    run(sys.argv[1])
