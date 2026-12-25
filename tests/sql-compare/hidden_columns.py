"""hidden_columns.py BINARY SEED N: random queries with filename, file_row_number, _row_id and _last_updated_sequence_number of Iceberg tables. After random
inserts, updates, deletes and compactions, each table is copied into DuckDB with these as ordinary columns, and both get the same queries: filters, groupings,
joins by them and by the visible columns, windows, top-N, subqueries and unions. A star and NATURAL JOIN have to leave them out."""
import csv, io, random, subprocess, sys, tempfile, duckdb
B, SEED, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]); R = random.Random(SEED); C = R.choice
VISIBLE, HIDDEN = ['k', 'g', 's'], ['_row_id', '_last_updated_sequence_number', 'file_row_number', 'filename']
def run(d, q):
    p = subprocess.run([B, '--no-init', '--folder', d, q], capture_output=True, text=True, timeout=60)
    if p.returncode: return p.stderr.strip()[:300]
    return [tuple(r) for r in csv.reader(io.StringIO(p.stdout))][1:]
def tables():
    d = tempfile.mkdtemp(); db = duckdb.connect()
    for t in 'tu':
        steps = [f"create table {t} (k int, g int, s varchar) {C(['', '', 'partitioned by (g) '])}with ('format-version' = '3')"]
        for _ in range(R.randint(1, 4)): steps.append(f"insert into {t} select i, {C(['i % 3', 'i // 50', 'null'])}, 'x' || (i % {R.randint(2, 40)}) from range({(a := R.randint(0, 200))}, {a + R.randint(1, C([5, 300]))}) r(i)")
        for _ in range(R.randint(0, 4)): steps.insert(R.randint(2, len(steps)), C([f"update {t} set s = 'new' where k % {R.randint(2, 9)} = 1", f"delete from {t} where k % {R.randint(2, 9)} = 0", f"update {t} set g = 7 where _row_id < {R.randint(1, 60)}", f"delete from {t} where file_row_number = 3"]))
        for q in steps:
            r = run(d, q)
            if isinstance(r, str): sys.exit(f'{q}: {r}')
        rows = run(d, f"select k, g, s, {', '.join(HIDDEN)} from {t}")
        if isinstance(rows, str): sys.exit(rows)
        db.sql(f"create table {t} (k int, g int, s varchar, _row_id bigint, _last_updated_sequence_number bigint, file_row_number bigint, filename varchar)")
        if rows: db.executemany(f"insert into {t} values (?, ?, ?, ?, ?, ?, ?)", [[None if v == 'NULL' else v for v in r] for r in rows])
        if (n := len({r[3] for r in rows if r[3] != 'NULL'})) != len(rows): print('BAD: row ids repeat or are null', t, len(rows), n)
    return d, db
def col(a=''): c = C(HIDDEN + HIDDEN + VISIBLE); return a + c, c
def const(c): return C([f"(select min({c}) from t)", f"(select max({c}) from u)"]) if c == 'filename' else f"'x{R.randint(0, 9)}'" if c == 's' else str(R.randint(0, 250) if c in ('k', '_row_id') else R.randint(0, 6))
def cond(a=''): x, c = col(a); return C([f"{x} {C(['=', '<', '>=', '<>'])} {const(c)}", f"{x} in ({const(c)}, {const(c)})", f"{x} is not null", f"{x} between {const(c)} and {const(c)}", f"({x} = {const(c)} or {a}k < 40)"])
def where(a=''): return '' if R.random() < .4 else ' where ' + C([cond(a), f'{cond(a)} and {cond(a)}', f'{cond(a)} or {cond(a)}'])
def query():
    r, t, (x, c), (y, _) = R.random(), C('tu'), col(), col(); m = C(['count(*)', f'min({y})', f'max({y})', f'count(distinct {y})', 'sum(k)', f'sum(_row_id)'])
    if r < .2: return f"select {x}, {y}, k from {t}{where()}"
    if r < .4: return f"select {x}, {m} from {t}{where()} group by {x}{C(['', ' having count(*) > 2'])}"
    if r < .5: return f"select {m}, count({x}) from {t}{where()}"
    if r < .65:
        o = C([c, 'k', 'g', '_row_id']); o = 's' if c == 's' else 'filename' if c == 'filename' else C(['k', '_row_id']) if o in ('k', '_row_id', 's', 'filename') else o
        return f"select a.k, b.{y}, a.{x} from {t} a {C(['', 'left ', 'full '])}join {C('tu')} b on {C([f'a.{x} = b.{o}', 'a._row_id = b._row_id', 'a.filename = b.filename and a.file_row_number = b.file_row_number'])}{C(['', ' where a.k < 60'])}"
    if r < .72: return f"select {x} from {t} where {x} {C(['in', 'not in'])} (select {c} from {C('tu')}{where()})"
    if r < .8: return f"select {x}, k, row_number() over (partition by {x} order by _row_id), {C(['sum(k)', 'count(*)', 'max(filename)'])} over (order by _row_id {C(['', 'rows 3 preceding'])}) from {t}{where()}"
    if r < .86: return f"select {x}, _row_id from {t}{where()} order by {x} {C(['', 'desc'])} nulls last, _row_id limit {R.randint(1, 20)}"
    if r < .92: return f"select {x} from t{where()} {C(['union all', 'union', 'except', 'intersect'])} select {c} from u{where()}"
    return C(['select * from t natural join u', f'select * from {t}{where()}', f'select count(*) from (select * from t union all by name select * from u)', f'select * from (select *, {x} as z from {t}) natural join (select k, {y} as q from {t})', 'select * from t join u using (k)'])
def bare(q):
    "DuckDB's table has the hidden columns in its star: there the same query reads them only where they are named."
    if '*' not in q.replace('count(*)', ''): return q
    v = ', '.join(VISIBLE)
    q = q.replace('select *, ', f'select {v}, ')
    if 'natural join u' in q: return f'select {v} from (select {v} from t) natural join (select {v} from u)'
    if 'using (k)' in q: return 'select t.k, t.g, t.s, u.g, u.s from t join u using (k)'
    if q.startswith('select * from (select'): return q
    return q.replace('select * from', f'select {v} from')
bad = refused = 0
for n in range(N):
    if n % 40 == 0: d, db = tables()
    q = query(); want = None
    try: want = sorted(tuple('NULL' if v is None else str(v) for v in r) for r in db.sql(bare(q)).fetchall())
    except duckdb.Error as e: refused += 1; print('DUCKDB', q, str(e)[:150]); continue
    got = run(d, q)
    if isinstance(got, str) or sorted(got) != want:
        bad += 1; print('BAD', d, q, '\n  ', len(want), got if isinstance(got, str) else (len(got), 'only DuckDB', [r for r in want if r not in got][:2], 'only ours', [r for r in got if r not in want][:2]))
print(f'{SEED}: {N} queries, {refused} refused by DuckDB, {bad} bad'); sys.exit(bad > 0)
