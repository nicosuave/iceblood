#!/usr/bin/env python3
"""COPY TO STDOUT (text/CSV/binary) and COPY FROM STDIN (text/CSV/chunking/tx/Extended/security) contract tests."""
import struct
import sys

from wire import (
    PgServer,
    make_bind,
    make_copy_data,
    make_copy_done,
    make_copy_fail,
    make_execute,
    make_parse,
    make_query,
    make_sync,
    parse_command_tag,
    parse_copy_response,
    parse_data_row,
    parse_error_fields,
)

PGCOPY_SIG = b"PGCOPY\n\xff\r\n\x00"


def run(binary: str):
    with PgServer(binary, token="copy-test-token", tls=True, allow_writes=True, queries=4) as srv:
        with srv.connect() as c:
            c.query("CREATE OR REPLACE TABLE t_copy (id INT, label VARCHAR, note VARCHAR)")
            c.query(
                """
                INSERT INTO t_copy VALUES
                    (1, 'alpha', 'plain'),
                    (2, 'beta,comma', 'has "quote"'),
                    (3, 'gamma', NULL)
                """
            )

            # 1. COPY TO STDOUT FORMAT TEXT (default tab-delimited, \N NULL)
            msgs = c.query("COPY (SELECT id, label, note FROM t_copy ORDER BY id) TO STDOUT")
            assert msgs[0][0] == b"H", f"expected CopyOutResponse ('H'), got {msgs[0]}"
            overall, col_fmts = parse_copy_response(msgs[0][1])
            assert overall == 0 and col_fmts == [0, 0, 0]
            text_out = b"".join(b for t, b in msgs if t == b"d").decode("utf-8")
            assert any(t == b"c" for t, _ in msgs), "missing CopyDone ('c')"
            # As in PostgreSQL, which psycopg's Copy.rows() relies on
            assert sum(t == b"d" for t, _ in msgs) == 3, "a CopyData message for each row"
            assert any(t == b"C" and parse_command_tag(b) == "COPY 3" for t, b in msgs)
            assert text_out == "1\talpha\tplain\n2\tbeta,comma\thas \"quote\"\n3\tgamma\t\\N\n", f"unexpected text COPY OUT: {text_out!r}"
            print("[OK] COPY TO STDOUT default TEXT format (tabs + \\N NULL)")

            # 2. COPY TO STDOUT FORMAT CSV with HEADER, custom NULL, and quoting
            msgs = c.query("COPY (SELECT id, label, note FROM t_copy ORDER BY id) TO STDOUT (FORMAT CSV, HEADER, NULL '<NULL>')")
            csv_out = b"".join(b for t, b in msgs if t == b"d").decode("utf-8")
            assert sum(t == b"d" for t, _ in msgs) == 4, "a CopyData message for the header and each row"
            expected_csv = (
                "id,label,note\n"
                "1,alpha,plain\n"
                "2,\"beta,comma\",\"has \"\"quote\"\"\"\n"
                "3,gamma,<NULL>\n"
            )
            assert csv_out == expected_csv, f"unexpected CSV COPY OUT:\nGOT: {csv_out!r}\nEXP: {expected_csv!r}"
            print("[OK] COPY TO STDOUT CSV with HEADER, custom NULL, embedded comma & quote escaping")

            # 3. COPY TO STDOUT FORMAT BINARY (exact PGCOPY header + big-endian fields + -1i16 trailer)
            msgs = c.query("COPY (SELECT id, label, note FROM t_copy ORDER BY id) TO STDOUT (FORMAT BINARY)")
            overall, col_fmts = parse_copy_response(msgs[0][1])
            assert overall == 1 and col_fmts == [1, 1, 1], f"binary CopyOutResponse: {overall} {col_fmts}"
            assert sum(t == b"d" for t, _ in msgs) == 4, "the header with the first row, and the trailer alone"
            raw_bin = b"".join(b for t, b in msgs if t == b"d")
            assert raw_bin[:11] == PGCOPY_SIG, f"bad PGCOPY signature: {raw_bin[:11]!r}"
            flags, ext_len = struct.unpack("!ii", raw_bin[11:19])
            assert flags == 0 and ext_len == 0
            at = 19
            parsed_rows = []
            while True:
                nf = struct.unpack("!h", raw_bin[at : at + 2])[0]
                at += 2
                if nf == -1:
                    break
                assert nf == 3
                row = []
                for _ in range(nf):
                    fl = struct.unpack("!i", raw_bin[at : at + 4])[0]
                    at += 4
                    if fl == -1:
                        row.append(None)
                    else:
                        row.append(raw_bin[at : at + fl])
                        at += fl
                parsed_rows.append(row)
            assert at == len(raw_bin), f"trailing bytes after PGCOPY trailer: {at} != {len(raw_bin)}"
            assert len(parsed_rows) == 3
            assert struct.unpack("!i", parsed_rows[0][0])[0] == 1 and parsed_rows[0][1] == b"alpha"
            assert struct.unpack("!i", parsed_rows[2][0])[0] == 3 and parsed_rows[2][2] is None
            print("[OK] COPY TO STDOUT FORMAT BINARY (PGCOPY header + rows + -1 trailer)")

            # 4. COPY FROM STDIN TEXT split across tiny mid-row & mid-UTF8 CopyData chunks!
            c.sendall(make_query("COPY t_copy FROM STDIN"))
            tag, body = c.read_msg()
            assert tag == b"G", f"expected CopyInResponse ('G'), got {tag!r}"
            payload = "4\tdelta\tcafé\n5\tepsilon\t\\N\n".encode("utf-8")
            # Split into 3-byte chunks (cuts right across UTF-8 multibyte chars and row newlines!)
            for i in range(0, len(payload), 3):
                c.sendall(make_copy_data(payload[i : i + 3]))
            c.sendall(make_copy_done())
            msgs = c.read_until_rfq()
            assert [t for t, _ in msgs] == [b"C", b"Z"], f"COPY IN TEXT result: {msgs}"
            assert parse_command_tag(msgs[0][1]) == "COPY 2"
            assert msgs[-1] == (b"Z", b"I")

            rows = [parse_data_row(b) for t, b in c.query("SELECT id, label, note FROM t_copy WHERE id >= 4 ORDER BY id") if t == b"D"]
            assert rows == [[b"4", b"delta", "café".encode("utf-8")], [b"5", b"epsilon", None]], f"unexpected COPY IN rows: {rows}"
            print("[OK] COPY FROM STDIN TEXT split mid-row & mid-UTF8 + \\N NULL")

            # 5. COPY FROM STDIN CSV with HEADER, explicit column subset, quotes, and CopyFail abort
            c.sendall(make_query("COPY t_copy (id, label) FROM STDIN (FORMAT CSV, HEADER)"))
            tag, _ = c.read_msg()
            assert tag == b"G"
            c.sendall(make_copy_data(b"id,label\n6,\"quoted,val\"\n") + make_copy_fail("abort test"))
            msgs = c.read_until_rfq()
            assert [t for t, _ in msgs] == [b"E", b"Z"], f"CopyFail must emit single E + single Z: {msgs}"
            assert parse_error_fields(msgs[0][1])["C"] == "57014"
            assert msgs[-1] == (b"Z", b"I")
            # Verify 0 rows inserted by aborted CopyFail
            cnt6 = [parse_data_row(b) for t, b in c.query("SELECT COUNT(*) FROM t_copy WHERE id = 6") if t == b"D"]
            assert cnt6 == [[b"0"]]

            # Now succeed with same COPY CSV HEADER + explicit column list
            c.sendall(make_query("COPY t_copy (id, label) FROM STDIN (FORMAT CSV, HEADER)"))
            tag, _ = c.read_msg()
            assert tag == b"G"
            c.sendall(make_copy_data(b"id,label\n6,\"quoted,val\"\n7,\"say \"\"hi\"\"\"\n") + make_copy_done())
            msgs = c.read_until_rfq()
            assert [t for t, _ in msgs] == [b"C", b"Z"] and parse_command_tag(msgs[0][1]) == "COPY 2"
            rows67 = [parse_data_row(b) for t, b in c.query("SELECT id, label, note FROM t_copy WHERE id IN (6, 7) ORDER BY id") if t == b"D"]
            assert rows67 == [[b"6", b"quoted,val", None], [b"7", b'say "hi"', None]], f"COPY CSV column subset: {rows67}"
            print("[OK] COPY FROM STDIN CSV HEADER + column subset + quoting + CopyFail rollback")

            # 6. COPY FROM STDIN inside explicit transaction (ReadyForQuery('T') + ROLLBACK reverts rows!)
            c.query("BEGIN")
            c.sendall(make_query("COPY t_copy FROM STDIN (FORMAT CSV)"))
            tag, _ = c.read_msg()
            assert tag == b"G"
            c.sendall(make_copy_data(b"99,ghost,temp\n") + make_copy_done())
            msgs = c.read_until_rfq()
            assert [t for t, _ in msgs] == [b"C", b"Z"] and msgs[-1] == (b"Z", b"T"), f"COPY IN inside BEGIN must keep RFQ='T': {msgs}"
            c.query("ROLLBACK")
            cnt99 = [parse_data_row(b) for t, b in c.query("SELECT COUNT(*) FROM t_copy WHERE id = 99") if t == b"D"]
            assert cnt99 == [[b"0"]], f"COPY IN row inside BEGIN was not rolled back: {cnt99}"
            print("[OK] COPY FROM STDIN inside BEGIN preserves ReadyForQuery('T') and rolls back on ROLLBACK")

            # 7. COPY TO STDOUT via Extended Query protocol
            c.sendall(
                make_parse("c_out", "COPY (SELECT id FROM t_copy WHERE id <= 2 ORDER BY id) TO STDOUT (FORMAT CSV)")
                + make_bind("c_p", "c_out")
                + make_execute("c_p", 0)
                + make_sync()
            )
            msgs = c.read_until_rfq()
            assert msgs[0][0] == b"1" and msgs[1][0] == b"2" and msgs[2][0] == b"H"
            out_ext = b"".join(b for t, b in msgs if t == b"d").decode()
            assert out_ext == "1\n2\n", f"Extended COPY TO STDOUT: {out_ext!r}"
            print("[OK] COPY TO STDOUT over Extended Query protocol")

            # 8. Forbidden server-file and PROGRAM COPY must be rejected with 42501
            for forbidden_sql in [
                "COPY t_copy TO '/tmp/iceblood_escape.csv'",
                "COPY t_copy FROM '/etc/passwd'",
                "COPY t_copy TO PROGRAM 'cat'",
                "COPY t_copy FROM PROGRAM 'echo 1'",
            ]:
                msgs = c.query(forbidden_sql)
                errs = [parse_error_fields(b) for t, b in msgs if t == b"E"]
                assert errs and errs[0]["C"] == "42501", f"expected 42501 for {forbidden_sql!r}, got {errs}"
            print("[OK] Server-file & PROGRAM COPY rejected with SQLSTATE 42501")

            # 9. Multi-batch streaming COPY FROM STDIN (>1200 rows spanning multiple 500-row batches)
            #    + atomicity rollback on CopyFail and mid-stream TCP disconnect after flushing >1 batch!
            c.query("CREATE OR REPLACE TABLE t_bulk (id INT, label VARCHAR)")
            c.sendall(make_query("COPY t_bulk FROM STDIN (FORMAT CSV)"))
            assert c.read_msg()[0] == b"G"
            bulk_rows = "".join(f"{i},row_{i}\n" for i in range(1, 1251)).encode("utf-8")
            for off in range(0, len(bulk_rows), 4096):
                c.sendall(make_copy_data(bulk_rows[off : off + 4096]))
            c.sendall(make_copy_done())
            msgs = c.read_until_rfq()
            assert [t for t, _ in msgs] == [b"C", b"Z"] and parse_command_tag(msgs[0][1]) == "COPY 1250", f"bulk COPY: {msgs}"
            agg = [parse_data_row(b) for t, b in c.query("SELECT COUNT(*), SUM(id) FROM t_bulk") if t == b"D"]
            assert agg == [[b"1250", str(1250 * 1251 // 2).encode()]], f"bulk agg mismatch: {agg}"

            # 9b. CopyFail after >600 rows (already flushed first 500-row batch into implicit tx!) must roll back all 600 rows
            c.query("CREATE OR REPLACE TABLE t_atomic (id INT, label VARCHAR)")
            c.sendall(make_query("COPY t_atomic FROM STDIN (FORMAT CSV)"))
            assert c.read_msg()[0] == b"G"
            batch650 = "".join(f"{i},abort_{i}\n" for i in range(1, 651)).encode("utf-8")
            c.sendall(make_copy_data(batch650) + make_copy_fail("mid-stream abort"))
            msgs = c.read_until_rfq()
            assert [t for t, _ in msgs] == [b"E", b"Z"] and parse_error_fields(msgs[0][1])["C"] == "57014"
            cnt_a = [parse_data_row(b) for t, b in c.query("SELECT COUNT(*) FROM t_atomic") if t == b"D"]
            assert cnt_a == [[b"0"]], f"multi-batch CopyFail leaked committed rows: {cnt_a}"

        # 9c. Abrupt TCP disconnect after >600 rows (flushed batch) must roll back all rows atomically
        with srv.connect() as c_drop:
            c_drop.sendall(make_query("COPY t_atomic FROM STDIN (FORMAT CSV)"))
            assert c_drop.read_msg()[0] == b"G"
            batch650 = "".join(f"{i},drop_{i}\n" for i in range(1, 651)).encode("utf-8")
            c_drop.sendall(make_copy_data(batch650))
            # Drop socket without CopyDone
        with srv.connect() as c:
            cnt_d = [parse_data_row(b) for t, b in c.query("SELECT COUNT(*) FROM t_atomic") if t == b"D"]
            assert cnt_d == [[b"0"]], f"multi-batch TCP drop leaked committed rows: {cnt_d}"
            print("[OK] Multi-batch streaming COPY FROM STDIN (1250 rows) + CopyFail & disconnect rollback atomicity")

            # 10. COPY FROM STDIN (FORMAT BINARY) full multi-type round-trip + truncated-EOF rejection
            c.query(
                """
                CREATE OR REPLACE TABLE t_bin_src (
                    k INT, b BOOLEAN, i2 SMALLINT, i8 BIGINT, f4 REAL, f8 DOUBLE PRECISION,
                    num DECIMAL(18, 4), d DATE, tm TIME, ts TIMESTAMP, u UUID, raw BLOB, txt VARCHAR
                )
                """
            )
            c.query(
                """
                INSERT INTO t_bin_src VALUES
                    (1, true,  -32768, -9223372036854775808, 1.5,  3.1415926535,  123456.7890, DATE '1999-12-31', TIME '13:14:15.123456', TIMESTAMP '1999-12-31 23:59:59.654321', UUID '12345678-9abc-def0-1234-56789abcdef0', from_hex('00ff7f'), 'alpha'),
                    (2, false,  32767,  9223372036854775807, CAST('NaN' AS REAL), CAST('-Infinity' AS DOUBLE PRECISION), -0.0005, DATE '2026-04-19', TIME '00:00:00', TIMESTAMP '2000-01-01 00:00:00', UUID '00000000-0000-0000-0000-000000000000', from_hex('deadbeef'), 'café'),
                    (3, NULL,   NULL,   NULL,                NULL, NULL,         NULL,         NULL,             NULL,               NULL,                                 NULL,                                      NULL,                 NULL)
                """
            )
            c.query("CREATE OR REPLACE TABLE t_bin_dst AS SELECT * FROM t_bin_src LIMIT 0")
            # Export binary PGCOPY stream from t_bin_src
            msgs = c.query("COPY (SELECT * FROM t_bin_src ORDER BY k) TO STDOUT (FORMAT BINARY)")
            raw_pgcopy = b"".join(b for t, b in msgs if t == b"d")
            assert raw_pgcopy[:11] == PGCOPY_SIG and raw_pgcopy[-2:] == b"\xff\xff"

            # Import raw PGCOPY stream split in odd 13-byte chunks into t_bin_dst
            c.sendall(make_query("COPY t_bin_dst FROM STDIN (FORMAT BINARY)"))
            tag, body = c.read_msg()
            assert tag == b"G"
            overall, col_fmts = parse_copy_response(body)
            assert overall == 1 and len(col_fmts) == 13 and all(f == 1 for f in col_fmts)
            for off in range(0, len(raw_pgcopy), 13):
                c.sendall(make_copy_data(raw_pgcopy[off : off + 13]))
            c.sendall(make_copy_done())
            msgs = c.read_until_rfq()
            assert [t for t, _ in msgs] == [b"C", b"Z"] and parse_command_tag(msgs[0][1]) == "COPY 3", f"COPY BINARY IN: {msgs}"

            src_rows = [parse_data_row(b) for t, b in c.query("SELECT * FROM t_bin_src ORDER BY k") if t == b"D"]
            dst_rows = [parse_data_row(b) for t, b in c.query("SELECT * FROM t_bin_dst ORDER BY k") if t == b"D"]
            assert src_rows == dst_rows, f"COPY BINARY round-trip mismatch:\nSRC: {src_rows}\nDST: {dst_rows}"

            # 10b. Truncated binary COPY stream (mid-tuple EOF) must fail with 22P04 and commit 0 rows
            c.query("CREATE OR REPLACE TABLE t_bin_trunc AS SELECT * FROM t_bin_src LIMIT 0")
            c.sendall(make_query("COPY t_bin_trunc FROM STDIN (FORMAT BINARY)"))
            assert c.read_msg()[0] == b"G"
            c.sendall(make_copy_data(raw_pgcopy[:-5]) + make_copy_done())
            msgs = c.read_until_rfq()
            errs = [parse_error_fields(b) for t, b in msgs if t == b"E"]
            assert errs and errs[0]["C"] == "22P04", f"expected 22P04 on truncated binary tuple, got {errs}"
            cnt_tr = [parse_data_row(b) for t, b in c.query("SELECT COUNT(*) FROM t_bin_trunc") if t == b"D"]
            assert cnt_tr == [[b"0"]], f"truncated binary COPY leaked rows: {cnt_tr}"
            print("[OK] COPY FROM STDIN (FORMAT BINARY) 13-type round-trip + mid-tuple 22P04 rollback")

            # 11. What follows a COPY in its simple query, or in its pipeline, runs
            c.query("CREATE OR REPLACE TABLE t_after (i INT)")
            c.sendall(make_query("COPY t_after FROM STDIN; INSERT INTO t_after VALUES (2); COPY t_after FROM STDIN; SELECT COUNT(*) FROM t_after"))
            assert c.read_msg()[0] == b"G"
            c.sendall(make_copy_data(b"1\n") + make_copy_done() + make_copy_data(b"3\n") + make_copy_done())
            msgs = c.read_until_rfq()
            tags = [parse_command_tag(b) for t, b in msgs if t == b"C"]
            assert tags == ["COPY 1", "INSERT 0 1", "COPY 1", "SELECT 1"], f"statements after a COPY: {msgs}"
            assert [parse_data_row(b) for t, b in msgs if t == b"D"] == [[b"3"]], f"rows after a COPY: {msgs}"
            c.sendall(
                make_parse("", "COPY t_after FROM STDIN") + make_bind("", "") + make_execute("", 0) + make_copy_data(b"4\n") + make_copy_done()
                + make_parse("", "INSERT INTO t_after VALUES (5)") + make_bind("", "") + make_execute("", 0) + make_sync()
            )
            msgs = c.read_until_rfq()
            assert [parse_command_tag(b) for t, b in msgs if t == b"C"] == ["COPY 1", "INSERT 0 1"], f"pipeline after a COPY: {msgs}"
            c.sendall(make_query("COPY t_after FROM STDIN; INSERT INTO t_after VALUES (100)"))
            assert c.read_msg()[0] == b"G"
            c.sendall(make_copy_fail("no"))
            msgs = c.read_until_rfq()
            assert [t for t, _ in msgs] == [b"E", b"Z"], f"a COPY that failed ends its query: {msgs}"
            total = [parse_data_row(b) for t, b in c.query("SELECT SUM(i) FROM t_after") if t == b"D"]
            assert total == [[b"15"]], f"rows after COPYs: {total}"
            print("[OK] Statements after a COPY in one simple query or pipeline run")

    print("copy.py: ALL PASSED")


if __name__ == "__main__":
    run(sys.argv[1])
