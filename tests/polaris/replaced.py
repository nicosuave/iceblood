"""replaced.py ICEBLOOD SEED [ROUNDS [STEPS]] [--trino]: tables that are replaced again and again in the REST catalog that ICEBERG_CATALOG_URI names, a real one
such as Polaris (up.sh) or Gravitino's. ICEBERG_CATALOG_WAREHOUSE, _CREDENTIAL and _SCOPE as all.sh has them, and AWS_ENDPOINT_URL for a store with the keys test/test. CREATE OR REPLACE TABLE with and without rows, from the table itself, with other columns, partitions and versions, alone
and in transactions with other changes before and after it, between inserts, deletes, updates, merges and ALTER, with rows appended by PyIceberg and tables
replaced by Trino. DuckDB says which rows are right. After each step iceblood and PyIceberg read the table, DuckDB's iceberg extension and Trino at the end of a round.
The metadata has to name the right schema for the current snapshot, and snapshots from before a replacement must still read as they were."""
import csv, io, os, random, subprocess, sys, time, uuid
import duckdb, pyarrow as pa
from pyiceberg.catalog import load_catalog
for d in ('conformance', 'writes'): sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', d))
import duckdb_ext_dir
a = [x for x in sys.argv[1:] if x[0] != '-']; ICE, SEED = os.path.abspath(a[0]), int(a[1]); ROUNDS = int(a[2]) if len(a) > 2 else 6; STEPS = int(a[3]) if len(a) > 3 else 14
E = os.environ; NS = 'replaced_' + uuid.uuid4().hex[:6]; bad = checked = refused = 0
props = {k: E['ICEBERG_CATALOG_' + k.upper()] for k in ('warehouse', 'credential', 'scope', 'token') if 'ICEBERG_CATALOG_' + k.upper() in E}
if 'AWS_ENDPOINT_URL' in E: props |= {'s3.endpoint': E['AWS_ENDPOINT_URL'], 's3.access-key-id': 'test', 's3.secret-access-key': 'test', 's3.region': 'us-east-1'}
if 'credential' not in props and 'token' not in props: props['auth'] = {'type': 'noop'}
CAT = load_catalog('c', uri=E['ICEBERG_CATALOG_URI'], **props)
TYPES = {'int': lambda r: str(r.randint(-50, 50)), 'bigint': lambda r: str(r.randint(-9, 9) * 10**10), 'varchar': lambda r: "'" + r.choice(['a', 'b', 'ü', 'long text of a row', '']) + "'",
         'date': lambda r: f"date '202{r.randint(0, 6)}-0{r.randint(1, 9)}-11'", 'double': lambda r: str(r.randint(-8, 8) / 4), 'decimal(12,2)': lambda r: str(r.randint(-900, 900) / 4), 'boolean': lambda r: r.choice(['true', 'false'])}
WAYS = {'int': ['{}', 'bucket(4, {})', 'truncate(10, {})'], 'bigint': ['bucket(4, {})'], 'varchar': ['{}', 'truncate(1, {})', 'bucket(3, {})'], 'date': ['year({})', 'month({})', '{}'], 'boolean': ['{}']}


def ice(sql):
    p = subprocess.run([ICE, '--no-init', sql], capture_output=True, text=True, timeout=120)
    if p.returncode: raise RuntimeError(p.stderr.strip())
    return p.stdout


def fault(*x):
    global bad
    bad += 1; print('WRONG', *(str(y)[:900] for y in x), sep='\n   ', flush=True)


def plain(rows):
    f = lambda v: None if v is None else v if isinstance(v, (str, bool)) else round(float(v), 6) if not hasattr(v, 'isoformat') else v.isoformat()
    return sorted((tuple(f(v) for v in r) for r in rows), key=repr)


class Table:
    def __init__(s, r, n): s.r, s.n, s.name, s.v = r, n, f'{NS}.t{n}', 0; s.cols = {}; s.next = 0; s.past = []; s.log = []

    def fresh(s):
        cols = {}
        for _ in range(s.r.randint(1, 4)):
            # A name may come back with another type.
            c = s.r.choice('abcdefg')
            if c not in cols: cols[c] = s.r.choice(list(TYPES))
        return {'k': 'int'} | cols

    def options(s, cols, r):
        s.v = max(s.v, r.choice([2, 2, 3])); at = [(c, t) for c, t in cols.items() if t in WAYS]; c, t = r.choice(at)
        part = f" partitioned by ({r.choice(WAYS[t]).format(c)})" if r.random() < .5 else ''
        return f"{part} with ('format-version'='{s.v}')"

    def make(s, first):
        """CREATE [OR REPLACE]: for iceblood, for DuckDB, the columns after it."""
        r = s.r; verb = 'create table' if first else 'create or replace table'; k = r.random()
        if first or k < .2:
            c = s.fresh(); body = ', '.join(f'{x} {t}' for x, t in c.items()); return f'{verb} {s.name} ({body}){s.options(c, r)}', f'{verb} t ({body})', c
        if k < .5:
            c = dict([('k', s.cols['k'])] + r.sample([x for x in s.cols.items() if x[0] != 'k'], r.randint(0, len(s.cols) - 1)))
            q = f"select {', '.join(c)} from {{}} where k % {r.randint(2, 5)} {r.choice(['=', '<>'])} 0"
            return f'{verb} {s.name}{s.options(c, r)} as {q.format(s.name)}', f'{verb} t as {q.format("t")}', c
        c = s.fresh(); n = 0 if r.random() < .15 else r.randint(1, 6)
        rows = ', '.join('(' + ', '.join(f'cast({s.value(x, t)} as {t})' for x, t in c.items()) + ')' for _ in range(max(n, 1)))
        q = f"select * from (values {rows}) z({', '.join(c)})" + (' where false' if n == 0 else '')
        return f'{verb} {s.name}{s.options(c, r)} as {q}', f'{verb} t as {q}', c

    def value(s, c, t):
        if c == 'k': s.next += 1; return str(s.next)
        return 'null' if s.r.random() < .15 else TYPES[t](s.r)

    def change(s):
        r = s.r; k = r.random(); c = [x for x in s.cols if x != 'k']
        if k < .5 or not c:
            q = f"insert into {{}} ({', '.join(s.cols)}) values " + ', '.join('(' + ', '.join(s.value(x, t) for x, t in s.cols.items()) + ')' for _ in range(r.randint(1, 5)))
        elif k < .65: q = f'delete from {{}} where k % {r.randint(2, 4)} = 0'
        elif k < .8: x = r.choice(c); q = f'update {{}} set {x} = {TYPES[s.cols[x]](r)} where k % 3 = {r.randint(0, 2)}'
        elif k < .9: x = r.choice(c); v = TYPES[s.cols[x]](r); q = f'merge into {{0}} using (select k + {r.choice([0, 2])} as k from {{0}}) z on {{0}}.k = z.k when matched then update set {x} = {v} when not matched then insert (k) values (z.k + {s.next + 100})'; s.next += 1000
        else:
            x = next(y for y in 'hijklmnopqrstuvwxyz' if y not in s.cols); t = r.choice(list(TYPES)); s.cols[x] = t; q = f'alter table {{}} add column {x} {t}'
        q2 = q.format('t')
        if q.startswith('merge'): return q.replace('{0}.k', 't.k').replace('merge into {0}', f'merge into {s.name} as t').replace('{0}', s.name), q2
        return q.format(s.name), q2


def check(t, D, sql):
    global checked
    checked += 1; items = ', '.join(t.cols); want = plain(D.execute(f'select {items} from t').fetchall())
    try:
        for c in (items, 'k'):
            got = [x or [''] for x in csv.reader(io.StringIO(ice(f"select {', '.join(f'cast({x} as varchar) as {x}' for x in c.split(', '))} from {t.name}")))]
            w = [[('NULL' if v is None else v) for v in x] for x in D.execute(f"select {', '.join(f'cast({x} as varchar)' for x in c.split(', '))} from t").fetchall()]
            if sorted(got[1:]) != sorted(w): fault('iceblood', t.name, sql, sorted(got[1:]), sorted(w))
        n = ice(f'select count(*) from {t.name}').split('\n')[1]
        if int(n) != len(want): fault('count', t.name, sql, n, len(want))
    except RuntimeError as e: return fault('iceblood fails to read', t.name, sql, e)
    try:
        p = CAT.load_table(t.name); m = p.metadata; got = plain(tuple(x.values()) for x in p.scan().to_arrow().select(list(t.cols)).to_pylist())
        if got != want: fault('PyIceberg', t.name, sql, got, want)
        now = m.snapshot_by_id(m.current_snapshot_id) if m.current_snapshot_id else None
        if [f.name for f in p.schema().fields] != list(t.cols): fault('columns', t.name, sql, p.schema(), list(t.cols))
        if not now and want: fault('no snapshot', t.name, sql)
        if now:
            r = m.refs.get('main')
            if not r or r.snapshot_id != now.snapshot_id: fault('main is not the current snapshot', t.name, sql, m.refs)
            if m.last_sequence_number < now.sequence_number or len({x.snapshot_id for x in m.snapshots}) != len(m.snapshots): fault('snapshots', t.name, sql, m.snapshots)
            if m.snapshot_log and m.snapshot_log[-1].snapshot_id != now.snapshot_id: fault('snapshot log', t.name, sql, m.snapshot_log)
            # A column that is added makes no snapshot, and the one there keeps its columns.
            if now.schema_id == m.current_schema_id and (not t.past or t.past[-1][0] != now.snapshot_id): t.past.append((now.snapshot_id, items, want))
    except Exception as e: fault('PyIceberg fails', t.name, sql, repr(e))


def history(t):
    ids = {x.snapshot_id for x in CAT.load_table(t.name).metadata.snapshots}
    for i, items, want in t.past[-8:]:
        if i not in ids: continue
        try:
            got = [x or [''] for x in csv.reader(io.StringIO(ice(f'select {items} from {t.name} for version as of {i}')))][1:]
            if len(got) != len(want): fault('an old snapshot', t.name, i, len(got), len(want))
            g2 = plain(tuple(x.values()) for x in CAT.load_table(t.name).scan(snapshot_id=i).to_arrow().select(items.split(', ')).to_pylist())
            if g2 != want: fault('PyIceberg, an old snapshot', t.name, i, g2, want)
        except Exception as e: fault('an old snapshot fails', t.name, i, items, repr(e))


T = None
if '--trino' in sys.argv:
    from trino import Trino
    p = {'iceberg.rest-catalog.nested-namespace-enabled': 'false'}
    if 'warehouse' in props: p['iceberg.rest-catalog.warehouse'] = props['warehouse']
    if 'credential' in props: p |= {'iceberg.rest-catalog.security': 'OAUTH2', 'iceberg.rest-catalog.oauth2.credential': props['credential'], 'iceberg.rest-catalog.oauth2.scope': props['scope'], 'iceberg.rest-catalog.oauth2.server-uri': E['ICEBERG_CATALOG_URI'] + '/v1/oauth/tokens'}
    if 'AWS_ENDPOINT_URL' in E: p |= {'fs.hadoop.enabled': 'false', 'fs.native-s3.enabled': 'true', 's3.endpoint': E['AWS_ENDPOINT_URL'], 's3.region': 'us-east-1', 's3.path-style-access': 'true', 's3.aws-access-key': 'test', 's3.aws-secret-key': 'test'}
    T = Trino(E['ICEBERG_CATALOG_URI'], p)
ice(f'create schema {NS}'); start = time.time()
for n in range(ROUNDS):
    r = random.Random(f'{SEED} {n}'); t = Table(r, n); D = duckdb.connect(); mine, his, t.cols = t.make(True); ice(mine); D.execute(his); check(t, D, mine)
    for step in range(STEPS):
        k = r.random(); todo = []
        if k < .3: m, h, c = t.make(False); todo = [(m, h, c)]
        elif k < .6:
            for _ in range(r.randint(2, 4)):
                if r.random() < .5: m, h, c = t.make(False); t.cols = c; todo.append((m, h, c))
                elif r.random() < .15:
                    m, h, c = t.make(True); t.cols = c; todo += [(f'drop table {t.name}', 'drop table t', c), (m, h, c)]
                else: m, h = t.change(); todo.append((m, h, dict(t.cols)))
        elif k < .7 and T and t.v:
            # Trino keeps the ids of names that come back, whatever their new type, so an old partition spec may then no longer load.
            c = {x: t.cols.get(x, y) for x, y in t.fresh().items()}; rows = ', '.join('(' + ', '.join(f'cast({t.value(x, y)} as {y})' for x, y in c.items()) + ')' for _ in range(3)); q = f"select * from (values {rows}) z({', '.join(c)})"
            tq = f"create or replace table l.{t.name} with (format_version = {t.v}) as {q}"
            try: T.run(tq)
            except RuntimeError as e:
                refused += 1; print('Trino refused', str(e)[:200]); continue
            t.cols = c; D.execute(f'create or replace table t as {q}'); check(t, D, tq); continue
        elif k < .8:
            p = CAT.load_table(t.name)
            m, h = f'append by PyIceberg', "insert into t (k) values (%d)" % (t.next + 1); t.next += 1
            s = p.schema().as_arrow(); row = pa.table({f.name: pa.array([t.next if f.name == 'k' else None], f.type) for f in s}, schema=s)
            try: p.append(row)
            except Exception as e: refused += 1; print('PyIceberg refused', repr(e)[:150]); continue
            D.execute(h); check(t, D, m); continue
        else: m, h = t.change(); todo = [(m, h, dict(t.cols))]
        sql = '; '.join(x[0] for x in todo)
        if len(todo) > 1: sql = f'begin; {sql}; commit'
        try: ice(sql)
        except RuntimeError as e: fault('refused', sql, e); break
        for x in todo:
            try: D.execute(x[1])
            except duckdb.Error as e: fault('DuckDB refuses', x[1], e)
        t.cols = todo[-1][2]; t.log.append(sql); check(t, D, sql)
    history(t); items = ', '.join(t.cols); want = plain(D.execute(f'select {items} from t').fetchall())
    if T:
        try:
            got = T.run(f"select {', '.join(f'cast({c} as varchar)' if y == 'date' else c for c, y in t.cols.items())} from l.{t.name}")
            if plain(tuple(None if v is None else float(v) if t.cols[c].startswith('dec') else v for c, v in zip(t.cols, x)) for x in got) != want: fault('Trino', t.name, got, want)
        except RuntimeError as e: fault('Trino fails', t.name, e)
    try:
        X = duckdb_ext_dir.connect(); at = CAT.load_table(t.name).metadata_location
        if at.startswith('s3'): X.execute("load httpfs"); X.execute("create secret (type s3, key_id 'test', secret 'test', region 'us-east-1', endpoint '%s', url_style 'path', use_ssl false)" % E['AWS_ENDPOINT_URL'].split('//')[1])
        got = plain(X.execute(f"select {items} from iceberg_scan('{at.removeprefix("file://")}')").fetchall())
        if got != want: fault('DuckDB', t.name, got, want)
    except duckdb.Error as e: print('DuckDB cannot', str(e)[:200])
print(f'{checked} states of {ROUNDS} tables in {time.time() - start:.0f} s, {refused} changes by others refused, {bad} different')
ice(f'drop schema {NS} cascade'); sys.exit(bad > 0)
