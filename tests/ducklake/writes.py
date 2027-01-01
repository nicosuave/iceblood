"""Changes tables of a DuckLake catalog at random with iceblood, beside the same changes of tables in DuckDB's memory.

    python3 tests/ducklake/writes.py ICEBLOOD SEED STEPS [--mixed | --duckdb] [--postgres 'host=.. port=.. user=.. dbname=..' | --mysql 'host=.. port=.. user=.. password=..']

After each statement both engines have to read the rows of the model from the catalog, with a random filter, and at the end from
older snapshots. --mixed has DuckDB make half of the changes, and --duckdb all of them, which shows what is DuckDB's own fault.
Every fourth seed encrypts the files. The catalog is a file of SQLite unless a server is given.
"""
import csv, io, os, random, subprocess, sys, tempfile, shutil
import duckdb
BIN, SEED, STEPS = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
MIXED = '--mixed' in sys.argv
ONLY = '--duckdb' in sys.argv   # to see what is DuckDB's own fault
R = random.Random(SEED); C = R.choice
T = tempfile.mkdtemp(prefix='iceblood-lake-writes-')


def given(name): return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else ''


SPACE, OPT = f'lake_writes_{SEED}_{os.getpid()}', f"DATA_PATH '{T}/data/'" + (', ENCRYPTED true' if SEED % 4 == 3 else '')


def server(kind, at, q): c = duckdb.connect(); c.execute(f"load {kind}; attach '{at}' as s (type {kind})"); c.execute(f"call {kind}_execute('s', '{q}')"); c.close()


if given('--postgres'):
    KIND = 'postgres:' + given('--postgres'); OPT += f", META_SCHEMA '{SPACE}'"; server('postgres', given('--postgres'), f'create schema {SPACE}')
elif given('--mysql'):
    # DuckDB's extension asks MySQL for a database called main, so iceblood alone reads and writes there.
    KIND = f'mysql:{given("--mysql")} db={SPACE}'; OPT += f", META_SCHEMA '{SPACE}'"; server('mysql', given('--mysql'), f'create database {SPACE}')
else: KIND = f'sqlite:{T}/c.sqlite'
ALONE = bool(given('--mysql'))
BY_DUCK = not ALONE and (MIXED or ONLY or SEED % 2 == 1)   # who makes the catalog
M = duckdb.connect(); M.execute("set timezone='UTC'")
TYPES = {'a': ['integer', 'bigint'], 'b': ['varchar'], 'c': ['double', 'decimal(9,2)', 'decimal(30,4)'], 'd': ['date', 'timestamp', 'timestamptz'], 'e': ['integer[]', 'struct(x integer, y varchar)', 'boolean', 'varchar[]'], 'f': ['smallint', 'uuid', 'blob', 'time', 'utinyint', 'float']}
VAL = {'integer': lambda: str(R.randrange(-50, 50)), 'bigint': lambda: C(['1', '-7', '9223372036854775807', str(R.randrange(10**12))]), 'varchar': lambda: C(["''", "'x'", "'it''s'", "'é ü'", f"'s{R.randrange(20)}'", "'a\"b\\c'", "'NULL'", "repeat('q', 300)"]),
       'double': lambda: C(['0.5', '-1e300', "'nan'::double", "'inf'::double", '3', '0.1']), 'decimal(9,2)': lambda: C(['1.25', '-9999999.99', '0']), 'decimal(30,4)': lambda: C(['12345678901234567890.1234', '-0.0001', '7']),
       'date': lambda: C(["date '2024-02-29'", "date '1969-12-31'", "date '0001-01-01'"]), 'timestamp': lambda: C(["timestamp '2024-02-29 12:34:56.789012'", "timestamp '1960-01-01'"]), 'timestamptz': lambda: "timestamptz '2024-03-01 10:00:00+02'",
       'integer[]': lambda: C(['[1, null, 3]', '[]', '[7]']), 'varchar[]': lambda: C(["['a', null]", '[]', "['x''y']"]), 'struct(x integer, y varchar)': lambda: C(["{'x': 1, 'y': 'z'}", "{'x': null, 'y': null}"]), 'boolean': lambda: C(['true', 'false']),
       'smallint': lambda: str(R.randrange(-300, 300)), 'uuid': lambda: "uuid '00000000-0000-0000-0000-00000000000%d'" % R.randrange(9), 'blob': lambda: C(["'\\x00\\xFF'::blob", "''::blob", "'ab'::blob"]), 'time': lambda: C(["time '12:00:01.5'", "time '00:00:00'"]), 'utinyint': lambda: str(R.randrange(256)), 'float': lambda: C(['0.5', '-2.25'])}
tables = {}   # name -> {column: type}
n = 0
count = {}


def v0(t): return VAL[t]()
def v(t): return 'null' if R.random() < .15 else VAL[t]()
def cell(x):
    x = 'NULL' if x is None else str(x)
    return x


def ice(q):
    p = subprocess.run([BIN, '--no-init', '--mode', 'csv', f"attach 'ducklake:{KIND}' as lake ({OPT}); use lake; {q}"], capture_output=True, text=True, timeout=100)
    if p.returncode: return p.stderr.strip()[:400] or f'exit {p.returncode}'
    return [tuple(r) for r in csv.reader(io.StringIO(p.stdout))]


def lake():
    c = duckdb.connect(); c.execute("load ducklake; set timezone='UTC'"); c.execute(f"attach 'ducklake:{KIND}' as lake ({OPT})"); c.execute('use lake'); return c


def dread(c, q): return sorted(tuple(map(cell, r)) for r in c.execute(q).fetchall())
def text(cols): return ', '.join(f'{x}::varchar' for x in cols)


def new_cols(): return {k: C(TYPES[k]) for k in ['a'] + sorted(R.sample('bcdef', R.randint(1, 5)))}
def rows(cols, k):
    global n
    out = []
    for _ in range(k): n += 1; out.append('(' + ', '.join([str(n)] + [f'({v(t)})::{t}' for t in cols.values()]) + ')')
    return ', '.join(out)
def where(cols): return C([f'id % {R.randint(2, 7)} = {R.randrange(2)}', f'id > {R.randrange(max(n, 1))}', 'a > 0', 'a is null', f'id = {R.randrange(n + 1)}', f'id between {R.randrange(n + 1)} and {R.randrange(n + 1)}', 'true' if R.random() < .2 else 'a < 5'] + (["b like 's%'", "b = ''"] if 'b' in cols else []))


def step():
    """A name of the kind, the statement, and what becomes of `tables`."""
    t = C(list(tables)) if tables else None
    k = R.random()
    if not t or k < .07 and len(tables) < 4:
        name = next(x for x in ('t1', 't2', 't3', 't4', 't5') if x not in tables); cols = new_cols()
        if t and R.random() < .4: return 'ctas', f'create table {name} as select * from {t} where {where(tables[t])}', {name: dict(tables[t])}
        return 'create', f"create table {name} (id bigint{C(['', ' not null'])}, {', '.join(f'{c} {y}' for c, y in cols.items())})", {name: cols}
    cols = tables[t]
    if k < .34: return 'insert', f'insert into {t} values {rows(cols, C([1, 3, 30]))}', {}
    if k < .38:
        some = [c for c in cols if R.random() < .5]
        return 'insert some', f"insert into {t} ({', '.join(['id'] + some)}) select id + 100000, {', '.join(some + [])}{', ' if some else ''}".rstrip(', ') + f" from {t} where {where(cols)}", {}
    if k < .43: return 'insert range', f"insert into {t} (id, a) select r + {n + 1000}, r % 9 from range({C([10, 3000])}) x(r)", {}
    if k < .55: return 'delete', f'delete from {t} where {where(cols)}', {}
    if k < .70:
        c = C(list(cols)); return 'update', f"update {t} set {c} = ({C([v(cols[c]), c])})::{cols[c]}{', id = id' if R.random() < .2 else ''} where {where(cols)}", {}
    if k < .78:
        s = f"(select * from (values {rows(cols, 3)}) v(id, {', '.join(cols)}) union all select distinct on (id) * from {t} where id % 5 = 1) s"
        return 'merge', f"merge into {t} using {s} on {t}.id = s.id when matched {C(['', 'and s.a > 0 '])}then {C(['update set a = 1', 'delete'])} when not matched then insert values (s.id, {', '.join('s.' + c for c in cols)})", {}
    if k < .80: return 'truncate', f'truncate {t}', {}
    if k < .82: return 'drop', f'drop table {t}', {t: None}
    if k < .84: cols2 = new_cols(); return 'replace', f"create or replace table {t} (id bigint, {', '.join(f'{c} {y}' for c, y in cols2.items())})", {t: cols2}
    if k < .88:
        c = next((c for c in 'bcdefgh' if c not in cols), None)
        if not c: return 'none', None, {}
        y = C(TYPES.get(c, ['integer', 'varchar'])); d = C(['', '', f' default ({VAL[y]()})::{y}' if y in ('integer', 'varchar', 'date', 'boolean', 'smallint', 'double') and 'repeat' not in y else ''])
        return 'add', f'alter table {t} add column {c} {y}{d}', {t: {**cols, c: y}}
    if k < .905:
        c = C([x for x in cols if x != 'a'] or ['']); return ('drop column', f'alter table {t} drop column {c}', {t: {x: y for x, y in cols.items() if x != c}}) if c and len(cols) > 1 else ('none', None, {})
    if k < .925:
        c = C([x for x in cols if x != 'a'] or ['']); new = next((x for x in 'ghijk' if x not in cols), None)
        return ('rename column', f'alter table {t} rename column {c} to {new}', {t: {new if x == c else x: y for x, y in cols.items()}}) if c else ('none', None, {})
    if k < .945:
        w = {'integer': 'bigint', 'smallint': 'integer', 'float': 'double', 'utinyint': 'usmallint'}
        c = C([x for x in cols if cols[x] in w] or ['']); return ('widen', f'alter table {t} alter column {c} type {w[cols[c]]}', {t: {**cols, c: w[cols[c]]}}) if c else ('none', None, {})
    if k < .96:
        c = C([x for x in cols if cols[x] in ('integer', 'varchar', 'bigint')] or ['']); return ('default', f"alter table {t} alter column {c} {C(['set default ' + (VAL[cols[c]]() if c else ''), 'drop default'])}", {}) if c else ('none', None, {})
    if k < .965: new = next(x for x in ('t1', 't2', 't3', 't4', 't5') if x not in tables); return 'rename', f'alter table {t} rename to {new}', {t: None, new: cols}
    return 'transaction', '; '.join(['begin'] + [change(C(list(tables))) for _ in range(R.randint(2, 8))] + [C(['commit', 'commit', 'rollback'])]), {}


def change(t):
    """A statement of a transaction."""
    cols = tables[t]; k = R.random()
    if k < .35: return f'insert into {t} values {rows(cols, C([1, 3, 30]))}'
    if k < .45: return f"insert into {t} (id, a) select id + 1000000, a from {C(list(tables))} where id % 3 = 1"
    if k < .65: return f'delete from {t} where {where(cols)}'
    if k < .85: c = C(list(cols)); return f'update {t} set {c} = ({v(cols[c])})::{cols[c]} where {where(cols)}'
    if k < .97: return f"merge into {t} using (select distinct on (id) * from {t} where id % 3 = 1) s on {t}.id = s.id and s.id % 2 = 0 when matched then {C(['update set a = 2', 'delete'])} when not matched then insert values (s.id + 2000000, {', '.join('s.' + c for c in cols)})"
    return f'truncate {t}'


VAL['usmallint'] = lambda: '9'
bad = 0
history = []


def check(q):
    global bad
    c = None if ALONE else lake()
    for t, cols in tables.items():
        some = C(['', '', f' where {where(cols)}', f' where {where(cols)}', *(f' where {c} {C(["=", ">", "<=", "<>"])} ({v0(cols[c])})::{cols[c]}' for c in cols)])
        s = f"select id::varchar, {text(cols)} from @{t}{some}"
        want = dread(M, s.replace('@', ''))
        for who, get in (('DuckDB', lambda: dread(c, s.replace('@', ''))), ('iceblood', lambda: ice(s.replace('@', '')))):
            if ALONE and who == 'DuckDB': continue
            try: got = get()
            except duckdb.Error as e: got = str(e)[:300]
            if isinstance(got, list) and who == 'iceblood': got = sorted(got[1:])
            if got != want:
                bad += 1
                print(f'BAD {SEED}: {who} reads {t}{some} after [{q[:400]}]\n   ', got if isinstance(got, str) else [r for r in got if r not in want][:3], 'WANT', [r for r in want if isinstance(got, str) or r not in got][:3], len(got), len(want), flush=True)
                return False
    if ALONE: return True
    history.append((c.execute("select max(snapshot_id) from ducklake_snapshots('lake')").fetchone()[0], {t: (f"select id::varchar, {text(cols)} from {t} at (version => {{}})", dread(M, f'select id::varchar, {text(cols)} from {t}')) for t, cols in tables.items()}))
    c.close()
    return True


if BY_DUCK: lake().close()
log = open(f'{T}/log', 'w')
for i in range(STEPS):
    how, q, makes = step()
    if not q: continue
    by = 'duck' if ONLY or MIXED and R.random() < .5 else 'ice'
    log.write(f'{by}: {q}\n'); log.flush()
    try:
        for x in q.split('; '): M.execute(x)
        ok = True
    except duckdb.Error as e:
        ok, why = False, str(e)[:200]
        try: M.execute('rollback')
        except duckdb.Error: pass
    if by == 'ice': r = ice(q); did, said = isinstance(r, list), r
    else:
        c = lake()
        try:
            for x in q.split('; '): c.execute(x)
            did, said = True, ''
        except duckdb.Error as e: did, said = False, str(e)[:300]
        c.close()
    count[how] = count.get(how, 0) + 1
    if did != ok:
        print(f'{"REFUSED" if ok else "TAKEN"} {SEED} by {by} [{q[:300]}] {said if ok else why}', flush=True)
        # The model goes on from what the catalog has, if only this one refused.
        if by == 'duck' or not ok: break
        count['refused'] = count.get('refused', 0) + 1
        if how in ('drop', 'transaction', 'replace', 'truncate', 'create', 'ctas', 'insert', 'delete', 'update', 'merge'): bad += 1; break
        break
    if ok:
        for t, cols in makes.items():
            if cols is None: del tables[t]
            else: tables[t] = cols
    if not check(q): break
else:
    for v_, ts in R.sample(history, min(12, len(history))):
        # DuckDB forgets tables if one connection reads several versions, once it has made an inlined table for a table that had none.
        c = lake()
        for t, (s, want) in ts.items():
            for who, get in (('DuckDB', lambda: dread(c, s.format(v_))), ('iceblood', lambda: ice(s.format(v_)))):
                try: got = get()
                except duckdb.Error as e:
                    got = str(e)[:300]
                    # It casts the later rows of a column that has been widened to its old type, before it leaves them out.
                    if 'ducklake_inlined_data' in got and 'failed to cast' in got: continue
                if isinstance(got, list) and who == 'iceblood': got = sorted(got[1:])
                if got != want: bad += 1; print(f'BAD {SEED}: {who} reads {t} of version {v_}:', str(got)[:300], 'WANT', str(want)[:300], flush=True)
        c.close()
if bad: print('kept', T)
else:
    shutil.rmtree(T)
    if given('--postgres'): server('postgres', given('--postgres'), f'drop schema {SPACE} cascade')
    if given('--mysql'): server('mysql', given('--mysql'), f'drop database {SPACE}')
print(f'seed {SEED}: {sum(count.values())} changes {count}, {bad} wrong')
sys.exit(bad > 0)
