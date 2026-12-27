"""iceblood, Spark, Trino, PyIceberg and Flink change the same tables in random turns, and all of them read them after every step.

    python3 mixed.py ICEBLOOD [SEED [STEPS [part of a table's name ..]]]

A step is a statement of one of them: inserts, also in an order that the files declare, overwrites of a table or its partitions, indexes that are Bloom filters, deletes, updates, merges, transactions, columns added, renamed, widened, moved and dropped, new defaults, other partitions, compaction of data, deletes and manifests,
statistics, expiry, rollback, a branch that is written to and then becomes main, and upgrades of the format. DuckDB gets the same change and says what the rows should be.
`spec.py` and `history.py` check files and metadata against the specification, and states from before are read again until they expire.
What an engine can't do is counted apart and leaves the table as it was; what iceblood can't is a fault. Without names it runs as up to four processes.
"""
import random, re, sys, time, traceback
SEED, STEPS = (int(x) for x in (sys.argv[2:4] + ['1', '40'][len(sys.argv[2:4]):])); HOW = sys.argv[2:4]; sys.argv[2:4] = []
import tables
from tables import FLINK_TYPES, TRINO_TYPES, Table, in_parts
from data import LAYOUTS, SORTED, rows
from flink import Flink
from pyiceberg.types import IntegerType, StringType

# Name: who makes the table, its layout and version, who changes it beside iceblood, and properties. In the layouts `real` and `uuid` others write partitions that some can't read or find again.
ALL = 'spark trino py'
KINDS = {'ice_plain_v2': (ALL, {}), 'ice_g_v3': (ALL, {}), 'spark_hash_v3': (ALL, {'write.delete.mode': 'merge-on-read', 'write.update.mode': 'merge-on-read', 'write.merge.mode': 'merge-on-read'}), 'flink_plain_v2': ('spark trino flink', {}), 'ice_time_v3': (ALL, {}),
         'trino_text_v2': (ALL, {}), 'spark_units_v1': (ALL, {}), 'py_g_v2': (ALL, {}), 'ice_ranked_v3': ('spark trino', {}), 'spark_decimal_v2': (ALL, {'write.delete.mode': 'merge-on-read', 'write.update.mode': 'merge-on-read', 'write.merge.mode': 'copy-on-write', 'write.delete.granularity': 'partition'}),
         'ice_real_v3': ('spark', {}), 'flink_g_v3': ('spark flink', {}), 'spark_worded_v3': ('spark trino', {'write.format.default': 'orc'}), 'ice_bytes_v2': (ALL, {}), 'trino_hash_v3': (ALL, {}), 'spark_plain_v2': (ALL, {'write.format.default': 'avro', 'write.delete.mode': 'merge-on-read', 'write.update.mode': 'merge-on-read'})}
POOL = 4000
SPARK_PARTS = {'day': 'days', 'year': 'years', 'hour': 'hours'}


def pool(t):
    """The rows that all inserts take theirs from, as the table `d.pool_..` in the catalog and in DuckDB. Everybody can write them (see `made` in foreign.py)."""
    q = rows(0, POOL).replace('chr(1114111)', 'chr(1114110)').replace('(-2147483648)::int', '(-2147483600)::int').replace('22:00:00.000001', '22:00:00.500001').replace('20:59:59.999999', '20:59:58.999999')
    x = D.execute(f"select {', '.join(t.now)} from ({q})").to_arrow_table(); D.register('x', x); D.execute(f'create table pool_{t.name} as select * from x'); P.create_table('d.pool_' + t.name, x.schema, properties={'write.parquet.compression-codec': 'zstd'}).append(x)


class Mixed(Table):
    def __init__(s, name, others, props):
        s.maker, layout, v = name.split('_')[:3]; super().__init__(name, layout, int(v[1:])); s.R = random.Random(f'{SEED} {name}'); s.others = others.split(); s.src = {c: c for c, _ in s.cols}; s.next = 0; s.wide = {'i': 'bigint', 'r': 'double', 'd9': 'decimal(12,2)'}
        s.default = {}; s.old = []; s.count = 0; s.parts = [p for p in s.part.split(', ') if p] if '(' not in s.part else re.findall(r'\w+\([^)]*\)|\w+', s.part); s.fixed = set(re.findall(r'\b(?:k|g|b|i|n|r|f|d9|d18|d38|day|ts|tz|s|x)\b', s.part + ' ' + (s.order or '')))
        s.props = props; pool(s)
        if s.maker == 'ice': L.ice(f"create table d.{name} ({', '.join(f'{c} {y}' for c, y in s.cols)}) {f'partitioned by ({s.part})' if s.part else ''} with ('format-version'='{s.v}')"); s.order and L.ice(f'alter table d.{name} write ordered by {s.order}')
        elif s.maker == 'trino':
            T.run(f"create table d.{name} ({', '.join(f'{c} {TRINO_TYPES.get(y, y)}' for c, y in s.cols)}) with (format_version = {s.v}, partitioning = array[{', '.join(map(s.trino_part, s.parts))}])")
        elif s.maker == 'flink':
            s.key = ['k', 'g'] if s.parts == ['g'] else ['k']; F.run('use catalog l')
            F.run(f"create table l.d.{name} ({', '.join(f'`{c}` {FLINK_TYPES[c]}' + (' not null' if c in s.key else '') for c, _ in s.cols)}, primary key ({', '.join(s.key)}) not enforced) {f'partitioned by ({s.part})' if s.part else ''} with ('format-version'='{s.v}')")
        else: tables.make_by_spark(s, props)
        if s.maker != 'spark' and props: L.spark(f"alter table d.{name} set tblproperties({', '.join(f'{k!r}={v!r}' for k, v in props.items())})")

    def trino_part(s, p):
        m = re.fullmatch(r'(bucket|truncate)\((\d+), (\w+)\)', p); return f"'{m[1]}({m[3]}, {m[2]})'" if m else f"'{p}'"

    def run(s, who, q):
        q = q.replace('{t}', 'd.' + s.name).replace('{pool}', 'd.pool_' + s.name)
        if who == 'spark': q = re.sub(r"\btimestamp '", "timestamp_ntz '", q)
        return {'ice': L.ice, 'spark': L.spark, 'trino': T.run, 'flink': lambda q: F.run(q)}[who](q)

    def both(s, who, what, do, *duck, still=None):
        """`do` is what `who` runs, a statement, several or a function. The same change goes to DuckDB if it worked."""
        s.what = f'{s.count} {who}: {what}'; s.still = still
        with open(L.W + '/steps.txt', 'a') as f: print(s.name, s.what, do if not callable(do) else '', file=f)
        try: do() if callable(do) else [s.run(who, q) for q in ([do] if isinstance(do, str) else do)]
        except Exception as e:
            m = re.sub(r'\s+', ' ', f'{type(e).__name__} {e}')[:300]
            if who == 'ice': s.say('REFUSED', 'iceblood', f'{do if not callable(do) else what}: {m}'); raise RuntimeError(m)
            # What an engine doesn't know it refuses. When it fails within, that may be over something iceblood wrote.
            if re.search('GENERIC_INTERNAL_ERROR|NullPointerException|ClassCastException|IndexOutOfBounds', m): s.say('REFUSED', who, f'{do if not callable(do) else what}: {m}'); return False
            w = 'write by ' + who; tables.TALLY[w, "can't"] += 1; tables.CANT[w, f"{s.name}, {what.split(' of ')[0]}: " + re.sub(r'[0-9a-f-]{20,}|\d{3,}|pool_\w+', '#', m)[:170]] += 1
            # Even so another reader has to find the table as it was. The statement may have been several commits.
            s.what += ' (failed)'; s.still = None; s.check(); return False
        for q in duck: D.execute(q.replace('{t}', s.name).replace('{pool}', 'pool_' + s.name))
        tables.TALLY['write by ' + ('iceblood' if who == 'ice' else who), 'right'] += 1; s.check(); return True

    # ---- Changes of rows ----

    def cond(s, who):
        """A condition that all understand alike, and PyIceberg's own form of it where it has one."""
        R = s.R; n = s.next; back = {v: c for c, v in s.src.items() if v}; at = lambda c: back.get(c); a = R.randint(0, max(n, 1)); m = R.randint(3, 9)
        out = [(f'k % {m} = {R.randint(0, m - 1)}', None), (f'k between {a} and {a + R.randint(0, 60)}', f'k >= {a} and k <= {a + 30}'), (f'k = {a}', f'k = {a}')]
        g = R.randint(0, 3)
        if at('g'): out += [(f"{at('g')} = {g} and k % 3 = 1", None), (f"{at('g')} = {g} and k < {a}", f"{at('g')} = {g} and k < {a}"), (f"{at('g')} is null and k % 2 = 0", None)]
        if at('s'): out += [(f"{at('s')} = 's{g}'", f"{at('s')} = 's{g}'"), (f"{at('s')} like 'a/%'", None), (f"{at('s')} is null", f"{at('s')} is null")]
        if at('i'): out += [(f"{at('i')} < -300", f"{at('i')} < -300"), (f"{at('i')} = 2147483647", f"{at('i')} = 2147483647")]
        if at('d9'): out += [(f"{at('d9')} > 0 and k % 4 = 1", None)]
        if at('d18'): out += [(f"{at('d18')} < {-7 * a}", None)]
        if at('ts'): out += [(f"{at('ts')} < timestamp '1970-01-01 12:00:00'", None)]
        if at('st'): out += [(f"{at('st')}.a > {a}", None)]
        # Trino 484 drops whole partitions for `i < -300`, also those where i is null, if they are by truncate(i).
        if who == 'trino' and any(re.fullmatch(r'truncate\(\d+, i\)', x) for x in s.parts): out = [x for x in out if ' < -300' not in x[0]]
        out = [(q, p if q == p or p is None else q.replace(f'between {a} and', f'>= {a} and k <=')) for q, p in out]
        return R.choice([x for x in out if x[1]] if who == 'py' else out)

    def touched(s, c): return {r[0] for r in D.execute(f'select k from {s.name} where {c}').fetchall()}

    def untouched(s, c): return {r[0] for r in D.execute(f'select k from {s.name}').fetchall()} - s.touched(c)

    def given(s, who):
        """What to insert into which columns. Only iceblood leaves some out: all others may write null where there is a default."""
        c = [x for x in s.src if x not in s.default or who == 'ice']
        if who == 'ice' and s.R.random() < .3: must = getattr(s, 'key', ['k']); c = must + s.R.sample([x for x in c if x not in must], len(c) // 2)
        return c

    def picked(s, who, c, at=''):
        """The columns of the pool for the columns `c`, and small numbers for those that were added."""
        name = lambda x: '`day`' if x == 'day' and who == 'flink' else '`tz`' if x == 'tz' and who == 'flink' else x
        def one(x):
            if s.src[x] is None: return f'{at}k % 5'
            v = at + name(s.src[x])
            if getattr(s, 'key', None) and s.src[x] in s.key and x != 'k': v = f'coalesce({v}, 0)'
            return v
        return ', '.join(f'cast({one(x)} as int)' if s.src[x] is None else one(x) for x in c)

    def insert(s, who, n=None):
        n = n or s.R.choice([1, 5, 40, 120]); a = s.next; s.next += n; c = list(s.src) if who != 'ice' else s.given(who); w = f'where k >= {a} and k < {a + n}'; put = f"insert into {{t}} ({', '.join(c)}) select {s.picked('duck', c)} from {{pool}} {w}"
        if who == 'py':
            x = D.execute(f"select {', '.join(f'{p} as {q}' for p, q in zip(s.split(s.picked('duck', c)), c))} from pool_{s.name} {w}").to_arrow_table(); return s.both(who, f'insert of {n}', lambda: s.table().append(s.fit(x)), put, still=True)
        if who == 'flink': return s.both(who, f'insert of {n}', f"insert into {{t}} ({', '.join('`' + x + '`' for x in c)}) select {s.picked('flink', c)} from {{pool}} {w}".replace('{pool}', f'l.d.pool_{s.name}').replace('{t}', 'l.d.' + s.name), put, still=True)
        s.both(who, f'insert of {n}', put, put, still=True)

    def ordered_insert(s, who):
        """Rows that iceblood writes in some order, which their files then declare."""
        n = s.R.choice([5, 40, 120]); a = s.next; s.next += n; c = list(s.src); o = s.R.sample([x for x in c if s.src[x] not in ('l', 'm', 'st', 'u', 'x')], s.R.randint(1, 2)); o = ', '.join(x + s.R.choice(['', ' desc', ' nulls first']) for x in o)
        put = f"insert into {{t}} ({', '.join(c)}) select * from (select {', '.join(f'{p} as {q}' for p, q in zip(s.split(s.picked('duck', c)), c))} from {{pool}} where k >= {a} and k < {a + n}) order by {o}"
        s.both('ice', f'insert of {n} by {o}', put, put, still=True)

    def overwrite(s, who):
        """INSERT OVERWRITE of the whole table, or of the partitions that get rows."""
        if who not in ('ice', 'spark') or s.v < 2: return
        n = s.R.choice([3, 40, 120]); a = s.next; s.next += n; c = list(s.src) if who == 'spark' else s.given(who); w = f'where k >= {a} and k < {a + n}'; gone = 'delete from {t}'
        at = {f['id']: f['name'] for x in s.meta['schemas'] if x['schema-id'] == s.meta['current-schema-id'] for f in x['fields']}; spec = next(x for x in s.meta['partition-specs'] if x['spec-id'] == s.meta['default-spec-id'])['fields']; keys = []
        for f in spec:
            x, h = at.get(f['source-id']), f['transform']
            if h == 'void': continue
            m = re.fullmatch(r'truncate\[(\d+)\]', h); keys.append({'identity': x, 'day': f'{x}::date', 'month': f"date_trunc('month', {x})", 'year': f'year({x})'}.get(h) if not m else f'left({x}, {m[1]})' if s.src.get(x) == 's' else None)
        # DuckDB has no bucket(). iceblood refuses files of other specs, Spark counts them in where they fit.
        dynamic = None not in keys and len(s.meta['partition-specs']) == 1 and s.R.random() < .75
        put = f"insert into {{t}} ({', '.join(c)}) select {s.picked('duck', c)} from {{pool}} {w}"; mode = 'dynamic' if dynamic else 'static'
        if dynamic and keys:
            new = f"select {s.picked('duck', c)} from {{pool}} {w}"; D.execute(f'create or replace temp table fresh as select * from {s.name} limit 0'); D.execute(f"insert into fresh ({', '.join(c)}) {new}".replace('{pool}', 'pool_' + s.name))
            gone = 'delete from {t} where ' + f"exists (select 1 from (select {', '.join(f'{k} as p{i}' for i, k in enumerate(keys))} from fresh) z where {' and '.join(f'z.p{i} is not distinct from {k}' for i, k in enumerate(keys))})"
        q = put.replace('insert into', 'insert overwrite', 1)
        if who == 'ice': s.both(who, f'overwrite of {n}, {mode}', f"set iceberg_partition_overwrite_mode = '{mode}'; {q}", gone, put, still=True)
        else:
            L.S.conf.set('spark.sql.sources.partitionOverwriteMode', mode)
            s.both(who, f'overwrite of {n}, {mode}', q, gone, put, still=True)

    def index(s, who):
        """An index for lookups: files written from now on have Bloom filters. None is made for a column that can't have one."""
        i = getattr(s, 'indexed', None)
        if i: q = f'drop index {i} on {{t}}'; s.indexed = None
        else:
            c = s.R.sample([x for x in s.src if s.src[x] in ('k', 's', 'n', 'i', 'day', 'd18', None)], 1); s.indexed = f'ix{s.count}'; q = f"create index {s.indexed} on {{t}} ({', '.join(c)})"
        s.both('ice', q, q, still=True)

    def split(s, q): return [x.strip() for x in re.split(r', (?![^()]*\))', q)]

    def table(s): return P.load_table('d.' + s.name)

    def fit(s, x):
        """An Arrow table in the types that the table has now, in its order."""
        want = s.table().schema().as_arrow(); return x.select([f.name for f in want]).cast(want)

    def delete(s, who):
        c, p = s.cond(who); q = f'delete from {{t}} where {c}'; s.both(who, f'delete where {c}', (lambda: s.table().delete(p)) if who == 'py' else q, q, still=True)

    def sets(s, who):
        R = s.R; back = {v: c for c, v in s.src.items() if v}; n = R.randint(0, 9); o = {'s': [f"'u{n}'", 'null', "''"], 'n': ['k * 2', 'null'], 'i': [str(n), '-2147483600'], 'd9': ['-1.5', 'null'], 'g': [str(n % 4)] + ['null'] * (not hasattr(s, 'key')), 'b': ['true', 'null'],
                  'f': ['0.5e0', 'null'], 'ts': [f"timestamp '2024-02-2{n} 23:00:00'"], 'x': ['null'], 'l': ['null'], 'day': [f"date '196{n}-03-01'"]}
        o = {back[c]: v for c, v in o.items() if c in back}; o.update({c: [str(n), 'null'] for c, v in s.src.items() if v is None}); return {c: R.choice(o[c]) for c in R.sample(sorted(o), min(len(o), R.randint(1, 3)))}

    def update(s, who):
        c, _ = s.cond(who); q = f"update {{t}} set {', '.join(f'{a} = {b}' for a, b in s.sets(who).items())} where {c}"; s.both(who, q[15:], q, q, still=s.untouched(c))

    def merge(s, who):
        """Some rows of old are deleted or updated, and new ones come."""
        R = s.R; a = R.randint(0, max(0, s.next - 1)); b = min(s.next, a + R.choice([3, 30, 90])); new = R.choice([0, 4, 30]); s.next += new; w = f'k >= {a} and k < {b} or k >= {s.next - new} and k < {s.next}'; c = [x for x in list(s.src)]; on = f'(select * from {{pool}} where {w})'
        have = {r[0] for r in D.execute(f'select k from {s.name}').fetchall()}
        if who in ('py', 'flink'):
            # Both know only an upsert: PyIceberg writes what differs, Flink deletes by key and writes all.
            gone = f"delete from {{t}} where k in (select k from {{pool}} where {w})" + (f" and exists (select 1 from {{pool}} p where p.k = {{t}}.k and coalesce(p.g, 0) = {{t}}.{next(x for x, y in s.src.items() if y == 'g')})" if getattr(s, 'key', []) == ['k', 'g'] else ''); put = f"insert into {{t}} ({', '.join(c)}) select {s.picked('duck', c)} from {{pool}} where {w}"
            s.ids = {k: v for k, v in s.ids.items() if k in have and not (a <= k < b)}
            if who == 'py':
                x = D.execute(f"select {', '.join(f'{p} as {q}' for p, q in zip(s.split(s.picked('duck', c)), c))} from pool_{s.name} where {w}").to_arrow_table(); return s.both(who, 'upsert', lambda: s.table().upsert(s.fit(x), join_cols=['k']), gone, put)
            return s.both(who, 'upsert', f"insert into l.d.{s.name} /*+ OPTIONS('upsert-enabled'='true') */ ({', '.join('`' + x + '`' for x in c)}) select {s.picked('flink', c)} from l.d.pool_{s.name} where {w}", gone, put)
        m = R.randint(2, 5); ups = {x: (f'c.{s.src[x]}' if s.src[x] and R.random() < .5 and x in ('s', 'n', 'd18') else y) for x, y in s.sets(who).items()}; ups = {x: y.replace('k * 2', 'o.k * 2') for x, y in ups.items()}; put = [x for x in c if x not in s.default]
        q = f"merge into {{t}} o using {on} c on o.k = c.k when matched and c.k % {m} = 0 then delete when matched then update set {', '.join(f'{x} = {y}' for x, y in ups.items())} when not matched then insert ({', '.join(put)}) values ({s.picked(who, put, 'c.')})"
        # Columns with a default that are left out get it from iceblood and DuckDB; others may write null, so they leave such tables to it.
        if s.default and who != 'ice': s.next -= new; return s.update(who)
        s.both(who, f'merge of {a} to {b} and {new} new', q, q, still={k for k in have if not a <= k < b})

    def transaction(s, who):
        c, d = s.cond('ice')[0], s.cond('ice')[0]; n = 7; a = s.next; s.next += n; cs = list(s.src); qs = [f'delete from {{t}} where {c}', f"insert into {{t}} ({', '.join(cs)}) select {s.picked('duck', cs)} from {{pool}} where k >= {a} and k < {a + n}", f"update {{t}} set {', '.join(f'{x} = {y}' for x, y in s.sets('ice').items())} where {d}"]
        s.R.shuffle(qs); s.both('ice', 'transaction ' + '; '.join(qs), 'begin; ' + '; '.join(qs) + '; commit', *qs)

    # ---- Changes of the table ----

    def alter(s, who):
        R = s.R; n = f'n{R.randint(10, 99)}'; kind = {'spark': 'type', 'ice': 'type', 'trino': 'set data type'}.get(who); word = 'integer' if who == 'trino' else 'int'; loose = [c for c in s.src if c != 'k' and s.src[c] not in s.fixed and s.src[c] not in ('s', 'g')]; r = R.random()
        if who == 'flink': return
        if n in s.src: return
        if who == 'py':
            def grow():
                with s.table().update_schema() as u: u.add_column(n, IntegerType())
            if s.both(who, f'add column {n}', grow, f'alter table {{t}} add column {n} int', still=True): s.src[n] = None
            return
        # Iceberg Java can't read defaults of columns that an ORC file lacks.
        if r < .15 and s.v >= 3 and who == 'ice' and s.props.get('write.format.default') != 'orc':
            v = R.randint(1, 9)
            if s.both(who, f'add column {n} default {v}', f'alter table {{t}} add column {n} int default {v}', f'alter table {{t}} add column {n} int default {v}', still=True): s.src[n] = None; s.default[n] = v
        elif r < .22 and s.default and who == 'ice':
            c = R.choice(sorted(s.default)); v = R.randint(10, 19); q = f'alter table {{t}} alter column {c} set default {v}'
            if s.both(who, f'default of {c} is {v}', q, q, still=True): s.default[c] = v
        elif r < .4:
            if s.both(who, f'add column {n}', f'alter table {{t}} add column {n} {word}', f'alter table {{t}} add column {n} int', still=True): s.src[n] = None
        elif r < .6:
            c = R.choice([x for x in s.src if x != 'k' and not hasattr(s, 'key')] or ['k']); q = f'alter table {{t}} rename column {c} to {n}'
            # A name that came back shall not be another column's.
            if c != 'k' and s.both(who, f'rename {c} to {n}', q, q, still=True): s.src = {n if x == c else x: y for x, y in s.src.items()}; s.default = {n if x == c else x: y for x, y in s.default.items()}
        elif r < .75 and s.wide:
            c0 = R.choice(sorted(s.wide)); c = next((x for x, y in s.src.items() if y == c0), None); y = s.wide.pop(c0)
            if c and not any(c0 in p for p in s.parts): s.both(who, f'widen {c}', f'alter table {{t}} alter column {c} {kind} {y}', f'alter table {{t}} alter column {c} type {y}', still=True)
        elif r < .85 and who == 'spark': c = R.choice(list(s.src)); s.both(who, f'move {c}', f'alter table {{t}} alter column {c} first', still=True)
        elif loose:
            c = R.choice(loose); q = f'alter table {{t}} drop column {c}'
            if s.both(who, f'drop {c}', q, q, still=True): s.src.pop(c); s.default.pop(c, None)

    def partitions(s, who):
        """One partition field more or less."""
        if who in ('py', 'flink') or hasattr(s, 'key'): return
        R = s.R; at = {v: c for c, v in s.src.items() if v}; new = [f'bucket({R.randint(2, 4)}, k)']
        if 's' in at: new += [f"truncate({R.randint(1, 3)}, {at['s']})"]
        if 'ts' in at: new += [f"{R.choice(['day', 'year'])}({at['ts']})"]
        if 'g' in at: new += [at['g']]
        source = lambda p: re.search(r'(\w+)\)?$', p)[1]; p = R.choice(new); words = lambda p: re.sub(r'^(day|year|hour)\(', lambda m: SPARK_PARTS[m[1]] + '(', p) if who == 'spark' else p
        # The names in s.parts may be older than a rename, so only fields that were added here, by columns that have the same name still, are dropped.
        mine = [x for x in s.parts if x in getattr(s, 'added', []) and source(x) in s.src]; s.added = getattr(s, 'added', [])
        if who == 'trino':
            if len(s.parts) != len(mine) or p in mine: return
            to = mine[1:] if len(mine) > 1 else mine + [p]
            if s.both(who, f'partitions {to}', f"alter table {{t}} set properties partitioning = array[{', '.join(map(s.trino_part, to))}]", still=True): s.parts = to; s.added = list(to); s.fix(to)
        elif mine and R.random() < .5:
            x = R.choice(mine)
            if s.both(who, f'drop partition field {x}', f'alter table {{t}} drop partition field {words(x)}', still=True): s.parts.remove(x)
        elif len(s.parts) < 3 and source(p) not in [source(x) for x in s.parts]:
            if s.both(who, f'add partition field {p}', f'alter table {{t}} add partition field {words(p)}', still=True): s.parts.append(p); s.added.append(p); s.fix([p])

    def fix(s, parts): s.fixed |= {s.src.get(re.search(r'(\w+)\)?$', p)[1]) for p in parts} - {None}

    def upkeep(s, who):
        R = s.R; f = 'l.system' if who == 'spark' else 'system'; t = "table => 'd.%s'" % s.name; one = f"options => map('rewrite-all', 'true')"
        if who == 'trino': q = R.choice(['alter table {t} execute optimize', 'alter table {t} execute optimize_manifests', 'analyze {t}'])
        elif who in ('py', 'flink'): return
        else:
            o = [f'call {f}.rewrite_data_files({t}, {one})', f"call {f}.rewrite_data_files({t}, options => map('min-input-files', '2', 'delete-file-threshold', '1'))", f'call {f}.rewrite_manifests({t})', f"call {f}.expire_snapshots({t}, older_than => timestamp '2100-01-01 00:00:00', retain_last => {R.randint(1, 3)})", f'call {f}.compute_table_stats({t})',
                 f"call {f}.rewrite_data_files({t}, strategy => 'sort', sort_order => 'k desc', {one})", f"call {f}.rewrite_data_files({t}, where => 'k < {R.randint(0, s.next)}', {one})"] + [f'call {f}.rewrite_position_delete_files({t}, {one})'] * 2 + [f'call {f}.compute_partition_stats({t})'] * bool(s.parts)
            q = R.choice(o)
        # Spark's parser takes `timestamp '..'` here as it is.
        s.both(who, re.sub(r'\(table => [^,)]*,? ?', '(', q), (lambda: L.spark(q)) if who == 'spark' else q, still=True)

    def upgrade(s, who):
        if s.v >= 3 or who in ('py', 'flink'): return
        v = s.v + 1; q = {'trino': f'alter table {{t}} set properties format_version = {v}', 'spark': f"alter table {{t}} set tblproperties('format-version'='{v}')", 'ice': f"alter table {{t}} set ('format-version' = '{v}')"}[who]
        if s.both(who, f'upgrade to version {v}', q, still=True): s.v = v

    def branch(s, who):
        """Others write to a branch, which then becomes main. Neither step changes main before."""
        if who not in ('ice', 'spark') or not s.meta.get('current-snapshot-id') or s.v < 2: return
        b = f'b{s.count}'; q = f'alter table {{t}} create branch {b}'; n = 9; a = s.next; s.next += n; c = list(s.src); put = f"insert into {{x}} ({', '.join(c)}) select {s.picked('duck', c)} from {{pool}} where k >= {a} and k < {a + n}"; other = 'spark' if who == 'ice' else 'ice'
        if not s.both(who, f'create branch {b}', q, still=True): return
        if s.both(other, f'insert into branch {b}', put.replace('{x}', '{t}.branch_' + b), still=True): s.both(who, f'fast forward to {b}', f"call {'l.' if who == 'spark' else ''}system.fast_forward('d.{s.name}', 'main', '{b}')", put.replace('{x}', '{t}'), still=True)
        s.both(who, f'drop branch {b}', f'alter table {{t}} drop branch {b}', still=True)

    # ---- States from before ----

    def shape(s): return D.execute(f'select column_name, data_type, column_default from (select * from duckdb_columns()) where table_name = ? order by column_index', [s.name]).fetchall()

    def keep(s):
        # A snapshot has the columns of its commit, so a state with others can't be read again by it.
        i = s.meta.get('current-snapshot-id'); now = next((x for x in s.meta.get('snapshots', []) if x['snapshot-id'] == i), {})
        if now.get('schema-id') == s.meta.get('current-schema-id') and i and i not in [o[0] for o in s.old]: n = f'old_{s.name}_{s.count}'; D.execute(f'create table {n} as select * from {s.name}'); s.old.append((i, n, s.shape(), dict(s.src)))

    def then(s):
        """What is left of the states from before is still what it was, for iceblood and Spark."""
        there = {x['snapshot-id'] for x in s.meta['snapshots']}; s.old = [o for o in s.old if o[0] in there]; names = s.names
        for i, n, _, _ in s.old[-3:]:
            # An older snapshot has the columns of its own time.
            s.columns = tables.columns(n); s.names = [c for c, _ in s.columns]; want = s.text(n); out = f'{L.W}/old.parquet'; what = s.what; s.what += f', snapshot {i} of before'
            try: L.ice(f"copy (select {', '.join(s.names)} from d.{s.name} version as of {i}) to '{out}' (format parquet)"); s.compare('iceblood', f"'{out}'", want)
            except RuntimeError as e: s.say('REFUSED', 'iceblood', str(e))
            try: D.register('spark_rows', L.S.sql(f"select {', '.join(s.names)} from d.{s.name} version as of {i}").toArrow()); s.compare('Spark', 'spark_rows', want)
            except Exception as e: s.cant('Spark', e)
            s.what = what
        s.names = names

    def rollback(s, who):
        # Without the partitions and columns of then the rows would be others.
        same = [o for o in s.old[:-1] if o[2] == s.shape() and o[3] == s.src and o[0] in {x['snapshot-id'] for x in s.meta['snapshots']}]
        # Going back is allowed only to an ancestor of the current snapshot.
        up = {x['snapshot-id']: x.get('parent-snapshot-id') for x in s.meta['snapshots']}; i = s.meta.get('current-snapshot-id'); above = []
        while i in up: above.append(i); i = up[i]
        same = [o for o in same if o[0] in above]
        if who not in ('ice', 'spark') or not same: return
        i, n, _, _ = s.R.choice(same); s.ids = {}; s.both(who, f'rollback to {i}', f"call {'l.' if who == 'spark' else ''}system.rollback_to_snapshot('d.{s.name}', {i})", 'delete from {t}', f'insert into {{t}} by name select * from {n}')

    def life(s):
        s.what = '0 create'; s.check(); s.insert(s.maker if s.maker in ('trino', 'flink') else 'ice' if s.v > 1 else 'spark', 150)
        if s.v == 1: s.insert('spark', 40); s.update('spark'); s.upgrade('ice')
        do = [(s.insert, 14), (s.ordered_insert, 8), (s.overwrite, 8), (s.index, 3), (s.delete, 16), (s.update, 16), (s.merge, 14), (s.transaction, 5), (s.alter, 12), (s.partitions, 6), (s.upkeep, 20), (s.upgrade, 1), (s.branch, 3), (s.rollback, 3)]
        while s.count < STEPS and s.next < POOL - 200:
            f = s.R.choices([a for a, _ in do], [b for _, b in do])[0]; who = 'ice' if f in (s.transaction, s.ordered_insert, s.index) or s.R.random() < .45 else s.R.choice(s.others); before = s.what
            if who == 'flink' and f not in (s.insert, s.merge): continue
            if who == 'py' and f in (s.update, s.partitions, s.upkeep): continue
            if f in (s.delete, s.update, s.merge) and D.execute(f'select count(*) from {s.name}').fetchone()[0] < 30: f = s.insert
            f(who)
            if s.what == before: continue
            s.count += 1
            if s.count % 3 == 0: s.keep()
            if s.count % 6 == 0: s.then()
            if any(b[0] == s.name for b in tables.BAD): print(f'{s.name} ends here, after step {s.count}', flush=True); return
        s.then()


kinds = in_parts(__file__, list(KINDS), HOW or [str(SEED), str(STEPS)]); L, P, T, D = tables.start(); began = time.time(); F = Flink(L.uri) if any(k.startswith('flink') for k in kinds) else None
for kind in kinds:
    try: Mixed(kind, *KINDS[kind]).life()
    except Exception as e: tables.TALLY['stopped early', 'WRONG'] += 1; tables.BAD.append((kind, '', '', '')); print(f'STOPPED {kind}: {str(e)[:700] if isinstance(e, RuntimeError) else traceback.format_exc()}', flush=True)
print('seed', SEED); tables.end(began)
