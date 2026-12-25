"""Spark, Trino, PyIceberg and DuckDB read what iceblood wrote, after every kind of write, on format versions 1 to 3.

    python3 writes.py ICEBLOOD [part of a table's name ..]

Without names it runs as four processes, each with a catalog and a Spark of its own.
The tables are in Iceberg's own REST catalog. A DuckDB table gets the same statements and says what the rows should be. After every statement
all engines read the table, and `spec.py` checks its metadata, manifests and files against the text of the specification.
What an engine can't read at all (types it lacks) is counted apart, by its message.
"""
import re, time
import tables
from tables import Table, in_parts
from data import LAYOUTS, rows

KINDS = [f'{n}_v{v}_{m}' for n in LAYOUTS for v, m in ((1, 'spark'), (2, 'ice'), (3, 'ice')) if m == 'ice' or n not in ('wide', 'uuid')]


def make(kind):
    layout, v, maker = kind.split('_'); t = Table(kind, layout, int(v[1:])); part = LAYOUTS[layout][0]
    if maker == 'ice': L.ice(f"create table d.{kind} ({', '.join(f'{c} {y}' for c, y in t.cols)}) {f'partitioned by ({part})' if part else ''} with ('format-version'='{t.v}')")
    else: tables.make_by_spark(t, {})
    if maker == 'ice' and t.order: L.ice(f'alter table d.{kind} write ordered by {t.order}')
    return t


def life(t):
    """Every kind of write, one after the other."""
    call = lambda q: (q, [None]); v3 = t.v >= 3; ins = lambda a, b: f"insert into {{t}} select {', '.join(t.now)} from ({rows(a, b)})"
    t.do('create', 'select 1')
    if t.v == 1:
        # iceblood reads version 1 and writes from version 2 on. Spark fills the table, so files and manifests of version 1 stay in it.
        a = D.execute(f"select {', '.join(t.now)} from ({rows(0, 200)})").to_arrow_table(); D.register('filled', a); L.S.createDataFrame(a).writeTo('d.' + t.name).append()
        D.execute(f'insert into {t.name} by name select * from filled'); t.what = 'insert by Spark'; t.check()
        t.do('upgrade to version 2', *call("alter table {t} set ('format-version' = '2')")); t.v = 2
    else: t.do('insert', ins(0, 200))
    t.do('insert of one row', ins(200, 201)); t.do('insert of nulls', 'insert into {t} (k) values (201), (202)'); t.do('insert of nothing', ins(0, 0))
    t.do('delete of some rows', 'delete from {t} where k % 10 = 3'); t.do('second delete in the same files', 'delete from {t} where k % 10 = 4'); t.do('delete of whole files', 'delete from {t} where g = 1'); t.do('delete of nothing', 'delete from {t} where k = -5')
    t.do('update', "update {t} set s = 'new', n = k, f = -0.0 where k % 10 = 5"); t.do('update of the partition', 'update {t} set g = 3, i = -7, ts = timestamp \'2024-02-29 23:00:00\' where k between 50 and 60')
    t.do('merge', f"merge into {{t}} o using (select {', '.join(t.now)} from ({rows(150, 260)})) c on o.k = c.k when matched and c.k % 4 = 0 then delete when matched then update set s = 'merged', d9 = -1.5 when not matched then insert")
    t.do('transaction', ['begin; delete from {t} where k = 20; ' + ins(300, 320) + "; update {t} set s = 'both' where k in (21, 301); commit"])
    t.do('add columns', ['alter table {t} add column extra varchar', 'alter table {t} add column st.z bigint'], ['alter table {t} add column extra varchar', 'alter table {t} add column st.z bigint'])
    t.do('rename', 'alter table {t} rename column s to words'); t.do('widen', ['alter table {t} alter column i type bigint', 'alter table {t} alter column r type double', 'alter table {t} alter column d9 type decimal(12,2)'])
    t.do('update after the schema changed', "update {t} set extra = 'e' || k, i = 5000000000 where k % 6 = 1")
    if not any(re.search(r'\bb\b', p) for p in [t.part]): t.do('drop a column', 'alter table {t} drop column b')
    if v3:
        t.do('add a column with a default', "alter table {t} add column code int default 42"); t.do('insert of the default', 'insert into {t} (k) values (400)'); t.do('change of the default', 'alter table {t} alter column code set default 43'); t.do('insert of the new default', 'insert into {t} (k) values (401)')
    t.do('new partitioning', *call('alter table {t} set partitioned by (bucket(5, k), truncate(3, words))')); t.do('insert after it', 'insert into {t} (k, words, g) select k::bigint, \'w\' || (k % 3), 2 from range(500, 540) z(k)'); t.do('delete over both', 'delete from {t} where k % 9 = 2')
    t.do('one partition field less', *call('alter table {t} drop partition field truncate(3, words)')); t.do('insert after that', "insert into {t} (k, words) values (600, 'x'), (601, null)")
    t.do('tag', *call('alter table {t} create tag kept')); t.do('branch', *call('alter table {t} create branch side')); t.do('insert into the branch', *call('insert into {t}.branch_side (k) values (999)')); t.do('delete in the branch', *call('delete from {t}.branch_side where k % 2 = 0'))
    t.do('compaction of manifests', *call(f"call system.rewrite_manifests('{{t}}')")); t.do('compaction of deletes', *call(f"call system.rewrite_position_delete_files(table => '{{t}}', options => map('rewrite-all', 'true'))"))
    t.do('compaction', *call(f"call system.rewrite_data_files(table => '{{t}}', options => map('rewrite-all', 'true'))")); t.do('delete after compaction', 'delete from {t} where k % 17 = 1')
    # Files say that they are sorted only if it is by the table's own order.
    own = '' if t.order else ", sort_order => 'k desc'"
    t.do('sorted compaction', *call(f"call system.rewrite_data_files(table => '{{t}}', strategy => 'sort'{own}, options => map('rewrite-all', 'true'))"))
    t.do('statistics', *call(f"call system.compute_table_stats('{{t}}')")); t.do('partition statistics', *call(f"call system.compute_partition_stats('{{t}}')"))
    t.do('fast forward', *call("alter table {t} drop branch side"))
    t.do('expiry', *call(f"call system.expire_snapshots(table => '{{t}}', older_than => timestamp '2100-01-01', retain_last => 1)"))
    if t.v == 2 and t.spark: t.do('upgrade to version 3', *call("alter table {t} set ('format-version' = '3')")); t.v = 3; t.do('delete after the upgrade', 'delete from {t} where k % 5 = 1'); t.do('update after the upgrade', "update {t} set words = 'v3' where k % 5 = 2"); t.do('insert after the upgrade', "insert into {t} (k, words) values (700, 'x')")
    t.do('truncate', 'truncate {t}'); t.do('insert after truncate', "insert into {t} (k, words) values (800, 'x'), (801, null)")
    t.do('create or replace', "create or replace table {t} partitioned by (g) as select k::bigint k, (k % 3)::int g, k / 7 f from range(50) z(k)", "create or replace table {t} as select k::bigint k, (k % 3)::int g, k / 7 f from range(50) z(k)")
    t.do('delete after replace', 'delete from {t} where k < 5')


kinds = in_parts(__file__, KINDS); L, P, T, D = tables.start(); began = time.time()
for kind in kinds:
    t = make(kind)
    try: life(t)
    except RuntimeError as e: t.say('REFUSED', 'iceblood', 'the statement: ' + str(e)[:400])
tables.end(began)
