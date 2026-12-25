"""Random small databases: temporary tables, Iceberg tables with deletes, updates and equality deletes, Parquet files and views, with a copy of the rows in Python."""
import json
import os

from values import KINDS, literal, maybe, of_type

ICEBERG = ['integer', 'bigint', 'double', 'real', 'decimal(9,2)', 'decimal(38,10)', 'boolean', 'varchar', 'date', 'timestamp', 'time', 'uuid', 'blob', 'integer[]', 'varchar[]', 'struct(a integer, b varchar)',
           'timestamptz', 'double[]', 'integer[][]', 'struct(a integer, b varchar)[]', 'map(varchar, integer)']
COMMON = ['integer', 'integer', 'bigint', 'varchar', 'varchar', 'varchar', 'double', 'date', 'decimal(9,2)', 'timestamp', 'boolean', 'timestamptz', 'decimal(38,10)']

# What most columns of a database are of, so that a query meets several of them: keys past 64 bits, times under a zone, nested values.
THEMES = [['decimal(38,10)', 'decimal(38,10)', 'integer', 'decimal(9,2)'], ['timestamptz', 'timestamptz', 'timestamp', 'date'], ['integer[]', 'varchar[]', 'struct(a integer, b varchar)', 'integer[][]', 'struct(a integer, b varchar)[]', 'map(varchar, integer)', 'integer', 'double[]'], ['timestamp', 'timestamp', 'integer', 'date']]


class Table:
    """`sql` is how a query names it. `data` has the rows as dicts, or is None if they are too many."""
    def __init__(self, name, sql, columns, data, count, how): self.name, self.sql, self.columns, self.data, self.count, self.how = name, sql, columns, data, count, how


class Database:
    """`setup` has the statements that write to the folder, `each` those that every session runs first, for what only it has."""
    def __init__(self, r, folder, big):
        self.r, self.folder, self.setup, self.each, self.tables, self.equality = r, folder, [], [], [], []
        self.theme = r.choice([None, None, None, None] + THEMES)
        for i in range(r.choice([2, 3, 4])): self.make(i, r.choice([0, 1, 1, 2, 5, 12, 30, 30, 120, 700]))
        if big: self.enlarge(r.choice([t for t in self.tables]))

    def column(self, columns, t, n):
        """Values for a column: few or many different ones, with or without NULLs, or sorted."""
        r = self.r
        nulls = r.choice([0, 0, .1, .4, 1 if r.random() < .15 else .1])
        pool = [of_type(r, t) for _ in range(r.choice([1, 2, 4, 12, 200]))]
        out = [None if r.random() < nulls else r.choice(pool) for _ in range(n)]
        if r.random() < .3 and KINDS[t] in ('int', 'date', 'str', 'ts'): out.sort(key=lambda v: (v is None, v if v is not None and not isinstance(v, str) else (v or '').encode()))
        return out

    def make(self, i, n):
        r = self.r
        kind = r.choice(['temp', 'temp', 'iceberg', 'iceberg', 'iceberg', 'v3', 'parquet', 'view'])
        types = COMMON if r.random() < .5 else [t for t in KINDS if t in ICEBERG or kind in ('temp', 'parquet', 'view') and t != 'interval']
        if self.theme and r.random() < .8: types = self.theme
        columns = [('id', 'integer')] + [(f'c{j}', r.choice(types)) for j in range(r.choice([1, 2, 3, 4, 6]))]
        made = [list(range(n))] + [self.column(columns, t, n) for _, t in columns[1:]]
        rows = [dict(zip([c for c, _ in columns], x)) for x in zip(*made)]
        name, out = f't{i}', self.each if kind == 'temp' else self.setup
        # The last column may come after some of the rows, and the one before it may have had another name.
        late = kind in ('iceberg', 'v3') and len(columns) > 2 and r.random() < .3
        old = 'was' if late and len(columns) > 3 and r.random() < .5 else columns[-2][0]
        spec = ', '.join(f'{c} {t}' for c, t in (columns if not late else columns[:-2] + [(old, columns[-2][1])]))
        part = ''
        if kind in ('iceberg', 'v3') and r.random() < (.6 if self.theme else .35):
            c, t = r.choice([x for x in (columns[:-2] if late else columns) if KINDS[x[1]] in ('int', 'str', 'date')])
            part = f" partitioned by ({r.choice([c, f'bucket({r.choice([3, 16])}, {c})', f'truncate(2, {c})' if KINDS[t] != 'date' else f'month({c})'])})"
        out.append(f"create {'temp ' if kind == 'temp' else ''}table {name} ({spec}){part}" + (" with ('format-version' = '3')" if kind == 'v3' else ''))
        if kind in ('iceberg', 'v3', 'parquet') and r.random() < .3: out.append(f"alter table {name} set ('write.parquet.row-group-limit' = '{r.choice([1, 7, 50])}')")
        if kind in ('iceberg', 'v3') and r.random() < .2: out.append(f"alter table {name} set ('write.parquet.bloom-filter-enabled.column.{columns[1][0]}' = 'true')")
        cut = sorted(r.randrange(n + 1) for _ in range(r.choice([0, 0, 1, 2, 4])))
        def insert(part, columns):
            if part: out.append(f'insert into {name} values ' + ', '.join('(' + ', '.join(literal(x[c], None if KINDS[t] in ('int', 'str', 'bool') else t) for c, t in columns) + ')' for x in part))
        since = r.randrange(len(cut) + 1) if late else -1
        for j, (a, b) in enumerate(zip([0] + cut, cut + [n])):
            if j < since: insert(rows[a:b], columns[:-1])
            if j == since:
                out.append(f'alter table {name} add column {columns[-1][0]} {columns[-1][1]}')
                if old != columns[-2][0]: out.append(f'alter table {name} rename column {old} to {columns[-2][0]}')
                rows = [{**x, columns[-1][0]: None} for x in rows[:a]] + rows[a:]
            if j >= since: insert(rows[a:b], columns)
        rows = self.change(name, columns, rows, out)
        sql = name
        if kind == 'parquet':
            sql = f"'{self.folder}/{name}.parquet'"
            out.append(f"copy (select * from {name} order by id) to {sql} (format parquet, row_group_size {r.choice([1, 5, 64, 100000])})")
        if kind == 'view':
            sql = f'v{i}'
            self.each.append(f"create temp view {sql} as select {', '.join(c for c, _ in columns)} from {name}")
        if kind in ('iceberg', 'v3') and rows and r.random() < .3: rows = self.delete_equal(name, columns, rows)
        self.tables.append(Table(name, sql, columns, rows, len(rows), kind + part))

    def change(self, name, columns, rows, out):
        r = self.r
        for _ in range(r.choice([0, 0, 1, 1, 2, 3])):
            k, a = r.randrange(2, 9), r.randrange(max(len(rows), 1))
            text, hit = r.choice([(f'id % {k} = 1', lambda x: x['id'] % k == 1), (f'id >= {a} and id < {a + k * 3}', lambda x: a <= x['id'] < a + k * 3), (f'id = {a}', lambda x: x['id'] == a)])
            if r.random() < .6:
                out.append(f'delete from {name} where {text}')
                rows = [x for x in rows if not hit(x)]
            else:
                c, t = r.choice(columns[1:])
                v = maybe(r, t, .2)
                out.append(f'update {name} set {c} = {literal(v, t)} where {text}')
                rows = [{**x, c: v} if hit(x) else x for x in rows]
        return rows

    def delete_equal(self, name, columns, rows):
        """An equality delete, which iceblood itself never writes: `finish` adds the file. NULL equals NULL there."""
        c, t = self.r.choice([(c, t) for c, t in columns if t in ('integer', 'varchar', 'date', 'bigint')])
        gone = [self.r.choice(rows)[c] for _ in range(self.r.choice([1, 1, 3]))]
        self.equality.append((name, c, gone))
        return [x for x in rows if x[c] not in gone]

    def enlarge(self, t):
        """A table of some 100,000 rows made of `t`, so that work is split among workers and memory limits matter."""
        if not t.count: return
        times = self.r.choice([20_000, 100_000, 200_000]) // t.count + 1
        self.setup.append(f"copy (select {', '.join(c if c != 'id' else f'(id + {len(t.data) + 1000} * x)::integer id' for c, _ in t.columns)} from {t.sql if t.how not in ('temp', 'view') else t.name}, range({times}) r(x)) to '{self.folder}/big.parquet' (format parquet, row_group_size 9000)") \
            if t.how != 'temp' else None
        if t.how != 'temp': self.tables.append(Table('big', f"'{self.folder}/big.parquet'", t.columns, None, t.count * times, 'big'))

    def finish(self):
        for name, c, gone in self.equality: equality_delete(f'{self.folder}/{name}', c, gone)


def equality_delete(root, column, values):
    import pyarrow as pa
    import pyarrow.parquet as pq
    from pyiceberg.manifest import DataFile, DataFileContent, FileFormat, ManifestContent, ManifestEntry, ManifestEntryStatus, ManifestWriterV2, write_manifest_list
    from pyiceberg.table import StaticTable
    from pyiceberg.typedef import Record

    class Deletes(ManifestWriterV2):
        def content(self): return ManifestContent.DELETES

        @property
        def _meta(self): return {**super()._meta, 'content': 'deletes'}

    metadata = f'{root}/metadata'
    version = max(int(f[1:].split('.')[0]) for f in os.listdir(metadata) if f.endswith('.metadata.json') and f[0] == 'v')
    table = StaticTable.from_metadata(f'{metadata}/v{version}.metadata.json')
    io, snap, field = table.io, table.current_snapshot(), table.schema().find_field(column)
    types = {'int': pa.int32(), 'long': pa.int64(), 'string': pa.string(), 'date': pa.date32()}
    path = f'{root}/data/equality.parquet'
    os.makedirs(os.path.dirname(path), exist_ok=True)
    pq.write_table(pa.table({column: values}, schema=pa.schema([pa.field(column, types[str(field.field_type)], True, {b'PARQUET:field_id': str(field.field_id).encode()})])), path)
    with open(f'{metadata}/v{version}.metadata.json') as f: meta = json.load(f)
    # An unpartitioned equality delete holds for all data files, but its spec has to have no fields.
    spec = next((s for s in table.specs().values() if not s.fields), None)
    if spec is None:
        from pyiceberg.partitioning import PartitionSpec
        spec = PartitionSpec(spec_id=max(s['spec-id'] for s in meta['partition-specs']) + 1)
        meta['partition-specs'].append({'spec-id': spec.spec_id, 'fields': []})
    d = DataFile.from_args(content=DataFileContent.EQUALITY_DELETES, file_path=path, file_format=FileFormat.PARQUET, partition=Record(), record_count=len(values), file_size_in_bytes=os.path.getsize(path),
                           column_sizes={}, value_counts={}, null_value_counts={}, nan_value_counts={}, lower_bounds={}, upper_bounds={}, split_offsets=None, equality_ids=[field.field_id], key_metadata=None, sort_order_id=None)
    d.spec_id = spec.spec_id
    seq, sid = meta['last-sequence-number'] + 1, snap.snapshot_id
    with Deletes(spec, table.schema(), io.new_output(f'{metadata}/equality-m0.avro'), sid, 'deflate') as w:
        w.add_entry(ManifestEntry.from_args(status=ManifestEntryStatus.ADDED, snapshot_id=sid, sequence_number=None, file_sequence_number=None, data_file=d))
    manifest = w.to_manifest_file()
    with write_manifest_list(2, io.new_output(f'{metadata}/equality-list.avro'), sid, snap.parent_snapshot_id, seq, 'deflate') as w: w.add_manifests([manifest] + snap.manifests(io))
    for x in meta['snapshots']:
        if x['snapshot-id'] == sid: x['manifest-list'], x['sequence-number'] = f'{metadata}/equality-list.avro', seq
    meta['last-sequence-number'] = seq
    with open(f'{metadata}/v{version + 1}.metadata.json', 'w') as f: json.dump(meta, f)
    with open(f'{metadata}/version-hint.text', 'w') as f: f.write(str(version + 1))
