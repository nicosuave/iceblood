"""Exercise native type binding, vector encodings and result validation."""

from decimal import Decimal

from check import cli


def round_trips(run):
    # test_all_types gives the low endpoint, high endpoint and NULL of each type.
    # Compare the text too, so equivalent durations with different fields cannot pass.
    fields = ("tinyint smallint utinyint usmallint uint hugeint uhugeint float date time "
              "timestamp timestamp_tz timestamp_ns timestamp_tz_ns uuid interval "
              "dec_4_1 dec_18_6 dec38_10").split()
    checks = [
        f'typeof(rich_echo("{f}")) = typeof("{f}") and '
        f'(rich_echo("{f}")::varchar is not distinct from "{f}"::varchar) as "same_{f}"'
        for f in fields
    ]
    run("select " + ", ".join(checks) + " from test_all_types()", [(True,) * len(fields)] * 3)
    run("select typeof(rich_echo(1.23)) as p, typeof(rich_echo(1::decimal(38,0))) as q, "
        "typeof(rich_echo(1::decimal(38,6))) as r, typeof(rich_echo(1.123456)) as s",
        [("DECIMAL(5,2)", "DECIMAL(38,0)", "DECIMAL(38,6)", "DECIMAL(18,6)")])
    # The parallel HUGEINT overload must gather both limbs in row order.
    run("select count(*) from (select (i-4000)::hugeint * '18446744073709551619'::hugeint as x "
        "from range(9001) t(i)) where rich_echo(x) = x", [(9001,)])
    run("select rich_echo(null)", error="ambiguous call")
    run("select rich_echo([1])", error="no overload")

    # A symmetric conversion error on input and output could pass a round trip.
    run("select rich_ticks('1969-12-31 23:59:59.999999'::timestamp) as t, "
        "rich_ticks('1970-01-01 01:00:00.123456+01'::timestamptz) as z, "
        "rich_ticks('1969-12-31 23:59:59.999999999'::timestamp_ns) as ns, "
        "rich_ticks('1970-01-01 00:00:00.123456789+00'::timestamptz_ns) as zn, "
        "rich_raw_date(-1)::varchar as d, rich_raw_time(1)::varchar as tm",
        [(-1, 123456, -1, 123456789, "1969-12-31", "00:00:00.000001")])
    run("select rich_interval(interval '3 months -2 days -10 microseconds')::varchar = "
        "(interval '-2 months 3 days -5 microseconds')::varchar", [(True,)])
    run("select rich_unsigned_bits(0::uhugeint) as lo, "
        f"rich_unsigned_bits('{2**128 - 1}'::uhugeint) as hi, rich_unscaled('-999.99'::decimal(5,2)) as d, "
        "rich_raw_uuid(unhex('00112233445566778899aabbccddeeff'))::varchar as u",
        [(0, -1, -99999, "00112233-4455-6677-8899-aabbccddeeff")])
    run("select rich_raw_date(-2147483647)::varchar as past, rich_raw_date(2147483647)::varchar as future, "
        f"rich_raw_large('{-2**64}'::hugeint)::varchar as n, rich_raw_large('{2**64}'::hugeint)::varchar as p",
        [("-infinity", "infinity", str(-2**64), str(2**64))])
    run("select rich_raw_float(16777217::double)::double as rounded, "
        "isnan(rich_raw_float('nan'::double)) as nan, isinf(rich_raw_float('inf'::double)) as inf",
        [(16777216, True, True)])


def aggregates(run):
    run("select rich_sum(i) from range(3) t(i)", [(3,)])
    run("select rich_sum(i) from range(0) t(i)", [(None,)])
    # Two groups cross the batch boundary. Skip a NULL in each group and
    # carry through the low limb while combining negative unscaled sums.
    value = "-123456789012345.678901"
    run(f"select i % 2 as k, rich_sum(rich_echo(case when i >= 2 then '{value}'::decimal(38,6) end))"
        " filter (where i < 18005)::varchar as s from range(18007) t(i) group by i % 2 order by k",
        [(k, str(Decimal(value) * len(range(2 + k, 18005, 2)))) for k in range(2)])
    run("select rich_sum('50000000000000000000000000000000'::decimal(38,6)) from range(2)",
        error="out-of-range DECIMAL")


def invalid_results(run):
    for kind, value in [
        ("tinyint", -129), ("smallint", 32768), ("utinyint", -1), ("usmallint", 65536),
        ("uinteger", 2**32), ("date", -(2**31)), ("time", 86400000001), ("float", "1e100"),
    ]:
        run(f"select rich_raw_{kind}({value})", error=f"out-of-range {kind}")
    run("select rich_raw_uuid(unhex('00112233445566778899aabbccddee'))", error="invalid UUID")
    run("select try(rich_raw_tinyint(i)) from range(126, 130) t(i) order by i",
        [(126,), (127,), (None,), (None,)])
    run("select rich_raw_small(-99999)::varchar as lo, rich_raw_small(99999)::varchar as hi, "
        f"rich_raw_large('{-10**38 + 1}'::hugeint)::varchar as n, "
        f"rich_raw_large('{10**38 - 1}'::hugeint)::varchar as p",
        [("-999.99", "999.99", str(-10**38 + 1), str(10**38 - 1))])
    for name, values in [("small", [-100000, 100000]), ("large", [-2**127, -10**38, 10**38])]:
        for value in values:
            run(f"select rich_raw_{name}('{value}'::hugeint)", error="out-of-range DECIMAL")


def checks(binary, path):
    run = cli(binary, path)
    round_trips(run)
    aggregates(run)
    invalid_results(run)
    for config in ("zero", "precision", "scale", "extra"):
        cli(binary, f"{path}={config}")("select 1", error="unsupported extension type")
