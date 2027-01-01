#!/usr/bin/env python3
"""Extended Query protocol, Parse/Bind/Describe/Execute/Flush/Sync/Close, and portal lifecycle contract tests."""
import struct
import sys

from wire import (
    OID_INT2,
    OID_INT4,
    OID_INT8,
    OID_TEXT,
    PgServer,
    make_bind,
    make_close,
    make_describe,
    make_execute,
    make_flush,
    make_parse,
    make_query,
    make_sync,
    parse_command_tag,
    parse_data_row,
    parse_error_fields,
    parse_param_description,
    parse_row_description,
)


def tags_of(msgs):
    return [t for t, _ in msgs]


def errors_of(msgs):
    return [parse_error_fields(b) for t, b in msgs if t == b"E"]


def run(binary: str):
    with PgServer(binary, token="ext-test-token", tls=True, allow_writes=True, queries=4) as srv:
        with srv.connect() as c:
            c.query("CREATE OR REPLACE TABLE t_ext (id INT, val VARCHAR)")
            c.query("INSERT INTO t_ext VALUES (1,'a'),(2,'b'),(3,'c'),(4,'d'),(5,'e')")

            # UINT8 is eight bits. An explicit parameter OID takes precedence over cast inference.
            c.sendall(
                make_parse("widths", "SELECT $1::UINT8, $2::UINT8", [0, OID_INT8])
                + make_describe(b"S", "widths")
                + make_sync()
            )
            msgs = c.read_until_rfq()
            assert tags_of(msgs) == [b"1", b"t", b"T", b"Z"], msgs
            assert parse_param_description(msgs[1][1]) == [OID_INT2, OID_INT8]
            assert [f["type_oid"] for f in parse_row_description(msgs[2][1])] == [OID_INT2, OID_INT2]

            # The largest UINT128 has 39 digits, more than a numeric parameter can hold.
            most = str(2**128 - 1).encode()
            c.sendall(
                make_parse("vast", "SELECT $1::UINT128")
                + make_describe(b"S", "vast")
                + make_bind("", "vast", params=[most])
                + make_execute("")
                + make_sync()
            )
            msgs = c.read_until_rfq()
            assert parse_param_description(msgs[1][1]) == [OID_TEXT]
            assert [parse_data_row(b) for t, b in msgs if t == b"D"] == [[most]], msgs

            # 1. Empty / whitespace / comment-only SQL in Extended Query (named & unnamed)
            for idx, empty_sql in enumerate(["", "   \n\t ", "-- only comment", "/* outer /* inner */ done */"]):
                sname = "" if idx == 0 else f"empty_{idx}"
                pname = "" if idx == 0 else f"ep_{idx}"
                c.sendall(
                    make_parse(sname, empty_sql)
                    + make_describe(b"S", sname)
                    + make_bind(pname, sname)
                    + make_describe(b"P", pname)
                    + make_execute(pname, 0)
                    + make_execute(pname, 0)
                    + make_sync()
                )
                msgs = c.read_until_rfq()
                assert tags_of(msgs) == [b"1", b"t", b"n", b"2", b"n", b"I", b"I", b"Z"], f"empty_sql={empty_sql!r}: {tags_of(msgs)}"
                assert parse_param_description(msgs[1][1]) == []
            print("[OK] Extended: empty/comment-only SQL Parse/Describe/Bind/Execute -> EmptyQueryResponse")

            # 2. Multi-statement rejected at Parse with 42601 (never executes)
            c.sendall(make_parse("multi", "INSERT INTO t_ext VALUES (99,'bad'); SELECT 1") + make_sync())
            msgs = c.read_until_rfq()
            errs = errors_of(msgs)
            assert len(errs) == 1 and errs[0]["C"] == "42601", f"expected 42601 for multi-stmt Parse, got {errs}"
            # Verify nothing executed
            cnt = [parse_data_row(b) for t, b in c.query("SELECT COUNT(*) FROM t_ext") if t == b"D"]
            assert cnt == [[b"5"]], f"multi-stmt Parse mutated table: {cnt}"
            print("[OK] Extended: multi-statement rejected at Parse with 42601, zero side effects")

            # 3. Invalid placeholders ($0 -> 42P02, $65536 -> 42P18) & non-placeholders inside strings/comments/idents
            c.sendall(make_parse("p0", "SELECT $0::int") + make_sync())
            errs = errors_of(c.read_until_rfq())
            assert errs and errs[0]["C"] == "42P02", f"expected 42P02 for $0, got {errs}"

            c.sendall(make_parse("pbig", "SELECT $65536::int") + make_sync())
            errs = errors_of(c.read_until_rfq())
            assert errs and errs[0]["C"] in ("42P18", "42P02"), f"expected 42P18/42P02 for $65536, got {errs}"

            # Semicolons and $n inside string literals, dollar-quotes, comments, and quoted idents are NOT splitters/params
            c.sendall(
                make_parse("lit_semi", "SELECT '; $1 $0' AS \"col$999\", $$a;b;$2$$ /* ; $3 */")
                + make_describe(b"S", "lit_semi")
                + make_bind("", "lit_semi")
                + make_execute("", 0)
                + make_sync()
            )
            msgs = c.read_until_rfq()
            assert tags_of(msgs) == [b"1", b"t", b"T", b"2", b"D", b"C", b"Z"], f"lit_semi failed: {msgs}"
            assert parse_param_description(msgs[1][1]) == []
            assert parse_data_row(msgs[4][1]) == [b"; $1 $0", b"a;b;$2"]
            print("[OK] Extended: placeholder validation & lexer-aware string/dollar/comment handling")

            # 4. Out-of-order and repeated placeholders ($2, $1, $2)
            c.sendall(
                make_parse("reord", "SELECT $2::varchar || ':' || CAST($1 AS VARCHAR) || ':' || $2::varchar", [OID_INT4, OID_TEXT])
                + make_bind("", "reord", [0, 0], [b"7", b"hi"], [0])
                + make_execute("", 0)
                + make_sync()
            )
            msgs = c.read_until_rfq()
            rows = [parse_data_row(b) for t, b in msgs if t == b"D"]
            assert rows == [[b"hi:7:hi"]], f"reordered/repeated params failed: {rows} {msgs}"
            print("[OK] Extended: out-of-order and repeated placeholders ($2, $1, $2)")

            # 5. Describe('S') always emits format_code=0, while Describe('P') reflects Bind result_formats!
            c.sendall(
                make_parse("fmt_div", "SELECT id, val FROM t_ext WHERE id = $1", [OID_INT4])
                + make_describe(b"S", "fmt_div")
                + make_bind("p_fmt", "fmt_div", [1], [struct.pack("!i", 2)], [1, 0])
                + make_describe(b"P", "p_fmt")
                + make_execute("p_fmt", 0)
                + make_sync()
            )
            msgs = c.read_until_rfq()
            assert tags_of(msgs) == [b"1", b"t", b"T", b"2", b"T", b"D", b"C", b"Z"], f"fmt_div: {tags_of(msgs)}"
            stmt_fields = parse_row_description(msgs[2][1])
            portal_fields = parse_row_description(msgs[4][1])
            assert [f["format_code"] for f in stmt_fields] == [0, 0], f"Describe(S) must have format 0: {stmt_fields}"
            assert [f["format_code"] for f in portal_fields] == [1, 0], f"Describe(P) must reflect Bind formats: {portal_fields}"
            row = parse_data_row(msgs[5][1])
            assert struct.unpack("!i", row[0])[0] == 2 and row[1] == b"b"
            print("[OK] Extended: Describe('S') vs Describe('P') format-code divergence")

            # 6. Duplicate named statement -> 42P05; unnamed freely overwrites; POSTGRESQL_DEFAULT_NAME distinct from ""
            c.sendall(make_parse("POSTGRESQL_DEFAULT_NAME", "SELECT 111") + make_parse("", "SELECT 222") + make_sync())
            msgs = c.read_until_rfq()
            assert tags_of(msgs) == [b"1", b"1", b"Z"]
            # Unnamed overwrite does not clobber POSTGRESQL_DEFAULT_NAME
            c.sendall(
                make_parse("", "SELECT 333")
                + make_bind("", "POSTGRESQL_DEFAULT_NAME")
                + make_execute("", 0)
                + make_sync()
            )
            msgs = c.read_until_rfq()
            assert [parse_data_row(b) for t, b in msgs if t == b"D"] == [[b"111"]]

            # Duplicate named Parse -> 42P05
            c.sendall(make_parse("fmt_div", "SELECT 1") + make_sync())
            errs = errors_of(c.read_until_rfq())
            assert errs and errs[0]["C"] == "42P05", f"expected 42P05 duplicate stmt, got {errs}"

            # Duplicate named portal -> 42P03
            c.sendall(
                make_bind("dup_p", "POSTGRESQL_DEFAULT_NAME")
                + make_bind("dup_p", "POSTGRESQL_DEFAULT_NAME")
                + make_sync()
            )
            errs = errors_of(c.read_until_rfq())
            assert errs and errs[0]["C"] == "42P03", f"expected 42P03 duplicate portal, got {errs}"
            print("[OK] Extended: naming collisions (42P05/42P03), unnamed overwrite, POSTGRESQL_DEFAULT_NAME isolation")

            # 7. Bind format-code and count validation quirks
            # 7a. Param count mismatch -> 08P01
            c.sendall(make_bind("", "fmt_div", [], [], []) + make_sync())
            errs = errors_of(c.read_until_rfq())
            assert errs and errs[0]["C"] == "08P01", f"expected 08P01 param count mismatch, got {errs}"

            # 7b. Param format count not in {0, 1, nparams} -> 08P01
            c.sendall(make_bind("", "fmt_div", [0, 0], [b"1"], []) + make_sync())
            errs = errors_of(c.read_until_rfq())
            assert errs and errs[0]["C"] == "08P01", f"expected 08P01 param fmt count mismatch, got {errs}"

            # 7c. Result format count not in {0, 1, ncols} -> 08P01
            c.sendall(make_bind("", "fmt_div", [0], [b"1"], [0, 0, 0]) + make_sync())
            errs = errors_of(c.read_until_rfq())
            assert errs and errs[0]["C"] == "08P01", f"expected 08P01 result fmt count mismatch, got {errs}"

            # 7d. Invalid param format code (2) with >=1 param (even NULL) -> 22023 at Bind
            c.sendall(make_bind("", "fmt_div", [2], [None], []) + make_sync())
            errs = errors_of(c.read_until_rfq())
            assert errs and errs[0]["C"] == "22023", f"expected 22023 invalid param format, got {errs}"

            # 7e. PG quirk: 0-param query with 1 param format code [2] is accepted at Bind
            c.sendall(make_bind("", "POSTGRESQL_DEFAULT_NAME", [2], [], []) + make_execute("", 0) + make_sync())
            msgs = c.read_until_rfq()
            assert tags_of(msgs) == [b"2", b"D", b"C", b"Z"], f"0-param single fmt code failed: {msgs}"

            # 7f. PG quirk: invalid result format code (2) accepted at Bind, echoed by Describe(P),
            # succeeds on 0-row Execute, fails with 22023 on >=1 row Execute!
            c.sendall(
                make_parse("zero_row", "SELECT id FROM t_ext WHERE id = -999")
                + make_bind("p_zero", "zero_row", [], [], [2])
                + make_describe(b"P", "p_zero")
                + make_execute("p_zero", 0)
                + make_sync()
            )
            msgs = c.read_until_rfq()
            assert tags_of(msgs) == [b"1", b"2", b"T", b"C", b"Z"], f"0-row invalid res fmt should succeed: {msgs}"
            assert parse_row_description(msgs[2][1])[0]["format_code"] == 2
            assert parse_command_tag(msgs[3][1]) == "SELECT 0"

            c.sendall(
                make_bind("p_one", "POSTGRESQL_DEFAULT_NAME", [], [], [2])
                + make_describe(b"P", "p_one")
                + make_execute("p_one", 0)
                + make_sync()
            )
            msgs = c.read_until_rfq()
            assert msgs[0][0] == b"2" and msgs[1][0] == b"T", f"Bind+Describe(P) should succeed before Execute: {msgs}"
            assert parse_row_description(msgs[1][1])[0]["format_code"] == 2
            errs = errors_of(msgs)
            assert errs and errs[0]["C"] == "22023", f"expected 22023 at Execute on 1-row invalid res fmt: {msgs}"
            print("[OK] Extended: Bind format validation & deferred 22023 result format quirk")

            # 8. Portal pagination: max_rows chunks, resume CommandComplete row count, exact boundary, and Close('S') keeps bound portal alive!
            c.sendall(
                make_parse("pag_s", "SELECT id FROM t_ext ORDER BY id")
                + make_bind("pag_p", "pag_s")
                + make_close(b"S", "pag_s")  # Closing statement must NOT kill already-bound portal!
                + make_execute("pag_p", 2)   # rows 1, 2 -> PortalSuspended
                + make_execute("pag_p", 0)   # rows 3, 4, 5 -> CommandComplete("SELECT 3")
                + make_execute("pag_p", 0)   # exhausted SELECT portal -> CommandComplete("SELECT 0")
                + make_sync()
            )
            msgs = c.read_until_rfq()
            assert tags_of(msgs) == [b"1", b"2", b"3", b"D", b"D", b"s", b"D", b"D", b"D", b"C", b"C", b"Z"], f"pagination tags: {tags_of(msgs)} {msgs}"
            assert parse_command_tag(msgs[9][1]) == "SELECT 3", f"final Execute tag should count rows in that Execute (SELECT 3), got {parse_command_tag(msgs[9][1])!r}"
            assert parse_command_tag(msgs[10][1]) == "SELECT 0", f"re-exec exhausted portal should be SELECT 0, got {parse_command_tag(msgs[10][1])!r}"

            # Statement pag_s is now gone -> Bind yields 26000
            c.sendall(make_bind("", "pag_s") + make_sync())
            errs = errors_of(c.read_until_rfq())
            assert errs and errs[0]["C"] == "26000", f"expected 26000 for closed stmt, got {errs}"

            # Portal pag_p was closed by Sync when Idle -> Execute yields 34000
            c.sendall(make_execute("pag_p", 0) + make_sync())
            errs = errors_of(c.read_until_rfq())
            assert errs and errs[0]["C"] == "34000", f"expected 34000 for post-Sync idle portal, got {errs}"

            # Exact boundary pagination (5 rows with max_rows=5 -> PortalSuspended, next Execute -> SELECT 0)
            c.sendall(
                make_parse("exact_s", "SELECT id FROM t_ext ORDER BY id")
                + make_bind("exact_p", "exact_s")
                + make_execute("exact_p", 5)
                + make_execute("exact_p", 1)
                + make_sync()
            )
            msgs = c.read_until_rfq()
            assert tags_of(msgs) == [b"1", b"2", b"D", b"D", b"D", b"D", b"D", b"s", b"C", b"Z"], f"exact boundary pagination: {tags_of(msgs)}"
            assert parse_command_tag(msgs[8][1]) == "SELECT 0"
            print("[OK] Extended: Close('S') preserves portal, resume counts, exact-boundary PortalSuspended, exhausted re-exec")

            # 9. Portal survives Sync inside BEGIN, closed by COMMIT/ROLLBACK
            c.query("BEGIN")
            c.sendall(make_bind("tx_p", "exact_s") + make_execute("tx_p", 2) + make_sync())
            msgs = c.read_until_rfq()
            assert tags_of(msgs) == [b"2", b"D", b"D", b"s", b"Z"] and msgs[-1][1] == b"T"
            # Resume tx_p AFTER Sync inside BEGIN!
            c.sendall(make_execute("tx_p", 2) + make_sync())
            msgs = c.read_until_rfq()
            assert tags_of(msgs) == [b"D", b"D", b"s", b"Z"] and msgs[-1][1] == b"T"
            # COMMIT closes all portals
            c.query("COMMIT")
            c.sendall(make_execute("tx_p", 0) + make_sync())
            errs = errors_of(c.read_until_rfq())
            assert errs and errs[0]["C"] == "34000", f"expected 34000 after COMMIT closed portal, got {errs}"
            print("[OK] Extended: portal survives Sync inside BEGIN and closes on COMMIT")

            # 10. Flush without Sync delivers responses mid-pipeline immediately
            c.sendall(make_parse("fl_s", "SELECT 77") + make_flush())
            t1, _ = c.read_msg()
            assert t1 == b"1", f"expected ParseComplete on Flush, got {t1!r}"
            c.sendall(make_bind("fl_p", "fl_s") + make_flush())
            t2, _ = c.read_msg()
            assert t2 == b"2", f"expected BindComplete on Flush, got {t2!r}"
            c.sendall(make_execute("fl_p", 0) + make_sync())
            msgs = c.read_until_rfq()
            assert tags_of(msgs) == [b"D", b"C", b"Z"] and parse_data_row(msgs[0][1]) == [b"77"]
            print("[OK] Extended: Flush delivers ParseComplete/BindComplete incrementally without Sync")

            # 11. Parameterized DML Describe('S') -> ParameterDescription + NoData (NOT RowDescription!)
            c.sendall(
                make_parse("ins_s", "INSERT INTO t_ext VALUES ($1, $2)", [OID_INT4, OID_TEXT])
                + make_describe(b"S", "ins_s")
                + make_bind("ins_p", "ins_s", [0, 0], [b"6", b"f"], [])
                + make_describe(b"P", "ins_p")
                + make_execute("ins_p", 0)
                + make_sync()
            )
            msgs = c.read_until_rfq()
            assert tags_of(msgs) == [b"1", b"t", b"n", b"2", b"n", b"C", b"Z"], f"param DML Describe: {tags_of(msgs)}"
            assert parse_param_description(msgs[1][1]) == [OID_INT4, OID_TEXT]
            assert parse_command_tag(msgs[5][1]) == "INSERT 0 1"
            print("[OK] Extended: parameterized DML Describe -> ParameterDescription + NoData")

            # 12. SQL DEALLOCATE & DEALLOCATE ALL
            c.query("DEALLOCATE fl_s")
            c.sendall(make_bind("", "fl_s") + make_sync())
            assert errors_of(c.read_until_rfq())[0]["C"] == "26000"
            c.query("DEALLOCATE ALL")
            c.sendall(make_bind("", "exact_s") + make_sync())
            assert errors_of(c.read_until_rfq())[0]["C"] == "26000"
            print("[OK] Extended: DEALLOCATE <name> and DEALLOCATE ALL")

            # 13. Flush during in_error_skip delivers ErrorResponse immediately before Sync (asyncpg pipelining)
            c.sendall(make_parse("bad_fl", "SELECT * FROM nonexistent_flush_tbl") + make_describe(b"S", "bad_fl") + make_flush())
            c.settimeout(3.0)
            tag, body = c.read_msg()
            assert tag == b"E", f"expected ErrorResponse on Flush during error skip, got {tag!r}"
            assert parse_error_fields(body)["C"] == "42P01"
            c.sendall(make_sync())
            msgs = c.read_until_rfq()
            assert tags_of(msgs) == [b"Z"] and msgs[0][1] == b"I", f"expected clean ReadyForQuery('I') after Sync, got {msgs}"
            print("[OK] Extended: Flush delivers ErrorResponse before Sync during error skip")

            # 14. The rows of a prepared statement have the columns that it was described with, or don't come. Drivers don't ask again.
            c.query("CREATE OR REPLACE TABLE t_alt (id INT, old INT, new INT)")
            c.query("INSERT INTO t_alt VALUES (1, 10, 100)")
            changes = [
                ["RENAME COLUMN old TO x", "RENAME COLUMN new TO old", "RENAME COLUMN x TO new"],
                ["ADD COLUMN more INT"],
                ["DROP COLUMN more"],
                ["ALTER COLUMN new TYPE BIGINT"],
            ]
            for n, steps in enumerate(changes):
                c.sendall(make_parse(f"alt_{n}", "SELECT * FROM t_alt") + make_describe(b"S", f"alt_{n}") + make_sync())
                assert errors_of(c.read_until_rfq()) == []
                again = make_bind("", f"alt_{n}") + make_execute("", 0) + make_sync()
                c.sendall(again)
                assert tags_of(c.read_until_rfq()) == [b"2", b"D", b"C", b"Z"]
                for step in steps:
                    assert errors_of(c.query(f"ALTER TABLE t_alt {step}")) == []
                c.sendall(again)
                msgs = c.read_until_rfq()
                assert tags_of(msgs) == [b"2", b"E", b"Z"], f"{steps}: {msgs}"
                # asyncpg looks for the message and pgjdbc for the routine before they prepare it again.
                e = errors_of(msgs)[0]
                assert (e["C"], e["M"], e.get("R")) == ("0A000", "cached plan must not change result type", "RevalidateCachedQuery")
            # A change that returns rows isn't called failed after it was done.
            c.sendall(make_parse("alt_ins", "INSERT INTO t_alt (id) VALUES (2) RETURNING *") + make_describe(b"S", "alt_ins") + make_sync())
            assert errors_of(c.read_until_rfq()) == []
            c.query("ALTER TABLE t_alt ADD COLUMN more INT")
            c.sendall(make_bind("", "alt_ins") + make_execute("", 0) + make_sync())
            assert tags_of(c.read_until_rfq()) == [b"2", b"D", b"C", b"Z"]
            print("[OK] Extended: a prepared SELECT whose columns an ALTER TABLE changed fails with 0A000")

    print("extended.py: ALL PASSED")


if __name__ == "__main__":
    run(sys.argv[1])
