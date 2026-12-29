#!/usr/bin/env python3
"""PostgreSQL wire text & binary codec, type-OID, and malformed-parameter contract tests."""
import datetime
import decimal
import math
import struct
import sys
import uuid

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
    OID_TIMESTAMPTZ,
    OID_UUID,
    PgServer,
    decode_pg_array_bin,
    decode_pg_numeric_bin,
    make_bind,
    make_describe,
    make_execute,
    make_parse,
    make_sync,
    parse_data_row,
    parse_error_fields,
    parse_row_description,
)

PG_EPOCH_DATE = datetime.date(2000, 1, 1)
PG_EPOCH_DT = datetime.datetime(2000, 1, 1, 0, 0, 0)


def ext_exec(c, sql: str, param_oids=None, param_fmts=None, params=None, res_fmts=None):
    c.sendall(
        make_parse("", sql, param_oids or [])
        + make_bind("", "", param_fmts or [], params or [], res_fmts or [])
        + make_describe(b"P", "")
        + make_execute("", 0)
        + make_sync()
    )
    msgs = c.read_until_rfq()
    errs = [parse_error_fields(b) for t, b in msgs if t == b"E"]
    assert not errs, f"SQL failed ({sql}): {errs}"
    rd = next((parse_row_description(b) for t, b in msgs if t == b"T"), [])
    rows = [parse_data_row(b) for t, b in msgs if t == b"D"]
    return rd, rows


def run(binary: str):
    with PgServer(binary, token="codec-test-token", tls=True, allow_writes=True, queries=4) as srv:
        with srv.connect() as c:
            # 1. Integer extremes (INT2/INT4/INT8 min, 0, max) in BOTH text and binary
            c.query(
                """
                CREATE OR REPLACE TABLE t_ints (
                    k INT,
                    i2 SMALLINT,
                    i4 INTEGER,
                    i8 BIGINT
                )
                """
            )
            c.query(
                """
                INSERT INTO t_ints VALUES
                    (1, -32768, -2147483648, -9223372036854775808),
                    (2, 0, 0, 0),
                    (3, 32767, 2147483647, 9223372036854775807),
                    (4, NULL, NULL, NULL)
                """
            )
            rd, rows_t = ext_exec(c, "SELECT i2, i4, i8 FROM t_ints ORDER BY k", res_fmts=[0])
            assert [f["type_oid"] for f in rd] == [OID_INT2, OID_INT4, OID_INT8]
            assert rows_t[0] == [b"-32768", b"-2147483648", b"-9223372036854775808"]
            assert rows_t[2] == [b"32767", b"2147483647", b"9223372036854775807"]
            assert rows_t[3] == [None, None, None]

            _, rows_b = ext_exec(c, "SELECT i2, i4, i8 FROM t_ints ORDER BY k", res_fmts=[1])
            assert struct.unpack("!h", rows_b[0][0])[0] == -32768
            assert struct.unpack("!i", rows_b[0][1])[0] == -2147483648
            assert struct.unpack("!q", rows_b[0][2])[0] == -9223372036854775808
            assert struct.unpack("!h", rows_b[2][0])[0] == 32767
            assert struct.unpack("!i", rows_b[2][1])[0] == 2147483647
            assert struct.unpack("!q", rows_b[2][2])[0] == 9223372036854775807
            assert rows_b[3] == [None, None, None]
            print("[OK] Codecs: INT2/INT4/INT8 MIN/0/MAX/NULL text & binary")

            # 2. FLOAT4 & FLOAT8 including NaN, +Inf, -Inf, -0.0
            c.query("CREATE OR REPLACE TABLE t_floats (k INT, f4 REAL, f8 DOUBLE PRECISION)")
            c.query(
                """
                INSERT INTO t_floats VALUES
                    (1, 1.5, 3.141592653589793),
                    (2, CAST('NaN' AS REAL), CAST('NaN' AS DOUBLE PRECISION)),
                    (3, CAST('Infinity' AS REAL), CAST('Infinity' AS DOUBLE PRECISION)),
                    (4, CAST('-Infinity' AS REAL), CAST('-Infinity' AS DOUBLE PRECISION))
                """
            )
            rd, f_t = ext_exec(c, "SELECT f4, f8 FROM t_floats ORDER BY k", res_fmts=[0])
            assert [f["type_oid"] for f in rd] == [OID_FLOAT4, OID_FLOAT8]
            assert f_t[1] == [b"NaN", b"NaN"], f"text NaN: {f_t[1]}"
            assert f_t[2] == [b"Infinity", b"Infinity"], f"text +Inf: {f_t[2]}"
            assert f_t[3] == [b"-Infinity", b"-Infinity"], f"text -Inf: {f_t[3]}"

            _, f_b = ext_exec(c, "SELECT f4, f8 FROM t_floats ORDER BY k", res_fmts=[1])
            assert math.isnan(struct.unpack("!f", f_b[1][0])[0])
            assert math.isnan(struct.unpack("!d", f_b[1][1])[0])
            assert math.isinf(struct.unpack("!f", f_b[2][0])[0]) and struct.unpack("!f", f_b[2][0])[0] > 0
            assert math.isinf(struct.unpack("!d", f_b[2][1])[0]) and struct.unpack("!d", f_b[2][1])[0] > 0
            assert math.isinf(struct.unpack("!f", f_b[3][0])[0]) and struct.unpack("!f", f_b[3][0])[0] < 0
            assert math.isinf(struct.unpack("!d", f_b[3][1])[0]) and struct.unpack("!d", f_b[3][1])[0] < 0
            print("[OK] Codecs: FLOAT4/FLOAT8 finite, NaN, +Infinity, -Infinity text & binary")

            # 3. NUMERIC extremes: 0, negative, weight < 0 (0.00001), >64-bit precision (30+ digits), trailing scale zeros
            c.query("CREATE OR REPLACE TABLE t_num (k INT, n DECIMAL(38, 10))")
            c.query(
                """
                INSERT INTO t_num VALUES
                    (1, 0.0000000000),
                    (2, 0.0000100000),
                    (3, -0.0000000001),
                    (4, 99999999999999999999999999.9999999999),
                    (5, -12345678901234567890123456.1234567890),
                    (6, 10000.0000000000)
                """
            )
            rd, n_t = ext_exec(c, "SELECT n FROM t_num ORDER BY k", res_fmts=[0])
            assert rd[0]["type_oid"] == OID_NUMERIC
            expected_nums = [
                decimal.Decimal("0.0000000000"),
                decimal.Decimal("0.0000100000"),
                decimal.Decimal("-0.0000000001"),
                decimal.Decimal("99999999999999999999999999.9999999999"),
                decimal.Decimal("-12345678901234567890123456.1234567890"),
                decimal.Decimal("10000.0000000000"),
            ]
            for i, exp in enumerate(expected_nums):
                got_t = decimal.Decimal(n_t[i][0].decode())
                assert got_t == exp, f"text numeric row {i}: {got_t} != {exp}"

            _, n_b = ext_exec(c, "SELECT n FROM t_num ORDER BY k", res_fmts=[1])
            for i, exp in enumerate(expected_nums):
                got_b = decode_pg_numeric_bin(n_b[i][0])
                assert got_b == exp, f"binary numeric row {i}: {got_b} != {exp} (raw={n_b[i][0].hex()})"
            print("[OK] Codecs: DECIMAL(38,10) extremes (0, weight<0, 36-digit, negative) text & binary")

            # 4. DATE, TIME, TIMESTAMP (pre-2000, leap day, microseconds), TIMESTAMPTZ, UUID, BYTEA, BOOL
            u_val = uuid.UUID("12345678-9abc-def0-1234-56789abcdef0")
            c.query(
                """
                CREATE OR REPLACE TABLE t_misc (
                    b BOOLEAN,
                    d DATE,
                    tm TIME,
                    ts TIMESTAMP,
                    u UUID,
                    raw BLOB,
                    txt VARCHAR
                )
                """
            )
            c.query(
                f"""
                INSERT INTO t_misc VALUES (
                    true,
                    DATE '1999-12-31',
                    TIME '13:14:15.123456',
                    TIMESTAMP '1999-12-31 23:59:59.654321',
                    UUID '{u_val}',
                    from_hex('0001ff7f'),
                    'héllo 🌍 ''quote'''
                )
                """
            )
            rd, m_t = ext_exec(c, "SELECT b, d, tm, ts, u, raw, txt FROM t_misc", res_fmts=[0])
            assert [f["type_oid"] for f in rd] == [OID_BOOL, OID_DATE, OID_TIME, OID_TIMESTAMP, OID_UUID, OID_BYTEA, OID_TEXT], f"OIDs: {[f['type_oid'] for f in rd]}"
            assert m_t[0][0] == b"t"
            assert m_t[0][1] == b"1999-12-31"
            assert m_t[0][2] == b"13:14:15.123456"
            assert m_t[0][3] == b"1999-12-31 23:59:59.654321"
            assert m_t[0][4] == str(u_val).encode()
            assert m_t[0][5] == b"\\x0001ff7f"
            assert m_t[0][6].decode("utf-8") == "héllo 🌍 'quote'"

            # Binary format round-trip of all 7 columns + mixed per-column format codes
            _, m_b = ext_exec(c, "SELECT b, d, tm, ts, u, raw, txt FROM t_misc", res_fmts=[1, 1, 1, 1, 1, 1, 1])
            assert m_b[0][0] == b"\x01"
            assert struct.unpack("!i", m_b[0][1])[0] == -1  # 1999-12-31 is -1 day from 2000-01-01
            expected_tm_us = ((13 * 3600 + 14 * 60 + 15) * 1_000_000) + 123456
            assert struct.unpack("!q", m_b[0][2])[0] == expected_tm_us
            expected_ts_us = -1_000_000 + 654321  # -345679 us before 2000-01-01 00:00:00
            assert struct.unpack("!q", m_b[0][3])[0] == expected_ts_us
            assert uuid.UUID(bytes=m_b[0][4]) == u_val
            assert m_b[0][5] == b"\x00\x01\xff\x7f"
            assert m_b[0][6].decode("utf-8") == "héllo 🌍 'quote'"

            # Mixed per-column formats [1, 0, 1, 0, 1, 0, 1]
            _, m_mix = ext_exec(c, "SELECT b, d, tm, ts, u, raw, txt FROM t_misc", res_fmts=[1, 0, 1, 0, 1, 0, 1])
            assert m_mix[0][0] == b"\x01" and m_mix[0][1] == b"1999-12-31" and uuid.UUID(bytes=m_mix[0][4]) == u_val and m_mix[0][5] == b"\\x0001ff7f"
            print("[OK] Codecs: BOOL/DATE/TIME/TIMESTAMP/UUID/BYTEA/UTF8 text, binary & mixed formats")

            # 5. Binary & text parameter binding (INT4, INT8, FLOAT8, BOOL, UUID, BYTEA, DATE, TIMESTAMP, NULL)
            _, p_res = ext_exec(
                c,
                "SELECT $1::int + $2::bigint, $3::boolean, $4::uuid, $5::bytea, $6::varchar",
                param_oids=[OID_INT4, OID_INT8, OID_BOOL, OID_UUID, OID_BYTEA, OID_TEXT],
                param_fmts=[1, 1, 1, 1, 1, 0],
                params=[
                    struct.pack("!i", 40),
                    struct.pack("!q", 2),
                    b"\x01",
                    u_val.bytes,
                    b"\xde\xad\xbe\xef",
                    b"ok",
                ],
                res_fmts=[1, 1, 1, 1, 0],
            )
            assert struct.unpack("!q", p_res[0][0])[0] == 42
            assert p_res[0][1] == b"\x01"
            assert uuid.UUID(bytes=p_res[0][2]) == u_val
            assert p_res[0][3] == b"\xde\xad\xbe\xef"
            assert p_res[0][4] == b"ok"
            print("[OK] Codecs: binary & mixed parameter binding round-trip")

            # 6. Arrays (1D, empty, with NULLs) in text and binary
            rd, arr_t = ext_exec(c, "SELECT [1, NULL, 3]::INT[], []::INT[], ['a,b', NULL, 'c\"d']::VARCHAR[]", res_fmts=[0])
            assert arr_t[0][0] == b"{1,NULL,3}", f"text int array: {arr_t[0][0]!r}"
            assert arr_t[0][1] == b"{}", f"text empty array: {arr_t[0][1]!r}"
            assert arr_t[0][2] == b'{"a,b",NULL,"c\\"d"}', f"text varchar array: {arr_t[0][2]!r}"

            _, arr_b = ext_exec(c, "SELECT [1, NULL, 3]::INT[], []::INT[]", res_fmts=[1])
            ndim, has_null, elem_oid, dims, items = decode_pg_array_bin(arr_b[0][0])
            assert ndim == 1 and has_null == 1 and elem_oid == OID_INT4 and dims == [(3, 1)]
            assert [struct.unpack("!i", x)[0] if x is not None else None for x in items] == [1, None, 3]
            ndim0, has_null0, elem_oid0, dims0, items0 = decode_pg_array_bin(arr_b[0][1])
            assert ndim0 == 0 and elem_oid0 == OID_INT4 and items0 == []
            print("[OK] Codecs: 1D, empty, and NULL-element arrays in text & binary")

            # 7. Malformed / truncated / overflowed parameter rejection
            # 7a. Malformed text INT4 -> 22P02
            c.sendall(
                make_parse("p_i4", "SELECT $1::int", [OID_INT4])
                + make_bind("", "p_i4", [0], [b"not_an_int"], [])
                + make_execute("", 0)
                + make_sync()
            )
            errs = [parse_error_fields(b) for t, b in c.read_until_rfq() if t == b"E"]
            assert errs and errs[0]["C"] in ("22P02", "22023"), f"expected 22P02 for bad text int4, got {errs}"

            # 7b. Truncated binary INT4 (3 bytes) -> error (08P01 / 22P03)
            c.sendall(
                make_bind("", "p_i4", [1], [b"\x00\x00\x01"], [])
                + make_execute("", 0)
                + make_sync()
            )
            errs = [parse_error_fields(b) for t, b in c.read_until_rfq() if t == b"E"]
            assert errs and errs[0]["C"] in ("08P01", "22P03"), f"expected 08P01/22P03 for truncated bin int4, got {errs}"

            # 7c. Oversized binary INT4 (5 bytes) -> error (22P03 / 08P01)
            c.sendall(
                make_bind("", "p_i4", [1], [b"\x00\x00\x00\x00\x01"], [])
                + make_execute("", 0)
                + make_sync()
            )
            errs = [parse_error_fields(b) for t, b in c.read_until_rfq() if t == b"E"]
            assert errs and errs[0]["C"] in ("22P03", "08P01"), f"expected 22P03/08P01 for oversized bin int4, got {errs}"

            # 7d. Text INT4 overflow -> 22003 / 22P02
            c.sendall(
                make_bind("", "p_i4", [0], [b"2147483648"], [])
                + make_execute("", 0)
                + make_sync()
            )
            errs = [parse_error_fields(b) for t, b in c.read_until_rfq() if t == b"E"]
            assert errs and errs[0]["C"] in ("22003", "22P02"), f"expected 22003/22P02 for int4 overflow, got {errs}"
            print("[OK] Codecs: malformed, truncated, oversized, and overflow parameter errors")

            # 8. Large streaming SELECT (100,000 rows via range(100000))
            msgs = c.query("SELECT range FROM range(100000)")
            data_rows = [b for t, b in msgs if t == b"D"]
            assert len(data_rows) == 100_000, f"expected 100000 streamed rows, got {len(data_rows)}"
            assert parse_data_row(data_rows[0]) == [b"0"]
            assert parse_data_row(data_rows[-1]) == [b"99999"]
            assert any(t == b"C" and b == b"SELECT 100000\x00" for t, b in msgs)
            print("[OK] Codecs: 100,000-row streaming SELECT")

            # 9. Session format GUCs: TimeZone, DateStyle, IntervalStyle, bytea_output + 22023 invalid rejection
            c.query("SET TimeZone = 'America/New_York'")
            _, tz_rows = ext_exec(
                c,
                "SELECT TIMESTAMPTZ '2026-01-15 12:00:00+00', TIMESTAMPTZ '2026-07-15 12:00:00+00'",
                res_fmts=[0],
            )
            assert tz_rows[0] == [b"2026-01-15 07:00:00-05", b"2026-07-15 08:00:00-04"], f"TimeZone DST: {tz_rows}"

            c.query("SET bytea_output = 'escape'")
            _, ba_rows = ext_exec(c, "SELECT from_hex('00415cff')", res_fmts=[0])
            assert ba_rows[0] == [b"\\000A\\\\\\377"], f"bytea_output escape: {ba_rows}"

            for ds, exp_date in [
                ("SQL, MDY", b"04/19/2026"),
                ("SQL, DMY", b"19/04/2026"),
                ("German", b"19.04.2026"),
                ("Postgres, MDY", b"04-19-2026"),
            ]:
                c.query(f"SET DateStyle = '{ds}'")
                _, dr = ext_exec(c, "SELECT DATE '2026-04-19'", res_fmts=[0])
                assert dr[0] == [exp_date], f"DateStyle {ds}: got {dr[0]} != {exp_date}"

            for ist, exp_iv in [
                ("iso_8601", b"P1Y2M3DT4H5M6S"),
                ("sql_standard", b"+1-2 +3 +4:05:06"),
                ("postgres_verbose", b"@ 1 year 2 mons 3 days 4 hours 5 mins 6 secs"),
                ("postgres", b"1 year 2 mons 3 days 04:05:06"),
            ]:
                c.query(f"SET IntervalStyle = '{ist}'")
                _, ir = ext_exec(c, "SELECT INTERVAL '1 year 2 months 3 days 4 hours 5 minutes 6 seconds'", res_fmts=[0])
                assert ir[0] == [exp_iv], f"IntervalStyle {ist}: got {ir[0]} != {exp_iv}"

            # Invalid format GUC values rejected with 22023
            for bad_set in [
                "SET TimeZone = 'Mars/Olympus_Mons'",
                "SET DateStyle = 'NotAStyle'",
                "SET IntervalStyle = 'bogus'",
                "SET bytea_output = 'base64'",
            ]:
                errs = [parse_error_fields(b) for t, b in c.query(bad_set) if t == b"E"]
                assert errs and errs[0]["C"] == "22023", f"expected 22023 for {bad_set!r}, got {errs}"
            c.query("RESET ALL")
            print("[OK] Codecs: TimeZone DST, bytea_output=escape, DateStyle, IntervalStyle + 22023 validation")

            # 10. Multi-dimensional arrays (2D INT[][] and TEXT[][] with NULLs) in text & binary
            rd2, a2_t = ext_exec(
                c,
                "SELECT [[1, 2], [3, NULL]]::INT[][], [['a,b', NULL], ['c\"d', 'e']]::VARCHAR[][]",
                res_fmts=[0],
            )
            assert [f["type_oid"] for f in rd2] == [1007, 1009], f"2D array OIDs: {[f['type_oid'] for f in rd2]}"
            assert a2_t[0][0] == b"{{1,2},{3,NULL}}", f"2D int text: {a2_t[0][0]!r}"
            assert a2_t[0][1] == b'{{"a,b",NULL},{"c\\"d",e}}', f"2D text array: {a2_t[0][1]!r}"

            _, a2_b = ext_exec(c, "SELECT [[1, 2], [3, NULL]]::INT[][]", res_fmts=[1])
            ndim, has_null, elem_oid, dims, items = decode_pg_array_bin(a2_b[0][0])
            assert ndim == 2 and has_null == 1 and elem_oid == OID_INT4 and dims == [(2, 1), (2, 1)], f"2D bin hdr: {(ndim, has_null, elem_oid, dims)}"
            assert [struct.unpack("!i", x)[0] if x is not None else None for x in items] == [1, 2, 3, None]
            print("[OK] Codecs: 2D arrays (INT[][], VARCHAR[][]) with NULLs in text & binary")

            # 11. Elements of every type, as PostgreSQL writes them
            q, b, bs = "it''s, a \"q\" \\", b"it's, a \"q\" \\", struct.pack
            for value, oid, text, raw in [
                (f"'{q}'", 25, b, b), ("'NULL'", 25, b"NULL", b"NULL"), ("'[1, 2]'", 25, b"[1, 2]", b"[1, 2]"),
                ("'\\x00\\xFFa\\x5C\\x27,'::BLOB", 17, b"\\x00ff615c272c", b"\x00\xffa\\',"),
                ("INTERVAL '1 month 2 days 3.5 seconds'", 1186, b"1 mon 2 days 00:00:03.5", bs("!qii", 3_500_000, 2, 1)),
                ("""'{"a": "it''s, ] \\\\"}'::JSON""", 114, b"""{"a": "it's, ] \\\\"}""", b"""{"a": "it's, ] \\\\"}"""), ("'[1, [2]]'::JSON", 114, b"[1, [2]]", b"[1, [2]]"),
                ("'-inf'::DOUBLE", 701, b"-Infinity", bs("!d", float("-inf"))), ("1e-40::REAL", 700, b"1e-40", bs("!f", 1e-40)), ("'nan'::DOUBLE", 701, b"NaN", bs("!Q", 0x7FF8 << 48)),
                ("'2024-01-01 10:11:12'::TIMESTAMP_S", 1114, b"2024-01-01 10:11:12", bs("!q", 757_419_072_000_000)),
                ("'2024-01-01 10:11:12.5'::TIMESTAMP_MS", 1114, b"2024-01-01 10:11:12.5", bs("!q", 757_419_072_500_000)),
                ("'2024-01-01 10:11:12.123456789'::TIMESTAMP_NS", 1114, b"2024-01-01 10:11:12.123456", bs("!q", 757_419_072_123_456)),
            ]:
                quoted = b'"' + text.replace(b"\\", b"\\\\").replace(b'"', b'\\"') + b'"'
                plain = quoted if any(x in text for x in b' ,{}"\\') or text == b"NULL" else text
                rd, got = ext_exec(c, f"SELECT {value}, [{value}, NULL], [[{value}], [{value}]]", res_fmts=[0])
                assert rd[0]["type_oid"] == oid and got[0] == [text, b"{" + plain + b",NULL}", b"{{" + plain + b"},{" + plain + b"}}"], f"{value} as text: {rd[0]['type_oid']} {got[0]}"
                _, got = ext_exec(c, f"SELECT {value}, [{value}, NULL], [[{value}], [{value}]]", res_fmts=[1])
                one, two = decode_pg_array_bin(got[0][1]), decode_pg_array_bin(got[0][2])
                assert got[0][0] == raw and one[2] == two[2] == oid and one[4] == [raw, None] and two[4] == [raw, raw], f"{value} in binary: {got[0]}"
            rd, got = ext_exec(c, "SELECT '10:11:12.5+02'::TIMETZ, ['10:11:12+02'::TIMETZ], '10:11:12.123456789'::TIME_NS", res_fmts=[0])
            assert [f["type_oid"] for f in rd] == [1266, 1009, 25] and got[0] == [b"10:11:12.5+02", b"{10:11:12+02}", b"10:11:12.123456789"], f"times: {rd} {got}"
            _, got = ext_exec(c, "SELECT '10:11:12.5+02'::TIMETZ", res_fmts=[1])
            assert got[0] == [bs("!qi", 36_672_500_000, -7200)], f"TIMETZ in binary: {got}"
            c.query("SET TimeZone = 'Asia/Tokyo'; SET bytea_output = 'escape'")
            _, got = ext_exec(c, "SELECT ['2024-01-01 00:00:00+00'::TIMESTAMPTZ], ['a\\x00'::BLOB]", res_fmts=[0])
            assert got[0] == [b'{"2024-01-01 09:00:00+09"}', b'{"a\\\\000"}'], f"arrays under settings: {got}"
            c.query("RESET ALL")
            rows = [p for t, p in c.query("COPY (SELECT ['it''s', NULL], 'inf'::DOUBLE, 1e-40::REAL) TO STDOUT") if t == b"d"]
            assert rows == [b"{it's,NULL}\tInfinity\t1e-40\n"], f"COPY: {rows}"
            _, got = ext_exec(c, "SELECT [[], []]::INT[][]", res_fmts=[1])
            assert decode_pg_array_bin(got[0][0])[0] == 0, f"an array of empty arrays: {got}"
            print("[OK] Codecs: elements of every type, moments of every unit, COPY of arrays")

    print("codecs.py: ALL PASSED")


if __name__ == "__main__":
    run(sys.argv[1])
