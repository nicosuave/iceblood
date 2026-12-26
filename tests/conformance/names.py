#!/usr/bin/env python3
"""How columns are found in data files: by field id, by a name mapping, or by name in files that have neither.

    python3 tests/conformance/names.py ./iceblood [first seed [number of tables]]        (needs duckdb, fastavro and pyarrow)

Each table has columns with names that are easily confused: `a.b` beside a struct `a` with a field `b`, the same field in several structs, `a` and `a_1`.
iceblood writes it, some of its files then lose their field ids, get other names, another order and columns that the table doesn't have, and the table may get
a name mapping, which can leave out a column or a field, whose values in those files are then NULL. Columns and fields are renamed, dropped, added and moved, and take over each other's names, between further rows.
Every value says which column and row it is of, and DuckDB has the same statements on a table of its own."""
import csv, glob, io, json, os, random, shutil, subprocess, sys, tempfile
from collections import Counter
import duckdb, fastavro, pyarrow as pa, pyarrow.parquet as pq

BINARY = os.path.abspath(sys.argv[1]); FIRST, TABLES = int(sys.argv[2]) if len(sys.argv) > 2 else 0, int(sys.argv[3]) if len(sys.argv) > 3 else 200
W = tempfile.mkdtemp(); total = Counter(); NAMES = ['a', 'b', 'c', 'a.b', 'a.c', 'a.b.c', 'a_1', 'b.c', 'element', 'key']


def run(sql):
    p = subprocess.run([BINARY, '--no-init', '--folder', W, sql], capture_output=True, text=True)
    if p.returncode: raise ValueError(p.stderr.strip()[:300] or f'signal {-p.returncode}')
    return [tuple(r) for r in csv.reader(io.StringIO(p.stdout))]


class Node:
    """A column or a field: its name, `int`, `text`, `struct`, `list` or `map`, and what is in it."""
    def __init__(s, r, name, depth=0):
        s.name = name; s.uid = r.randrange(10**6); s.id = None; s.kids = []; s.form = r.choice(['int', 'text'] if depth > 1 else ['int', 'text', 'struct', 'struct', 'struct', 'list', 'map'])
        if s.form == 'struct': s.kids = [Node(r, n, depth + 1) for n in r.sample(NAMES[:6], r.randint(1, 3))]
        if s.form == 'list': s.kids = [Node(r, 'element', depth + 1)]
        if s.form == 'map': s.kids = [Node(r, 'value', 2)]
    def sql(s):
        if s.form == 'struct': return 'struct(' + ', '.join(f'"{k.name}" {k.sql()}' for k in s.kids) + ')'
        return {'int': 'int', 'text': 'varchar'}.get(s.form) or (f'{s.kids[0].sql()}[]' if s.form == 'list' else f'map(varchar, {s.kids[0].sql()})')
    def value(s, k):
        if s.form == 'int': return 'null' if (s.uid + k) % 7 == 0 else str(s.uid * 1000 + k)
        if s.form == 'text': return 'null' if (s.uid + k) % 5 == 0 else f"'t{s.uid}_{k}'"
        if s.form == 'struct': return '{' + ', '.join(f"'{x.name}': {x.value(k)}" for x in s.kids) + '}'
        return f'[{s.kids[0].value(k)}, {s.kids[0].value(k + 1)}]' if s.form == 'list' else f"map {{'k{k}': {s.kids[0].value(k)}}}"
    def leaves(s, path):
        """SQL for each single value under it that structs lead to."""
        if s.form in ('int', 'text'): yield path, s
        for k in s.kids if s.form == 'struct' else []: yield from k.leaves(f'({path})."{k.name}"')
    def all(s):
        yield s
        for k in s.kids: yield from k.all()


def bare(x, n, names, r):
    """The array `x` of node `n` under the names `names` in files, without field ids and with the fields of structs in another order."""
    if n.form == 'struct':
        order = list(range(len(n.kids))); r.shuffle(order); kids = [bare(x.field(i), n.kids[i], names, r) for i in order]
        return pa.StructArray.from_arrays(kids, fields=[pa.field(names[n.kids[i].uid], k.type) for i, k in zip(order, kids)])
    if n.form == 'list': return pa.ListArray.from_arrays(x.offsets, bare(x.values, n.kids[0], names, r))
    if n.form == 'map': return pa.MapArray.from_arrays(x.offsets, x.keys, bare(x.items, n.kids[0], names, r))
    return x


def newest(t): return max(glob.glob(f'{W}/{t}/metadata/v*.metadata.json'), key=lambda p: int(os.path.basename(p)[1:].split('.')[0]))


def give_ids(t, cols):
    m = json.load(open(newest(t))); s = next(s for s in m['schemas'] if s['schema-id'] == m['current-schema-id'])
    def walk(n, i, typ):
        n.id = i
        if n.form == 'struct':
            for k in n.kids: f = next(f for f in typ['fields'] if f['name'] == k.name); walk(k, f['id'], f['type'])
        elif n.form == 'list': walk(n.kids[0], typ['element-id'], typ['element'])
        elif n.form == 'map': n.key = typ['key-id']; walk(n.kids[0], typ['value-id'], typ['value'])
    for c in cols: f = next(f for f in s['fields'] if f['name'] == c.name); walk(c, f['id'], f['type'])


def strip(t, path, cols, names, r):
    """Writes the data file again without field ids."""
    a = pq.read_table(path).combine_chunks(); out = [('k', a['k'].combine_chunks())]
    for c in cols: x = a[c.name]; out.append((names[c.uid], bare(x.combine_chunks() if x.num_chunks != 1 else x.chunk(0), c, names, r)))
    if r.random() < .5: out.append(('zz', pa.array([-1] * a.num_rows))); out.append(('yy', pa.array([{'a': -2, 'b': -3}] * a.num_rows)))
    r.shuffle(out); pq.write_table(pa.Table.from_arrays([x for _, x in out], [n for n, _ in out]), path, row_group_size=5)
    for p in glob.glob(f'{W}/{t}/metadata/*.avro'):
        if os.path.basename(p).startswith('snap-'): continue
        with open(p, 'rb') as f: q = fastavro.reader(f); rows = list(q); schema = q.writer_schema; keys = {k: v for k, v in q.metadata.items() if not k.startswith('avro.')}
        for x in rows:
            if x['data_file']['file_path'].endswith(os.path.basename(path)): x['data_file'].update(file_size_in_bytes=os.path.getsize(path), split_offsets=None, column_sizes=None)
        with open(p, 'wb') as f: fastavro.writer(f, schema, rows, metadata=keys)
        for l in glob.glob(f'{W}/{t}/metadata/snap-*.avro'):
            with open(l, 'rb') as f: q = fastavro.reader(f); rows = list(q); schema = q.writer_schema; keys = {k: v for k, v in q.metadata.items() if not k.startswith('avro.')}
            for x in rows:
                if x['manifest_path'].endswith(os.path.basename(p)): x['manifest_length'] = os.path.getsize(p)
            with open(l, 'wb') as f: fastavro.writer(f, schema, rows, metadata=keys)


def mapping(cols, names, out_of):
    """The name mapping of the columns `cols`, without those whose `uid` is in `out_of`."""
    def one(n):
        out = {'field-id': n.id, 'names': [names[n.uid]]}
        if n.form == 'map': out['fields'] = [{'field-id': n.key, 'names': ['key']}, one(n.kids[0])]
        elif n.kids: out['fields'] = [one(k) for k in n.kids if k.uid not in out_of]
        return out
    return [{'field-id': 1, 'names': ['k']}] + [one(c) for c in cols if c.uid not in out_of]


def check(t, seed, cols, what):
    """All rows, and each value by itself: read, filtered by, and as minimum and maximum."""
    single = [('"' + c.name + '"', c) for c in cols]; leaves = [x for p, c in single for x in c.leaves(f't.{p}')]
    asks = [f"select k, {', '.join(f't.{p}::varchar' for p, _ in single)} from {{}} t order by k"] + [f'select k, t.{p}::varchar from {{}} t order by k' for p, _ in single]
    for p, n in leaves:
        asks += [f'select k, {p}::varchar from {{}} t order by k', f'select count({p}), min({p})::varchar, max({p})::varchar from {{}} t', f'select k from {{}} t where {p} is null order by k']
        for k in (3, 12, 23):
            if n.value(k) != 'null': asks.append(f'select k from {{}} t where {p} = {n.value(k)} order by k'); asks.append(f'select k, {p}::varchar from {{}} t where {p} >= {n.value(k)} order by k')
    for q in asks:
        want = [tuple('NULL' if x is None else str(x) for x in r) for r in D.execute(q.format(t)).fetchall()]
        try: got = run(q.format(t))[1:]
        except ValueError as e: got = str(e)
        total['right' if got == want else 'WRONG'] += 1
        if got != want: bad.append((seed, what, q.format(t), got if isinstance(got, str) else [x for x in got if x not in want][:2], [x for x in want if x not in got][:2] if not isinstance(got, str) else ''))


def table(seed):
    r = random.Random(seed); t = f't{seed}'; cols = [Node(r, n) for n in r.sample(NAMES[:8], r.randint(2, 5))]; how = r.choice(['ids', 'names', 'mapping', 'mapping', 'mapping'])
    steps = [f'format {(v := r.choice([2, 3]))}', how]
    def both(q): steps.append(q[:200]); run(q); D.execute(q)
    make = f"create table {t} (k int, {', '.join(f'"{c.name}" {c.sql()}' for c in cols)})"; run(make + f" with ('format-version' = {v})"); D.execute(make); steps.append(make)
    rows = lambda a, b: both(f"insert into {t} (k, {', '.join(f'"{c.name}"' for c in cols)}) " + ' union all '.join(f"select {k}, {', '.join(f'{c.value(k)}::{c.sql()}' for c in cols)}" for k in range(a, b)))
    rows(0, 10); give_ids(t, cols); data = lambda: set(glob.glob(f'{W}/{t}/data/**/*.parquet', recursive=True)); names = {n.uid: n.name for c in cols for n in c.all()}
    if how == 'mapping' and r.random() < .7:
        # Names of the files that are those of other columns of the table.
        def swap(kids):
            was = [k.name for k in kids]; new = r.sample(was + ['old', 'a.b.old', 'x.a'], len(was)); names.update({k.uid: n for k, n in zip(kids, new)})
        swap(cols)
        for c in cols:
            for n in c.all():
                if n.form == 'struct': swap(n.kids)
    if how != 'ids':
        for p in data(): strip(t, p, cols, names, r)
    if how == 'mapping':
        left_out = set()
        if r.random() < .4:
            c = r.choice(cols); left_out.add(c.uid if c.form != 'struct' or len(c.kids) == 1 else r.choice(c.kids).uid)
            D.execute(f'update {t} set "{c.name}" = ' + ('null' if c.uid in left_out else '{' + ', '.join(f"'{k.name}': " + (f'null::{k.sql()}' if k.uid in left_out else f't."{c.name}"."{k.name}"') for k in c.kids) + '}').replace('t."', f'{t}."'))
        both_map = json.dumps(mapping(cols, names, left_out)); steps.append('mapping ' + both_map); p = newest(t); m = json.load(open(p)); m.setdefault('properties', {})['schema.name-mapping.default'] = both_map; json.dump(m, open(p, 'w'))
    check(t, seed, cols, steps[-1:])
    if how == 'names': return steps
    for i in range(r.randint(1, 4)):
        c = r.choice(cols); do = r.choice(['rename', 'swap', 'field', 'drop', 'add', 'add'])
        # A name with a dot leads into a struct in ALTER TABLE. A mapping gives a new name of a column to it alone, also in the files from before.
        if '.' in c.name and do != 'add': continue
        taken = [x.name for x in cols] + (list(names.values()) if how == 'mapping' else []); free = [n for n in NAMES[:8] + ['d', 'e', 'f', 'g'] if n not in taken and '.' not in n]
        if do == 'rename' and free: n = r.choice(free); both(f'alter table {t} rename column "{c.name}" to "{n}"'); c.name = n
        elif do == 'swap' and how == 'ids' and (others := [x for x in cols if x is not c and '.' not in x.name]):
            d = r.choice(others); a, b = c.name, d.name; both(f'alter table {t} rename column "{a}" to tmp'); both(f'alter table {t} rename column "{b}" to "{a}"'); both(f'alter table {t} rename column tmp to "{b}"'); c.name, d.name = b, a
        elif do == 'field' and c.form == 'struct' and '.' not in c.name:
            k = r.choice(c.kids); n = r.choice(['n1', 'n2', 'a', 'b', 'c'])
            # ALTER TABLE refuses a path that is another column's name too.
            if '.' not in k.name and f'{c.name}.{k.name}' not in [x.name for x in cols] and n not in [x.name for x in c.kids] + (list(names.values()) if how == 'mapping' else []):
                both_q = f'alter table {t} rename column {c.name}.{k.name} to {n}'; both(both_q); k.name = n
        elif do == 'drop' and len(cols) > 2: both(f'alter table {t} drop column "{c.name}"'); cols.remove(c)
        elif do == 'add' and free: d = Node(r, r.choice(free)); both(f'alter table {t} add column "{d.name}" {d.sql()}'); cols.append(d)
        rows(10 * i + 10, 10 * i + 20)
    if r.random() < .5: run(f"delete from {t} where k % 4 = 1"); D.execute(f"delete from {t} where k % 4 = 1"); steps.append('delete')
    check(t, seed, cols, steps[2:]); return steps


D = duckdb.connect(); bad = []; wrong = set()
for seed in range(FIRST, FIRST + TABLES):
    n = len(bad)
    try: table(seed)
    except (ValueError, duckdb.Error) as e: total['STOPPED'] += 1; print(f'STOPPED {seed}: {str(e)[:300]}')
    shutil.rmtree(f'{W}/t{seed}', ignore_errors=True); D.execute(f'drop table if exists t{seed}')
    if len(bad) > n:
        s, what, q, got, want = bad[n]; print(f'WRONG table {s}, {len(bad) - n} answers, such as {q}\n    got      {got}\n    expected {want}\n    after ' + '\n          '.join(x[:400] for x in what)); wrong.add(s)
shutil.rmtree(W); print(', '.join(f'{n} {k}' for k, n in total.items() if n), f'of {TABLES} tables, {len(wrong)} with wrong answers'); sys.exit(bool(bad or total['STOPPED']))
