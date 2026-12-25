#!/usr/bin/env python3
"""Tables that the specification allows and no writer at hand makes: iceblood writes one, its metadata, manifests or files are then changed, and it has
to find the rows that DuckDB finds in a table of its own.

    python3 tests/conformance/crafted.py ./iceblood        (needs duckdb, fastavro and pyarrow)"""
import glob, json, os, shutil, sys, tempfile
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


for f in (promoted, unknown, with_rows, projected, sorted_otherwise):
    try: f()
    except (ValueError, Crash) as e: total['WRONG'] += 1; print('WRONG', f.__name__, 'stopped:', str(e)[:500])
print(', '.join(f'{n} {k}' for k, n in total.items()))
shutil.rmtree(W); sys.exit(total['WRONG'] > 0)
