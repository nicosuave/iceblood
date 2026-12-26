"""Schemas of iceblood's tables evolve where rows, defaults and old partition specs depend on them, and Spark, Trino, PyIceberg and DuckDB read the tables after each step.

    python3 evolved.py ICEBLOOD [part of a table's name ..]

`widened`: columns that an old partition spec has are widened, then rows of its files are deleted, so its manifests are written anew under the new schema. `promoted`: columns with defaults are widened. `inner`: fields with
defaults come into structs, also in structs, lists and maps, and rows are written without them. DuckDB holds the expected rows. It has no such defaults itself, so its statements spell the values out.
"""
import re, sys, time
import tables
from data import LAYOUTS
from tables import Table

ONLY = sys.argv[2:]; L, P, T, D = tables.start(); began = time.time()
S = 'struct(a int, i struct(d date))'; E = 'struct(a int)[]'; M = 'map(varchar, struct(a int))'
LAYOUTS.update({'widened': ('r', [('k', 'bigint'), ('r', 'float'), ('i', 'int'), ('p', 'decimal(5,2)')]), 'promoted': ('', [('k', 'bigint')]), 'inner': ('', [('k', 'bigint'), ('o', S), ('e', E), ('m', M)])})


class Evolved(Table):
    def compare(s, who, rel, want):
        """What two readers get wrong in Spark's tables too isn't counted against ours, if it is all that differs."""
        # PyIceberg 0.12 reads a null map of structs as an empty one, and Trino 484 reads fields that a file lacks as null, whatever their default.
        alike = {'PyIceberg': lambda r: [x or '[]' for x in r], 'Trino': lambda r: [x and re.sub(r"'([fghj])': [^,}]*", r"'\1': NULL", x) for x in r]}.get(who); what = {'PyIceberg': 'null maps of structs', 'Trino': 'defaults of fields'}
        if alike and s.name.startswith('inner'):
            try: got = s.text(rel)
            except Exception as e: s.cant(who, e); return
            if got != want and sorted(map(alike, got)) == sorted(map(alike, want)): tables.TALLY[who, "can't"] += 1; tables.CANT[who, what[who]] += 1; return
        super().compare(who, rel, want)


def make(name, v):
    layout = name.split('_')[0]; t = Evolved(name, layout, v)
    L.ice(f"create table d.{name} ({', '.join(f'{c} {y}' for c, y in t.cols)}) {f'partitioned by ({t.part})' if t.part else ''} with ('format-version' = '{v}')")
    return t


def widened(t, part):
    odd = 'nan' if t.v == 2 else 'inf'  # PyIceberg finds no deletion vector in a partition of NaN.
    if part != 'r': L.ice(f'alter table d.{t.name} set partitioned by ({part})'); t.part = part
    t.do('insert', f"insert into {{t}} values (1, 1.5, 1, 1.5), (2, 0.1, -2, -2.5), (3, 0.1, -2, -2.5), (4, 1.5, 1, 1.5), (5, null, null, null), (6, '{odd}', 7, 0), (7, '{odd}', 7, 0)")
    t.do('partitioned no more', 'alter table {t} reset partitioned by', ['']); t.part = ''
    t.do('widen', ['alter table {t} alter column r type double', 'alter table {t} alter column i type bigint', 'alter table {t} alter column p type decimal(20,2)'])
    t.do('delete one of two rows', 'delete from {t} where k = 2'); t.do('insert of wider values', 'insert into {t} values (8, 1e300, 5000000000, 123456789012.25)')
    t.do('delete a whole file', 'delete from {t} where k in (1, 4)'); t.do('delete by the widened value', 'delete from {t} where r = 0.1::float::double')
    t.do('update', 'update {t} set r = 0.1 where k = 6'); t.do('compaction of manifests', "call system.rewrite_manifests('{t}')", ['']); t.do('partitioned again', f'alter table {{t}} set partitioned by ({part})', ['']); t.part = part
    t.do('insert into the new partitions', 'insert into {t} values (9, 0.1, 5000000000, 123456789012.25)')
    t.do('compaction', "call system.rewrite_data_files(table => '{t}', options => map('rewrite-all', 'true'))", [''])


def promoted(t):
    t.do('insert', 'insert into {t} values (1), (2)')
    for c, y, v, wide, now in (('r', 'float', '0.1', 'double', '0.1'), ('i', 'int', '7', 'bigint', '5000000000'),
                               ('p', 'decimal(5,2)', '1.25', 'decimal(20,2)', '123456789012.25'),
                               ('day', 'date', "date '1969-02-03'", 'timestamp', "timestamp '2024-01-02 03:04:05.000006'")):
        t.do(f'default of {y}', f'alter table {{t}} add column {c} {y} default {v}'); t.do(f'insert of it {c}', f'insert into {{t}} (k) values (1{len(c)}{ord(c[0])})')
        t.do(f'{y} to {wide}', f'alter table {{t}} alter column {c} type {wide}', [f'alter table {{t}} alter column {c} drop default', f'alter table {{t}} alter column {c} type {wide}', f'alter table {{t}} alter column {c} set default {v}::{y}'])
        t.do(f'insert after it {c}', f'insert into {{t}} (k) values (2{len(c)}{ord(c[0])})'); t.do(f'another default {c}', f'alter table {{t}} alter column {c} set default {now}'); t.do(f'insert of that {c}', f'insert into {{t}} (k) values (3{len(c)}{ord(c[0])})')
    t.do('delete by a default', "delete from {t} where day = timestamp '1969-02-03 00:00:00' and k = 1"); t.do('update of all', 'update {t} set k = k + 1000')


def inner(t):
    """DuckDB's rows are worked out by `wide`: each struct that is there has the field with its default."""
    a = "values (1, null, null, null), (2, {'a': 1, 'i': {'d': '2020-01-01'::date}}, [{'a': 1}], map {'x': {'a': 1}}), (3, {'a': null, 'i': null}, [null, {'a': 3}], map {'x': {'a': 1}, 'y': null}), (4, {'a': 4, 'i': {'d': null}}, [], map([]::varchar[], []::struct(a int)[]))"
    more = lambda k: a.replace('(1,', f'({k + 1},').replace('(2,', f'({k + 2},').replace('(3,', f'({k + 3},').replace('(4,', f'({k + 4},')
    t.do('insert', 'insert into {t} ' + a)
    # What the rows of `a` are with the fields, where `f`, `g`, `h` and `j` are their defaults.
    def wide(k, f, g, h, j):
        return f"""select k::bigint k, case when o is null then null else {{'a': o.a::int, 'i': case when o.i is null then null else {{'d': o.i.d, 'g': {g}::varchar}} end, 'f': {f}::float}} end o,
          list_transform(e, lambda x: case when x is null then null else {{'a': x.a::int, 'h': {h}::int}} end) e,
          case when m is null then null when cardinality(m) = 0 then map([]::varchar[], []::struct(a int, j date)[]) else map(map_keys(m), list_transform(map_values(m), lambda x: case when x is null then null else {{'a': x.a::int, 'j': {j}::date}} end)) end m
          from ({more(k)}) z(k, o, e, m)"""
    one = ('0.1', "'o''ne'", '7', "'2020-02-29'"); two = ('2.5', "'two'", '8', "'1969-12-31'")
    fields = [('o.f', 'float'), ('o.i.g', 'varchar'), ('e.element.h', 'int'), ('m.value.j', 'date')]
    t.do('add the fields', [f'alter table {{t}} add column {c} {y} default {v}' for (c, y), v in zip(fields, one)], 'create or replace table {t} as ' + wide(0, *one))
    t.do('insert without them', 'insert into {t} ' + more(10), 'insert into {t} ' + wide(10, *one))
    t.do('change the defaults', [f'alter table {{t}} alter column {c} set default {v}' for (c, _), v in zip(fields[:2], two[:2])], [''])
    t.do('insert of the others', 'insert into {t} ' + more(20), 'insert into {t} ' + wide(20, *two[:2], *one[2:])); t.do('insert of null for them', "insert into {t} (k, o) values (30, {'a': 1, 'i': {'d': null, 'g': null}, 'f': null})")
    t.do('insert of texts', "insert into {t} (k, o) values (31, {'a': 1, 'i': {'d': null, 'g': 'x'}, 'f': 0.1})"); t.do('update by a default', 'update {t} set k = k + 100 where o.f = 0.1::float')
    t.do('delete by a default', "delete from {t} where o.i.g = 'o''ne'"); t.do('delete where the struct is null', 'delete from {t} where o.f is null and k < 100')
    t.do('widen a field', 'alter table {t} alter column o.f type double', "create or replace table {t} as select k, case when o is null then null else {'a': o.a, 'i': o.i, 'f': o.f::double} end o, e, m from {t}")
    t.do('compaction', "call system.rewrite_data_files(table => '{t}', options => map('rewrite-all', 'true'))", [''])


ALL = [(f'widened_{n}_v{v}', v, lambda t, p=p: widened(t, p)) for n, p in (('r', 'r'), ('all', 'r, i, p'), ('hash', 'bucket(4, i), truncate(1, p), r')) for v in (2, 3)] + [('promoted_v3', 3, promoted), ('inner_v3', 3, inner)]
for name, v, steps in ALL:
    if ONLY and not any(o in name for o in ONLY): continue
    t = make(name, v)
    try: steps(t)
    except RuntimeError as e: t.say('REFUSED', 'iceblood', 'the statement: ' + str(e)[:400])
tables.end(began)
