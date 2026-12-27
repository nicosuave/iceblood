#!/usr/bin/env python3
"""Tables that the specification allows and no writer at hand makes: iceblood writes one, its metadata, manifests or files are then changed, and it has
to find the rows that DuckDB finds in a table of its own.

    python3 tests/conformance/crafted.py ./iceblood [promoted claims ..]        (needs duckdb, fastavro and pyarrow)"""
import glob, json, os, shutil, struct, sys, tempfile
from collections import Counter
import duckdb, fastavro, pyarrow as pa, pyarrow.parquet as pq
from corpora import ask, Crash

BINARY = os.path.abspath(sys.argv[1]); W = tempfile.mkdtemp(); total = Counter(); D = duckdb.connect()


def run(name, sql):
    names, rows = ask(BINARY, sql, '--folder', f'{W}/{name}')
    if names is None: raise ValueError(rows)
    return rows


def make(name, *sql):
    for q in sql: run(name, q)


def metadata(name, change):
    """Changes the newest metadata."""
    p = max(glob.glob(f'{W}/{name}/t/metadata/v*.metadata.json'), key=lambda p: int(os.path.basename(p)[1:].split('.')[0])); m = json.load(open(p)); change(m); json.dump(m, open(p, 'w'))


def avro(p, change, meta=lambda m: None):
    with open(p, 'rb') as f: r = fastavro.reader(f); rows = list(r); schema = r.writer_schema; keys = {k: v for k, v in r.metadata.items() if not k.startswith('avro.')}
    for x in rows: change(x)
    meta(keys)
    with open(p, 'wb') as f: fastavro.writer(f, schema, rows, metadata=keys)


def manifests(name, change, meta=lambda m: None):
    """Changes the entries of all manifests, and gives the lists their new lengths."""
    d = f'{W}/{name}/t/metadata/'; lists = glob.glob(d + 'snap-*.avro')
    for p in set(glob.glob(d + '*.avro')) - set(lists): avro(p, change, meta)
    for p in lists: avro(p, lambda x: x.update(manifest_length=os.path.getsize(x['manifest_path'])))


def same(name, what, table, filters, cols='*'):
    """`table` is DuckDB's."""
    for f in filters:
        q = lambda t: f"select k, concat_ws(' | ', {cols}) v from {t} where {f} order by k"
        try: got = [tuple(r) for r in run(name, q('t'))]
        except (ValueError, Crash) as e: total['WRONG'] += 1; print('WRONG', what, f, '\n   ', str(e)[:300]); continue
        want = [(str(a), str(b)) for a, b in D.execute(q(table)).fetchall()]; total['right' if got == want else 'WRONG'] += 1
        if got != want: print('WRONG', what, f, '\n    expected', want[:6], '\n    got     ', got[:6])


def refused(name, what, sql):
    try: run(name, sql); total['WRONG'] += 1; print('WRONG', what, 'is not refused')
    except ValueError: total['refused as it should'] += 1


def newest(name):
    """The metadata file with the highest number, and what is in it."""
    p = max(glob.glob(f'{W}/{name}/t/metadata/v*.metadata.json'), key=lambda p: int(os.path.basename(p)[1:].split('.')[0])); return p, json.load(open(p))


def retyped(name, new, row, what, column, to):
    """A type that a column can't be promoted to: the change is refused, or gives the table another column, whose id no other had, and leaves all schemas from before."""
    shutil.rmtree(f'{W}/{name}', ignore_errors=True); make(name, new, row); (path, was), sql = newest(name), f'alter table t alter column {column} type {to}'
    try: run(name, sql)
    except ValueError:
        good = newest(name) == (path, was); total['refused as it should' if good else 'WRONG'] += 1
        if not good: print('WRONG', what, 'left something in the metadata')
        return
    now = newest(name)[1]; schema = next(s for s in now['schemas'] if s['schema-id'] == now['current-schema-id']); f = next(f for f in schema['fields'] if f['name'] == column)
    old = {s['schema-id']: s for s in was['schemas']}; good = f['id'] > was['last-column-id'] and all(s == old.get(s['schema-id'], s) for s in now['schemas']) and len(now['schemas']) > len(old); total['right' if good else 'WRONG'] += 1
    if not good: print('WRONG', what, 'gives the column', f)


def outside(what, want, *sql):
    """A default that the specification has no place for: the engine keeps it in a property, and no schema has a default. `want` is table `t` afterwards."""
    name = 'outside'; shutil.rmtree(f'{W}/{name}', ignore_errors=True); make(name, *sql); got = sorted(run(name, 'select * from t'))
    good = got == want and not any(k in f for s in newest(name)[1]['schemas'] for f in s['fields'] for k in ('initial-default', 'write-default')); total['right' if good else 'WRONG'] += 1
    if not good: print('WRONG', what, 'gives', got, newest(name)[1]['schemas'])


def retype(old, new):
    """Another schema in which column `d` has type `new`, as another engine may have added it."""
    def change(m):
        s = json.loads(json.dumps(next(s for s in m['schemas'] if s['schema-id'] == m['current-schema-id']))); s['schema-id'] = m['current-schema-id'] = max(s['schema-id'] for s in m['schemas']) + 1
        f = next(f for f in s['fields'] if f['name'] == 'd'); assert f['type'] == old; f['type'] = new; m['schemas'].append(s)
    return change


def promoted():
    """Files keep the partition values of the type that their column had."""
    dates = "(1, date '2020-01-01'), (2, date '1969-12-31'), (3, null), (4, date '1970-01-01'), (5, date '1950-06-07'), (6, date '2020-02-29')"
    at = ['true', 'd is null', 'd is not null', "d = timestamp '1969-12-31'", "d = timestamp '2020-01-01'", "d > timestamp '1969-12-31 11:00:00'", "d < timestamp '1969-12-31 12:00:00'", "d in (timestamp '1970-01-01', timestamp '2020-01-01 00:00:01')",
          "d <> timestamp '1970-01-01'", "d between timestamp '1950-01-01' and timestamp '1970-01-01'", "d = timestamp '2020-01-01 00:00:01'"]
    for i, by in enumerate(('d', 'bucket(16, d)', 'day(d)', 'month(d)', 'year(d)', '')):
        for new, sql in (('timestamp', 'timestamp'), ('timestamp_ns', 'timestamp_ns')):
            n = f'dates{i}{new}'; make(n, f"create table t (k int, d date) {f'partitioned by ({by})' if by else ''} with ('format-version' = 3)", 'insert into t values ' + dates)
            if by: make(n, 'alter table t reset partitioned by')
            if by in ('d', 'bucket(16, d)'): refused(n, f'date to {sql} after {by}', f'alter table t alter column d type {sql}')
            metadata(n, retype('date', new)); D.execute(f"create or replace table t as select k, d::{sql} d from (values {dates}) v(k, d)")
            same(n, f'date to {sql}, partitioned by {by or "nothing"}', 't', at, "k, strftime(d, '%Y-%m-%d %H:%M:%S')")
            # What is written next has the new type beside the old files.
            more = "(7, timestamp '1969-12-31 00:00:00'), (8, timestamp '2020-01-01 00:00:01')"; make(n, 'insert into t values ' + more, 'delete from t where k = 4', "update t set k = 9 where d = timestamp '1950-06-07'"); D.execute('insert into t values ' + more + '; delete from t where k = 4; update t set k = 9 where k = 5')
            same(n, f'date to {sql}, partitioned by {by or "nothing"}, then changed', 't', at, "k, strftime(d, '%Y-%m-%d %H:%M:%S')")
    for old, new, rows, by, values in (('int', 'bigint', '(1, 5), (2, -7), (3, null), (4, 2147483647), (5, -2147483648)', ('d', 'bucket(8, d)', 'truncate(10, d)'), ('5', '-7', '2147483647', '-2147483648', '2147483648')),
                                       ('float', 'double', "(1, 0.1), (2, -7.5), (3, null), (4, 3e38), (5, 'nan'), (6, 0)", ('d',), ('0.1::float', '-7.5', '0.1', "'nan'::double", '0')),
                                       ('decimal(9, 2)', 'decimal(30, 2)', '(1, 0.10), (2, -7.55), (3, null), (4, 9999999.99), (5, -9999999.99)', ('d', 'bucket(8, d)', 'truncate(10, d)'), ('0.1', '-7.55', '9999999.99', '99999999999.99'))):
        for b in by:
            n = f'{old}{by.index(b)}'.replace(' ', ''); make(n, f'create table t (k int, d {old}) partitioned by ({b})', 'insert into t values ' + rows, f'alter table t alter column d type {new}'); D.execute(f'create or replace table t (k int, d {old}); insert into t values {rows}; alter table t alter d type {new}')
            for then in ('', ', then changed'):
                if then:
                    for run_ in (lambda q: make(n, q), D.execute): run_('insert into t select k + 10, d from t'); run_('delete from t where k = 12')
                same(n, f'{old} to {new}, partitioned by {b}{then}', 't', ['true', 'd is null', *(f'd {o} {v}' for o in ('=', '<', '>=', '<>') for v in values)], 'k, d')


def unknown():
    """A transform that nobody knows says nothing about the rows, also one of several columns."""
    values = ', '.join(f"({k}, {k % 7}, 's{k % 5}')" for k in range(40)); D.execute(f'create or replace table t as select * from (values {values}) v(k, a, s)')
    for v in (2, 3):
        for many in (False, True)[:v - 1]:
            n = f'unknown{v}{many}'; make(n, f"create table t (k int, a int, s varchar) partitioned by (bucket(4, a)) with ('format-version' = {v})", 'insert into t values ' + values)
            def change(m):
                for s in m['partition-specs']:
                    for f in s['fields']:
                        f['transform'] = 'curve[4]'
                        if many: del f['source-id']; f['source-ids'] = [2, 3]
            metadata(n, change)
            same(n, f"unknown transform{' of two columns' if many else ''}, version {v}", 't', ['true', 'a = 3', 'a in (1, 2)', 'a is null', "s = 's1' and a > 4", 'a <> 2'], 'k, a, s'); refused(n, 'insert by an unknown transform', "insert into t values (100, 1, 'x')")


def with_rows():
    """Position deletes may have the deleted rows beside their positions."""
    make('rows', 'create table t (k int, s varchar)', "insert into t select i, 's' || i from range(100) r(i)", 'delete from t where k % 7 = 3'); D.execute("create or replace table t as select i k, 's' || i s from range(100) r(i) where i % 7 <> 3")
    size = {}
    for p in glob.glob(f'{W}/rows/t/**/*.parquet', recursive=True):
        a = pq.read_table(p)
        if 'file_path' not in a.column_names: continue
        ids = lambda n: {b'PARQUET:field_id': str(n).encode()}; pos = a['pos'].to_pylist()
        row = pa.StructArray.from_arrays([pa.array(pos, pa.int32()), pa.array([f's{x}' for x in pos])], fields=[pa.field('k', pa.int32(), metadata=ids(1)), pa.field('s', pa.string(), metadata=ids(2))])
        pq.write_table(pa.table([a['file_path'].combine_chunks(), a['pos'].combine_chunks(), row], schema=pa.schema([pa.field('file_path', pa.string(), False, ids(2147483546)), pa.field('pos', pa.int64(), False, ids(2147483545)), pa.field('row', row.type, True, ids(2147483544))])), p); size[p] = os.path.getsize(p)
    assert size
    def change(x):
        f = x['data_file']
        if f['file_path'] in size: f['file_size_in_bytes'] = size[f['file_path']]
    manifests('rows', change); same('rows', 'position deletes with rows', 't', ['true', 'k < 20', "s = 's10'", "s = 's4'"], 'k, s')


def projected():
    """A file without field ids: the value of an identity partition comes first, then the name mapping, the default, and null."""
    make('order', "create table t (k int, p int, m int, d int, n int) partitioned by (p) with ('format-version' = 3)", 'insert into t values (1, 5, 0, 0, 0), (2, 5, 0, 0, 0)')
    p, = glob.glob(f'{W}/order/t/data/**/*.parquet', recursive=True); pq.write_table(pa.table({'k': pa.array([1, 2], pa.int32()), 'p': pa.array([99, 99], pa.int32()), 'old_m': pa.array([11, 12], pa.int32()), 'n': pa.array([77, 77], pa.int32())}), p); size = os.path.getsize(p)
    def change(m):
        for s in m['schemas']:
            for f in s['fields']:
                if f['name'] in 'md': f['initial-default'] = f['write-default'] = 8
        m.setdefault('properties', {})['schema.name-mapping.default'] = json.dumps([{'field-id': 1, 'names': ['k']}, {'field-id': 2, 'names': ['p']}, {'field-id': 3, 'names': ['m', 'old_m']}, {'field-id': 4, 'names': ['d']}])
    metadata('order', change)
    def bare(x):
        x['data_file']['file_size_in_bytes'] = size
        for c in ('lower_bounds', 'upper_bounds', 'value_counts', 'null_value_counts', 'nan_value_counts', 'column_sizes', 'split_offsets'):
            if c in x['data_file']: x['data_file'][c] = None
    manifests('order', bare); D.execute('create or replace table t as select * from (values (1, 5, 11, 8, null::int), (2, 5, 12, 8, null)) v(k, p, m, d, n)')
    same('order', 'column projection', 't', ['true', 'p = 5', 'p = 99', 'm = 11', 'm = 8', 'd = 8', 'n is null', 'n = 77'], "k, p, m, d, coalesce(n, -1)")


def sorted_otherwise():
    """Trino puts NaN before other numbers where the specification has it last, and engines differ on -0.0 and 0.0. Such files claim the same order."""
    make('sorted', 'create table t (k int, g int, f double)', 'alter table t write ordered by g asc nulls first, f asc nulls first, k asc nulls first', "insert into t select i, i % 3, case i % 5 when 0 then 'nan'::double when 1 then 0 when 2 then -1.5 when 3 then null else i end from range(60) r(i)", "call system.rewrite_data_files(table => 't', strategy => 'sort', options => map('rewrite-all', 'true'))")
    p = max(glob.glob(f'{W}/sorted/t/data/**/*.parquet', recursive=True), key=os.path.getmtime); assert run('sorted', 'select sort_order_id from t.files') == [['1']]; a = pq.read_table(p); kind = lambda f: (0, 0, 0) if f is None else (1, 0, 0) if f != f else (2, f, 0)
    rows = a.to_pylist(); i = sorted(range(len(rows)), key=lambda i: (rows[i]['g'], kind(rows[i]['f']), rows[i]['f'] == 0 and rows[i]['k'] % 2, rows[i]['k'])); b = a.take(i)
    b = b.set_column(2, b.schema.field(2), pa.chunked_array([[-0.0 if x == 0 and k % 2 == 0 else x for x, k in zip(b['f'].to_pylist(), b['k'].to_pylist())]], pa.float64())); pq.write_table(b, p)
    manifests('sorted', lambda x: x['data_file'].update(file_size_in_bytes=os.path.getsize(p), split_offsets=None)); D.execute('create or replace table t as select k, g, f + 0.0 f from read_parquet(?)', [p])
    for by in ('g, f', 'g, f, k', 'g desc nulls last, f desc nulls last', 'g desc nulls last, f desc nulls last, k desc', 'g'):
        by = ', '.join(x if ' ' in x else x + ' asc nulls first' for x in by.split(', '))
        for end in ('', ' limit 9'):
            q = f"select g || ' ' || coalesce((f + 0.0)::varchar, 'null') {'' if 'k' not in by else "|| ' ' || k"} v from t order by {by}{end}" if by.count(',') else f'select g::varchar v from t order by {by}{end}'
            got = [r[0] for r in run('sorted', q)]; want = [r[0] for r in D.execute(q).fetchall()]; total['right' if got == want else 'WRONG'] += 1
            if got != want: print('WRONG order by', by, end, '\n    expected', want[:12], '\n    got     ', got[:12])


def rows_or_refused(name, what, table, filters, cols='*', must=None):
    """What metadata claims wrongly may stop a query, with a message, but not change its rows. `must` is 'rows' or 'refused' where only one will do."""
    for f in filters:
        q = lambda t: f"select k, concat_ws(' | ', {cols}) v from {t} where {f} order by k"
        want = [(str(a), str(b)) for a, b in D.execute(q(table)).fetchall()]
        try: got = [tuple(r) for r in run(name, q('t'))]
        except ValueError as e: kind, got = 'refused', str(e)[:300]
        else: kind = 'rows' if got == want else 'WRONG'
        if must and kind != must: kind = 'WRONG'
        total[{'rows': 'right', 'refused': 'refused as it should'}.get(kind, kind)] += 1
        if kind == 'WRONG': print('WRONG', what, f, '\n    expected', must or 'rows or refused', want[:6], '\n    got     ', got[:6] if isinstance(got, list) else got)


def claims():
    """Counts, sizes, formats and offsets that aren't true of the files."""
    at = ['true', 'k < 20', "s = 's150'", 's is null']; D.execute("create or replace table t as select i::int k, case when i % 10 <> 0 then 's' || i end s from range(200) r(i) where i % 7 <> 3")
    def table(n, v=2): make(n, f"create table t (k int, s varchar) with ('format-version' = '{v}')", "insert into t select i, case when i % 10 <> 0 then 's' || i end from range(200) r(i)", 'delete from t where k % 7 = 3')
    for what, change, must in (('fewer rows', lambda f: f.update(record_count=100), None), ('more rows', lambda f: f.update(record_count=1000), None), ('no rows', lambda f: f.update(record_count=0), None),
                               ('a size too small', lambda f: f.update(file_size_in_bytes=f['file_size_in_bytes'] - 9), None), ('a size too large', lambda f: f.update(file_size_in_bytes=f['file_size_in_bytes'] + 9), None),
                               ('no size', lambda f: f.update(file_size_in_bytes=0), None), ('a size below zero', lambda f: f.update(file_size_in_bytes=-1), None), ('a size of 2^62', lambda f: f.update(file_size_in_bytes=1 << 62), None),
                               ('another format', lambda f: f.update(file_format='ORC'), 'refused'), ('no known format', lambda f: f.update(file_format='CSV'), 'refused'), ('a format in small letters', lambda f: f.update(file_format='parquet'), 'rows'),
                               ('offsets beyond the file', lambda f: f.update(split_offsets=[1 << 40]), 'rows'), ('offsets out of order', lambda f: f.update(split_offsets=[900, 4, -1]), 'rows'), ('no offsets', lambda f: f.update(split_offsets=[]), 'rows')):
        for content in (0, 1):
            n = f"claim {what} {content}".replace(' ', '_'); table(n); manifests(n, lambda x: x['data_file']['content'] == content and change(x['data_file']))
            rows_or_refused(n, f"{what} claimed for {('data', 'deletes')[content]}", 't', at, 'k, s', must)
    # Where a deletion vector is in its file, and what a manifest list counts.
    for field in ('content_offset', 'content_size_in_bytes'):
        for far in (1 << 27, 1 << 40, 1 << 62):
            n = f'vector_{field}_{far}'; table(n, 3); manifests(n, lambda x: x['data_file']['content'] == 1 and x['data_file'].update({field: far})); rows_or_refused(n, f'{field} {far} claimed for a vector', 't', at, 'k, s', 'refused')
    n = 'counted'; table(n)
    for p in glob.glob(f'{W}/{n}/t/metadata/snap-*.avro'): avro(p, lambda x: x.update({c: (1 << 31) - 1 if 'files' in c else 1 << 62 for c in x if c.endswith('_count')}))
    rows_or_refused(n, 'counts of a manifest list', 't', at, 'k, s', 'rows'); make(n, 'delete from t where k = 5'); D.execute('delete from t where k = 5'); rows_or_refused(n, 'counts of a manifest list, after a delete', 't', at, 'k, s', 'rows')


def summaries():
    """The counts of a snapshot's summary are optional, and rows don't depend on them."""
    D.execute("create or replace table t as select i::int k, 's' || i s from range(200) r(i) where i % 7 <> 3 union all select 500, 's'")
    n = 'summary'; make(n, 'create table t (k int, s varchar)', "insert into t select i, 's' || i from range(200) r(i)", 'delete from t where k % 7 = 3', "insert into t values (500, 's')")
    for v in ('0', '7', '-1', '99999999999999999999', '', 'many', None):
        def change(m):
            for s in m['snapshots']:
                for k in list(s['summary']):
                    if k == 'operation' or not k.startswith(('total-', 'added-', 'deleted-', 'removed-', 'changed-')): continue
                    if v is None: del s['summary'][k]
                    else: s['summary'][k] = v
        metadata(n, change)
        same(n, f'counts of the summary are {v!r}', 't', ['true', 'k < 20', "s = 's150'"], 'k, s')
        got = run(n, 'select count(*), max(k) from t'); total['right' if got == [['172', '500']] else 'WRONG'] += 1
        if got != [['172', '500']]: print('WRONG count, summary', v, got)


def keyed():
    """Equality deletes: on a real, which the specification doesn't allow, and those that the summary denies."""
    for typ, values, gone in (('int', [3, None], 'd is null or d = 3'), ('double', [3.0], None), ('float', [3.0], None)):
        for lie in (False, True):
            n = f'keys_{typ}_{lie}'; make(n, f'create table t (k int, d {typ})', 'insert into t select i, case when i < 9 then i end from range(10) r(i)', 'delete from t where k = 1', 'insert into t values (20, 3)')
            D.execute(f"create or replace table t as select * from (select i::int k, (case when i < 9 then i end)::{typ} d from range(10) r(i)) where not ({gone or 'false'}) union all select 20, 3")
            size = {}
            for p in glob.glob(f'{W}/{n}/t/**/*.parquet', recursive=True):
                if 'file_path' in pq.read_schema(p).names:
                    pq.write_table(pa.table([pa.array(values, {'int': pa.int32(), 'double': pa.float64(), 'float': pa.float32()}[typ])], schema=pa.schema([pa.field('d', {'int': pa.int32(), 'double': pa.float64(), 'float': pa.float32()}[typ], True, {b'PARQUET:field_id': b'2'})])), p); size[p] = os.path.getsize(p)
            assert size
            def change(x):
                f = x['data_file']
                if f['file_path'] in size:
                    f.update(content=2, equality_ids=[2], record_count=len(values), file_size_in_bytes=size[f['file_path']], split_offsets=None)
                    for c in ('lower_bounds', 'upper_bounds', 'value_counts', 'null_value_counts', 'nan_value_counts', 'column_sizes', 'referenced_data_file'):
                        if c in f: f[c] = None
            manifests(n, change)
            def counts(m):
                for s in m['snapshots']:
                    if lie: s['summary']['total-equality-deletes'] = '0'
                    else: s['summary'].pop('total-equality-deletes', None)
            metadata(n, counts)
            rows_or_refused(n, f"equality deletes on {typ}{', denied by the summary' if lie else ''}", 't', ['true', 'k < 6', 'd = 3', 'd is null'], 'k, d', 'rows' if gone else 'refused')


def void_keys():
    """An equality delete of a spec whose fields are all void, as DROP PARTITION FIELD leaves them in version 1, is about every partition."""
    n = 'void_keys'; make(n, 'create table t (k int, d int) partitioned by (d)', 'insert into t select i, i % 2 from range(10) r(i)')
    metadata(n, lambda m: (m['partition-specs'].append({'spec-id': 1, 'fields': [{'source-id': 2, 'field-id': 1000, 'name': 'd', 'transform': 'void'}]}), m.update({'default-spec-id': 1})))
    make(n, 'insert into t values (20, 0), (21, 1)', 'delete from t where k = 20'); size = {}
    for p in glob.glob(f'{W}/{n}/t/**/*.parquet', recursive=True):
        if 'file_path' in pq.read_schema(p).names: pq.write_table(pa.table([pa.array([1], pa.int32())], schema=pa.schema([pa.field('d', pa.int32(), True, {b'PARQUET:field_id': b'2'})])), p); size[p] = os.path.getsize(p)
    def change(x):
        f = x['data_file']
        if f['file_path'] in size: f.update(dict.fromkeys(('lower_bounds', 'upper_bounds', 'value_counts', 'null_value_counts', 'nan_value_counts', 'column_sizes', 'referenced_data_file') & f.keys()), content=2, equality_ids=[2], record_count=1, file_size_in_bytes=size[f['file_path']], split_offsets=None)
    manifests(n, change); D.execute('create or replace table t as select * from (values (0, 0), (2, 0), (4, 0), (6, 0), (8, 0), (20, 0)) v(k, d)')
    same(n, 'equality deletes of a spec of void fields', 't', ['true', 'd = 1', 'k > 5'], 'k, d'); make(n, "call convert_equality_deletes(table => 't')"); same(n, 'the same as deletes by position', 't', ['true', 'd = 1', 'k > 5'], 'k, d')


def missing():
    """Ids that name nothing, each of which would leave a reader guessing."""
    n = 'missing'; make(n, 'create table t (k int, g int) partitioned by (g)', 'alter table t write ordered by k', "insert into t values (1, 1), (2, 2)"); D.execute('create or replace table t as select * from (values (1, 1), (2, 2)) v(k, g)')
    old = {}
    for k in ('current-schema-id', 'default-spec-id', 'default-sort-order-id', 'current-snapshot-id'):
        def change(m): old.update(m); m[k] = 99
        metadata(n, change)
        # Rows don't depend on the order that files should have. INSERT follows none and says so of its files, but compaction by the table's order has to know it.
        rows_or_refused(n, f'{k} names nothing', 't', ['true', 'k = 2'], 'k, g', 'rows' if 'sort' in k else 'refused')
        refused(n, f'a change where {k} names nothing', "call rewrite_data_files(table => 't', strategy => 'sort')" if 'sort' in k else 'insert into t values (3, 3)')
        if 'sort' in k: make(n, 'alter table t write ordered by g'); same(n, 'the order is set again', 't', ['true'], 'k, g')
        metadata(n, lambda m: (m.clear(), m.update(old)))
    def one(m): m['snapshots'][-1]['schema-id'] = 99
    metadata(n, one); rows_or_refused(n, "the snapshot's schema-id names nothing", 't', ['true', 'k = 2'], 'k, g')


def least():
    """Truncated values below the least number of the type: Java wraps round, others may keep what mathematics says or stop at the least number."""
    for typ, low in (('int', -(1 << 31)), ('bigint', -(1 << 63))):
        n = f'least_{typ}'; vals = [low, low + 1, low + 7, low + 8, low + 9, low + 18, -1, 0, 5]; sql = ', '.join(f"({i}, '{v}'::{typ})" for i, v in enumerate(vals)); make(n, f'create table t (k int, d {typ}) partitioned by (truncate(10, d))', f'insert into t values {sql}'); D.execute(f'create or replace table t as select * from (values {sql}) v(k, d)')
        at = ['true', 'd is not null', *(f"d {o} '{v}'::{typ}" for v in vals for o in ('=', '<', '<=', '>', '>=', '<>')), f"d in ('{low}'::{typ}, 5)", f"d between '{low}'::{typ} and '{low + 8}'::{typ}"]
        same(n, f'truncated {typ} as iceblood writes it', 't', at, 'k, d')
        size = 1 << (32 if typ == 'int' else 64)
        for what, to in (('wrapped round', lambda t, v: t + size if t < low else t), ('at the least number', lambda t, v: max(t, low)), ('as they are', lambda t, v: v if t < low else t)):
            def change(x):
                f = x['data_file']; v = int.from_bytes(next(b['value'] for b in f['lower_bounds'] if b['key'] == 2), 'little', signed=True); f['partition'] = {k: to(v - v % 10, v) for k in f['partition']}
            manifests(n, change); same(n, f'truncated {typ} {what}', 't', at, 'k, d')


def places():
    """Bounds of geometries: two corners of 2 to 4 numbers, from what DuckDB reads as their coordinates. None on a globe unless there are only points on it."""
    nan = float('nan'); inf = float('inf')
    sets = {'xy': [[(1, 2)], [(-3.5, 7), (4, -1e300)]], 'xyz': [[(1, 2, 3)], [(-1, 5, -9), (0, 0, 4)]], 'xym': [[(1, 2, 3)], [(-1, 5, -9), (0, 0, 4)]], 'xyzm': [[(1, 2, 3, 4)], [(5, 6, 7, -8), (0, 0, 0, 0)]], 'zeros': [[(-0.0, 0.0)], [(0.0, -0.0)]],
            'a coordinate is NaN': [[(1, nan)], [(4, 5), (nan, 9)]], 'all y are NaN': [[(1, nan)], [(4, nan), (3, nan)]], 'infinite': [[(-inf, 2)], [(1, inf)]], 'empty': [[], [(3, 4)]], 'all empty': [[], []], 'one empty beside z': [[], [(3, 4, 5)]], 'beyond a globe': [[(200, 2)], [(1, 100)]]}
    code = {'xy': 0, 'xyz': 1000, 'xym': 2000, 'xyzm': 3000}; made = 0
    def wkb(ps, dims, big, kind):
        o = '>' if big else '<'; w = bytes([not big]); n = len(dims)
        if kind == 1: return w + struct.pack(o + 'I', 1 + code[dims]) + struct.pack(o + f'{n}d', *(ps[0] if ps else (nan,) * n))
        body = b''.join(struct.pack(o + f'{n}d', *p) for p in ps)
        if kind == 4: body = b''.join(w + struct.pack(o + 'I', 1 + code[dims]) + struct.pack(o + f'{n}d', *p) for p in ps)
        return w + struct.pack(o + 'II', kind + code[dims], len(ps)) + body
    for name, rows in sets.items():
        dims = name if name in code else next((('', '', 'xy', 'xyz', 'xyzm')[len(p)] for ps in rows for p in ps), 'xy')
        for typ in ('geometry', 'geography'):
            for lines in (False, True):
                for big in (False, True):
                    made += 1; n = f'places{made}'; blobs = [wkb(ps, dims, big and i, 2 if lines and len(ps) != 1 else 4 if len(ps) != 1 else 1) for i, ps in enumerate(rows)]
                    values = ', '.join(f"({i}, unhex('{b.hex()}')::blob::{typ})" for i, b in enumerate(blobs));
                    what = f"{typ} {name}{' of lines' if lines else ''}{', one the other way round' if big else ''}"
                    make(n, f"create table t (k int, g {typ}) with ('format-version' = 3)", f'insert into t values {values}, (9, null)')
                    # What there is of each dimension, without NaN.
                    seen = [[p[d] for ps in rows for p in ps if p[d] == p[d]] for d in range(len(dims))]; at = {c: s for c, s in zip(dims, seen) if s}; want = (None, None)
                    globe = typ == 'geography' and (any(len(ps) != 1 for ps in rows) and lines or any(not -180 <= x <= 180 for x in at.get('x', [])) or any(not -90 <= y <= 90 for y in at.get('y', [])))
                    # A place with a number for only one of x and y may be anywhere on the other axis: no box then. One without any is empty.
                    half = any((p[0] == p[0]) != (p[1] == p[1]) for ps in rows for p in ps)
                    if 'x' in at and 'y' in at and not globe and not half:
                        last = 'm' if 'm' in at else 'z' if 'z' in at else 'y'; want = tuple([f(at[c]) if c in at else nan for c in 'xyzm'[:'xyzm'.index(last) + 1]] for f in (min, max))
                    p, = [p for p in glob.glob(f'{W}/{n}/t/metadata/*.avro') if not os.path.basename(p).startswith('snap-')]
                    with open(p, 'rb') as f: d, = [e['data_file'] for e in fastavro.reader(f)]
                    got = tuple(next((list(struct.unpack(f"<{len(b['value']) // 8}d", b['value'])) for b in d[k] or [] if b['key'] == 2), None) for k in ('lower_bounds', 'upper_bounds'))
                    ok = repr(got).replace('-0.0', '0.0') == repr(tuple(w and [float(x) for x in w] for w in want)).replace('-0.0', '0.0'); total['right' if ok else 'WRONG'] += 1
                    if not ok: print('WRONG bounds of', what, '\n    expected', want, '\n    got     ', got)


def around():
    """A box on a globe may go over the meridian of 180 degrees, so that its lower x is above its upper one."""
    n = 'around'; make(n, "create table t (k int, g geography) with ('format-version' = 3)", "insert into t values (1, 'POINT(175 1)'::geography), (2, 'POINT(-175 2)'::geography)")
    pack = lambda *v: struct.pack(f'<{len(v)}d', *v)
    def change(x):
        for k, v in (('lower_bounds', pack(170, 0)), ('upper_bounds', pack(-170, 5))):
            for b in x['data_file'][k]:
                if b['key'] == 2: b['value'] = v
    manifests(n, change)
    for f, want in (("g = 'POINT(175 1)'::geography", ['1']), ("g in ('POINT(-175 2)'::geography, 'POINT(0 0)'::geography)", ['2']), ("g <> 'POINT(175 1)'::geography", ['2']), ('g is null', []), ('g is not null', ['1', '2'])):
        try: got = [r[0] for r in run(n, f'select k from t where {f} order by k')]
        except (ValueError, Crash) as e: got = str(e)[:200]
        total['right' if got == want else 'WRONG'] += 1
        if got != want: print('WRONG over the meridian', f, 'expected', want, 'got', got)

def forbidden():
    """Changes that the specification forbids writers. Each has to be refused, and leave the table's metadata as it was. Other types can also come in another column."""
    cols = "k int, i int, l bigint, r float, f double, e decimal(9, 2), day date, ts timestamp, tz timestamptz, s varchar, b blob, o boolean, st struct(a int, b varchar), xs int[], m map(varchar, int)"
    new = lambda name, v, part='', more='': f"create table {name} ({cols}{more}) {part} with ('format-version' = {v})"
    row = "insert into t select 1, 1, 1, 1, 1, 1, '2020-01-01', '2020-01-01', '2020-01-01', 'a', 'a', true, {'a': 1, 'b': 'x'}, [1], map {'a': 1}"
    for v in (2, 3):
        n = f'forbidden{v}'; make(n, new('t', v), row, 'insert into t (k) values (2)'); state = lambda: sorted((p, open(p, 'rb').read()) for p in glob.glob(f'{W}/{n}/*/metadata/*')); was = state()
        types = [('i', 'varchar'), ('i', 'double'), ('i', 'decimal(12, 0)'), ('l', 'int'), ('l', 'double'), ('l', 'timestamp'), ('f', 'float'), ('r', 'int'), ('e', 'decimal(8, 2)'), ('e', 'decimal(12, 3)'), ('e', 'decimal(12, 1)'), ('e', 'double'),
                 ('day', 'timestamptz'), ('day', 'varchar'), ('day', 'int'), ('ts', 'timestamptz'), ('ts', 'date'), ('ts', 'timestamp_ns'), ('tz', 'timestamp'), ('s', 'blob'), ('b', 'varchar'), ('s', 'int'), ('o', 'int'), ('st', 'int'), ('xs', 'int'), ('st.a', 'varchar'), ('i', 'int[]')] + [('day', 'timestamp'), ('day', 'timestamp_ns')] * (v == 2)
        for c, to in types: retyped(n + 'types', new('t', v), row, f'version {v}: {c} to {to}', c, to)
        for what, sql in {'a required column without a default': 'alter table t add column q int not null', 'a required column whose default is null': 'alter table t add column q int not null default null', 'null values made required': 'alter table t alter column i set not null',
                          'a name twice': 'alter table t add column i int', 'a name twice but for its case': 'alter table t add column I int', 'a renamed column with the name of another': 'alter table t rename column i to l', 'a field twice': 'alter table t add column st.a int',
                          'the last format again': f"alter table t set ('format-version' = {v - 1})", 'a format that is not known': "alter table t set ('format-version' = 5)"}.items(): refused(n, f'version {v}: {what}', sql)
        wide = [] if v == 3 else ['variant', 'geometry', 'geography', 'timestamp_ns']
        for typ in wide: refused(n, f'version {v}: a column of {typ}', f'alter table t add column q {typ}'); refused(n, f'version {v}: a new table with {typ}', f"create table u (k int, q {typ}) with ('format-version' = 2)")
        t = f"create table t (k int) with ('format-version' = {v})"
        if v == 2:
            outside('version 2: a default', [['1', '3'], ['2', '3']], t, 'insert into t values (1)', 'alter table t add column q int default 3', 'insert into t (k) values (2)')
            outside('version 2: a default set later', [['1', 'NULL'], ['2', '3']], t, 'alter table t add column q int', 'insert into t (k) values (1)', 'alter table t alter column q set default 3', 'insert into t (k) values (2)')
        else:
            for typ, x, shown in (('variant', "'1'::json::variant", '1'), ('geometry', "'POINT(1 1)'", 'POINT (1 1)'), ('geography', "'POINT(1 1)'", 'POINT (1 1)')):
                outside(f'a default of {typ}', [['1', shown], ['2', shown]], t, 'insert into t values (1)', f'alter table t add column q {typ} default {x}', 'insert into t (k) values (2)')
                outside(f'a default of {typ} in a new table', [['1', shown]], t.replace('k int', f'k int, q {typ} default {x}'), 'insert into t (k) values (1)')
        for part in ('st', 'xs', 'm', 'xs.element', 'm.value', 'truncate(3, f)', 'truncate(3, day)', 'truncate(3, o)', 'truncate(0, i)', 'truncate(-1, i)', 'bucket(0, i)', 'bucket(-1, i)', 'bucket(4, f)', 'bucket(4, r)', 'bucket(4, o)', 'bucket(4, st)', 'year(i)', 'month(s)', 'day(l)', 'hour(day)', 'nothing', 'bucket(4, nothing)', 'i, i', 'year(ts), year(ts)', 'day(ts), i, day(ts)'):
            refused(n, f'version {v}: partitions by {part}', f'alter table t set partitioned by ({part})'); refused(n, f'version {v}: a new table partitioned by {part}', new('u', v, f'partitioned by ({part})'))
        for order in ('st', 'xs', 'm', 'nothing'): refused(n, f'version {v}: written ordered by {order}', f'alter table t write ordered by {order}')
        total['right' if state() == was else 'WRONG'] += 1
        if state() != was: print(f'WRONG version {v}: a refused change left something in the metadata')

def by_number():
    """Rows deleted by number from Avro files, of which this program writes none, read in the order of the table and in others."""
    for v in (2, 3):
        n = f'by_number{v}'; make(n, f"create table t (k int, s varchar) with ('format-version' = {v})", *(f"insert into t select range + {i * 5000}, 'v' || range from range(5000)" for i in range(3)))
        def change(x):
            f = x['data_file']; p = f['file_path']; rows = pq.read_table(p).to_pylist(); f['file_path'] = p = p[:-7] + 'avro'
            schema = {'type': 'record', 'name': 'r', 'fields': [{'name': 'k', 'type': ['null', 'int'], 'field-id': 1}, {'name': 's', 'type': ['null', 'string'], 'field-id': 2}]}
            with open(p, 'wb') as out: fastavro.writer(out, schema, rows)
            f.update(file_format='AVRO', file_size_in_bytes=os.path.getsize(p), split_offsets=None)
        manifests(n, change); make(n, 'delete from t where k % 3 = 0 or k between 5000 and 5100'); left = [k for k in range(15000) if k % 3 and not 5000 <= k <= 5100]
        for what, q, want in (('as they lie', 'select k from t', left), ('with a filter', 'select k from t where k > 9000', [k for k in left if k > 9000]), ('up to a limit', 'select k from t limit 6000', left[:6000]),
                              ('sorted', 'select k from t order by k desc', left[::-1]), ('counted', 'select count(s) from t', [len(left)]), ('through a limit', 'select count(*), sum(k) from (select k from t limit 4000)', [4000, sum(left[:4000])])):
            got = [int(x) for r in run(n, q) for x in r]; total['right' if got == want else 'WRONG'] += 1
            if got != want: print('WRONG', f'version {v}: rows of Avro files after a delete,', what, '\n    expected', len(want), want[:6], '\n    got     ', len(got), got[:6])


for f in (forbidden, promoted, unknown, with_rows, projected, sorted_otherwise, claims, summaries, keyed, void_keys, missing, least, places, around, by_number):
    if sys.argv[2:] and f.__name__ not in sys.argv[2:]: continue
    try: f()
    except (ValueError, Crash) as e: total['WRONG'] += 1; print('WRONG', f.__name__, 'stopped:', str(e)[:500])
print(', '.join(f'{n} {k}' for k, n in total.items()))
shutil.rmtree(W); sys.exit(total['WRONG'] > 0)
