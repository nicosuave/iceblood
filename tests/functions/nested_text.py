"""nested_text.py BIN SEED N: puts random values, alone, inside lists, structs, maps, variants and JSON, through what makes text of them or compares them:
casts, concat, format, JSON functions, string_agg, list functions, aggregates. Every query runs in a session with its own time zone, also in DuckDB.
Prints each difference that isn't `known`, and what only iceblood refuses. JSON[] cast to JSON has other spaces in DuckDB, so spaces after commas aren't compared there."""
import collections, csv, io, random, re, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
import duckdb

BIN, SEED, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(SEED); C = R.choice
TIMES = ['2024-03-10 02:30:00', '2024-07-01 23:15:30.25', '2024-11-03 01:30:00', '1969-12-31 23:59:59', '2024-01-31 00:00:00', '2000-02-29 12:00:00.123456']
ZONES = ['America/New_York', 'Asia/Kathmandu', 'Europe/Berlin', 'UTC']
TEXTS = ["''", "' a'", "'a b'", "'a, b'", "'null'", "'NULL'", "'it''s'", "'\"q\"'", "'{x}'", "'[1]'", "'(a)'", "'a=b'", "'a:b'", "'back\\slash'", "'é😀'", "'1'", "'true'", "'a\nb'", "'\t'"]
MADE = {
    'timestamptz': lambda: f"'{C(TIMES)}{C(['+00', '-05', '+05:45', ''])}'", 'timestamp': lambda: f"'{C(TIMES)}'", 'date': lambda: f"'{C(TIMES)[:10]}'",
    'time': lambda: f"'{C(TIMES)[11:]}'", 'timetz': lambda: f"'{C(TIMES)[11:]}{C(['+00', '-05', ''])}'", 'timestamptz_ns': lambda: f"'{C(TIMES)}+00'",
    'timestamp_ns': lambda: f"'{C(TIMES)}'", 'timestamp_s': lambda: f"'{C(TIMES)[:19]}'",
    'interval': lambda: C(["'1 month 2 days'", "'-3 hours'", "'0 days'", "'1 year 00:00:01.5'"]),
    'integer': lambda: C(['0', '-1', '7', '2147483647']), 'utinyint': lambda: C(['0', '255']), 'hugeint': lambda: C(['0', '-170141183460469231731687303715884105728', '18446744073709551616']),
    'double': lambda: C(['0', '1.5', '-1e300', '1e15', '1e16', '0.1', '1e-5', "'nan'", "'inf'", "'-inf'"]), 'float': lambda: C(['0', '0.1', '1e10', '16777216', '3e38', "'nan'", "'-inf'"]),
    'decimal(9,2)': lambda: C(['0', '1.5', '-2.55', '1234567.89']), 'decimal(38,10)': lambda: C(['0', '0.5', '-1234567890123456789012345678.0123456789']),
    'boolean': lambda: C(['true', 'false']), 'varchar': lambda: C(TEXTS), 'blob': lambda: C(["'abc'", "'\\x00\\xFF'", "''", "'a\"b'"]), 'bit': lambda: C(["'0101'", "'1'"]),
    'uuid': lambda: "'0b5b1a2e-1111-4222-8333-444455556666'", 'json': lambda: C(["'{\"a\": 1}'", "'[1, null]'", "'\"s\"'", "'null'", "'1.50'", "'{}'"]),
}
SHAPES = ['{x}', '{x}', '[{x}, y]', "{{'a': {x}, 'b': [y]}}", 'map([1], [{x}])', "[{{'a': {x}}}]", 'row({x}, 1)', 'row([{x}])', '{x}::variant', '[{x}, null]::variant', "{{'a': {x}}}::variant", '[{x}::variant]',
          "{{'a': {x}}}::json", '[{x}]::json', "{{'a': null, 'b c': {x}}}", '[[{x}], []]', "union_value(k := {x})"]
ROWS = ['Q::varchar', 'to_json(Q)::varchar', "concat('a', Q, 'b')", "concat_ws('-', Q, y)", "Q::varchar || 'z'", "format('{}', Q)", "printf('%s', Q)", "json_object('k', Q)::varchar", 'json_array(Q, 1)::varchar',
        'list_transform([Q], lambda q: q::varchar)::varchar', 'md5(Q::varchar)', 'length(Q::varchar)', 'Q = Q', 'Q is distinct from null', 'coalesce(Q, null)::varchar', '[Q]::varchar[]::varchar', 'struct_pack(q := Q)::varchar',
        'row(Q)::varchar', "Q::varchar like '%0%'", "case when i > 1 then Q::varchar else 'n' end", 'list_sort([Q, Q])::varchar', 'json_structure(to_json(Q))::varchar', "to_json([Q])->>'$[0]'", 'list_contains([Q], Q)',
        'list_distinct([Q, Q])::varchar', "array_to_string([Q], ',')", '[Q, null, Q]::varchar', "map(['k'], [Q])::varchar", 'json_type(to_json(Q))', 'Q::variant::varchar', 'Q::variant::json::varchar', 'variant_typeof(Q::variant)',
        "Q::json::varchar", 'json_pretty(to_json(Q))', 'Q::varchar::varchar', 'nullif(Q, Q) is null', 'try_cast(Q as varchar)', "json_extract(to_json([Q]), '$[0]')::varchar", 'list_position([Q], Q)', "list_string_agg([Q], '|')"]
WHOLE = ["string_agg(Q::varchar, ',' order by i)", 'list(Q order by i)::varchar', 'json_group_array(Q)::varchar', "json_group_object(i, Q)::varchar", 'first(Q order by i)::varchar', 'arg_max(Q, i)::varchar', 'count(distinct Q::varchar)',
         'min(Q)::varchar', 'max(Q)::varchar', 'count(distinct Q)', 'list(Q order by i)::json::varchar', "string_agg(Q, ',' order by i)", 'any_value(Q order by i)::varchar', 'histogram(Q::varchar)::varchar']


def known(kind, q):
    """Whether `q` is of a sort that differs on purpose, or because DuckDB isn't consistent."""
    zoned = kind.startswith('timestamptz'); q = q.split(' v from ')[0]
    return ('variant_typeof' in q or 'json_pretty' in q or 'decimal' in kind and 'variant' in q and 'json' in q or kind == 'json' and ']::json' in q or zoned and 'row(' in q and 'json' in q
            or 'union' in q and '[' in q and (zoned or kind == 'timetz' or '::varchar[]' in q) or 'union' in q and 'row(' in q or kind == 'timetz' and re.search('(min|max)', q) is not None)


def query():
    kind = C(['timestamptz', *MADE]); one = lambda p: 'null::' + kind if R.random() < p else f'({MADE[kind]()})::{kind}'
    whole = R.random() < .25; call = C(WHOLE if whole else ROWS).replace('Q', '(' + C(SHAPES).format(x=C('xy')) + ')')
    rows = ', '.join(f'({i}, {one(.2)}, {one(0)})' for i in range(4))
    return kind, C(ZONES), f"select {'' if whole else 'i, '}{call} v from (values {rows}) t(i, x, y)" + ('' if whole else ' order by i')


def ours(q):
    p = subprocess.run([BIN, '--no-init', f"set timezone = '{q[1]}'; {q[2]}"], capture_output=True, text=True, timeout=60)
    return (None, p.stderr.strip()[-300:]) if p.returncode else ([r or [''] for r in csv.reader(io.StringIO(p.stdout, newline=''))][1:], '')


def shown(rows): return [['NULL' if v is None else str(v).lower() if isinstance(v, bool) else str(v) for v in r] for r in rows]


QS = [query() for _ in range(N)]; db = duckdb.connect(); tally = collections.Counter()
with ThreadPoolExecutor(4) as pool: answers = list(pool.map(ours, QS))
for (kind, zone, q), (got, why) in zip(QS, answers):
    try: db.execute(f"set timezone = '{zone}'"); want = shown(db.execute(q).fetchall())
    except Exception as e:
        want = None
        if 'INTERNAL' in str(e) or 'invalidated' in str(e): db = duckdb.connect(); tally['internal errors of DuckDB'] += 1; continue
    if got is None and want is None: tally['refused by both'] += 1; continue
    if want is None: tally['refused by DuckDB'] += 1; continue
    if got is None: tally['refused by us'] += 1; print('ONLY WE REFUSE', zone, q, '\n  ', why); continue
    tight = (lambda rows: [[re.sub(',\s+', ',', v) for v in r] for r in rows]) if 'json' in q else (lambda rows: rows)
    if tight(want) == tight(got): tally['same'] += 1; continue
    if known(kind, q): tally['known'] += 1; continue
    tally['differs'] += 1; bad = [(w, g) for w, g in zip(want, got) if tight([w]) != tight([g])][:2] or [(want, got)]
    print('DIFFERS', zone, q, *(f'\n   DuckDB {w}\n   ours   {g}' for w, g in bad))
print(f'{SEED}: {dict(tally)}')
sys.exit(tally['differs'] > 0)
