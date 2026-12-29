#!/usr/bin/env python3
"""Simple Query multi-statement, transaction state machine, GUC rollback, and driver probe contract tests."""
import sys

from wire import (
    PgServer,
    make_bind,
    make_execute,
    make_parse,
    make_query,
    make_sync,
    parse_command_tag,
    parse_data_row,
    parse_error_fields,
    parse_parameter_status,
    parse_row_description,
)


def run(binary: str):
    with PgServer(binary, token="multi-test-token", tls=True, allow_writes=True, queries=4) as srv:
        with srv.connect() as c:
            # 1. Startup ParameterStatus baseline required by psql/libpq/psycopg/asyncpg/pgx/SQLAlchemy/JDBC
            for key in (
                "server_version",
                "server_encoding",
                "client_encoding",
                "DateStyle",
                "IntervalStyle",
                "TimeZone",
                "standard_conforming_strings",
                "integer_datetimes",
                "is_superuser",
                "session_authorization",
            ):
                assert key in c.params, f"missing startup ParameterStatus {key!r}: {c.params}"
            assert c.params["server_encoding"] == "UTF8"
            assert c.params["client_encoding"] == "UTF8"
            assert c.params["standard_conforming_strings"] == "on"
            assert c.params["integer_datetimes"] == "on"
            assert c.params["server_version"].startswith("16.")
            print("[OK] Startup ParameterStatus baseline complete")

            # 2. Empty & comment-only Simple Query -> EmptyQueryResponse ('I') + ReadyForQuery('I')
            for q in ("", "   \n\t ", ";;;", "-- comment only\n", "/* block /* nested */ */ ; "):
                msgs = c.query(q)
                assert [t for t, _ in msgs] == [b"I", b"Z"], f"empty query {q!r}: {msgs}"
                assert msgs[-1][1] == b"I"
            print("[OK] Empty/comment/semicolon-only Simple Query -> EmptyQueryResponse")

            # 3. Multi-statement batch with quoted/dollar-quoted/comment-embedded semicolons + empty slots
            msgs = c.query("SELECT ';';;; SELECT $$a;b$$ /* ; */; SELECT 1 + 2")
            rows = [parse_data_row(b) for t, b in msgs if t == b"D"]
            tags = [parse_command_tag(b) for t, b in msgs if t == b"C"]
            assert rows == [[b";"], [b"a;b"], [b"3"]], f"multi-stmt rows: {rows}"
            assert tags == ["SELECT 1", "SELECT 1", "SELECT 1"]
            assert msgs[-1] == (b"Z", b"I")
            print("[OK] Multi-statement splitter handles quoted/dollar-quoted/comment semicolons")

            # 4. Mid-batch error preserves prior CommandComplete tags and stops trailing statements
            c.query("CREATE OR REPLACE TABLE t_ms (id INT)")
            msgs = c.query("INSERT INTO t_ms VALUES (1); SELECT * FROM missing_tbl_ms; INSERT INTO t_ms VALUES (2)")
            tags = [parse_command_tag(b) for t, b in msgs if t == b"C"]
            errs = [parse_error_fields(b) for t, b in msgs if t == b"E"]
            assert tags == ["INSERT 0 1"], f"expected first INSERT tag preserved and trailing skipped: {tags}"
            assert len(errs) == 1 and errs[0]["C"] == "42P01", f"expected 42P01 error, got {errs}"
            assert msgs[-1] == (b"Z", b"I")
            # Trailing INSERT (2) must NOT have executed
            cnt = [parse_data_row(b) for t, b in c.query("SELECT COUNT(*) FROM t_ms WHERE id = 2") if t == b"D"]
            assert cnt == [[b"0"]], f"trailing statement after error executed: {cnt}"
            print("[OK] Mid-batch Simple Query error stops trailing statements")

            # 5. Unterminated string/comment syntax error -> single ErrorResponse(42601) + single RFQ('I')
            msgs = c.query("SELECT 'unterminated")
            assert [t for t, _ in msgs] == [b"E", b"Z"], f"unterminated literal: {msgs}"
            assert parse_error_fields(msgs[0][1])["C"] == "42601"
            assert msgs[1][1] == b"I"
            # Verify no extra RFQ leaked onto the wire
            msgs2 = c.query("SELECT 99")
            assert [parse_data_row(b) for t, b in msgs2 if t == b"D"] == [[b"99"]]
            print("[OK] Unterminated literal -> 42601 + single ReadyForQuery")

            # 6. Explicit transaction lifecycle: BEGIN -> nested BEGIN (Notice 25001) -> error -> 'E' -> 25P02 -> COMMIT -> ROLLBACK
            msgs = c.query("BEGIN ISOLATION LEVEL REPEATABLE READ")
            assert msgs[-1] == (b"Z", b"T")
            msgs = c.query("BEGIN")
            assert any(t == b"N" and parse_error_fields(b).get("C") == "25001" for t, b in msgs), f"expected 25001 notice on nested BEGIN: {msgs}"
            assert msgs[-1] == (b"Z", b"T")

            # Set a GUC inside transaction, insert row, and bind a suspended portal before forcing error
            c.query("SET application_name = 'in-tx-name'")
            assert c.params.get("application_name") == "in-tx-name"
            c.query("INSERT INTO t_ms VALUES (77)")
            c.sendall(make_parse("s_tx", "SELECT id FROM t_ms") + make_bind("p_tx", "s_tx") + make_execute("p_tx", 1) + make_sync())
            msgs = c.read_until_rfq()
            assert msgs[-1] == (b"Z", b"T")

            # Trigger error -> ReadyForQuery('E')
            msgs = c.query("SELECT * FROM nope_in_tx")
            assert msgs[-1] == (b"Z", b"E")

            # Both Simple Query AND Extended Execute on previously valid suspended portal must fail with 25P02!
            msgs = c.query("SELECT 1")
            errs = [parse_error_fields(b) for t, b in msgs if t == b"E"]
            assert errs and errs[0]["C"] == "25P02" and msgs[-1] == (b"Z", b"E")

            c.sendall(make_execute("p_tx", 0) + make_sync())
            msgs = c.read_until_rfq()
            errs = [parse_error_fields(b) for t, b in msgs if t == b"E"]
            assert errs and errs[0]["C"] == "25P02" and msgs[-1] == (b"Z", b"E")

            # COMMIT in aborted tx ('E') MUST succeed with CommandComplete("ROLLBACK"), ReadyForQuery('I'),
            # and roll back BOTH table changes AND transactional GUC changes!
            msgs = c.query("COMMIT")
            tags = [parse_command_tag(b) for t, b in msgs if t == b"C"]
            assert tags == ["ROLLBACK"], f"COMMIT in aborted tx must return ROLLBACK, got {tags}"
            assert msgs[-1] == (b"Z", b"I")

            # Verify row 77 was rolled back and GUC reverted
            cnt77 = [parse_data_row(b) for t, b in c.query("SELECT COUNT(*) FROM t_ms WHERE id = 77") if t == b"D"]
            assert cnt77 == [[b"0"]], f"row 77 not rolled back: {cnt77}"
            app_val = [parse_data_row(b) for t, b in c.query("SHOW application_name") if t == b"D"]
            assert app_val == [[b""]], f"GUC not rolled back on aborted tx: {app_val}"
            print("[OK] Explicit tx: nested BEGIN, 25P02 (Simple+Extended), COMMIT-in-aborted -> ROLLBACK + GUC rollback")

            # 7. SET / SET LOCAL / SHOW / RESET / DISCARD ALL
            c.query("SET application_name = 'outer-app'")
            c.query("BEGIN")
            c.query("SET LOCAL application_name = 'local-app'")
            assert [parse_data_row(b) for t, b in c.query("SHOW application_name") if t == b"D"] == [[b"local-app"]]
            c.query("COMMIT")
            # SET LOCAL must revert on COMMIT!
            after_local = [parse_data_row(b) for t, b in c.query("SHOW application_name") if t == b"D"]
            assert after_local == [[b"outer-app"]], f"SET LOCAL did not revert on COMMIT: {after_local}"

            c.query("RESET application_name")
            assert [parse_data_row(b) for t, b in c.query("SHOW application_name") if t == b"D"] == [[b""]]
            c.query("SET TimeZone = 'America/New_York'")
            assert c.params.get("TimeZone") == "America/New_York"
            c.query("DISCARD ALL")
            assert [parse_data_row(b) for t, b in c.query("SHOW TimeZone") if t == b"D"] == [[b"UTC"]]
            print("[OK] GUC SET / SET LOCAL / SHOW / RESET / DISCARD ALL + ParameterStatus")

            # 8. Driver compatibility probes (SQLAlchemy, asyncpg, psql, JDBC)
            # 8a. SQLAlchemy startup probes
            for sql, check in [
                ("SELECT pg_catalog.version()", lambda v: v.startswith("PostgreSQL 16.")),
                ("SELECT version()", lambda v: v.startswith("PostgreSQL 16.")),
                ("SELECT current_database()", lambda v: len(v) > 0),
                ("SELECT current_schema()", lambda v: len(v) > 0),
                ("SHOW standard_conforming_strings", lambda v: v == "on"),
                ("SHOW transaction isolation level", lambda v: len(v) > 0),
                ("SELECT pg_backend_pid()", lambda v: int(v) == c.pid),
            ]:
                msgs = c.query(sql)
                rows = [parse_data_row(b) for t, b in msgs if t == b"D"]
                assert len(rows) == 1 and rows[0][0] is not None and check(rows[0][0].decode()), f"probe {sql!r} failed: {rows} {msgs}"

            # 8b. asyncpg pool reset probes
            msgs = c.query("UNLISTEN *")
            assert [parse_command_tag(b) for t, b in msgs if t == b"C"] == ["UNLISTEN"]
            msgs = c.query("CLOSE ALL")
            assert [parse_command_tag(b) for t, b in msgs if t == b"C"] == ["CLOSE CURSOR ALL"]
            msgs = c.query("SELECT pg_advisory_unlock_all()")
            rows = [parse_data_row(b) for t, b in msgs if t == b"D"]
            assert len(rows) == 1 and rows[0][0] == b"", f"pg_advisory_unlock_all should return empty bytes (VOID), got {rows} {msgs}"
            print("[OK] Driver probes (SQLAlchemy / asyncpg / psql / JDBC)")

            # 9. ROLLBACK outside transaction emits Notice 25P01 + CommandComplete("ROLLBACK")
            msgs = c.query("ROLLBACK")
            assert any(t == b"N" and parse_error_fields(b).get("C") == "25P01" for t, b in msgs), f"expected 25P01 notice: {msgs}"
            assert [parse_command_tag(b) for t, b in msgs if t == b"C"] == ["ROLLBACK"]
            print("[OK] ROLLBACK outside transaction -> Notice 25P01 + CommandComplete")

    print("multistatement.py: ALL PASSED")


if __name__ == "__main__":
    run(sys.argv[1])
