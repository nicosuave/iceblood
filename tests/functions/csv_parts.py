"""csv_parts.py ICEBLOOD SEED N [OTHER]: conditions on text columns of CSV files that are read in parts, in iceblood and DuckDB. Beside the text are columns of other types,
some with faulty values in rows that the conditions rule out; files have any delimiter, quote and escape, comments, compression, Hive partitions, and are looked into or not. The rows
are counted, written by CREATE TABLE AS that reads one call twice, and merged into a table, from CSV and the same rows as JSON. What DuckDB alone refuses is only counted: it reads faulty values of rows that are ruled out. OTHER, a second program, is asked where the first differs, and then has to say the same."""
import collections, duckdb, os, random, shutil, subprocess, sys, tempfile

B, SEED, N, *OTHER = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]), *sys.argv[4:]
R = random.Random(SEED); C = R.choice; db = duckdb.connect(); db.execute('set threads = 2')
W = tempfile.mkdtemp(prefix='iceblood-csv-parts-'); tally = collections.Counter()
WORDS = ['D', 'I', 'DUNIT', 'PRICE', '', 'NULL', 'a,b;c', 'say "x"', "it's", 'back\\slash', 'line\nend', '#no', 'é', 'longer than sixteen bytes', 'longer than sixteen bytes, too', ' D ']
TYPES = {'k': 'VARCHAR', 'w': 'VARCHAR', 'i': 'INTEGER', 'n': 'DECIMAL(12,2)', 'd': 'DATE', 't': 'TIMESTAMP', 'f': 'DOUBLE', 'b': 'BOOLEAN', 'z': 'VARCHAR'}


def quoted(x): return "'" + x.replace("'", "''") + "'"


def value(c, i, slashes):
    if c == 'k': return C(WORDS[:4])
    if c == 'w': return C(WORDS)
    if c == 'i': return str(i)
    if R.random() < .05: return ''
    y, m, d = 1990 + i % 50, 1 + i % 12, 1 + i % 28
    s = '/' if slashes else '-'
    return {'n': f'{i % 977 - 300}.{i % 90 + 10}', 'd': f'{y}{s}{m:02}{s}{d:02}', 't': f'{y}{s}{m:02}{s}{d:02} {i % 24:02}:{i % 60:02}:07', 'f': C(['1.5', '-0.0', '0', '1e3', f'{i / 8}']), 'b': C(['true', 'false']), 'z': C(WORDS[:6]) + str(i % 5)}[c]


def files(at):
    """Writes some files of one kind: their call, columns and whether values are faulty."""
    cols = ['k', 'w', 'i'] + R.sample('ndtfbz', C([0, 2, 6])); R.shuffle(cols)
    delim, quote, escape, nl = C(',,;|\t'), C('""\''), C('q\\'), C(['\n', '\n', '\r\n'])
    slashes, bad, comment, gz, hive = R.random() < .3, C([0, 0, 0, .001, .02]), R.random() < .15, R.random() < .2, R.random() < .25
    n, names = C([3, 2000, 30_000, 150_000]), []
    escape = quote if escape == 'q' else escape
    parts = C([1, 1, 2, 5]); every = R.random() < .1
    for p in range(parts):
        lines = [delim.join(cols)]
        for i in range(p * n, p * n + n // parts + 1):
            out = []
            for c in cols:
                v = value(c, i, slashes)
                if bad and c in 'nd' and R.random() < bad: v = 'oops'
                if every or any(x in v for x in (delim, quote, '\n', '#', escape)): v = quote + v.replace(escape, escape * 2).replace(quote, escape + quote if escape != quote else quote) + quote if escape != quote else quote + v.replace(quote, quote * 2) + quote
                out.append(v)
            lines.append(delim.join(out))
            if comment and i % 97 == 5: lines.append('# a comment')
        folder = f'{W}/s{at}' + (f'/h=x{p % 3}' if hive else ''); os.makedirs(folder, exist_ok=True)
        path = f'{folder}/f{p}.csv'; open(path, 'w', newline='').write(nl.join(lines) + (nl if R.random() < .8 else ''))
        if gz: subprocess.run(['gzip', path], check=True); path += '.gz'
        names.append(path)
    o = ['header = true', f"delim = {quoted(delim)}", f'quote = {quoted(quote)}', f'escape = {quoted(escape)}']
    looks = R.random() < .4
    o.append(('types' if looks else 'columns') + ' = {' + ', '.join(f"'{c}': '{TYPES[c]}'" for c in cols) + '}')
    if not looks and R.random() < .7: o.append('auto_detect = false')
    if comment: o.append("comment = '#'")
    if hive: o.append('hive_partitioning = true')
    if R.random() < .3: o.append("nullstr = 'NULL'")
    if bad and R.random() < .5: o.append('ignore_errors = true')
    if R.random() < .2: o.append('filename = true')
    return f"read_csv([{', '.join(map(quoted, names))}], {', '.join(o)})", cols + ['h'] * hive


def condition(cols):
    def one():
        c = C(['k', 'k', 'w', 'w', 'z' if 'z' in cols else 'k', 'h' if 'h' in cols else 'w'])
        v = lambda: quoted(C(['x0', 'x1']) if c == 'h' else C(WORDS) + ('3' if c == 'z' else ''))
        return C([f'{c} = {v()}', f'{c} = {v()}', f'{c} in ({v()}, {v()}, {v()})', f'{c} in ({", ".join(v() for _ in range(20))})', f'{c} >= {v()}', f'{c} between {v()} and {v()}', f"{c} like {quoted(C(['D', 'long', 'x']))[:-1]}%'", f"{c} like '%e%'", f'{c} is not null', f'{c} is null', f'{c} <> {v()}', f'upper({c}) = {v()}', f'i % 7 = 3', f'i < 900', f'({c} = {v()} or i > 1000)'])
    return ' and '.join(one() for _ in range(C([1, 1, 2, 3])))


def ran(binary, sql, *o):
    p = subprocess.run([binary, '--no-init', '--folder', f'{W}/lake{0 if binary == B else 1}', '--mode', 'tabs', *o, sql], capture_output=True, text=True, timeout=170)
    return None if p.returncode else p.stdout.split('\n')[-2].split('\t'), p.stderr[:300]


def theirs(sql):
    try: return [str(x) if x is not None else 'NULL' for x in db.execute(sql).fetchone()], ''
    except duckdb.Error as e: return None, str(e)[:300]


bad = 0
for at in range(N):
    call, cols = files(at)
    # Nothing in one number depends on the order, and every value is in it.
    total = lambda of: f"select count(*) c, sum(h7(i)) s, max(i) m, {', '.join(f'count({c}) n{c}, sum(h7({c})) h{c}' for c in cols if c != 'i')} from {of}"
    macro = "create or replace temp macro h7(x) as ('0x' || substr(md5(replace(x::varchar, '-0.0', '0.0')), 1, 7))::bigint; "
    db.execute(macro)
    for k in range(4):
        w1, w2 = condition(cols), condition(cols)
        how = C(['read', 'read', 'twice', 'merge', 'json'])
        some = ', '.join(cols)
        if how == 'read': make, of = '', f'(select {some} from {call} where {w1})'
        elif how == 'twice': make, of = f'create or replace table t as select {some} from {call} where {w1} union all select {some} from {call} where {w2}', 't'
        elif how == 'json':
            j = f'{W}/j{at}_{k}.json'
            try: db.execute(f"copy (select {some} from {call}) to '{j}'")
            except duckdb.Error: tally['no json'] += 1; continue
            src = f"read_json('{j}', columns = {{{', '.join(f"{c!r}: {TYPES.get(c, 'VARCHAR')!r}" for c in cols)}}})"
            make, of = f'create or replace table t as select {some} from {src} where {w1} union all select {some} from {src} where {w2}', 't'
        else:
            make = f"create or replace table t as select {some} from {call} where {w1}; merge into t using (select * from {call} where {w2}) s on t.i = s.i when matched then update set k = s.w, w = 'met' when not matched then insert ({some}) values ({', '.join('s.' + c for c in cols)})"
            of = 't'
        q = total(of)
        o = ['--workers', C('144'), *C([[], [], ['--memory', '120']])]
        text = macro + (make + '; ' if make else '') + q
        (a, x), (b, y) = ran(B, text, *o), theirs((make + '; ' if make else '') + q)
        if a == b: tally['same' if a else 'both refuse'] += 1; tally['with rows'] += bool(a) and a[0] != '0'; continue
        old, z = ran(OTHER[0], text, *o) if OTHER else (None, '')
        # A faulty value in a row that is ruled out: either may see it first.
        kind = 'refused' if a is None else 'DuckDB refuses' if b is None else 'WRONG'
        fine = old == a if OTHER else kind == 'DuckDB refuses'
        tally[kind] += 1; bad += not fine
        if kind == 'WRONG' or not fine: print('OLD' if fine else 'BAD', kind, how, o, make or w1, call, '\n   ours  ', x or a, '\n   DuckDB', y or b, '\n   other ', z or old, flush=True)
    shutil.rmtree(f'{W}/s{at}')
print(f'{SEED}: {dict(tally)}, {bad} bad')
shutil.rmtree(W)
sys.exit(bad > 0)
