"""Tables with keys and checks that iceblood declares in a REST catalog, read by all engines after every step and changed by Spark and Trino.

    python3 constrained.py ICEBLOOD [part of a table's name ..]        needs what writes.py needs, two minutes

The key is NOT NULL from the start: ADD PRIMARY KEY would make it so, which history.py takes for no evolution.
ADD CONSTRAINT and CREATE UNIQUE INDEX commit a snapshot of kind `replace` with the files of the one before. It has to be a snapshot like others for whoever reads, reads changes across it, rolls back, compacts and expires."""
import sys, time
import tables
from tables import Table

L, P, T, D = tables.start(); began = time.time(); only = sys.argv[2:]


def told(t, who, what, good, more=''): t.what = what; t.say('right' if good else 'WRONG', who, str(more)[:400])


def refused(t, q):
    try: L.ice(q.replace('{t}', 'd.' + t.name)); told(t, 'refusals', q, False, 'it was not refused')
    except RuntimeError as e: told(t, 'refusals', q, 'constraint' in str(e), e)


def newest(t): return P.load_table('d.' + t.name).current_snapshot()


def declare(t, q, bare=False):
    """A statement that declares something. It changes no row, and each snapshot that it adds has the files of the one before."""
    old = newest(t); t.do(q, q, 'select 1'); now = newest(t)
    if old and now.snapshot_id != old.snapshot_id:
        s = now.summary; told(t, 'snapshots', q, now.parent_snapshot_id == old.snapshot_id and s.operation.value == 'replace' and s['total-records'] == old.summary['total-records'] and s.additional_properties.get('added-records', '0') == '0', s)


def by(t, who, what, q, duck=None):
    t.what = f'{who}: {what}'; t.still = None
    try: {'spark': L.spark, 'trino': T.run}[who](q.replace('{t}', 'd.' + t.name))
    except Exception as e: told(t, 'write by ' + who, what, False, e); return
    D.execute((duck or q).replace('{t}', t.name)); t.check()


for layout, v in (('plain', 2), ('plain', 3), ('g', 2), ('g', 3)):
    t = f'constrained_{layout}_v{v}'
    if only and not any(x in t for x in only): continue
    t = Table(t, layout, v); cols = ', '.join(c for c, _ in t.cols); fill = lambda a, b: f'insert into {{t}} select {cols} from ({tables.rows(a, b)})'
    props = "with ('format-version' = '%d', 'write.delete.mode' = 'merge-on-read', 'write.update.mode' = 'merge-on-read', 'write.merge.mode' = 'merge-on-read')" % v
    t.do('create', f"create table {{t}} ({', '.join(f"{c} {y}{' not null' if c == 'k' else ''}" for c, y in t.cols)}) {f'partitioned by ({t.part})' if t.part else ''} {props}", 'select 1')
    declare(t, 'alter table {t} add constraint early check (k >= 0)')
    t.do('insert', fill(0, 60)); first = newest(t); t.do('delete', 'delete from {t} where k % 9 = 4')
    declare(t, 'alter table {t} add constraint positive check (k < 100000)'); declare(t, 'create unique index one on {t} (k)'); marked = newest(t)
    refused(t, 'update {t} set k = 7 where k = 8'); refused(t, 'insert into {t} (k) values (100001)'); refused(t, 'insert into {t} (k) values (-1)')
    # Changes across the snapshots without any.
    n = D.execute(f'select count(*) from {t.name} where k >= 0').fetchone()[0]
    t.do('insert more', fill(60, 80)); last = newest(t)
    got = L.S.read.format('iceberg').option('start-snapshot-id', str(marked.snapshot_id)).option('end-snapshot-id', str(last.snapshot_id)).load('d.' + t.name).count(); told(t, 'changes', 'Spark reads what was appended', got == 20, got)
    for q, want in ((f'select count(*) from d.{t.name} version as of {marked.snapshot_id}', n), (f'select count(*) from d.{t.name} version as of {first.snapshot_id}', 60)): got = int(L.spark(q)[0][0]); told(t, 'changes', q, got == want, got)
    got = int(T.run(f'select count(*) from d.{t.name} for version as of {marked.snapshot_id}')[0][0]); told(t, 'changes', 'Trino at the declaring snapshot', got == n, got)
    # The others don't know of constraints and keep them.
    by(t, 'spark', 'update', 'update {t} set g = 3 where k between 20 and 25'); by(t, 'trino', 'delete', 'delete from {t} where k between 26 and 28'); by(t, 'trino', 'update', 'update {t} set g = 2 where k = 30'); by(t, 'spark', 'delete', 'delete from {t} where k = 31')
    refused(t, 'insert into {t} (k) values (33)'); declare(t, 'alter table {t} add constraint again check (k <> 26)')
    by(t, 'spark', 'compaction', "call l.system.rewrite_data_files(table => '{t}', options => map('rewrite-all', 'true'))", 'select 1'); by(t, 'trino', 'compaction', 'alter table {t} execute optimize', 'select 1')
    t.do('merge', 'delete from {t} where k = 40'); declare(t, 'drop index one on {t}'); declare(t, 'alter table {t} add primary key (k)'); refused(t, 'insert into {t} (k) values (33)')
    by(t, 'spark', 'manifests', "call l.system.rewrite_manifests('{t}')", 'select 1')
    here = newest(t); L.spark(f'delete from d.{t.name} where k < 10')
    by(t, 'spark', 'rollback', f"call l.system.rollback_to_snapshot('{{t}}', {here.snapshot_id})", 'select 1')
    by(t, 'spark', 'expiry', "call l.system.expire_snapshots(table => '{t}', older_than => timestamp '2100-01-01 00:00:00', retain_last => 1)", 'select 1'); t.do('insert at last', fill(80, 90))
    kept = {k for k in P.load_table('d.' + t.name).properties if k.startswith('iceblood.constraint.')}; told(t, 'properties', 'all kept', len(kept) == 4, kept)
tables.end(began)
