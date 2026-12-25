"""iceblood reads what Spark, Trino, PyIceberg and Flink wrote, after every kind of write, then changes it, and they read that.

    python3 foreign.py ICEBLOOD [part of a table's name ..]

As `writes.py` the other way round. While others write, only iceblood reads, unless it is wrong. The tables' names say who writes, the layout (data.py), the format version, and how: file format, copy on
write or merge on read, and properties that change what files and statistics look like. Flink's have equality deletes.
"""
import re, time
import tables
from tables import Table, in_parts
from data import LAYOUTS, rows
from flink import Flink
from pyiceberg.types import LongType, StringType

# What a writer can be told, in turns.
ODD = [{}, {'write.metadata.metrics.default': 'none'}, {'write.metadata.metrics.default': 'counts', 'write.parquet.compression-codec': 'gzip'}, {'write.metadata.metrics.default': 'full', 'write.parquet.row-group-size-bytes': 4096, 'write.parquet.page-size-bytes': 512, 'write.parquet.page-row-limit': 20},
       {'write.metadata.metrics.default': 'truncate(1)', 'write.parquet.dict-size-bytes': 64, 'write.parquet.compression-codec': 'snappy', 'write.metadata.compression-codec': 'gzip'}, {'write.delete.granularity': 'partition', 'write.parquet.bloom-filter-enabled.column.s': 'true', 'write.parquet.bloom-filter-enabled.column.k': 'true', 'write.parquet.compression-codec': 'lz4'},
       {'write.object-storage.enabled': 'true', 'write.manifest.compression-codec': 'zstd', 'write.data.partition-columns': 'false'}]
COMMON = [n for n in LAYOUTS if n not in ('wide', 'uuid')]
KINDS = {}
for i, n in enumerate(COMMON):
    KINDS[f'spark_{n}_v1_{("parquet", "avro", "orc")[i % 3]}_cow'] = ODD[i % 7]
    for j, v in enumerate((2, 3)):
        KINDS[f'spark_{n}_v{v}_{("parquet", "parquet", "avro", "orc")[(i + j) % 4]}_{("mor", "cow")[(i // 2 + j) % 3 == 2]}'] = ODD[(i + 3 * j + 1) % 7]
    KINDS[f'py_{n}_v{1 + i % 2}'] = ODD[(i + 3) % 5]
# Trino 484 writes infinity as 0 into a partition of it, and fails on one of NaN.
for i, n in enumerate(n for n in LAYOUTS if n != 'real'): KINDS[f'trino_{n}_v{2 + i % 2}_{("parquet", "orc", "parquet", "avro")[i % 4]}'] = {}
for n in ('plain', 'g', 'text'):
    for v in (2, 3): KINDS[f'flink_{n}_v{v}_{("parquet", "avro", "orc")[len(n) % 3] if v == 2 else "parquet"}'] = {}


def both(t, what, run, *duck):
    """Lets `run` change the table and DuckDB change its twin by the same statements, then reads both."""
    t.what = what
    try: run()
    except Exception as e:
        # The writer's own limit. The table stays as it was.
        w = 'write by ' + t.name.split('_')[0]; tables.TALLY[w, "can't"] += 1; tables.CANT[w, f'{t.name}, {what}: ' + re.sub(r'\s+', ' ', f'{type(e).__name__} {e}')[:160]] += 1; return
    for q in duck: D.execute(q.replace('{t}', t.name))
    t.check()


def made(t, a, b):
    """The rows without what the writer is known to get wrong by itself."""
    q = rows(a, b)
    # ORC keeps a moment as seconds cut towards 1970 and a fraction, so readers can't tell those before 1970 with a fraction below 1 ms, or within its last second.
    if '_orc' in t.name: q = q.replace('22:00:00.000001', '22:00:00.500001').replace('20:59:59.999999', '20:59:58.999999')
    # PyIceberg looks for the rows of partition NaN by comparing, finds none and divides by their number. The partitions -0.0 and 0.0 are two, but equal, so it writes the rows of both twice.
    if t.name.startswith('py_real'): q = q.replace("'nan'::double", '1e300::double').replace("'-0.0'::double", '-1.5::double')
    # Trino 484 cuts an upper bound of only U+10FFFF to an empty text and then fails.
    # It also refuses to truncate the least int.
    return q.replace('chr(1114111)', 'chr(1114110)').replace('(-2147483648)::int', '(-2147483600)::int') if t.name.startswith('trino') else q


def source(t, a, b):
    """Rows `a` to `b` as an Iceberg table of plain Parquet files, which PyIceberg writes, and as the DuckDB table `src`."""
    x = D.execute(f"select {', '.join(t.now)} from ({made(t, a, b)})").to_arrow_table(); D.execute('drop table if exists src'); D.register('x', x); D.execute('create table src as select * from x')
    n = f'd.src_{t.name}_{a}'; P.create_table(n, x.schema, properties={'write.parquet.compression-codec': 'zstd'}).append(x)
    return n, x


INTO = "insert into {t} by name select * from src"
MERGED = ["delete from {t} where k % 4 = 0 and k in (select k from src)", "update {t} set s = 'merged', d9 = -1.5 where k in (select k from src)", "insert into {t} by name select * from src where k not in (select k from {t}) and k not in (select k from gone)"]


def merge(t, run, q):
    """The merge that all have: matched rows are deleted or updated, others inserted."""
    D.execute(f"create or replace table gone as select k from {t.name}"); both(t, 'merge', lambda: run(q), *MERGED)


def by_sql(t, run, who, fmt, props):
    """Spark and Trino."""
    n = 'd.' + t.name; T_ = who == 'trino'; src, _ = source(t, 0, 200); more, _ = source(t, 150, 260); cols = ', '.join(t.now)
    # PyIceberg has UUIDs from DuckDB as texts.
    of = lambda c: f'cast({c} as uuid)' if c.split('.')[-1] == 'u' else c
    D.execute(f"create or replace table src as select {cols} from ({made(t, 0, 200)})")
    both(t, 'insert', lambda: run(f"insert into {n} ({cols}) select {', '.join(map(of, t.now))} from {src}"), INTO); both(t, 'insert of nulls', lambda: run(f'insert into {n} (k) values (201), (202)'), 'insert into {t} (k) values (201), (202)')
    for what, q in (('delete of some rows', 'delete from {t} where k % 10 = 3'), ('second delete in the same files', 'delete from {t} where k % 10 = 4'), ('delete of whole files', 'delete from {t} where g = 1'),
                    ('update', "update {t} set s = 'new', n = k where k % 10 = 5"), ('update of the partition', "update {t} set g = 3, i = -7, ts = timestamp '2024-02-29 23:00:00' where k between 50 and 60")):
        both(t, what, lambda: run(q.replace('{t}', n).replace("timestamp '", "timestamp_ntz '" if not T_ else "timestamp '")), q)
    D.execute(f"create or replace table src as select {cols} from ({made(t, 150, 260)})")
    merge(t, run, f"merge into {n} o using {more} c on o.k = c.k when matched and c.k % 4 = 0 then delete when matched then update set s = 'merged', d9 = -1.5 when not matched then insert ({cols}) values ({', '.join(of('c.' + c) for c in t.now)})")
    both(t, 'add a column', lambda: run(f'alter table {n} add column extra {"varchar" if T_ else "string"}'), 'alter table {t} add column extra varchar'); both(t, 'rename', lambda: run(f'alter table {n} rename column s to words'), 'alter table {t} rename column s to words')
    wide = (('i', 'bigint'), ('r', 'double'), ('d9', 'decimal(12,2)'))
    both(t, 'widen', lambda: [run(f'alter table {n} alter column {c} {"set data type" if T_ else "type"} {y}') for c, y in wide], *[f'alter table {{t}} alter column {c} type {y}' for c, y in wide])
    both(t, 'update after the schema changed', lambda: run(f"update {n} set extra = 'e', i = 5000000000 where k % 6 = 1"), "update {t} set extra = 'e', i = 5000000000 where k % 6 = 1")
    if 'b' not in t.part.split(', '): both(t, 'drop a column', lambda: run(f'alter table {n} drop column b'), 'alter table {t} drop column b')
    if T_: both(t, 'new partitioning', lambda: run(f"alter table {n} set properties partitioning = array['bucket(k, 5)', 'truncate(words, 3)']"))
    else: both(t, 'new partitioning', lambda: [run(f'alter table {n} add partition field bucket(5, k)'), run(f'alter table {n} add partition field truncate(3, words)')])
    both(t, 'insert after it', lambda: run(f"insert into {n} (k, words, g) select k, 'w', 2 from {more}"), "insert into {t} (k, words, g) select k, 'w', 2 from src"); both(t, 'delete over both', lambda: run(f'delete from {n} where k % 9 = 2'), 'delete from {t} where k % 9 = 2')
    if T_: both(t, 'compaction', lambda: run(f'alter table {n} execute optimize')); return
    both(t, 'compaction of manifests', lambda: run(f"call l.system.rewrite_manifests('{n}')"))
    if fmt == 'parquet' and t.v > 1: both(t, 'compaction of deletes', lambda: run(f"call l.system.rewrite_position_delete_files(table => '{n}', options => map('rewrite-all', 'true'))"))
    both(t, 'compaction', lambda: run(f"call l.system.rewrite_data_files(table => '{n}', options => map('rewrite-all', 'true'))"))


def by_py(t, props):
    x = lambda q: D.execute(q).to_arrow_table(); it = lambda: P.load_table('d.' + t.name); cols = ', '.join(t.now); a = x(f'select {cols} from ({made(t, 0, 200)})'); D.execute(f'create or replace table src as select {cols} from ({made(t, 0, 200)})')
    both(t, 'append', lambda: it().append(a), INTO); both(t, 'delete of some rows', lambda: it().delete('k < 20'), 'delete from {t} where k < 20')
    D.execute(f'create or replace table src as select {cols} from ({made(t, 300, 330)})'); both(t, 'overwrite', lambda: it().overwrite(x('select * from src'), 'g = 3'), 'delete from {t} where g = 3', INTO)
    def grow():
        with it().update_schema() as u: u.add_column('extra', StringType()); u.rename_column('s', 'words'); u.update_column('i', LongType())
    both(t, 'schema changes', grow, 'alter table {t} add column extra varchar', 'alter table {t} rename column s to words', 'alter table {t} alter column i type bigint')
    D.execute(f"create or replace table src as select * exclude (s), s words, 'e' extra from (select {cols} from ({made(t, 400, 440)}))"); both(t, 'append after them', lambda: it().append(x(f"select {', '.join(r[0] for r in D.execute(f'describe {t.name}').fetchall())} from src")), INTO)


def by_flink(t):
    n = 'l.d.' + t.name; F.run('use catalog l'); src, _ = source(t, 0, 200); cols = ', '.join(t.now); D.execute(f'create or replace table src as select {cols} from ({made(t, 0, 200)})'); fill = {'g': 'coalesce(g, 0)', 's': "coalesce(s, 'none')"}
    keyed = lambda c: fill[c] + ' as ' + c if c in t.key and c in fill else c; put = ', '.join(map(keyed, t.now)); put_ = put.replace('day', '`day`').replace('tz', '`tz`'); on = lambda a: ' and '.join(f'{{t}}.{c} = {a}.{c}' for c in t.key)
    D.execute(f'create or replace table src as select {put} from src')
    both(t, 'append', lambda: F.run(f"insert into {n} select {put_} from l.{src}"), INTO)
    D.execute(f"create or replace table src as select * replace (k + 1000000 as n) from (select {put} from ({made(t, 0, 200)})) where k % 10 = 5")
    both(t, 'upsert', lambda: F.run(f"insert into {n} /*+ OPTIONS('upsert-enabled'='true') */ select {', '.join('k + 1000000' if c == 'n' else keyed(c) if c != 'day' else '`day`' for c in t.now)} from l.{src} where k % 10 = 5"), f'delete from {{t}} using src where {on("src")}', INTO)
    row = lambda k, s, z: ', '.join({'k': f'{k}', 'g': '2', 's': f"'{s}'", 'n': f'{z}'}.get(c, NULLS[c]) for c in t.now); add = lambda k, s, z: f"insert into {{t}} (k, g, s, n) values ({k}, 2, '{s}', {z})"; gone = lambda k, s: f"delete from {{t}} where k = {k} and (g = 2 or {'g' not in t.key}) and (s = '{s}' or {'s' not in t.key})"
    # A changelog with a row that is added, changed and removed within one commit, which position deletes record beside the equality deletes.
    both(t, 'changelog', lambda: F.changes(n, [('+I', row(900, 'a', 1)), ('-U', row(900, 'a', 1)), ('+U', row(900, 'a', 2)), ('+I', row(901, 'b', 1)), ('-D', row(901, 'b', 1)), ('+I', row(902, 'c', 1)), ('-D', row(6, 'none', 0)), ('-D', row(10, 's0', 0)), ('-D', row(26, 's1', 0))]),
         add(900, 'a', 2), add(902, 'c', 1), gone(6, 'none'), gone(10, 's0'), gone(26, 's1'))
    both(t, 'changelog again', lambda: F.changes(n, [('-D', row(900, 'a', 2)), ('+I', row(900, 'a', 3)), ('-U', row(902, 'c', 1)), ('+U', row(902, 'c', 9))]), gone(900, 'a'), gone(902, 'c'), add(900, 'a', 3), add(902, 'c', 9))


NULLS = {c: f'cast(null as {y})' for c, y in {'k': 'bigint', 'g': 'int', 'i': 'int', 's': 'string', 'b': 'boolean', 'n': 'bigint', 'r': 'float', 'f': 'double', 'd9': 'decimal(9,2)', 'd18': 'decimal(18,4)', 'd38': 'decimal(38,10)', 'day': 'date', 'ts': 'timestamp(6)', 'tz': 'timestamp_ltz(6)', 'x': 'bytes', 'st': 'row<a int, b string, c row<d double>>',
         'l': 'array<int>', 'm': 'map<string, bigint>', 'ls': 'array<row<u bigint, v string>>'}.items()}
TRINO_TYPES = {'float': 'real', 'timestamp': 'timestamp(6)', 'timestamptz': 'timestamp(6) with time zone', 'blob': 'varbinary', 'int[]': 'array(integer)', 'struct(a int, b varchar, c struct(d double))': 'row(a integer, b varchar, c row(d double))', 'struct(u bigint, v varchar)[]': 'array(row(u bigint, v varchar))', 'time': 'time(6)'}


def life(kind, props):
    who, layout, v, *how = kind.split('_'); t = Table(kind, layout, int(v[1:])); t.alone = True
    if who == 'spark':
        mode = {'mor': 'merge-on-read', 'cow': 'copy-on-write'}[how[1]]; tables.make_by_spark(t, {'write.format.default': how[0], **{f'write.{k}.mode': mode for k in ('delete', 'update', 'merge')}, **props}); by_sql(t, L.spark, who, how[0], props)
    elif who == 'trino':
        part = re.sub(r'(bucket|truncate)\((\d+), (\w+)\)', r'\1(\3; \2)', t.part); part = ', '.join(f"'{p.replace(';', ',')}'" for p in part.split(', ')) if part else ''
        by = ', '.join(f"'{x}'" for x in (t.order or '').upper().split(', '))
        T.run(f"create table d.{kind} ({', '.join(f'{c} {TRINO_TYPES.get(y, y)}' for c, y in t.cols)}) with (format = '{how[0]}', format_version = {t.v}{f', partitioning = array[{part}]' if part else ''}{f', sorted_by = array[{by}]' if t.order else ''})"); by_sql(t, T.run, who, how[0], props)
    elif who == 'py': tables.make_by_spark(t, props); by_py(t, props)
    else:
        t.key = {'plain': ['k'], 'g': ['k', 'g'], 'text': ['k', 's']}[layout]; types = {c: y.replace('cast(null as ', '')[:-1] for c, y in NULLS.items()}
        F.run(f"create table l.d.{kind} ({', '.join(f'`{c}` {types[c]}' + (' not null' if c in t.key else '') for c, _ in t.cols)}, primary key ({', '.join(t.key)}) not enforced) {f'partitioned by ({t.part})' if t.part else ''} with ('format-version'='{t.v}', 'write.format.default'='{how[0]}')"); by_flink(t)
    ours(t)


def ours(t):
    """iceblood changes what the others left."""
    t.alone = False; s = 'words' if 'words' in t.names else 's'
    if t.v == 1: t.do("iceblood's upgrade to version 2", "alter table {t} set ('format-version' = '2')", [None]); t.v = 2
    t.do("iceblood's delete", 'delete from {t} where k % 8 = 1'); t.do("iceblood's update", f"update {{t}} set {s} = 'ice' where k % 7 = 2"); t.do("iceblood's insert", f"insert into {{t}} (k, g, {s}) values (5000, 1, 'z'), (5001, 3, 'y')")
    t.do("iceblood's compaction", "call system.rewrite_data_files(table => '{t}', options => map('rewrite-all', 'true'))", [None])
    if t.v == 2: t.do("iceblood's upgrade to version 3", "alter table {t} set ('format-version' = '3')", [None]); t.v = 3; t.do("iceblood's delete after it", 'delete from {t} where k % 6 = 0')


kinds = in_parts(__file__, list(KINDS)); L, P, T, D = tables.start(); began = time.time(); F = Flink(L.uri) if any(k.startswith('flink') for k in kinds) else None
for kind in kinds:
    try: life(kind, KINDS[kind])
    except RuntimeError as e: tables.TALLY['stopped early', 'WRONG'] += 1; tables.BAD.append(kind); print(f'STOPPED {kind}: {str(e)[:700]}', flush=True)
tables.end(began)
