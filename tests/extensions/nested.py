"""Native packed lists, structs and maps, from the public C header through SQL."""

from struct import pack

from check import cli


def descriptors(binary, path):
    short = cli(binary, f"{path}=short")("select 1", error="invalid extension descriptor size")
    if "nested close:" in short.stderr:
        raise AssertionError("used a callback from a truncated descriptor")
    for config, error in [
        ("legacy", "invalid nested extension type"), ("empty", "nested extension type table"),
        ("many", "nested extension type table"), ("null-types", "nested extension type table"),
        ("null-fields", "nested extension type descriptor"), ("kind", "nested extension type descriptor"),
        ("list", "nested extension type descriptor"), ("map", "nested extension type descriptor"),
        ("struct", "nested extension type descriptor"), ("unnamed", "struct field name"),
        ("blank", "struct field name"), ("repeated", "duplicate struct field"),
        ("cycle", "cycle"), ("self", "cycle"), ("deep", "depth 32"), ("expanded", "4096 nodes"),
        ("missing", "invalid nested extension type"), ("unused", "invalid nested extension type"),
        ("result", "invalid nested extension type"), ("column", "invalid nested extension type"),
        ("raw", "unsupported extension type"),
    ]:
        cli(binary, f"{path}={config}", lifecycle=("nested",))("select 1", error=error)
    value = "[" * 32 + "1::bigint" + "]" * 32
    cli(binary, f"{path}=max-depth", lifecycle=("nested",))(
        f"select nest_echo({value})" + "[1]" * 32, [(1,)])

    # The second module reuses tag zero for BOOLEAN[]. Its tag one names
    # the same BIGINT[] as the first module's tag zero.
    both = ("nested", "second")
    cli(binary, path, f"{path}=other", lifecycle=both)(
        "select nest_echo([true])[1] as b, nest_echo([8::bigint])[1] as n", [(True, 8)])
    cli(binary, path, f"{path}=duplicate", lifecycle=both)(
        "select 1", error="duplicate extension function nest_echo")


def scalars(run):
    run("select typeof(nest_echo([1])) as t, nest_echo([1, null, -3])[3] as n, "
        "nest_echo(['café', '', null])[1] as s, nest_echo(['x', null])[2] is null as missing, "
        "length(nest_echo([]::bigint[])) as empty, nest_echo(null::varchar[]) is null as absent",
        [("BIGINT[]", -3, "café", True, 0, True)])
    run("select nest_echo(null)", error="ambiguous call to nest_echo")
    run("select nest_echo([true])", error="no overload of nest_echo")
    run("select nest_echo({'label': 'x', 'other': [1::bigint]})", error="no overload of nest_echo")
    run("select nest_echo({'items': [1::bigint], 'label': 'x'})", error="no overload of nest_echo")
    run("select nest_echo(map(['a','b'], [[7::bigint], null]))['a'][1] as n, "
        "nest_echo(map(['a','b'], [[7::bigint], null]))['b'] is null as missing", [(7, True)])
    run("select nest_echo(r).label as name, nest_echo([r, null])[1].items[2] as value, "
        "nest_echo(map(['a'], [[r, null]]))['a'][2] is null as missing, "
        "nest_echo(map(['a'], [[r, null]]))['a'][1].items[1] as n "
        "from (select {'label':'tea', 'items':[5::bigint, -7]} as r)", [("tea", -7, True, 5)])
    # Variable-length strings and NULLs in several parallel batches.
    run("select count(xs), sum(length(xs[1])), count(xs[2]) from "
        "(select nest_echo(case when i % 5 <> 0 then [i::varchar, null] end) as xs from range(18001) t(i))",
        [(14400, sum(len(str(i)) for i in range(18001) if i % 5), 0)])


def word(n):
    return pack("<q", n)


def wide(n):
    return n.to_bytes(16, "little", signed=True)


def counted(data):
    return pack("<I", len(data)) + data


def leaves(run):
    # Compare both directions with independently encoded values. In particular
    # nested UBIGINT occupies two words, UHUGEINT flips its high bit and a
    # negative interval component borrows from the word above it.
    fields = [
        ("b", "true", word(1)),
        ("i", "-11::bigint", word(-11)),
        ("d", "1.25::double", pack("<d", 1.25)),
        ("s", "'café'", counted("café".encode())),
        ("j", "42::integer", word(42)),
        ("u", "18446744073709551615::ubigint", wide(2**64 - 1)),
        ("bin", "unhex('00ff')", counted(b"\x00\xff")),
        ("tiny", "(-128)::tinyint", word(-128)),
        ("small", "(-32768)::smallint", word(-32768)),
        ("ut", "255::utinyint", word(255)),
        ("us", "65535::usmallint", word(65535)),
        ("ui", "4294967295::uinteger", word(2**32 - 1)),
        ("f", "2.5::float", pack("<d", 2.5)),
        ("dt", "date '1969-12-31'", word(-1)),
        ("tm", "time '01:02:03.000004'", word(3723000004)),
        ("ts", "timestamp '1969-12-31 23:59:59.999999'", word(-1)),
        ("tz", "'1970-01-01 01:00:00.123456+01'::timestamptz", word(123456)),
        ("ns", "'1969-12-31 23:59:59.999999999'::timestamp_ns", word(-1)),
        ("zn", "'1970-01-01 00:00:00.123456789+00'::timestamptz_ns", word(123456789)),
        ("id", "'00112233-4455-6677-8899-aabbccddeeff'::uuid", counted(bytes(range(0, 256, 17)))),
        ("h", f"'{-2**100}'::hugeint", wide(-2**100)),
        ("uh", f"'{2**128 - 1}'::uhugeint", wide(2**127 - 1)),
        ("iv", "interval '3 months -2 days -10 microseconds'", wide((3 << 96) - (2 << 64) - 10)),
        ("lo", "'-999.99'::decimal(5,2)", word(-99999)),
        ("hi", "'123456789012345.678901'::decimal(38,6)", wide(123456789012345678901)),
    ]
    row = "{" + ", ".join(f"'{k}': {sql}" for k, sql, _ in fields) + "}"
    raw = b"".join(b"\x01" + data for _, _, data in fields).hex()
    run(f"select hex(nest_pack({row}))", [(raw.upper(),)])
    comparisons = ", ".join(f'typeof(x."{k}") = typeof({sql}) and '
                            f'x."{k}"::varchar = ({sql})::varchar as "same_{k}"' for k, sql, _ in fields)
    run(f"select {comparisons} from (select nest_unpack(unhex('{raw}')) as x)", [(True,) * len(fields)])
    # Only the offending field is non-NULL. The others still require markers.
    for name, data in [
        ("b", word(2)), ("tiny", word(128)), ("u", wide(2**64)), ("s", counted(b"\xff")),
        ("f", pack("<d", 1e100)), ("tm", word(86400000001)), ("id", counted(b"x" * 15)),
        ("lo", word(100000)), ("hi", wide(-10**38)),
    ]:
        bad = b"".join(b"\x01" + data if k == name else b"\0" for k, _, _ in fields)
        run(f"select nest_unpack(unhex('{bad.hex()}'))", error="invalid nested extension result")


def malformed(run):
    pair = b"\x01" + counted(b"x") + b"\0"
    for fn, raw in [
        ("list", b"\x01\0"), ("list", pack("<I", 2**32 - 1)), ("list", pack("<IB", 1, 2)),
        ("list", pack("<IB", 1, 1) + bytes(7)), ("list", bytes(5)),
        ("map", pack("<I", 1) + b"\0\0"), ("map", pack("<I", 2) + pair * 2),
        ("map", pack("<I", 1) + pair[:-1] + b"\x01\xff\xff\xff\xff"),
        ("keys", pack("<IBdBBdB", 2, 1, 0.0, 0, 1, -0.0, 0)),
    ]:
        run(f"select nest_{fn}(unhex('{raw.hex()}'))", error="invalid nested extension result")
    run("select try(nest_list(unhex(x)))[1] from (values (1,'01000000010700000000000000'), "
        "(2,'0100000002')) t(i,x) order by i", [(7,), (None,)])


def aggregates(run, configured):
    run("select nest_sum([i])[1] from range(0) t(i)", [(None,)])
    run("select nest_sum([null::bigint]) is null from range(9)", [(True,)])
    run("select i % 2 as k, nest_echo(nest_sum(nest_echo([i, null, -1])) filter (where i % 7 <> 0))[1] "
        "from range(18007) t(i) group by i % 2 order by k",
        [(k, sum(i - 1 for i in range(k, 18007, 2) if i % 7)) for k in range(2)])
    run("select k, count(*) as n, nest_echo(nest_sum(xs))[1] as total from "
        "(select i % 3 as k, nest_echo([i,null]) as xs from range(9009) t(i)) q "
        "group by grouping sets ((k),()) order by k nulls last",
        [(k, 3003, sum(range(k, 9009, 3))) for k in range(3)] + [(None, 9009, sum(range(9009)))])
    run("select i, (select nest_sum([j, null])[1] from range(2) t(j) where j=o.i) as total "
        "from range(3) o(i) order by i", [(0, 0), (1, 1), (2, None)])
    run("select i, nest_sum(xs)[1] as total, sum(seq) as n from range(4) t(i), "
        "nest_rows(nest_echo([i, null, 2::bigint])) group by i order by i",
        [(i, 2*i + 4, 3) for i in range(4)])
    run("select unnest(xs) as x from (select nest_sum([i]) as xs from range(12) t(i) "
        "group by i % 2) order by x", [(30,), (36,)])
    run("with q as materialized (select i%2 as k, list(i) as xs from range(5000) t(i) group by 1) "
        "select nest_sum(nest_echo(xs))[1] as total from q", [(sum(range(5000)),)])
    configured("final")("select nest_sum([i]) from range(5) t(i)", error="invalid nested extension result")


def tables(run, configured):
    def counts(p, released, fetched):
        expected = f"nested close: 0 live, {released} released, 1 open, {fetched} fetch, 1 destroy"
        if expected not in p.stderr:
            raise AssertionError(f"{p.args!r}\nexpected {expected!r}\n{p.stderr}")

    counts(run("select xs[1], xs[2], seq from nest_rows([42::bigint, null]) order by seq",
               [(42, None, 1), (42, None, 2)]), 2, 3)
    run("select seq, xs is null from nest_rows(null::bigint[]) order by seq", [(1, True), (2, True)])
    run("select i, seq, nest_echo(xs)[1], length(xs) from "
        "(select i, case when i > 0 then [i, null] end as arr from range(3) t(i)) l, "
        "lateral nest_rows(l.arr) r order by i, seq",
        [(i, seq, i or None, 2 if i else None) for i in range(3) for seq in (1, 2)])
    # The second batch has a malformed list. LIMIT must stop before it,
    # whereas count(*) must validate even the unprojected list.
    bad = configured("table")
    counts(bad("select seq from nest_rows([9::bigint]) limit 1", [(1,)]), 1, 1)
    counts(bad("select count(*) from nest_rows([9::bigint])", error="invalid nested extension result"), 2, 2)


def checks(binary, path):
    def configured(config):
        return cli(binary, f"{path}={config}", lifecycle=("nested",))

    descriptors(binary, path)
    run = configured("")
    scalars(run)
    leaves(run)
    malformed(run)
    aggregates(run, configured)
    tables(run, configured)
