"""Tables of iceblood with columns of types that Iceberg lacks (INTERVAL, UHUGEINT, HUGEINT, TIMETZ, TIME_NS, BIT, JSON, ENUM, UNION, whole numbers narrower than INTEGER or without a sign), changed by Spark, Trino, PyIceberg and Flink.

    python3 declared.py ICEBLOOD [part of a test's name ..]

The others see what is stored: text, a decimal, or a struct. They get valid rows from a pool in that form, and after each change iceblood has to read the declared values, all others the stored ones, and the
properties with the types have to be there still (`turns`). What they write that isn't of the declared type has to be an error in every query that would return it, never a value (`strange`), and columns that they rename,
drop, add or change keep their type or show the stored one (`evolved`). DuckDB holds the expected rows.
"""
import re, sys, time
import pyarrow as pa
import tables
from flink import Flink

ONLY = sys.argv[2:]; L, P, T, D = tables.start(); F = Flink(L.uri); began = time.time(); say = tables.TALLY
D.execute("set timezone='UTC'")

ENUM = "enum('x', 'b', 'a', '', 'long name')"
COLS = {'iv': 'interval', 'uh': 'uhugeint', 'hu': 'hugeint', 'tz': 'timetz', 'tn': 'time_ns', 'bi': 'bit', 'js': 'json', 'en': ENUM, 'un': 'union(n int, t varchar)', 'li': 'interval[]', 'st': f'struct(j json, e {ENUM}, h hugeint)',
        'ma': 'map(varchar, uhugeint)', 'lu': 'union(n int, t varchar)[]', 'ti': 'tinyint', 'sm': 'smallint', 'ut': 'utinyint', 'us': 'usmallint', 'ui': 'uinteger', 'ub': 'ubigint'}
WHOLE = {'tinyint': 'int', 'smallint': 'int', 'utinyint': 'int', 'usmallint': 'int', 'uinteger': 'bigint', 'ubigint': 'decimal(20, 0)', 'hugeint': 'decimal(38, 0)'}
VALUES = {'iv': ['1 day', '24 hours', '1 month', '-3 days', '00:00:00.5', '1 year 2 months 3 days 04:05:06.789', '0 days'], 'uh': ['0', '7', '18446744073709551616', '340282366920938463463374607431768211455'],
          'hu': ['0', '-1', '9223372036854775808', '-99999999999999999999999999999999999999'], 'tz': ['10:00:00+00', '12:00:00+02', '10:00:00.5-05:30', '23:59:59.999999-15'], 'tn': ['00:00:00', '10:00:00.123456789', '23:59:59.999999999'],
          'bi': ['0', '1', '0101', '111111111', '000000001'], 'js': ['1', '"a"', '{"a": 1}', '{"a": [1, 2], "b": null}', 'null', '"é"'], 'en': ['x', 'b', 'a', '', 'long name'],
          'ti': ['-128', '0', '127'], 'sm': ['-32768', '5', '32767'], 'ut': ['0', '200', '255'], 'us': ['0', '40000', '65535'], 'ui': ['0', '3000000000', '4294967295'], 'ub': ['0', '9223372036854775807', '9223372036854775808', '18446744073709551615']}


def pick(c, k):
    """A value of column `c` in row `k`, as DuckDB writes it."""
    v = VALUES[c]; return 'null' if (k * 7 + len(c + c[0]) + ord(c[0])) % 6 == 0 else f"'{v[(k * 11 + ord(c[1])) % len(v)]}'::{COLS[c]}"


def one_of(k): return ['null', 'union_value(n := 1)', "union_value(t := 'a')", "union_value(t := '1')", 'union_value(n := null::int)'][k % 5] + f"::{COLS['un']}"


def row(k):
    x = {c: pick(c, k) for c in VALUES}; x['un'] = one_of(k)
    x['li'] = ['null', '[]'][k % 2] + '::interval[]' if k % 5 == 0 else f"[{pick('iv', k + 1)}, {pick('iv', k + 2)}]"; x['st'] = f"null::{COLS['st']}" if k % 7 == 0 else f"{{'j': {pick('js', k + 1)}, 'e': {pick('en', k + 1)}, 'h': {pick('hu', k + 1)}}}::{COLS['st']}"
    x['ma'] = f"null::{COLS['ma']}" if k % 6 == 0 else f"map {{'k': {pick('uh', k + 1)}, 'l': {pick('uh', k + 3)}}}::{COLS['ma']}"; x['lu'] = f"null::{COLS['lu']}" if k % 8 == 0 else f"[{one_of(k + 1)}, {one_of(k + 2)}]"
    return f"select {k}::bigint k, {', '.join(f'{x[c]} {c}' for c in COLS)}"


def stored(c, y):
    """What the files have for column `c` of type `y`, in DuckDB's SQL."""
    if y.startswith('union') and y.endswith('[]'): return f'list_transform({c}, lambda x: {stored("x", y[:-2])})'
    if y.startswith('union'): return f"case when {c} is null then null else {{'_member': (union_tag({c}) = 't')::int::bigint, 'n': {c}.n, 't': {c}.t}} end"
    if y == 'interval[]': return f'{c}::varchar[]'
    if y.startswith('struct'): return f"case when {c} is null then null else {{'j': {c}.j::varchar, 'e': {c}.e::varchar, 'h': {c}.h::decimal(38, 0)}} end"
    if y.startswith('map'): return f'{c}::map(varchar, varchar)'
    return f'{c}::{WHOLE[y]}' if y in WHOLE else c if y in ('bigint', 'int', 'varchar', 'varchar[]') else f'{c}::varchar'


def shown(c):
    # PyIceberg reads a null list of structs as an empty one, and writes it so, and Trino writes the entries of a map in any order.
    return f'list_sort(map_entries({c}))::varchar' if c.startswith('ma') else f"coalesce({c}::varchar, '[]')" if c.startswith('lu') else f'{c}::varchar'


def look(rel, cols):
    """Rows as texts that are equal for equal values."""
    return sorted(D.execute(f"select {', '.join(map(shown, cols))} from {rel}").fetchall(), key=lambda r: int(r[0]))


def bad(kind, who, where, what): say[who, kind] += 1; tables.BAD.append((where, what, who, '')); print(f'{kind} {who}: {where}\n    {str(what)[:900]}', flush=True)


def same(who, where, got, want):
    if got == want: say[who, 'right'] += 1; return True
    a = [r for r in want if r not in got][:1]; b = [r for r in got if r not in want][:1]; bad('WRONG', who, where, f'{len(want)} rows expected, {len(got)} read: {[(x, y) for x, y in zip(a[0], b[0]) if x != y] if a and b else a or b}'); return False


def attempt(who, where, f):
    try: return f(), True
    except Exception as e: tables.TALLY[who, "can't"] += 1; tables.CANT[who, f"{where}: " + re.sub(r'\s+', ' ', str(e).split('Caused by: ')[-1])[:170]] += 1; return None, False


def ice(q):
    """The answer, or an error's text."""
    try: return L.ice(q)
    except RuntimeError as e: return str(e)


def props(name): return {k: v for k, v in P.load_table('d.' + name).metadata.properties.items() if k.startswith('iceblood.type.')}


def readers(name, where, cols, trino=True):
    """Everybody reads table `name`, whose twin in DuckDB has the columns `cols` with their types."""
    want = look(name, cols); show = ', '.join(map(shown, cols)); got = ice(f'select {show} from d.{name} order by k')
    if isinstance(got, str): bad('REFUSED', 'iceblood', where, got)
    else: same('iceblood', where, [tuple(None if x == 'NULL' else x for x in r) for r in got], [tuple(None if x == 'NULL' else x for x in r) for r in want])
    raw = f"(select {', '.join(f'{stored(c, y)} {c}' for c, y in cols.items())} from {name})"; want = look(raw, cols); schema = D.execute(f'select * from {raw} limit 0').to_arrow_table().schema
    for who, f in (('Spark', lambda: L.S.table('d.' + name).select(*cols).toArrow()), ('Trino', lambda: T.arrow('d.' + name, schema)), ('PyIceberg', lambda: P.load_table('d.' + name).scan().to_arrow().select(list(cols)))):
        a, ok = attempt(who, 'read', f)
        if ok: D.register('theirs', a); same(who, where, look('theirs', cols), want)


def types(name, where, cols):
    """Whether iceblood says the declared types."""
    got = ice(f"select {', '.join(f'typeof({c})' for c in cols)} from d.{name} limit 1"); want = [str(x) for x in D.execute(f"select {', '.join(f'typeof({c})' for c in cols)} from {name} limit 1").fetchall()[0]]
    # An ENUM inside of another value is plain text.
    want = [re.sub(r'ENUM\([^)]*\)', 'VARCHAR', x) if x.startswith('STRUCT') else x for x in want]
    same('types', where, got if isinstance(got, str) else got[0], want)


def pool(name, rows, cols, typed):
    """A table of plain stored columns that the others take rows from: `d.name` in the catalog, and in DuckDB with declared types if `typed`."""
    if typed: D.execute(f'create or replace table {name} as {rows}'); x = D.execute(f"select {', '.join(f'{stored(c, y)} {c}' for c, y in cols.items())} from {name}").to_arrow_table()
    else: x = D.execute(rows).to_arrow_table()
    P.create_table('d.' + name, x.schema).append(x); return x


def put(who, name, cols, source, where, x=None):
    """Appends rows of the pool `source`."""
    c = ', '.join(cols); q = f'insert into d.{name} ({c}) select {c} from d.{source} where {where}'
    if who == 'spark': L.spark(q)
    elif who == 'trino': T.run(q)
    elif who == 'flink': F.run(q.replace('d.', 'l.d.'))
    elif who == 'py':
        t = P.load_table('d.' + name); D.register('src', x); a = D.execute(f'select {c} from src where {where}').to_arrow_table(); s = t.schema().as_arrow(); t.append(a.select([f.name for f in s]).cast(s))


def turns(name, version, part, fmt):
    cols = {'k': 'bigint', **COLS}; c = ', '.join(cols); rest = [x for x in cols if x != 'k']; what = [0]; x = pools['pool']
    L.ice(f"create table d.{name} ({', '.join(f'{a} {b}' for a, b in cols.items())}) {f'partitioned by ({part})' if part else ''} with ('format-version' = '{version}')"); D.execute(f"create table {name} ({', '.join(f'{a} {b}' for a, b in cols.items())})")
    L.spark(f"alter table d.{name} set tblproperties('write.format.default'='{fmt}', 'write.delete.mode'='merge-on-read', 'write.update.mode'='merge-on-read', 'write.merge.mode'='merge-on-read')"); had = props(name)
    def step(who, said, f, *duck):
        what[0] += 1; where = f'{name} after {what[0]} {who}: {said}'
        if who == 'ice':
            try: f()
            except RuntimeError as e: bad('REFUSED', 'iceblood', where, e); return
        elif not attempt('write by ' + who, said, f)[1]: duck = ()
        else: say['write by ' + who, 'right'] += 1
        for q in duck: D.execute(q)
        readers(name, where, cols); types(name, where, cols)
        if props(name) != had: bad('WRONG', 'properties', where, (props(name), had))
        else: say['properties', 'right'] += 1
    own = lambda q: (lambda: L.ice(q.replace('T!', 'd.' + name).replace('P!', 'd.typed')), q.replace('T!', name).replace('P!', 'pool'))
    step('ice', 'insert', *own(f'insert into T! select {c} from P! where k < 20'))
    for i, who in enumerate(('spark', 'trino', 'py', 'flink')): w = f'k >= {20 + 20 * i} and k < {40 + 20 * i}'; step(who, 'insert', lambda: put(who, name, cols, 'pool', w, x), f'insert into {name} select {c} from pool where {w}')
    for i, who in enumerate(('spark', 'ice', 'trino')):
        # Rows get the values of others, and new ones come.
        src = f"select k - {100 + 10 * i} k, {', '.join(rest)} from {{}} where k >= {105 + 10 * i} and k < {130 + 10 * i}"; sets = ', '.join(f'{r} = s.{r}' for r in rest); q = f"merge into {{}} t using ({src}) s on t.k = s.k when matched then update set {sets} when not matched then insert ({c}) values ({', '.join('s.' + a for a in cols)})"
        step(who, 'merge', lambda: {'spark': L.spark, 'trino': T.run, 'ice': L.ice}[who](q.format('d.' + name, 'd.typed' if who == 'ice' else 'd.pool')), q.format(name, 'pool'))
    step('ice', 'update', *own("update T! set iv = interval 3 day, uh = 5::uhugeint, js = '[1]'::json, un = union_value(t := 'new'), en = 'b' where k % 7 = 3"))
    step('spark', 'update', lambda: L.spark(f"update d.{name} set iv = '2 days', en = 'a', un = named_struct('_member', 0L, 'n', 5, 't', null), li = array('1 day') where k % 7 = 4"), f"update {name} set iv = '2 days', en = 'a', un = union_value(n := 5), li = ['1 day'::interval] where k % 7 = 4")
    step('trino', 'update', lambda: T.run(f"update d.{name} set tz = '01:00:00+01', bi = '11', un = cast(row(1, null, 'tr') as row(_member bigint, n integer, t varchar)) where k % 7 = 5"), f"update {name} set tz = '01:00:00+01', bi = '11', un = union_value(t := 'tr') where k % 7 = 5")
    for who, cond in (('spark', "en = 'x' and k % 2 = 0"), ('trino', "js like '{%' and k % 3 = 0"), ('ice', "iv > interval 20 day and k % 2 = 1")):
        step(who, 'delete where ' + cond, lambda: {'spark': L.spark, 'trino': T.run, 'ice': L.ice}[who](f'delete from d.{name} where {cond}'), f"delete from {name} where {cond.replace('js like', 'js::varchar like')}")
    step('py', 'delete', lambda: P.load_table('d.' + name).delete("en = 'long name' and k < 60"), f"delete from {name} where en = 'long name' and k < 60")
    step('spark', 'compaction', lambda: L.spark(f"call l.system.rewrite_data_files(table => 'd.{name}', options => map('rewrite-all', 'true'))"))
    step('trino', 'compaction', lambda: T.run(f'alter table d.{name} execute optimize')); step('ice', 'compaction', lambda: L.ice(f"call system.rewrite_data_files(table => 'd.{name}', options => map('rewrite-all', 'true'))"))
    if version == 2: step('spark', 'upgrade', lambda: L.spark(f"alter table d.{name} set tblproperties('format-version'='3')"))
    step('spark', 'manifests', lambda: L.spark(f"call l.system.rewrite_manifests('d.{name}')")); step('trino', 'properties', lambda: T.run(f"comment on table d.{name} is 'x'")); step('ice', 'update', *own("update T! set hu = -7::hugeint where k % 5 = 0"))
    # Names and other columns.
    for who, a, b in (('spark', 'iv', 'iv2'), ('trino', 'uh', 'uh2'), ('ice', 'en', 'en2')):
        q = f'alter table {{}} rename column {a} to {b}'; step2 = {'spark': L.spark, 'trino': T.run, 'ice': L.ice}[who]; step2(q.format('d.' + name)); D.execute(q.format(name)); cols = {b if z == a else z: y for z, y in cols.items()}; where = f'{name} after {who}: rename {a}'; readers(name, where, cols); types(name, where, cols)
    with P.load_table('d.' + name).update_schema() as u: u.rename_column('js', 'js2')
    D.execute(f'alter table {name} rename column js to js2'); cols = {'js2' if z == 'js' else z: y for z, y in cols.items()}; readers(name, f'{name} after py: rename js', cols); types(name, f'{name} after py: rename js', cols)
    for who, a in (('spark', 'bi'), ('trino', 'tz')): {'spark': L.spark, 'trino': T.run}[who](f'alter table d.{name} drop column {a}'); D.execute(f'alter table {name} drop column {a}'); cols.pop(a); readers(name, f'{name} after {who}: drop {a}', cols); types(name, f'{name} after {who}: drop {a}', cols)
    # The same name again is another column.
    L.spark(f'alter table d.{name} add column bi string'); T.run(f'alter table d.{name} add column tz varchar'); L.spark(f"update d.{name} set bi = 'no bits', tz = 'late' where k % 2 = 0"); D.execute(f'alter table {name} add column bi varchar'); D.execute(f'alter table {name} add column tz varchar'); D.execute(f"update {name} set bi = 'no bits', tz = 'late' where k % 2 = 0")
    cols |= {'bi': 'varchar', 'tz': 'varchar'}; readers(name, f'{name} after bi and tz came again as text', cols); types(name, f'{name} after bi and tz came again as text', cols)


BAD = {'iv': ['later', '', '1 fortnight', '1'], 'uh': ['-1', '1.5', '340282366920938463463374607431768211456', '', 'x', '1e3', ' 7', '07', '+7'], 'tz': ['25:00:00+00', '', 'noon', '10:00:00+99', '10:00:00'], 'tn': ['24:00:01', '', '10:00:99', '10', '10:00'],
       'bi': ['012', '', 'x', ' 1'], 'js': ['{bad', '', 'nul', '{"a": 1} x', "{'a': 1}", 'NaN', '01'], 'en': ['zz', 'X', 'x ', 'long'],
       'un': [(7, None, None), (-1, None, None), (None, 1, None), (None, None, None), (0, 1, 'both'), (1, 1, None), (0, None, 'a'), (2, None, None)]}
BAD |= {'ti': [128, -129, 100000], 'sm': [32768, -32769], 'ut': [256, -1], 'us': [65536, -1], 'ui': [4294967296, -1], 'ub': [18446744073709551616, -1]}
BAD |= {'li': [[x] for x in BAD['iv'][:2]] + [['1 day', 'later']], 'st': [{'j': '{bad', 'e': 'x', 'h': 1}], 'ma': [{'k': '-1'}, {'k': '1.5', 'l': '3'}], 'lu': [[x] for x in BAD['un'][:6]]}

GOOD = {'iv': "'1 month'", 'uh': "'7'", 'tz': "'10:00:00+00'", 'tn': "'10:00:00.123456789'", 'bi': "'0101'", 'js': "'[1]'", 'en': "'b'", 'un': "union_value(t := 'fine')", 'li': "['1 day'::interval]", 'st': "{'j': '[1]', 'e': 'b', 'h': 1}", 'ma': "map {'k': 7}", 'lu': "[union_value(n := 1)]", 'ti': '1', 'sm': '1', 'ut': '1', 'us': '1', 'ui': '1', 'ub': '1'}


def literal(c, v):
    q = lambda x: 'null' if x is None else str(x) if isinstance(x, int) else "'" + x.replace("'", "''") + "'"
    if c == 'un': return f"{{'_member': {q(v[0])}::bigint, 'n': {q(v[1])}::int, 't': {q(v[2])}::varchar}}"
    if c == 'li': return f"[{', '.join(map(q, v))}]::varchar[]"
    if c == 'lu': return f"[{', '.join(literal('un', x) for x in v)}]"
    if c == 'st': return f"{{'j': {q(v['j'])}, 'e': {q(v['e'])}, 'h': {v['h']}::decimal(38, 0)}}"
    if c == 'ma': return f"map {{{', '.join(f'{q(a)}: {q(b)}' for a, b in v.items())}}}::map(varchar, varchar)"
    return f'{v}::{WHOLE[COLS[c]]}' if c in COLS and COLS[c] in WHOLE else q(v)


def strange():
    """One row that isn't of the declared type, by each engine, in a table with a good one."""
    for c, y in COLS.items():
        if c not in BAD: continue
        for i, v in enumerate(BAD[c]):
            who = ('spark', 'trino', 'py', 'flink')[(i + len(c)) % 4] if c != 'un' else ('spark', 'trino', 'py', 'flink')[i % 4]; name = f'odd_{c}_{i}'
            x = pool('src_' + name, f"select 1::bigint k, {stored('g', y)} {c} from (select {GOOD[c]}::{y} g) union all select 2, {literal(c, v)}", {}, False)
            L.ice(f'create table d.{name} (k bigint, {c} {y})'); _, ok = attempt('write by ' + who, f'strange {c}', lambda: put(who, name, ['k', c], 'src_' + name, 'true', x))
            if not ok: L.spark(f'insert into d.{name} select * from d.src_{name}')
            where = f'{c} {v!r} by {who}'; plain = f"d.{name}"
            # The value itself, if DuckDB takes the text for one: '10:00:00' is a TIMETZ.
            if c in ('un', 'lu'): fine = None
            else:
                try: fine = D.execute(f'select ({literal(c, v)})::{y}::varchar').fetchall()[0][0]
                except Exception: fine = None
            for q in (f'select {c}::varchar from {plain} where k = 2', f'select {c} from {plain} where k = 2', f'select * from {plain}', f'select k, {c} from {plain} order by {c}' if c not in ('ma',) else f'select {c} from {plain}', f'select distinct {c} from {plain} where k = 2', f'select {c}, count(*) from {plain} where k = 2 group by {c}',
                      f'select max({c})::varchar from {plain} where k = 2', f'select min({c})::varchar from {plain} where k = 2', f'select max({c})::varchar, min({c})::varchar from {plain}', f'select any_value({c})::varchar from {plain} where k = 2', f'select list({c})::varchar from {plain}', f'select first({c} order by k desc)::varchar from {plain}',
                      f'select {c}::varchar from (select * from {plain} order by k desc limit 1)', f'select a.{c}::varchar from {plain} a join {plain} b on a.k = b.k where b.k = 2', f'select {c}::varchar from {plain} where k = 2 union all select null', f'select lag({c}) over (order by k desc)::varchar from {plain}',
                      f"select concat({c}, '!') from {plain} where k = 2", f'select {{\'a\': {c}}}::varchar from {plain} where k = 2', f'select (select {c} from {plain} where k = 2)::varchar', f'create or replace table d.copy as select {c} from {plain} where k = 2', f'select {c}::varchar from {plain} where {c} is not null and k = 2'):
                got = ice(q)
                if isinstance(got, str): say['strange', 'refused as it should'] += 1; panic(got, where, q)
                elif fine is not None and (q.startswith('create') or any(fine in ' '.join(r) for r in got)): say['strange', 'read as DuckDB does'] += 1
                elif 'create' in q: bad('WRONG', 'strange', where, f'{q}: made {ice("select * from d.copy")}')
                else: bad('WRONG', 'strange', where, f'{q}: {got}')
            # The other row and the other column are not concerned, and iceblood's own rewrites leave the text as it is.
            if ice(f'select k from {plain} order by k') != [['1'], ['2']]: bad('WRONG', 'strange', where, ice(f'select k from {plain} order by k'))
            got = ice(f'select k, {c}::varchar from {plain} where k = 1')
            if isinstance(got, str): bad('REFUSED', 'strange', where, 'the good row: ' + got)
            for q in (f"call system.rewrite_data_files(table => '{plain}', options => map('rewrite-all', 'true'))", f'delete from {plain} where k = 1', f'update {plain} set k = k + 0 where k = 2'):
                got = ice(q)
                if isinstance(got, str): tables.CANT['iceblood', f'{q.split()[0]} beside a strange {c}: {got[:120]}'] += 1; say['strange', "can't"] += 1
                a = P.load_table('d.' + name).scan().to_arrow(); D.register('now', a); D.register('src', x); now, was = (D.execute(f'select {c}::varchar from {t} where k = 2').fetchall() for t in ('now', 'src'))
                # A text that is a value may come back as that type writes it.
                same('kept', f'{where}, {q}', now, now if fine is not None and now == [(fine,)] else was)
            # A strange value can be replaced.
            got = ice(f'update {plain} set {c} = null where k = 2')
            if isinstance(got, str) or ice(f'select k, {c} from {plain}') != [['2', 'NULL']]: bad('REFUSED', 'strange', where, f"set to null: {got if isinstance(got, str) else ice(f'select k, {c} from {plain}')}")
            else: say['repaired', 'right'] += 1


def panic(text, where, q):
    if not text.startswith('iceblood: ') or 'signal' in text: bad('WRONG', 'crash', where, f'{q}: {text}')


def evolved():
    """Changes by others inside of a union and other types under a declared name."""
    made = 0
    def table(cols, rows):
        nonlocal made
        made += 1; n = f'evo{made}'; L.ice(f'create table d.{n} (k int, {cols})'); L.ice(f'insert into d.{n} {rows}'); return n
    def shows(n, said, want):
        got = ice(f'select * from d.{n} order by k')
        # Either the values from before, or an error.
        if isinstance(got, str): say['evolved', 'refused'] += 1; panic(got, said, ''); print(f'  {said}: {got[:200]}', flush=True)
        elif got == want: say['evolved', 'right'] += 1
        else: bad('WRONG', 'evolved', said, f'{got} instead of {want}, {ice(f"describe d.{n}")}, {props(n)}')
    u = 'u union(n int, t varchar, d date)'; rows = "select 1, union_value(n := 5)::union(n int, t varchar, d date) union all select 2, union_value(t := 'x')::union(n int, t varchar, d date) union all select 3, union_value(n := null::int)::union(n int, t varchar, d date) union all select 4, union_value(d := date '2020-01-01')::union(n int, t varchar, d date)"
    def rows_of(n, said, want):
        # Each row alone: its value under its member's name, an error, or the struct that is stored. A member that was dropped takes its values along.
        for k, (v, tag) in want.items():
            got = ice(f'select u, union_tag(u) from d.{n} where k = {k}')
            if isinstance(got, str) and 'union_tag' in got: got = ice(f'select u from d.{n} where k = {k}'); how = 'plain' if not isinstance(got, str) and str(got[0][0]).startswith('{') else 'WRONG'
            else: how = 'refused' if isinstance(got, str) else 'right' if got == [[v, tag]] or tag is None and got == [['NULL', 'NULL']] else 'WRONG'
            if isinstance(got, str): panic(got, said, '')
            if how == 'WRONG': bad('WRONG', 'evolved', f'{said}, row {k}', f'{got} instead of {[v, tag]}, {ice(f"describe d.{n}")[1:]}')
            else: say['evolved', how] += 1
    was = {1: ('5', 'n'), 2: ('x', 't'), 3: ('NULL', 'n'), 4: ('2020-01-01', 'd')}; less = lambda m: {k: (v, None if t == m else t) for k, (v, t) in was.items()}
    for said, q, want in (('nothing', None, was), ('a member renamed', 'rename column u.n to m', {k: (v, 'm' if t == 'n' else t) for k, (v, t) in was.items()}), ('a member added last', 'add column u.z int', was), ('a member added first', 'add column u.z int first', was), ('a member added after _member', 'add column u.z int after _member', was),
                          ('members in another order', 'alter column u.n after t', was), ('_member moved last', 'alter column u._member after d', was), ('_member renamed', 'rename column u._member to tag', was), ('_member dropped', 'drop column u._member', was), ('the first member dropped', 'drop column u.n', less('n')),
                          ('the last member dropped', 'drop column u.d', less('d')), ('a member widened', 'alter column u.n type bigint', was)):
        n = table(u, rows)
        if q: L.spark(f'alter table d.{n} {q}')
        rows_of(n, 'union, ' + said, want)
        # A new row by iceblood after that.
        typ = ice(f'describe d.{n}')[1][1]
        if typ.startswith('UNION'):
            got = ice(f"insert into d.{n} select 9, 'new'")
            if isinstance(got, str): bad('REFUSED', 'evolved', f'union, {said}: insert', got)
            else: rows_of(n, f'union, {said}, then inserted', {9: ('new', 't')})
    n = table('h hugeint, st struct(j json, h hugeint), i interval', "select 1, 5::hugeint, {'j': '[1]'::json, 'h': 6::hugeint}, interval 1 day"); L.spark(f'alter table d.{n} rename column st.j to jj'); shows(n, 'a field of a struct renamed', [['1', '5', "{'jj': '[1]', 'h': 6}", '1 day']])
    L.spark(f'alter table d.{n} drop column st.jj'); L.spark(f'alter table d.{n} add column st.jj string first'); L.spark(f"insert into d.{n} select 2, 7, named_struct('jj', 'no json', 'h', 8), '2 days'"); shows(n, 'a field of a struct dropped and added', [['1', '5', "{'jj': NULL, 'h': 6}", '1 day'], ['2', '7', "{'jj': no json, 'h': 8}", '2 days']])
    # A replaced table keeps ids of columns with the same names, and the properties.
    for new, want in (("select 1 k, 5 i", [['1', '5']]), ("select 1 k, 'later' i", [['1', 'later']]), ("select 1 k, '1 day' i", [['1', '1 day']])):
        n = table('i interval', 'select 1, interval 1 day'); L.spark(f'create or replace table d.{n} using iceberg as {new}'); shows(n, f'replaced by Spark: {new}', want)
        n = table('i interval', 'select 1, interval 1 day'); T.run(f'create or replace table d.{n} as {new}'); shows(n, f'replaced by Trino: {new}', want)
        n = table('i interval', 'select 1, interval 1 day'); L.ice(f'create or replace table d.{n} as {new}'); shows(n, f'replaced by iceblood: {new}', want)
    n = table('i interval', 'select 1, interval 1 day'); s = P.load_table('d.' + n).current_snapshot().snapshot_id; L.spark(f'alter table d.{n} drop column i'); L.spark(f'alter table d.{n} add column i string'); L.spark(f"insert into d.{n} values (2, 'later')"); shows(n, 'dropped and added', [['1', 'NULL'], ['2', 'later']])
    same('evolved', 'the old snapshot', ice(f'select k, i, typeof(i) from d.{n} version as of {s}'), [['1', '1 day', 'INTERVAL']])


def altered():
    """ALTER COLUMN TYPE to and from the types by iceblood, between changes by the others."""
    for version in (2, 3):
        n = f'alt{version}'; first = {'k': 'bigint', **COLS}; cols = dict(first); c = ', '.join(cols)
        L.ice(f"create table d.{n} ({', '.join(f'{a} {b}' for a, b in cols.items())}) with ('format-version' = '{version}')"); D.execute(f"create table {n} ({', '.join(f'{a} {b}' for a, b in cols.items())})")
        put('spark', n, cols, 'pool', 'k < 100'); D.execute(f'insert into {n} select {c} from pool where k < 100'); L.spark(f'delete from d.{n} where k % 10 = 3'); D.execute(f'delete from {n} where k % 10 = 3')
        snapshot, before = P.load_table('d.' + n).current_snapshot().snapshot_id, look(n, cols)
        for i, (a, to, by) in enumerate((('iv', 'varchar', ''), ('uh', 'varchar', ''), ('iv', 'interval', ''), ('uh', 'uhugeint', ''), ('en', 'varchar', ''), ('en', ENUM, ''), ('js', 'varchar', ''), ('js', 'json', ''), ('hu', 'varchar', ''), ('hu', 'hugeint', ''), ('tn', 'varchar', ''), ('tn', 'time_ns', ''), ('tz', 'varchar', ''), ('tz', 'timetz', ''), ('bi', 'varchar', ''), ('bi', 'bit', ''),
                                         ('un', 'varchar', 'un.t'), ('un', 'union(n int, t varchar)', 'union_value(t := un)'), ('li', 'varchar[]', ''), ('li', 'interval[]', ''), ('st', 'interval', 'interval 2 day'), ('k', 'hugeint', ''), ('k', 'bigint', ''))):
            q = f'alter table {{}} alter column {a} type {to}' + (f' using {by}' if by else ''); where = f'{n}: {a} to {to}'; got = ice(q.format('d.' + n))
            if isinstance(got, str): bad('REFUSED', 'altered', where, got); continue
            D.execute(q.format(n)); cols[a] = to; readers(n, where, cols); types(n, where, cols)
            # The others write into what came of it.
            who = ('spark', 'trino', 'flink')[i % 3]; w = f'k >= {100 + 5 * i} and k < {105 + 5 * i}'; same_types = {z: y for z, y in cols.items() if y.lower() == first[z].lower()}; z = ', '.join(same_types)
            if attempt('write by ' + who, 'insert', lambda: put(who, n, same_types, 'pool', w))[1]: D.execute(f'insert into {n} ({z}) select {z} from pool where {w}')
            readers(n, f'{where}, then rows by {who}', cols)
        got = ice(f"select {', '.join(map(shown, first))} from d.{n} version as of {snapshot} order by k")
        if isinstance(got, str): bad('REFUSED', 'altered', f'{n}: the snapshot from before', got)
        else: same('altered', f'{n}: the snapshot from before', [tuple(None if x == 'NULL' else x for x in r) for r in got], [tuple(None if x == 'NULL' else x for x in r) for r in before])


pools = {}; KINDS = {'turns_v2': (2, '', 'parquet'), 'turns_v3': (3, '', 'parquet'), 'turns_part_v2': (2, 'en', 'parquet'), 'turns_cut_v3': (3, 'bucket(4, uh), truncate(1, iv)', 'orc'), 'turns_avro_v2': (2, 'truncate(1, en)', 'avro')}
L.ice(f"create table d.typed (k bigint, {', '.join(f'{a} {b}' for a, b in COLS.items())})")
for a in range(0, 200, 40): L.ice('insert into d.typed ' + ' union all '.join(row(k) for k in range(a, a + 40)))
pools['pool'] = pool('pool', ' union all '.join(row(k) for k in range(200)), {'k': 'bigint', **COLS}, True)
readers('typed', 'made by iceblood', {'k': 'bigint', **COLS}) if D.execute('create table typed as select * from pool') else None
for n, (v, part, fmt) in KINDS.items():
    if ONLY and not any(o in n for o in ONLY): continue
    try: turns(n, v, part, fmt)
    except Exception as e: bad('WRONG', 'stopped early', n, __import__('traceback').format_exc()[-1500:])
for f in (strange, evolved, altered):
    if ONLY and not any(o in f.__name__ for o in ONLY): continue
    try: f()
    except Exception as e: bad('WRONG', 'stopped early', f.__name__, __import__('traceback').format_exc()[-1500:])
tables.end(began)
