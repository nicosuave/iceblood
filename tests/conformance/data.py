"""The columns, layouts and rows that `writes.py` and `foreign.py` fill their tables with, and the filters that they read them by."""

# name, type for iceblood and DuckDB. The first ones are those that Spark has too.
COMMON = [('k', 'bigint'), ('g', 'int'), ('b', 'boolean'), ('i', 'int'), ('n', 'bigint'), ('r', 'float'), ('f', 'double'), ('d9', 'decimal(9,2)'), ('d18', 'decimal(18,4)'), ('d38', 'decimal(38,10)'), ('day', 'date'), ('ts', 'timestamp'), ('tz', 'timestamptz'),
          ('s', 'varchar'), ('x', 'blob'), ('st', 'struct(a int, b varchar, c struct(d double))'), ('l', 'int[]'), ('m', 'map(varchar, bigint)'), ('ls', 'struct(u bigint, v varchar)[]')]
WIDE = COMMON + [('t', 'time'), ('u', 'uuid')]
LAYOUTS = {'plain': ('', COMMON), 'g': ('g', COMMON), 'hash': ('bucket(4, k), truncate(2, s)', COMMON), 'time': ('day(ts), g', COMMON), 'units': ('year(day), hour(tz)', COMMON), 'real': ('f', COMMON), 'decimal': ('bucket(3, d18), truncate(50, i)', COMMON),
           'wide': ('', WIDE), 'uuid': ('bucket(3, u), t', WIDE), 'text': ('s', COMMON), 'bytes': ('truncate(1, x), b', COMMON),
           'ranked': ('', COMMON), 'worded': ('g', COMMON), 'floated': ('', COMMON)}
# How the rows of these layouts' files are sorted.
SORTED = {'ranked': 'n desc nulls last, k asc nulls first', 'worded': 's asc nulls first, k asc nulls first', 'floated': 'f asc nulls first, k desc nulls last'}


def rows(a, b):
    """Rows `a` to `b`, with the values at which statistics go wrong: nulls, NaN, both zeros, infinities, ends of types, long and odd texts."""
    return f"""select k::bigint k, case when k % 7 = 0 then null else (k % 4)::int end g, case k % 3 when 0 then true when 1 then false end b,
      case k % 11 when 0 then null when 1 then 2147483647 when 2 then (-2147483648)::int else (k * 37 % 1000 - 500)::int end i, case k % 13 when 0 then null when 1 then 9223372036854775807 when 2 then (-9223372036854775807 - 1)::bigint else k * 1000003 end n,
      case k % 9 when 0 then null when 1 then 'nan'::float when 2 then '-0.0'::float when 3 then 0::float when 4 then '-inf'::float else (k / 8)::float end r,
      case k % 10 when 0 then null when 1 then 'nan'::double when 2 then '-0.0'::double when 3 then 0::double when 4 then 'inf'::double else (k % 3) / 4 end f,
      case when k % 8 = 0 then null else (k % 2 * 2 - 1) * (k * 12.34 % 9999999.99) end::decimal(9,2) d9, case when k % 9 = 0 then null else (k * -7.0001) end::decimal(18,4) d18,
      case k % 6 when 0 then null when 1 then 9999999999999999999999999999.9999999999 when 2 then -9999999999999999999999999999.9999999999 else k * 0.0000000001 end::decimal(38,10) d38,
      case when k % 12 = 0 then null else date '1969-12-20' + (k * 5 % 40)::int end "day", case when k % 10 = 5 then null else timestamp '1969-12-31 22:00:00.000001' + interval (k * 7 % 90) hour end ts,
      case when k % 10 = 6 then null else timestamptz '1969-12-31 20:59:59.999999+00' + interval (k * 3 % 50) hour end tz,
      case k % 9 when 0 then null when 1 then '' when 2 then repeat('zé', 25) when 3 then repeat(chr(1114111), 20) when 4 then 'a/b=c %2F' when 5 then 'null' else 's' || (k % 5) end s,
      case k % 6 when 0 then null when 1 then ''::blob when 2 then '\\xFF\\xFF\\xFF\\xFF\\xFF\\xFF\\xFF\\xFF\\xFF\\xFF\\xFF\\xFF\\xFF\\xFF\\xFF\\xFF\\xFF\\xFF'::blob when 3 then '\\x00\\x01'::blob else ('b' || (k % 7))::blob end x,
      case when k % 5 = 0 then null else {{'a': case when k % 3 = 0 then null else k::int end, 'b': 'b' || (k % 4), 'c': case when k % 4 = 0 then null else {{'d': k / 2}} end}} end st,
      case k % 5 when 0 then null when 1 then []::int[] when 2 then [null, k::int]::int[] else [k::int, 1, 2] end l, case k % 4 when 0 then null when 1 then map([]::varchar[], []::bigint[]) else map(['a', 'k' || k], [k, null]::bigint[]) end m,
      case k % 4 when 0 then null when 1 then [] when 2 then [null, {{'u': k, 'v': null}}] else [{{'u': k, 'v': 'v' || k}}, {{'u': null, 'v': ''}}] end::struct(u bigint, v varchar)[] ls,
      case when k % 7 = 3 then null else time '23:59:59.999999' - interval (k * 11 % 1400) minute end t, case when k % 7 = 4 then null else ('00000000-0000-4000-8000-' || lpad((k * 7919 % 100000)::varchar, 12, 'f'))::uuid end u
      from range({a}, {b}) z(k)"""


def text(columns):
    """The columns, name and DuckDB's type of each, as texts that are equal for equal values."""
    # iceblood has one zero (docs/functions.md), and PyIceberg 0.12 reads a null list of structs as an empty one, from its own files too. Trino writes the
    # entries of a map in any order.
    return ', '.join(f'cast({c} + 0.0::float as varchar)' if y in ('FLOAT', 'DOUBLE') else f"coalesce(cast({c} as varchar), '[]')" if y.startswith('STRUCT') and y.endswith('[]') else f'cast(list_sort(map_entries({c})) as varchar)' if y.startswith('MAP') else f'cast({c} as varchar)' for c, y in columns)


EDGES = {'k': ['0', '100', '199', '-1'], 'g': ['0', '1', '3', '4'], 'b': ['true', 'false'], 'i': ['2147483647', '-2147483648', '0', '-7', '37'], 'n': ['9223372036854775807', '(-9223372036854775807 - 1)', '4000012'], 'r': ["'nan'::float", "'-inf'::float", '0::float', '2.5::float'],
         'f': ["'nan'::double", "'inf'::double", '0::double', '0.5::double'], 'd9': ['-12.34', '24.68', '0'], 'd18': ['-14.0002', '0'], 'd38': ['9999999999999999999999999999.9999999999', '-9999999999999999999999999999.9999999999', '0.0000000004'], 'day': ["date '1970-01-01'", "date '1969-12-25'", "date '1970-01-20'"],
         'ts': ["timestamp '1970-01-01 00:00:00'", "timestamp '1969-12-31 22:00:00.000001'", "timestamp '1970-01-02 05:00:00.000001'"], 'tz': ["timestamptz '1969-12-31 23:59:59.999999+00'", "timestamptz '1970-01-01 00:00:00+00'", "timestamptz '1970-01-02 00:00:00+00'"],
         's': ["''", "'s1'", "'a/b=c %2F'", "repeat('zé', 25)", "repeat('zé', 8)", 'repeat(chr(1114111), 20)', "'null'"], 'x': ["''::blob", "'\\xFF\\xFF\\xFF\\xFF\\xFF\\xFF\\xFF\\xFF\\xFF\\xFF\\xFF\\xFF\\xFF\\xFF\\xFF\\xFF\\xFF\\xFF'::blob", "'\\x00\\x01'::blob", "'b3'::blob"],
         't': ["time '23:59:59.999999'", "time '12:00:00'"], 'u': ["'00000000-0000-4000-8000-fffffff07919'::uuid"]}
ALIAS = {'s': 'words'}


def filters(names):
    """One statement that counts the rows of `{t}` for each filter that statistics, partitions and dictionaries can prune by."""
    fs = []
    for c, vs in EDGES.items():
        at = c if c in names else ALIAS.get(c)
        if at not in names: continue
        fs += [f'{at} is null', f'{at} is not null'] + [f'{at} {op} {v}' for v in vs for op in (('=', '<', '>', '<=', '>=', '<>') if c != 'b' else ('=', '<>'))] + [f'{at} in ({", ".join(vs)})', f'{at} not in ({vs[0]})']
        if c == 's': fs += [f"{at} like 's%'", f"{at} like 'zé%'", f"starts_with({at}, 'a/')", f"{at} not like 's%'"]
    for p, x in (('st', 'st.a > 50'), ('st', "st.b = 'b1'"), ('st', 'st.c.d <= 3'), ('st', 'st is null'), ('st', 'st.a is null'), ('l', 'l is null'), ('m', 'm is null')):
        if p in names: fs.append(x)
    return fs, ' union all '.join(f"select {i} i, count(*) c, sum(k) k from {{t}} where {f}" for i, f in enumerate(fs)) + ' order by 1'


def orders(names):
    """Statements that read `{t}` in an order, which files that are sorted already may answer without a sort. The k-th calls its column `ok`."""
    out = []; has = [c if c in names else ALIAS.get(c) for c in ('k', 'n', 's', 'f', 'g', 'ts', 'd18', 'r', 'day')]
    for i, c in enumerate(c for c in has if c in names):
        for j, (way, back) in enumerate((('asc', 'desc'), ('desc', 'asc'))):
            for nulls, last in (('first', 'last'), ('last', 'first')):
                for k in (f'k {way} nulls {nulls}', f'k {back} nulls {last}')[:1 if c == 'k' else 2]:
                    out.append(f"select k o{len(out)} from {{t}} order by {c} {way} nulls {nulls}{', ' + k if c != 'k' else ''}{('', ' limit 7', ' limit 50')[(i + j + len(out)) % 3]}")
    return out
