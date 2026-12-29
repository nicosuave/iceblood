"""text_ends.py BIN SEED N: MIN and MAX of texts, filters on them and ORDER BY text LIMIT n over files whose footers can mislead, against DuckDB,
which reads the rows from before. The bounds of texts are cut short, by characters or in the middle of one, with is_min_value_exact and
is_max_value_exact false or missing, only have the older names, in the signed order of older writers, or lack one side, the null count, or
everything; the column order is missing; row groups and files are empty or all NULL. Texts share long starts, or differ between the orders of UTF-8
and UTF-16. Each round reads them as plain files, and as an Iceberg table that took them with add_files or INSERT, whose rows are deleted by position,
vector or value, updated, and whose columns are renamed, dropped and added again, with a default or none. Each query also runs without the shortcut."""
import csv, importlib.util, io, os, random, struct, subprocess, sys, tempfile
import duckdb, pyarrow as pa, pyarrow.parquet as pq
from thrift import Thrift, written

BIN, SEED, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
_at = os.path.join(os.path.dirname(os.path.abspath(__file__)), '../file-skipping/ends_told.py')
_spec = importlib.util.spec_from_file_location('ends_told', _at); ends_told = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(ends_told)
HARD = ['', ' ', 'a', 'A', 'b', 'Z', 'z', '~', '\x7f', 'é', 'É', 'ß', 'ü', '\uffff', '\ue000', '😀', '\U0010ffff', '中', "it's", 'a"b', 'a,b', 'a\nb', 'e\u0301']

def odd(R, path):
    """Gives the file at `path` a footer that another writer could have left."""
    C = R.choice; b = open(path, 'rb').read(); n = struct.unpack('<I', b[-8:-4])[0]; m = Thrift(b[-8 - n:-8]).value(12)
    share, whole = C([0, .2, .6, 1]), C([None] * 5 + ['cut', 'unsaid', 'old', 'signed'])
    for g in m[4][1][1]:
        for c in g[1][1][1]:
            md = c[3][1]
            if R.random() < .4: [c.pop(f, None) for f in (4, 5, 6, 7)]
            if 12 not in md or R.random() >= share or md[1][1] >> 1 != 6: continue
            st = md[12][1]; how = whole or C(['none', 'empty', 'no nulls', 'no max', 'no min', 'cut', 'cut', 'cut', 'unsaid', 'old', 'signed', 'half'])
            if how == 'none': del md[12]
            elif how == 'empty': md[12] = (12, {})
            elif how == 'no nulls': st.pop(3, None)
            elif 5 not in st or 6 not in st: continue
            elif how == 'no max': [st.pop(f, None) for f in (5, 1, 7)]
            elif how == 'no min': [st.pop(f, None) for f in (6, 2, 8)]
            elif how == 'unsaid': [st.pop(f, None) for f in (7, 8, 1, 2)]
            elif how in ('old', 'signed'):
                lo, hi = st[6][1], st[5][1]; [st.pop(f, None) for f in (5, 6, 7, 8)]
                # Signed bytes put what isn't ASCII first.
                if how == 'signed' and max(hi, default=0) > 127: lo, hi = hi, lo
                st[1], st[2] = (8, hi), (8, lo)
            else:
                lo, hi, most, said = st[6][1], st[5][1], C([1, 2, 5, 16, 64]), R.random() < .6; [st.pop(f, None) for f in (1, 2, 7, 8)]
                a, z = lo[:most], hi
                if len(hi) > most and (k := next((i for i in range(most - 1, -1, -1) if hi[i] < 255), None)) is not None: z = hi[:k] + bytes([hi[k] + 1])
                if how == 'half': a, z = C([(a, hi), (lo, z)])
                st[6], st[5] = (8, a), (8, z)
                if said: st[7], st[8] = (1, z == hi), (1, a == lo)
    if R.random() < .1: m.pop(7, None)
    f = written(12, m); open(path, 'wb').write(b[:-8 - n] + f + struct.pack('<I', len(f)) + b'PAR1')

def texts(R, n):
    """`n` texts, of one kind or another."""
    C = R.choice; kind = C(['hard', 'hard', 'start', 'rising', 'few', 'nulls', 'mixed']); start = C(['', 'p' * 15, 'p' * 16, 'é' * 9, 'x' * 70, 'long ' * 70]); at = R.randrange(5000); share = C([0, 0, .1, .9])
    make = {'hard': lambda i: C(HARD) + C(HARD), 'start': lambda i: start + C(HARD) + str(R.randrange(50)), 'rising': lambda i: f'{start}{at + i:07d}', 'few': lambda i: start + C('ab'), 'nulls': lambda i: None,
            'mixed': lambda i: C([start, '', C(HARD) * 3, str(i)])}[kind]
    return [None if R.random() < share else make(i) for i in range(n)]

def sql(v): return 'NULL' if v is None else "'" + v.replace("'", "''") + "'"
def shown(v): return 'NULL' if v is None else str(v)

class Round:
    def __init__(s, seed, D):
        s.R, s.D, s.db, s.seed = random.Random(seed), D, duckdb.connect(), seed; s.names = ['s', 't']; s.log = []; s.next = 0
        s.db.execute('create table x (id bigint, g int, s varchar, t varchar)')
    def part(s):
        R = s.R; C = R.choice; n = C([0, 1, 7, 60, 300, 3000]); ids = range(s.next, s.next + n); s.next += n
        t = pa.table({'id': pa.array(ids, pa.int64()), 'g': pa.array([i % 7 for i in ids], pa.int32()), **{c: pa.array(texts(R, n), pa.string()) for c in 'st'}})
        path = f'{s.D}/f{len(os.listdir(s.D))}.parquet'
        if C([0, 1]): s.db.register('part', t); s.db.execute(f"copy part to '{path}' (format parquet, row_group_size 2048)")
        else: pq.write_table(t, path, row_group_size=C([20, 299, 10 ** 6]), write_statistics=R.random() < .9, write_page_index=R.random() < .5, data_page_size=C([100, 2 ** 20]), write_batch_size=C([10, 1000]), use_dictionary=R.random() < .6)
        odd(R, path); return t, path
    def ice(s, q, *more, ok=True):
        r = subprocess.run([BIN, '--no-init', '--folder', f'{s.D}/lake', *more, q], capture_output=True, text=True, timeout=120)
        if ok and r.returncode: raise SystemExit(f'seed {s.seed}: {q}\n{r.stderr[-600:]}\n' + '\n'.join(s.log))
        s.log.append(q); return r
    def query(s, place, real):
        R = s.R; C = R.choice; c, d = R.sample(s.names, 2); seen = [r[0] for r in s.db.execute(f'select {c} from {real} using sample 5 rows (reservoir, {R.randrange(999)})').fetchall() if r[0] is not None] + ['', 'p' * 16, '\uffff', '~']
        v = C(seen); v = C([v, v, v[:len(v) // 2], v + 'a']); v = sql(v); way = f"{C(['', 'desc'])} nulls {C(['first', 'last'])}"; lim = f"limit {C([1, 1, 3, 40, 1000])}{C(['', '', ' offset 5'])}"
        cond = C([f'{c} {C(["<", "<=", ">", ">=", "=", "<>"])} {v}', f'{c} between {v} and {sql(C(seen))}', f'{d} is not null', f'{c} is null', f'id % 5 = 1', f'{c} in ({v}, {sql(C(seen))})', f'starts_with({c}, {v})', 'true', 'g < 3'])
        two = f'(select * from {place} union all select * from {place} where id % 2 = 0)'
        return C([lambda: f'select min({c}), max({c}) from {place}'] * 3 + [lambda: f'select {C(["min", "max"])}({c}) from {place}'] * 3 + [
            lambda: f'select count(*), max({d}), min({c}), count({c}), min(id), max({c}) from {place}', lambda: f'select max({c}), min({d}) from {place}', lambda: f'select min({c}), count(*) filter (g = 1) from {place}',
            lambda: f'select min({c}) filter ({cond}), max({c}) from {place}', lambda: f'select min({c} || {v}), max(coalesce({c}, {v})), min(lower({c})) from {place}', lambda: f'select hex(min(encode({c}))), max({c}) from {place}',
            lambda: f'select lower(min({c} collate nocase)), lower(max({c} collate nocase)) from {place}', lambda: f'select min({c}), max({c}) from {two}', lambda: f'select min(m), max(m) from (select {c} m from {place} limit 1000000)',
            lambda: f'select count(*) from {place} where {c} = (select {C(["min", "max"])}({c}) from {place})', lambda: f'select (select max({c}) from {place}), (select min({d}) from {place} where {cond})',
            lambda: f'select min({c}), max({d}) from {place} having count(*) > 3', lambda: f'select max(greatest({c}, {d})), min(least({c}, {d})) from {place}', lambda: f'select max(a.{c}), min(b.{c}) from {place} a join {place} b using (id)'] + [
            lambda: f'select min({c}), max({c}), count(*) from {place} where {cond}', lambda: f'select {C(["min", "max"])}({c}) from {place} where {cond}', lambda: f'select {c} from {place} where {cond} order by {c} {way} {lim}',
            lambda: f'select {c} from {place} order by {c} {way} {lim}', lambda: f'select {c}, id from {place} where {cond} order by {c} {way}, id {lim}', lambda: f'select {c}, {d} from {place} order by {c} {way}, {d} {way} {lim}',
            lambda: f'select distinct {c} from {place} order by {c} {way} {lim}', lambda: f'select {c}, count(*) from {place} where {cond} group by {c} order by {c} {way} {lim}', lambda: f'select g, min({c}), max({c}) from {place} group by g order by g',
            lambda: f'select {c} from {two} order by {c} {way} {lim}'] * 2)()
    def check(s, place, real, times):
        bad = 0
        for _ in range(times):
            q = s.query('PLACE', real); w = s.R.choice(['1', '2', '4', '8'])
            want = [[shown(v) for v in r] for r in s.db.execute(q.replace('PLACE', real)).fetchall()]
            for more in ([], ['--without', 'counts']) if 'order by' not in q else ([],):
                r = subprocess.run([BIN, '--no-init', '--folder', f'{s.D}/lake', '--workers', w, '--mode', 'csv', *more, q.replace('PLACE', place)], capture_output=True, timeout=120)
                got = [x or [''] for x in csv.reader(io.StringIO(r.stdout.decode('utf-8', 'replace'), newline=''))][1:]
                if r.returncode or got != want:
                    bad += 1; print('BAD seed', s.seed, more, w, q.replace('PLACE', place), r.stderr.decode()[-300:], ascii(got[:3])[:300], ascii(want[:3])[:300], *(s.log if place == 'x' else []), sep='\n  ', flush=True)
        return bad
    def change(s):
        R = s.R; C = R.choice; c = C(s.names); db = s.db
        do = C(['delete', 'delete ends', 'delete ends', 'update', 'rename', 'again', 'compact'])
        def both(q): s.ice(q); db.execute(q)
        if do == 'delete': both(f'delete from x where {C(["id % 3 = 1", "g = 2", f"id < {s.next // 2}", f"{c} is null"])}')
        elif do == 'delete ends': both(f'delete from x where {c} = (select {C(["min", "max"])}({c}) from x)')
        elif do == 'update': both(f'update x set {c} = {C([sql(C(HARD)), "NULL", f"{c} || {sql(chr(233))}"])} where id % {C([4, 90])} = 0')
        elif do == 'rename': new = f'{c[0]}{len(s.log)}'; both(f'alter table x rename column {c} to {new}'); s.names[s.names.index(c)] = new
        elif do == 'again':
            # The new column of this name has another id, and the older files keep what they have.
            how = C(['', f" default {sql(C(['', 'mmm', 'é' * 20]))}"]) if s.v3 else ''
            both(f'alter table x drop column {c}'); new = c
            # By Iceberg's name mapping it would take over the old values in files without field ids, so there it gets another name.
            if any('add_files' in q for q in s.log): new = f'{c[0]}{len(s.log)}'; s.names[s.names.index(c)] = new
            both(f'alter table x add column {new} varchar{how}')
        else: s.ice("call system.rewrite_data_files(table => 'x')")

def rounds(seed):
    with tempfile.TemporaryDirectory(prefix='text-ends-') as D:
        s = Round(seed, D); R = s.R; C = R.choice; bad = 0; os.mkdir(f'{D}/lake'); parts = [s.part() for _ in range(C([1, 2, 4, 9]))]
        for t, _ in parts: s.db.register('part', t); s.db.execute('insert into x select * from part')
        s.db.execute('create table plain as from x'); bad += s.check('read_parquet([' + ', '.join(f"'{p}'" for _, p in parts) + '])', 'plain', 12)
        s.v3 = C([0, 1]); s.db.execute('delete from x')
        s.ice(f"create table x (id bigint, g int, s varchar, t varchar) with ('format-version' = '{3 if s.v3 else 2}', 'write.delete.mode' = '{C(['merge-on-read', 'copy-on-write'])}', 'write.update.mode' = '{C(['merge-on-read', 'copy-on-write'])}')")
        fresh = True
        for t, p in parts:
            s.db.register('part', t); names = ', '.join(['id', 'g'] + s.names)
            # Files keep the names that they came with.
            if fresh and R.random() < .7: s.ice(f"call system.add_files(table => 'x', source_table => '`parquet`.`{p}`')")
            else: s.ice(f"insert into x ({names}) select id, g, s, t from '{p}'")
            s.db.execute(f'insert into x ({names}) select id, g, s, t from part')
            if R.random() < .4: s.change(); fresh = fresh and s.names == ['s', 't'] and not any(' add column' in q for q in s.log)
        bad += s.check('x', 'x', 14)
        if R.random() < .5 and s.db.execute('select count(*) from x').fetchone()[0]:
            c = C(s.names); gone = {r[0] for r in s.db.execute(f'select min({c}), max({c}) from x').fetchall() for r in [[r[0]], [r[1]]]} - {None} if R.random() < .7 else {C(HARD)}
            try: ends_told.add_equality_delete(f'{D}/lake/x', c, sorted(gone))
            except Exception as e: print('seed', seed, 'no equality delete:', repr(e)[:200]); return bad
            s.log.append(f'equality delete of {c} {ascii(gone)}')
            for v in gone: s.db.execute(f'delete from x where {c} = {sql(v)}')
            bad += s.check('x', 'x', 8)
        return bad

if __name__ == '__main__':
    bad = sum(rounds(s) for s in range(SEED, SEED + N)); print(f'{SEED}: {N} rounds, {bad} bad'); sys.exit(bad > 0)
