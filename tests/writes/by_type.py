"""Keys, ON CONFLICT, UPDATE, MERGE, DELETE, partitions and defaults with the smallest and largest value of each type, against DuckDB:
python3 tests/writes/by_type.py BIN"""
import os, sys, tempfile
os.environ['ICEBLOOD_BINARY'] = sys.argv[1]
here = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [here + '/../../python/src', here + '/../sql-compare']
import iceblood
from type_values import C, c as duck

# What iceblood refuses, by the words of its error: not of these types on purpose.
REFUSED = ('partition', 'not supported yet', 'needs a table of format version 3', 'need a table of format version 3', "can't be part of a key", 'over 38 digits', 'out of range')
folder = tempfile.mkdtemp()
ours = iceblood.connect(folder=folder, init=False)
ran = bad = refused = 0

def answer(con, q):
    try: return [str(r) for r in con.execute(q).fetchall()]
    except Exception as e: return '!! ' + str(e).split('\n')[0][:200]

for name, typ, low, high in C:
    lo, hi = f'cast({low} as {typ})', f'cast({high} as {typ})'
    for version in (2, 3):
        for kind in ('plain', 'key', 'part'):
            t, key = f'"w_{name}"', ' primary key' if kind == 'key' else ''
            by = f" partitioned by ({'x' if version == 3 else 'bucket(4, x)'})" if kind == 'part' else ''
            made = answer(ours, f"create or replace table {t}(n int, x {typ}{key}){by} with ('format-version' = '{version}')")
            if isinstance(made, str):
                refused += 1
                if not any(w in made for w in REFUSED): bad += 1; print('BAD', name, version, kind, made)
                continue
            if isinstance(answer(duck, f'create or replace table {t}(n int, x {typ}{key})'), str): continue
            if kind == 'key': first = [f'insert into {t} values (3, {lo})', f'insert into {t} values (3, {lo}) on conflict do nothing', f'insert into {t} values (4, {hi}) on conflict (x) do update set n = excluded.n + 10', f'insert or replace into {t} values (9, {lo})']
            else: first = [f'insert into {t} values (3, null), (4, {lo}), (5, {hi})']
            steps = [f'insert into {t} values (1, {lo}), (2, {hi})', *first, f'update {t} set n = n + 100 where x = {lo}', f'update {t} set x = {hi} where n = 4',
                f'merge into {t} t using (select 50 n, {hi} x union all select 60, {lo}) s on t.x = s.x when matched then update set n = t.n + s.n when not matched then insert values (s.n, s.x)',
                f'delete from {t} where x = {hi}', f'insert into {t} select n + 7, {hi} from (values (1)) v(n)', f'delete from {t} where x in (select {lo})', f'update {t} set x = null where n = 3',
                f'delete from {t} where x is null', f'alter table {t} alter n type bigint', f'insert into {t} select 77, {lo}', f'alter table {t} add column z {typ} default {hi}',
                *([] if kind == 'key' else [f'insert into {t}(n) values (99)']), f'select count(*) from {t} where x = {lo}', f'select count(*) from {t} where x > {lo}', f'select count(*) from {t} where x between {lo} and {hi} or z = {hi}']
            added = False
            for s in steps:
                want, got = answer(duck, s), answer(ours, s)
                ran += 1
                if isinstance(want, str) and isinstance(got, str): continue
                if isinstance(got, str) and any(w in got for w in REFUSED): refused += 1; break
                added = added or 'add column z' in s
                rows = f'select n, x::varchar{", z::varchar" if added else ""} from {t} order by all'
                # An UPDATE of a key counts other rows in DuckDB.
                if (want != got and not s.startswith('update')) or answer(duck, rows) != answer(ours, rows):
                    bad += 1
                    print('BAD', name, version, kind, s[:200], '\n  duck', str(want)[:200], str(answer(duck, rows))[:300], '\n  ours', str(got)[:200], str(answer(ours, rows))[:300])
                    break
print(f'{ran} statements, {refused} refused, {bad} wrong')
sys.exit(bad > 0)
