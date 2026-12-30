#!/usr/bin/env python3
"""Differential PostgreSQL 16 wire-protocol oracle suite.

Launches an ephemeral local PostgreSQL 16 instance alongside `iceblood serve --pg-listen`,
sends identical raw wire-protocol frames to both servers, and asserts wire-level parity
on message tag sequences, ReadyForQuery status, SQLSTATEs, CommandComplete tags,
RowDescription OIDs/format codes, DataRow bytes (text & binary), and COPY payloads.
"""
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time

from wire import (
    OID_BOOL,
    OID_BYTEA,
    OID_DATE,
    OID_FLOAT4,
    OID_FLOAT8,
    OID_INT2,
    OID_INT4,
    OID_INT8,
    OID_NUMERIC,
    OID_TEXT,
    OID_TIME,
    OID_TIMESTAMP,
    OID_UUID,
    PgConn,
    PgServer,
    make_bind,
    make_close,
    make_describe,
    make_execute,
    make_parse,
    make_query,
    make_sync,
    parse_command_tag,
    parse_copy_response,
    parse_data_row,
    parse_error_fields,
    parse_param_description,
    parse_row_description,
    pick_free_port,
)


def find_pg_bin() -> str | None:
    for cand in ("/usr/lib/postgresql/16/bin", "/usr/lib/postgresql/17/bin", "/usr/lib/postgresql/15/bin"):
        if os.path.isfile(os.path.join(cand, "postgres")) and os.path.isfile(os.path.join(cand, "initdb")):
            return cand
    p = shutil.which("postgres")
    return os.path.dirname(p) if p else None


class EphemeralPostgres:
    """Runs an isolated non-root PostgreSQL cluster in a temporary directory."""

    def __init__(self, pg_bin: str):
        self.pg_bin = pg_bin
        self.tmpdir_obj = None
        self.pgdata = ""
        self.sockdir = ""
        self.port = 0
        self.proc: subprocess.Popen | None = None

    def __enter__(self) -> "EphemeralPostgres":
        self.tmpdir_obj = tempfile.TemporaryDirectory(prefix="pg16-oracle-")
        self.pgdata = os.path.join(self.tmpdir_obj.name, "pgdata")
        self.sockdir = os.path.join(self.tmpdir_obj.name, "sock")
        os.makedirs(self.sockdir)
        self.port = pick_free_port()

        subprocess.run(
            [
                os.path.join(self.pg_bin, "initdb"),
                "-D", self.pgdata,
                "-U", "postgres",
                "--auth=trust",
                "--encoding=UTF8",
                "--no-sync",
                "--no-instructions",
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        self.proc = subprocess.Popen(
            [
                os.path.join(self.pg_bin, "postgres"),
                "-D", self.pgdata,
                "-h", "127.0.0.1",
                "-p", str(self.port),
                "-k", self.sockdir,
                "-c", "fsync=off",
                "-c", "timezone=UTC",
                "-c", "datestyle=ISO, MDY",
                "-c", "intervalstyle=postgres",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        deadline = time.time() + 15.0
        while time.time() < deadline:
            try:
                with socket.create_connection(("127.0.0.1", self.port), timeout=0.3):
                    # Verify PG is past recovery and accepting startups
                    with PgConn("127.0.0.1", self.port) as c:
                        msgs = c.startup_and_auth(user="postgres", database="postgres")
                        if msgs and msgs[-1][0] == b"Z":
                            return self
            except (OSError, EOFError, AssertionError):
                if self.proc.poll() is not None:
                    raise RuntimeError(f"postgres exited early:\n{self.proc.stderr.read()}")
                time.sleep(0.1)
        raise RuntimeError("timed out waiting for ephemeral PostgreSQL 16")

    def connect(self) -> PgConn:
        c = PgConn("127.0.0.1", self.port)
        msgs = c.startup_and_auth(user="postgres", database="postgres")
        assert msgs[-1][0] == b"Z", f"PG16 startup failed: {msgs}"
        return c

    def __exit__(self, *args):
        if self.proc is not None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=5)
        if self.tmpdir_obj is not None:
            self.tmpdir_obj.cleanup()


def summarize(msgs: list[tuple[bytes, bytes]]) -> list[tuple]:
    """Normalize a wire message stream into comparable structural tuples (ignoring non-portable error text)."""
    out = []
    for tag, body in msgs:
        if tag == b"Z":
            out.append(("Z", body.decode()))
        elif tag == b"C":
            out.append(("C", parse_command_tag(body)))
        elif tag == b"E":
            ef = parse_error_fields(body)
            out.append(("E", ef.get("V", ef.get("S")), ef.get("C")))
        elif tag == b"N":
            ef = parse_error_fields(body)
            out.append(("N", ef.get("C")))
        elif tag == b"T":
            rd = parse_row_description(body)
            out.append(("T", [(f["type_oid"], f["format_code"]) for f in rd]))
        elif tag == b"t":
            out.append(("t", parse_param_description(body)))
        elif tag == b"D":
            out.append(("D", parse_data_row(body)))
        elif tag == b"H":
            out.append(("H", parse_copy_response(body)))
        elif tag == b"d":
            out.append(("d", body))
        elif tag in (b"1", b"2", b"3", b"n", b"s", b"I", b"c"):
            out.append((tag.decode(),))
        elif tag == b"S":
            continue  # ParameterStatus may arrive async
        else:
            out.append((tag.decode("latin1"), body))
    return out


def diff_send(label: str, pg_conn: PgConn, ib_conn: PgConn, wire_bytes: bytes, compare_data: bool = True):
    pg_conn.sendall(wire_bytes)
    ib_conn.sendall(wire_bytes)
    pg_msgs = summarize(pg_conn.read_until_rfq())
    ib_msgs = summarize(ib_conn.read_until_rfq())
    if not compare_data:
        pg_msgs = [m[:1] if m[0] == "D" else m for m in pg_msgs]
        ib_msgs = [m[:1] if m[0] == "D" else m for m in ib_msgs]
    assert pg_msgs == ib_msgs, (
        f"DIFF MISMATCH [{label}]:\n"
        f"  PG 16:    {pg_msgs}\n"
        f"  iceblood: {ib_msgs}"
    )


def run(binary: str):
    pg_bin = find_pg_bin()
    if not pg_bin:
        if os.environ.get("PGWIRE_REQUIRE_ALL_DRIVERS") == "1":
            raise RuntimeError("PGWIRE_REQUIRE_ALL_DRIVERS=1 but local postgres binary not installed")
        print("[SKIP] differential.py: local postgres binary not installed")
        return

    with EphemeralPostgres(pg_bin) as pg, PgServer(binary, token=None, tls=False, allow_writes=True, queries=4) as ib:
        with pg.connect() as pg_c, ib.connect(use_tls=False) as ib_c:
            # Setup identical schema & rows on both servers
            setup = [
                "CREATE TABLE t_diff (id INTEGER, i2 SMALLINT, i8 BIGINT, b BOOLEAN, f4 REAL, f8 DOUBLE PRECISION, num NUMERIC(18, 4), txt TEXT, d DATE, ts TIMESTAMP, u UUID)",
                """INSERT INTO t_diff VALUES
                    (1, -32768, -9223372036854775808, true,  1.5,   3.1415926535,  123456.7890, 'alpha', DATE '1999-12-31', TIMESTAMP '1999-12-31 23:59:59.123456', '12345678-9abc-def0-1234-56789abcdef0'),
                    (2,  0,      0,                   false, -0.25, 0.0,           0.0000,      'beta',  DATE '2000-01-01', TIMESTAMP '2000-01-01 00:00:00',        '00000000-0000-0000-0000-000000000000'),
                    (3,  32767,  9223372036854775807, NULL,  NULL,  NULL,         -0.0005,      NULL,    DATE '2026-04-19', TIMESTAMP '2026-04-19 12:34:56.654321', NULL)
                """,
            ]
            for s in setup:
                diff_send(f"setup: {s[:30]}", pg_c, ib_c, make_query(s))
            print("[OK] Differential: DDL + INSERT CommandComplete & RFQ parity")

            # 1. Empty / comment-only Simple Query
            diff_send("empty simple", pg_c, ib_c, make_query("   ; -- hi\n"))

            # 2. Multi-statement Simple Query
            diff_send("multi simple", pg_c, ib_c, make_query("SELECT id FROM t_diff WHERE id = 1; SELECT id FROM t_diff WHERE id = 2"))

            # 3. Exact byte-for-byte text & binary DataRow + OID parity across all 11 types!
            q_all = "SELECT id, i2, i8, b, f4, f8, num, txt, d, ts, u FROM t_diff ORDER BY id"
            diff_send("all types text", pg_c, ib_c, make_query(q_all))
            diff_send(
                "all types binary",
                pg_c,
                ib_c,
                make_parse("bin_all", q_all)
                + make_describe(b"S", "bin_all")
                + make_bind("bp_all", "bin_all", [], [], [1])
                + make_describe(b"P", "bp_all")
                + make_execute("bp_all", 0)
                + make_sync(),
            )
            print("[OK] Differential: 11-type text & binary DataRow + RowDescription byte-for-byte parity with PG 16")

            # 4. Extended protocol: mixed formats, binary params, Describe(S) vs Describe(P)
            diff_send(
                "ext mixed binary params",
                pg_c,
                ib_c,
                make_parse("q_param", "SELECT id, num, txt FROM t_diff WHERE id >= $1 AND b = $2 ORDER BY id", [OID_INT4, OID_BOOL])
                + make_describe(b"S", "q_param")
                + make_bind("p_param", "q_param", [1, 1], [struct.pack("!i", 1), b"\x01"], [1, 1, 0])
                + make_describe(b"P", "p_param")
                + make_execute("p_param", 0)
                + make_sync(),
            )

            # 5. Extended pagination: exact boundary max_rows=3 on 3 rows + next Execute(1) + re-exec exhausted!
            diff_send(
                "exact boundary PortalSuspended",
                pg_c,
                ib_c,
                make_parse("q_pag", "SELECT id FROM t_diff ORDER BY id")
                + make_bind("p_pag", "q_pag")
                + make_execute("p_pag", 3)
                + make_execute("p_pag", 1)
                + make_execute("p_pag", 0)
                + make_sync(),
            )

            # 6. Extended pagination chunked: max_rows=2 then max_rows=0 -> CommandComplete("SELECT 1")
            diff_send(
                "chunked pagination resume count",
                pg_c,
                ib_c,
                make_bind("p_pag2", "q_pag")
                + make_execute("p_pag2", 2)
                + make_execute("p_pag2", 0)
                + make_sync(),
            )

            # 7. Close('S') keeps bound portal alive, post-Sync idle portal -> 34000, closed stmt -> 26000
            diff_send(
                "Close(S) preserves bound portal",
                pg_c,
                ib_c,
                make_parse("q_close", "SELECT id FROM t_diff WHERE id = 1")
                + make_bind("p_close", "q_close")
                + make_close(b"S", "q_close")
                + make_execute("p_close", 0)
                + make_sync(),
            )
            diff_send("closed stmt 26000", pg_c, ib_c, make_bind("", "q_close") + make_sync())
            diff_send("post-Sync idle portal 34000", pg_c, ib_c, make_execute("p_close", 0) + make_sync())

            # 8. Duplicate named stmt (42P05) & duplicate named portal (42P03)
            diff_send("dup stmt 42P05", pg_c, ib_c, make_parse("q_pag", "SELECT 1") + make_sync())
            diff_send(
                "dup portal 42P03",
                pg_c,
                ib_c,
                make_bind("dp", "q_pag") + make_bind("dp", "q_pag") + make_sync(),
            )

            # 9. Invalid result format code deferred to Execute: 0-row succeeds, 1-row fails with 22023!
            diff_send(
                "deferred 22023 on 0 rows",
                pg_c,
                ib_c,
                make_parse("z0", "SELECT id FROM t_diff WHERE id = -1")
                + make_bind("pz0", "z0", [], [], [2])
                + make_describe(b"P", "pz0")
                + make_execute("pz0", 0)
                + make_sync(),
            )
            diff_send(
                "deferred 22023 on 1 row",
                pg_c,
                ib_c,
                make_parse("z1", "SELECT id FROM t_diff WHERE id = 1")
                + make_bind("pz1", "z1", [], [], [2])
                + make_describe(b"P", "pz1")
                + make_execute("pz1", 0)
                + make_sync(),
            )

            # 10. Parameterized INSERT Describe -> ParameterDescription + NoData + CommandComplete("INSERT 0 1")
            diff_send(
                "param DML NoData",
                pg_c,
                ib_c,
                make_parse("ins1", "INSERT INTO t_diff (id, txt) VALUES ($1, $2)", [OID_INT4, OID_TEXT])
                + make_describe(b"S", "ins1")
                + make_bind("pins1", "ins1", [0, 0], [b"10", b"ten"], [])
                + make_describe(b"P", "pins1")
                + make_execute("pins1", 0)
                + make_sync(),
            )
            print("[OK] Differential: Extended Query, pagination, errors, and DML parity with PG 16")

            # 11. Transactions: BEGIN -> error -> 'E' -> 25P02 -> COMMIT returns ROLLBACK + 'I'
            diff_send("tx BEGIN", pg_c, ib_c, make_query("BEGIN"))
            diff_send("tx nested BEGIN", pg_c, ib_c, make_query("BEGIN"))
            diff_send("tx INSERT", pg_c, ib_c, make_query("INSERT INTO t_diff (id, txt) VALUES (99, 'ghost')"))
            diff_send("tx undefined table -> E", pg_c, ib_c, make_query("SELECT * FROM missing_diff_tbl"))
            diff_send("tx 25P02 in E", pg_c, ib_c, make_query("SELECT 1"))
            diff_send("tx COMMIT in E -> ROLLBACK", pg_c, ib_c, make_query("COMMIT"))
            diff_send("tx verify rollback", pg_c, ib_c, make_query("SELECT COUNT(*) FROM t_diff"))
            print("[OK] Differential: transaction state machine ('I'/'T'/'E', 25P02, COMMIT-in-E -> ROLLBACK) parity with PG 16")

            # 12. COPY TO STDOUT text, CSV, and BINARY exact byte-for-byte parity!
            for copy_sql in [
                "COPY (SELECT id, i2, txt FROM t_diff WHERE id <= 3 ORDER BY id) TO STDOUT",
                "COPY (SELECT id, i2, txt FROM t_diff WHERE id <= 3 ORDER BY id) TO STDOUT (FORMAT CSV, HEADER)",
                "COPY (SELECT id, i2, i8, b, num, txt, d, ts, u FROM t_diff WHERE id <= 3 ORDER BY id) TO STDOUT (FORMAT BINARY)",
            ]:
                pg_c.sendall(make_query(copy_sql))
                ib_c.sendall(make_query(copy_sql))
                pg_raw = pg_c.read_until_rfq()
                ib_raw = ib_c.read_until_rfq()
                # Normalize CopyData chunk boundaries by concatenating consecutive 'd' frames
                pg_h = [parse_copy_response(b) for t, b in pg_raw if t == b"H"]
                ib_h = [parse_copy_response(b) for t, b in ib_raw if t == b"H"]
                assert pg_h == ib_h, f"COPY header mismatch ({copy_sql}): {pg_h} != {ib_h}"
                pg_bytes = b"".join(b for t, b in pg_raw if t == b"d")
                ib_bytes = b"".join(b for t, b in ib_raw if t == b"d")
                assert pg_bytes == ib_bytes, f"COPY payload byte mismatch ({copy_sql}):\nPG16: {pg_bytes!r}\nIB:   {ib_bytes!r}"
                pg_tags = [parse_command_tag(b) for t, b in pg_raw if t == b"C"]
                ib_tags = [parse_command_tag(b) for t, b in ib_raw if t == b"C"]
                assert pg_tags == ib_tags
            print("[OK] Differential: COPY TO STDOUT TEXT, CSV, and BINARY byte-for-byte parity with PG 16")

            # 13. Session format GUCs: TimeZone DST, bytea_output=escape, DateStyle, IntervalStyle parity with PG 16!
            diff_send("SET TimeZone NY", pg_c, ib_c, make_query("SET TimeZone = 'America/New_York'"))
            diff_send(
                "TIMESTAMPTZ NY winter+summer DST",
                pg_c,
                ib_c,
                make_query("SELECT TIMESTAMPTZ '2026-01-15 12:00:00+00', TIMESTAMPTZ '2026-07-15 12:00:00+00'"),
            )
            diff_send("SET bytea_output escape", pg_c, ib_c, make_query("SET bytea_output = 'escape'"))
            diff_send(
                "bytea escape parity",
                pg_c,
                ib_c,
                make_parse("ba_esc", "SELECT $1::BYTEA", [OID_BYTEA])
                + make_bind("p_ba_esc", "ba_esc", [1], [b"\x00A\\\xff"], [0])
                + make_execute("p_ba_esc", 0)
                + make_sync(),
            )
            for ds in ("SQL, MDY", "SQL, DMY", "German", "Postgres, MDY", "ISO, MDY"):
                diff_send(f"SET DateStyle {ds}", pg_c, ib_c, make_query(f"SET DateStyle = '{ds}'"))
                diff_send(f"DATE in {ds}", pg_c, ib_c, make_query("SELECT DATE '2026-04-19'"))
            for ist in ("iso_8601", "sql_standard", "postgres_verbose", "postgres"):
                diff_send(f"SET IntervalStyle {ist}", pg_c, ib_c, make_query(f"SET IntervalStyle = '{ist}'"))
                diff_send(
                    f"INTERVAL in {ist}",
                    pg_c,
                    ib_c,
                    make_query("SELECT INTERVAL '1 year 2 months 3 days 4 hours 5 minutes 6 seconds'"),
                )
            diff_send("RESET ALL", pg_c, ib_c, make_query("RESET ALL"))
            print("[OK] Differential: TimeZone DST, bytea_output=escape, DateStyle, IntervalStyle byte-for-byte parity with PG 16")

            # 14. 2D arrays (INT[][] and TEXT[][] with NULLs) in BOTH text and binary!
            q_arr2 = "SELECT ARRAY[[1, 2], [3, NULL]]::INT[][], ARRAY[['a,b', NULL], ['c\"d', 'e']]::TEXT[][]"
            diff_send("2D arrays text", pg_c, ib_c, make_query(q_arr2))
            diff_send(
                "2D arrays binary",
                pg_c,
                ib_c,
                make_parse("arr2_bin", q_arr2)
                + make_bind("p_arr2_bin", "arr2_bin", [], [], [1])
                + make_execute("p_arr2_bin", 0)
                + make_sync(),
            )
            print("[OK] Differential: 2D arrays (INT[][], TEXT[][] with NULLs) text & binary parity with PG 16")

            # 15. Cross-engine COPY BINARY: export PGCOPY bytes from real PG 16 -> import into iceblood -> compare SELECT!
            from wire import make_copy_data, make_copy_done
            pg_c.sendall(make_query("COPY (SELECT id, i2, i8, b, num, txt, d, ts, u FROM t_diff WHERE id <= 3 ORDER BY id) TO STDOUT (FORMAT BINARY)"))
            pg_bin_stream = b"".join(b for t, b in pg_c.read_until_rfq() if t == b"d")
            ib_c.query("CREATE TABLE t_from_pg16 (id INTEGER, i2 SMALLINT, i8 BIGINT, b BOOLEAN, num NUMERIC(18, 4), txt TEXT, d DATE, ts TIMESTAMP, u UUID)")
            ib_c.sendall(make_query("COPY t_from_pg16 FROM STDIN (FORMAT BINARY)"))
            assert ib_c.read_msg()[0] == b"G"
            ib_c.sendall(make_copy_data(pg_bin_stream) + make_copy_done())
            ib_done = ib_c.read_until_rfq()
            assert any(t == b"C" and parse_command_tag(b) == "COPY 3" for t, b in ib_done), f"cross-engine COPY BINARY: {ib_done}"
            pg_c.sendall(make_query("SELECT id, i2, i8, b, num, txt, d, ts, u FROM t_diff WHERE id <= 3 ORDER BY id"))
            ib_c.sendall(make_query("SELECT id, i2, i8, b, num, txt, d, ts, u FROM t_from_pg16 ORDER BY id"))
            assert summarize(pg_c.read_until_rfq()) == summarize(ib_c.read_until_rfq()), "cross-engine COPY BINARY rows diverged from PG 16!"
            print("[OK] Differential: real PG 16 COPY BINARY -> iceblood COPY FROM STDIN (FORMAT BINARY) exact parity")

            # 16. to_regtype() and to_regclass() + ::regtype / ::regclass (text, binary, columns, parameters, errors)
            for s in [
                "CREATE SCHEMA s_reg",
                "CREATE TABLE s_reg.t_sub (id INT)",
                'CREATE TABLE "MixedReg" (id INT)',
                "CREATE VIEW v_reg AS SELECT 1 AS a",
                "CREATE SEQUENCE sq_reg",
            ]:
                diff_send(f"reg setup: {s[:28]}", pg_c, ib_c, make_query(s))

            q_rt = (
                "SELECT to_regtype('int4'), to_regtype('integer'), to_regtype('character varying'), "
                "to_regtype('double precision'), to_regtype('timestamp with time zone'), "
                "to_regtype('numeric(10,2)'), to_regtype('varchar(5)'), to_regtype('int4[]'), "
                "to_regtype('pg_catalog.int4'), to_regtype('\"int4\"'), to_regtype('\"integer\"'), "
                "to_regtype('hstore'), to_regtype(NULL)"
            )
            diff_send("to_regtype text", pg_c, ib_c, make_query(q_rt))
            diff_send(
                "to_regtype binary",
                pg_c,
                ib_c,
                make_parse("rt_bin", q_rt)
                + make_describe(b"S", "rt_bin")
                + make_bind("p_rt_bin", "rt_bin", [], [], [1])
                + make_describe(b"P", "p_rt_bin")
                + make_execute("p_rt_bin", 0)
                + make_sync(),
            )
            q_rt_col = "SELECT to_regtype(x), to_regtype(x)::text FROM (VALUES ('int4'), ('varchar(5)'), ('int4[]'), ('hstore'), (NULL)) v(x)"
            diff_send("to_regtype col text", pg_c, ib_c, make_query(q_rt_col))
            diff_send(
                "to_regtype col binary",
                pg_c,
                ib_c,
                make_parse("rt_col_b", q_rt_col)
                + make_bind("p_rt_col_b", "rt_col_b", [], [], [1])
                + make_execute("p_rt_col_b", 0)
                + make_sync(),
            )
            diff_send(
                "to_regtype param text+bin",
                pg_c,
                ib_c,
                make_parse("rt_p", "SELECT to_regtype($1), to_regtype($1)::text")
                + make_describe(b"S", "rt_p")
                + make_bind("p_rt_p", "rt_p", [0], [b"character varying"], [1, 0])
                + make_execute("p_rt_p", 0)
                + make_sync(),
            )
            diff_send(
                "to_regtype unknown param",
                pg_c,
                ib_c,
                make_bind("p_rt_u", "rt_p", [0], [b"hstore"], [0, 0])
                + make_execute("p_rt_u", 0)
                + make_sync(),
            )
            diff_send("regtype cast error 42704", pg_c, ib_c, make_query("SELECT 'hstore'::regtype"))

            q_rc = (
                "SELECT to_regclass('t_diff'), to_regclass('T_DIFF'), to_regclass('s_reg.t_sub'), "
                "to_regclass('\"MixedReg\"'), to_regclass('MixedReg'), to_regclass('v_reg'), "
                "to_regclass('sq_reg'), to_regclass('pg_catalog.pg_class'), to_regclass('pg_class'), "
                "to_regclass('missing_rel'), to_regclass(NULL)"
            )
            diff_send("to_regclass text", pg_c, ib_c, make_query(q_rc))
            diff_send(
                "to_regclass pg_catalog binary",
                pg_c,
                ib_c,
                make_parse("rc_bin", "SELECT to_regclass('pg_catalog.pg_class'), to_regclass('pg_catalog.pg_constraint'), to_regclass('missing_rel')")
                + make_describe(b"S", "rc_bin")
                + make_bind("p_rc_bin", "rc_bin", [], [], [1])
                + make_describe(b"P", "p_rc_bin")
                + make_execute("p_rc_bin", 0)
                + make_sync(),
            )
            q_rc_col = "SELECT to_regclass(x), to_regclass(x)::text FROM (VALUES ('t_diff'), ('s_reg.t_sub'), ('\"MixedReg\"'), ('pg_catalog.pg_class'), ('missing_rel'), (NULL)) v(x)"
            diff_send("to_regclass col text", pg_c, ib_c, make_query(q_rc_col))
            diff_send(
                "to_regclass param",
                pg_c,
                ib_c,
                make_parse("rc_p", "SELECT to_regclass($1), to_regclass($1)::text")
                + make_describe(b"S", "rc_p")
                + make_bind("p_rc_p", "rc_p", [0], [b"s_reg.t_sub"], [0, 0])
                + make_execute("p_rc_p", 0)
                + make_sync(),
            )
            diff_send(
                "cast regclass param binary",
                pg_c,
                ib_c,
                make_parse("rc_cast", "SELECT CAST($1 AS REGCLASS)")
                + make_describe(b"S", "rc_cast")
                + make_bind("p_rc_cast", "rc_cast", [0], [b"pg_catalog.pg_constraint"], [1])
                + make_execute("p_rc_cast", 0)
                + make_sync(),
            )
            diff_send("regclass missing 42P01", pg_c, ib_c, make_query("SELECT 'missing_rel'::regclass"))
            diff_send("regclass empty 42602", pg_c, ib_c, make_query("SELECT ''::regclass"))
            print("[OK] Differential: to_regtype() and to_regclass() text, binary, columns, params, and errors parity")

    print("differential.py: ALL PASSED")


if __name__ == "__main__":
    run(sys.argv[1])
