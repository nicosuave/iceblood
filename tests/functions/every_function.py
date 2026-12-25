"""every_function.py BIN SEED ROUNDS [REGEX]: calls every scalar function, operator, macro and aggregate of DuckDB's own catalog, in every overload, with random
arguments of its parameters' types, over rows with NULLs and edge values, against DuckDB. Unlike compare.py it needs no list of calls, so that no function
is left out. Aggregates run over all rows, by groups, with FILTER and DISTINCT, as windows, and over many groups with little memory. A call that fails for
some row is asked again for single rows. REGEX picks functions by name. A round takes about a minute. `DIFFERS` and `CRASH` are bugs, `OTHER TYPE` has the
same values, and calls that only one engine refuses are printed too. The end lists the functions that never worked and those that iceblood doesn't know.
INFINITE=1 adds infinite dates and timestamps, KEEP=DIR keeps the tables, LAST=FILE has the call that DuckDB is running."""
import collections, csv, io, os, random, re, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
from threading import Timer
import duckdb

BIN, SEED, ROUNDS, ONLY = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]), sys.argv[4] if len(sys.argv) > 4 else ''
R = random.Random(SEED); C = R.choice; csv.field_size_limit(10**9)
db = duckdb.connect(config={'threads': 2, 'memory_limit': '3GB'}); db.execute("set timezone='UTC'")
D = tempfile.TemporaryDirectory(prefix='every-function-')

ints = lambda lo, hi: [str(x) for x in (0, 1, 2, 3, 5, 7, 10, 31, 64, 100, lo, hi, hi - 1)] + ([str(x) for x in (-1, -2, -7, lo + 1)] if lo else [])
VALUES = {
    'TINYINT': ints(-2**7, 2**7 - 1), 'SMALLINT': ints(-2**15, 2**15 - 1), 'INTEGER': ints(-2**31, 2**31 - 1), 'BIGINT': ints(-2**63, 2**63 - 1) + ['1700000000', '1700000000123456'], 'HUGEINT': ints(-2**127, 2**127 - 1),
    'UTINYINT': ints(0, 2**8 - 1), 'USMALLINT': ints(0, 2**16 - 1), 'UINTEGER': ints(0, 2**32 - 1), 'UBIGINT': ints(0, 2**64 - 1), 'UHUGEINT': ints(0, 2**128 - 1),
    'DOUBLE': ['0', '-0.0', '1', '-1', '0.5', '-2.5', '1.5', '2.5', '3.14159', '1e-10', '1e10', '1e300', '-1e300', '5e-324', "'nan'", "'inf'", "'-inf'", '100', '0.1', '0.2'], 'FLOAT': ['0', '-0.0', '1', '-1.5', '0.1', '2.5', '1e30', "'nan'", "'inf'", "'-inf'", '16777217'],
    'DECIMAL(9,2)': ['0', '1', '-1', '0.5', '2.55', '-2.55', '1234567.89', '-1234567.89', '0.01', '9999999.99'], 'BOOLEAN': ['true', 'false'],
    'VARCHAR': ["''", "'a'", "'abc'", "'ABC'", "'Abc abc'", "' a b '", "'é'", "'日本語'", "'😀x'", "'a,b,c'", "'1'", "'-12.5'", "'2024-02-29'", "'2024-01-31 10:20:30'", "'%Y-%m-%d'", "'day'", "'month'", "'year'", "'hour'", "'UTC'", "'America/New_York'", "'{\"a\": [1, 2, {\"b\": null}]}'", "'$.a'", "'[1,2]'",
                "'aaaaaaaaaaaaaaaaaaaaaaaaaaaa'", "'a\\nb'", "'/tmp/x.y/z.csv'", "'ss'", "'ß'", "'0101'", "'zz top'", "'<b>'", "'a%20b'", "'YWJj'", "'616263'", "'{}'", "'{} {}'", "'%d'", "'%s'", "'sum'", "'max'", "'list'", "'string_agg'", "'minute'", "'quarter'", "'1.5 GB'", "'i'", "'g'", "'^a'", "'(.)b'", "'desc'"],
    'BLOB': ["''", "'abc'", "'\\x00\\xFF'", "'a\\x00b'", "'aaaaaaaaaaaaaaaaaaaa'"], 'BIT': ["'0'", "'1'", "'0101'", "'111111111'", "'00000000000000001'"], 'UUID': ["'00000000-0000-0000-0000-000000000000'", "'ffffffff-ffff-ffff-ffff-ffffffffffff'", "'a0eebc99-9c0b-4ef8-bb6d-6bb9bd380a11'", "'0189f7ea-ae2c-7a80-8d2e-1f0b4b8f8d2e'"],
    'DATE': ["'1970-01-01'", "'2024-02-29'", "'2023-12-31'", "'1969-12-31'", "'2000-01-01'", "'1900-02-28'", "'9999-12-31'", "'0001-01-01'", "'infinity'", "'2024-12-30'"], 'TIME': ["'00:00:00'", "'23:59:59.999999'", "'12:34:56.789'", "'24:00:00'"],
    'TIMESTAMP': ["'1970-01-01'", "'2024-02-29 12:34:56.789012'", "'2023-12-31 23:59:59.999999'", "'1969-12-31 23:59:59'", "'2024-03-31 00:30:00'", "'0001-01-01'", "'9999-12-31 23:59:59'", "'infinity'", "'-infinity'", "'2024-01-31'"],
    'INTERVAL': ["'0 days'", "'1 day'", "'1 month'", "'-1 month'", "'1 year 2 months 3 days 04:05:06.789'", "'-3 days 2 hours'", "'90 minutes'", "'40 days'"], 'JSON': ["'null'", "'1'", "'\"a\"'", "'[1,2,3]'", "'{\"a\":1,\"b\":[true,null]}'", "'{}'", "'[]'", "'1.5'"],
}
VALUES |= {'TIMESTAMP WITH TIME ZONE': VALUES['TIMESTAMP'], 'TIMESTAMP_S': VALUES['TIMESTAMP'][:5], 'TIMESTAMP_MS': VALUES['TIMESTAMP'][:5], 'TIMESTAMP_NS': VALUES['TIMESTAMP'][:5], 'TIME WITH TIME ZONE': ["'00:00:00+00'", "'12:34:56+05:30'", "'23:59:59-08'"]}
ALIAS = {'DECIMAL': 'DECIMAL(9,2)', 'TIMESTAMPTZ': 'TIMESTAMP WITH TIME ZONE'}
KEY = {t: 'c_' + re.sub(r'\W+', '_', t).strip('_').lower() for t in VALUES}
# Kept as text in the files: Parquet has no such type, or DuckDB writes them as another.
TEXT = ('HUGEINT', 'UHUGEINT', 'BIT', 'INTERVAL', 'JSON', 'TIMESTAMP_S', 'TIME WITH TIME ZONE')
if not os.environ.get('INFINITE'):
    for t in ('DATE', *(t for t in VALUES if t.startswith('TIMESTAMP'))): VALUES[t] = [v for v in VALUES[t] if 'infinity' not in v]
LISTS = ['BIGINT', 'DOUBLE', 'VARCHAR', 'DATE', 'FLOAT', 'BOOLEAN']


def literal(t): return 'null' if R.random() < .08 else f'cast({C(VALUES[t])} as {t})'


def make(path, rows):
    cols = ['i::bigint id', '(i % 7)::int g', f'(hash(i, 9) % {max(1, rows // 3)})::bigint many']
    for n, (t, vs) in enumerate(VALUES.items()):
        cols.append(f"case when hash(i, {n}) % 9 > 0 then ([{', '.join(f'cast({v} as {t})' + ('::VARCHAR' if t in TEXT else '') for v in vs)}])[1 + (hash(i, {n + 50}) % {len(vs)})::int] end {KEY[t]}")
    for t in LISTS: cols.append(f"case when i % 11 > 0 then [case when hash(i, j, 1) % 6 > 0 then ([{', '.join(f'cast({v} as {t})' for v in VALUES[t])}])[1 + (hash(i, j) % {len(VALUES[t])})::int] end for j in range((i % 5)::bigint)] end l_{t.lower()}")
    cols.append("case when i % 13 > 0 then map(['a', 'b', 'k' || i % 4], [i % 5, null, i % 3]) end mp, case when i % 12 > 0 then {'a': i % 4, 'b': 'x' || i % 3} end st")
    db.execute(f"copy (select {', '.join(cols)} from range({rows}) r(i)) to '{path}'")


SMALL, LARGE = (f"{os.environ.get('KEEP') or D.name}/{x}.parquet" for x in ('small', 'large'))
make(SMALL, 150); make(LARGE, 120_000)


def argument(t, any_type, fixed):
    """A column or a literal of type `t`. Some arguments have to be constants, and constants take other ways through an engine."""
    t = ALIAS.get(t, t)
    if t in ('ANY', 'T', 'K', 'V'): t = any_type
    if t in ('ANY[]', 'T[]', 'K[]', 'V[]'): t = (any_type if any_type in LISTS else 'BIGINT') + '[]'
    if t in VALUES:
        cast = f'{KEY[t]}::{t}' if t in TEXT or R.random() < .1 else KEY[t]
        return literal(t) if fixed or R.random() < .3 else cast
    if t.endswith('[]') and t[:-2] in LISTS: return f'l_{t[:-2].lower()}' if R.random() < .75 else f"[{', '.join(literal(t[:-2]) for _ in range(R.randrange(0, 4)))}]::{t}"
    if t.startswith(('FLOAT[', 'DOUBLE[')): return f"[{', '.join(C(['1', '0.5', '-2', '3']) for _ in range(3))}]::{t.split('[')[0]}[3]"
    if t.startswith('MAP'): return 'mp'
    if t.startswith(('STRUCT', 'TUPLE')): return 'st'
    if t == 'LAMBDA': return C(['lambda x: x is not null', 'lambda x: x', 'lambda x, y: x', 'lambda x, y: y'])
    return None


# Random, about the session, the file system or the clock, or answers that no two versions share.
SKIP = re.compile(r'^(random|setseed|gen_random_uuid|uuid|uuidv?\d?|current_.*|now|today|get_current.*|transaction_timestamp|txid.*|nextval|currval|version|pg_.*|has_.*|col_description|obj_description|shobj_description|format_pg_type|format_type|inet_.*|getvariable|getenv|read_.*|write_log|add_parquet_key|enable_.*|disable_.*|sleep.*|pi|checkpoint|error|stats|in_search_path|file_exists|which_secret|parse_duckdb.*|current|user|session_user|db_.*|icu_collate.*|__internal.*|.*create_sort_key|hash|vector_type|md5_number.*|query.*|finalize|combine|.*aggregate_state.*|json_serialize.*|json_deserialize.*|json_execute.*|from_substrait|get_.*block.*|reservoir_quantile|approx_.*|histogram_values|any_value|arbitrary|first|last|getdatabase|geomfrom.*|st_.*|variant_.*|to_variant|enum_.*|is_histogram.*|equi_width_bins|constant_or_null|remap_struct|collate_.*|can_cast_implicitly|cast_to_type|.*_byte_comparable|make_type|replace_type|map_.*pg_oid|__.*|setval|ago|sum_no_overflow|struct_.*|union_.*|row|parquet_.*|generate_subscripts|test_.*|memory.*)$')
ORDERED = {'list', 'array_agg', 'string_agg', 'group_concat', 'listagg', 'arg_min', 'arg_max', 'argmin', 'argmax', 'min_by', 'max_by', 'arg_min_null', 'arg_max_null', 'arg_min_nulls_last', 'arg_max_nulls_last', 'mode', 'fsum', 'kahan_sum', 'sumkahan', 'json_group_array', 'json_group_object', 'json_group_structure', 'map_from_entries', 'histogram', 'histogram_exact'}
# DuckDB is the odd one, or the difference is written down in docs/: the mean of intervals is exact here, FLOATs in `lttb` are DOUBLEs, `+ list` gives a null
# back, and TRUNC of a UHUGEINT to places that aren't constant is a DOUBLE. The message is how the difference looks.
KNOWN = {'avg': 'interval', 'mean': 'interval', 'lttb': '', 'trunc': 'uhugeint', '+': r'\(\+ ', 'median': 'interval', 'quantile_cont': 'interval'}
functions = db.execute("""select function_name, function_type, coalesce(parameter_types, []), varargs from duckdb_functions()
  where function_type in ('scalar', 'aggregate', 'macro') order by all""").fetchall()
functions = [f for f in functions if not SKIP.match(f[0]) and re.search(ONLY, f[0])]
kind_of = {f[0]: f[1] for f in functions}
known = {r[0] for r in csv.reader(io.StringIO(subprocess.run([BIN, '--no-init', "select distinct function_name from duckdb_functions()"], capture_output=True, text=True).stdout))}


def call(name, types, varargs):
    any_type = C(['BIGINT', 'INTEGER', 'DOUBLE', 'VARCHAR', 'DATE', 'TIMESTAMP', 'BOOLEAN', 'DECIMAL(9,2)', 'HUGEINT', 'FLOAT', 'BLOB', 'UBIGINT', 'TIME', 'INTERVAL', 'UUID'])
    types = list(types) + ([varargs] * R.randrange(0, 3) if varargs else [])
    args = [argument(t or ('ANY[]' if i == 0 and name.startswith(('list_', 'array_')) else any_type), any_type, len(types) > 1 and i > 0 and R.random() < .5) for i, t in enumerate(types)]
    if None in args: return None
    if re.match(r'^\w+$', name): return name, args
    if len(args) == 1: return (None, f'({args[0]}){name}') if name == '!__postfix' else (None, f'{name} ({args[0]})')
    return (None, f'({args[0]}) {name} ({args[1]})') if len(args) == 2 else None


def near(a, b, least=1e-9):
    if a == b: return True
    # Numbers anywhere in the text, such as in lists, may differ in their last digits.
    number = r'-?(?:\d+\.?\d*(?:e[+-]?\d+)?|nan|inf)'
    x, y = re.findall(number, a), re.findall(number, b)
    if re.sub(number, '#', a) != re.sub(number, '#', b) or len(x) != len(y) or not re.search(r'[.enf]', a + b): return False
    return all(p == q or p.strip('-') == q.strip('-') == 'nan' or 'n' not in p + q and abs(float(p) - float(q)) <= max(1e-14, least * max(abs(float(p)), abs(float(q)))) for p, q in zip(x, y))


def ours(sql, how):
    if '--memory' not in how: how = ['--memory', '1500', *how]
    r = subprocess.run([BIN, '--no-init', *how, sql], capture_output=True, text=True, timeout=60, env={**os.environ, 'TZ': 'UTC'}, errors='replace')
    if r.returncode not in (0, 1): return f'CRASH {r.returncode} ' + r.stderr[:600]
    return 'ERR ' + r.stderr.strip()[-200:] if r.returncode else [x for x in csv.reader(io.StringIO(r.stdout, newline=''))][1:]


def theirs(sql):
    if os.environ.get('LAST'): open(os.environ['LAST'], 'w').write(sql)
    slow = Timer(10, db.interrupt); slow.start()
    try: return [['NULL' if v is None else str(v) for v in r] for r in db.execute(sql).fetchall()]
    except duckdb.InterruptException: return 'SLOW'
    except (duckdb.InternalException, duckdb.FatalException): return 'BROKEN'
    except Exception as e: return 'ERR ' + str(e)[:200]
    finally: slow.cancel()


def question(f):
    name, kind, types, varargs = f
    made = call(name, types, varargs)
    if made is None: return None
    fn, args = made
    # These build what a number says.
    if name in ('repeat', 'lpad', 'rpad', 'range', 'generate_series', 'list_resize', 'array_resize', 'bar', 'binom', 'factorial', '!__postfix', 'bitstring', 'set_bit', '**', '<<'):
        args = [f'(({a}) % 300)' if re.match(r'(?i)(c_\w*(int|decimal|double|float)|cast.* as \w*(int|integer|decimal|double|float|DECIMAL.9,2.)\))', a) and 'interval' not in a.lower() else a for a in args]
    # What overflows or cancels out in between depends on the order of the additions.
    if re.match(r'(var|std|sem|regr_|cov|corr|mad|quantile_cont|median|kurtosis|skewness|product)', name): args = [f'(case when abs({a}) < 1e20 then {a} end)' if re.match('c_(double|float)', a) else a for a in args]
    # Equal keys would leave the choice of rows open.
    if name.startswith(('arg_', 'argm', 'max_by', 'min_by')) and (len(args) == 3 or 'nulls_last' in name): args[1] = 'id'
    if kind != 'aggregate':
        e = args if fn is None else f'{fn}({", ".join(args)})'
        if name in ('list_distinct', 'array_distinct'): e = f'list_sort({e})'
        return name, f"select id, typeof({e}), ({e})::varchar from '{SMALL}' order by id", [], e
    order = ' order by id' if name in ORDERED else ''
    where = C(['', '', ' filter (id % 3 > 0)']); a = ', '.join(args)
    way = C(['all', 'group', 'group', 'distinct', 'window', 'many'])
    if way == 'window': return name, f"select id, ({fn}({a}){where} over (partition by g order by id rows between {C(['unbounded', '3'])} preceding and current row))::varchar from '{SMALL}' order by id", [], a
    if way == 'distinct' and not order: e = f'{fn}(distinct {a}){where}'
    else: e = f'{fn}({a}{order}){where}'
    if way == 'all': return name, f"select typeof({e}), ({e})::varchar, count(*) from '{C([SMALL, LARGE])}'", [], a
    if way == 'many': return name, f"select many, ({e})::varchar x from '{LARGE}' group by many order by many limit 20000", C([[], ['--memory', '20'], ['--memory', '60', '--workers', '2']]), a
    return name, f"select g, ({e})::varchar x from '{SMALL}' group by g order by g", [], a


def judge(q):
    name, sql, how, e = q
    got = ours(sql, how); return q, got


def alike(a, b): return len(a) == len(b) and all(len(x) == len(y) and all(near(p, q, 1e-6 if 'FLOAT' in x else 1e-9) for p, q in zip(x, y)) for x, y in zip(a, b))


count = collections.Counter(); worst = {}; missing = collections.Counter(); answered = set(); asked = set()
with ThreadPoolExecutor(2) as pool:
    for _ in range(ROUNDS):
        for q, got in pool.map(judge, [q for q in map(question, functions) if q]):
            name, sql, how, e = q; asked.add(name)
            if name.isidentifier() and name not in known: missing[name] += 1; continue
            want = theirs(sql)
            if kind_of[name] != 'aggregate' and (isinstance(want, str) or isinstance(got, str)) and want not in ('SLOW', 'BROKEN') and not str(got).startswith('CRASH'):
                # Some row fails: single rows tell more.
                for row in R.sample(range(150), 8):
                    one = sql.replace(' order by id', f' where id = {row}'); got, want = ours(one, how), theirs(one)
                    if isinstance(want, str) != isinstance(got, str) or not isinstance(want, str) and not alike(got, want): sql = one; break
                    if not isinstance(want, str): count['same row'] += 1; answered.add(name)
            if want in ('SLOW', 'BROKEN'): count[want.lower() + ' in DuckDB'] += 1; continue
            if isinstance(want, str) and isinstance(got, str) and not got.startswith('CRASH'): count['both fail'] += 1; continue
            if not isinstance(want, str) and not isinstance(got, str) and alike(got, want): count['same'] += 1; answered.add(name); continue
            if isinstance(got, str) and not got.startswith('CRASH'): kind = 'only iceblood fails'
            elif isinstance(want, str): kind = 'only DuckDB fails'
            elif isinstance(got, str): kind = 'CRASH'
            elif 'typeof(' in sql and len(got) == len(want) and (n := 1 if sql.startswith('select id') else 0) >= 0 and alike([r[:n] + r[n + 1:] for r in got], [r[:n] + r[n + 1:] for r in want]): kind = 'OTHER TYPE'
            else: kind = 'DIFFERS'
            if name in KNOWN and kind in ('DIFFERS', 'OTHER TYPE') and re.search(KNOWN[name], sql, re.I): kind = 'known'
            count[kind] += 1
            if kind == 'known': continue
            what = got if isinstance(got, str) else want if isinstance(want, str) else next(((x, y) for x, y in zip(got, want) if not alike([x], [y])), (len(got), len(want)))
            if (name, kind) not in worst: worst[name, kind] = 1; print(kind, '|', name, '|', ' '.join(how), sql.replace(os.path.dirname(SMALL), 'D'), '|', str(what)[:400], flush=True)
print(f'{SEED}: {dict(count)}; {len(answered)} of {len(asked)} functions answered alike; never: {sorted(asked - answered - set(missing))}; unknown to iceblood: {sorted(missing)}')
sys.exit(count['DIFFERS'] + count['CRASH'] > 0)
