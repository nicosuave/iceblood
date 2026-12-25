# planning.py BIN [ROUNDS]: how the time of a statement grows with its size, over a table of 330 small files with deletes. Each kind runs at a
# size and at four times that, and fails when the larger one takes over eight times as long. DuckDB has to give the same rows.
import csv, io, os, re, subprocess, sys, tempfile, time, duckdb

BIN, ROUNDS = os.path.abspath(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else 3
WHERE = ['k = %d', 'k <> %d', 'k < %d', 'i >= %d', 'g in (%d, 1, 2)', "s like 's%d%%'", 'd > %d', 'i is not null and k > %d']
ROWS = "select k, (k % 4)::int g, (k * 37 % 1000)::int i, 's' || (k % 5) s, k / 8 d, (k % 330)::int p from range(0, 33000) z(k)"
pairs = lambda i: f'(values (1, {i}), (2, {i})) v{i}(x, y)'
KINDS = {
    'scans in a UNION ALL': (60, lambda n: ' union all '.join(f'select {i} i, count(*) c, sum(k) k from t where {WHERE[i % len(WHERE)] % (i % 50)}' for i in range(n))),
    'aggregates of one scan': (60, lambda n: ' union all '.join(f'select {i} i, sum(k + {i}) k from t' for i in range(n))),
    'joins of a table with itself': (10, lambda n: 'select count(*) from t a0 ' + ' '.join(f'join t a{i} on a{i}.k = a{i - 1}.k and a{i}.g = 1' for i in range(1, n))),
    'joins with small tables': (10, lambda n: 'select count(*) from t a0 ' + ' '.join(f'join {pairs(i)} on a0.g = v{i}.x' for i in range(1, n))),
    'left joins': (10, lambda n: 'select count(*) from t a0 ' + ' '.join(f'left join {pairs(i)} on a0.g = v{i}.x' for i in range(1, n))),
    'CTEs that read one another': (20, lambda n: 'with ' + ', '.join(f"c{i} as (select k from {'t' if i == 0 else f'c{i - 1}'} where k > {i})" for i in range(n)) + f' select count(*), sum(k) from c{n - 1}'),
    'subqueries as values': (25, lambda n: 'select ' + ', '.join(f'(select max(k) from t where i > {i}) x{i}' for i in range(n))),
    'EXISTS': (10, lambda n: 'select count(*) from t a where ' + ' and '.join(f'exists (select 1 from t b where b.k = a.k + {i})' for i in range(n))),
    'columns': (200, lambda n: 'select ' + ', '.join(f'sum(i + {i}) x{i}' for i in range(n)) + ' from t'),
    'windows': (12, lambda n: 'select count(*), ' + ', '.join(f'sum(w{i})' for i in range(n)) + ' from (select ' + ', '.join(f'row_number() over (partition by g order by k + {i}) w{i}' for i in range(n)) + ' from t)'),
    'values in IN': (1600, lambda n: 'select count(*) from t where k in (' + ', '.join(str(i * 3) for i in range(n)) + ')'),
    'conditions with OR': (400, lambda n: 'select count(*) from t where ' + ' or '.join(f'(k = {i} and i > {i % 90})' for i in range(n))),
    'conditions with AND': (400, lambda n: 'select count(*) from t where ' + ' and '.join(f'k <> {i}' for i in range(n))),
    'arms of a CASE': (400, lambda n: 'select sum(case ' + ' '.join(f'when k = {i} then {i}' for i in range(n)) + ' end) from t'),
    'rows of VALUES': (1600, lambda n: 'select count(*), sum(a) from (values ' + ', '.join(f"({i}, 'x{i}')" for i in range(n)) + ') v(a, b)'),
}
tmp = tempfile.TemporaryDirectory()
os.chdir(tmp.name)
os.mkdir('lake')


def run(sql):
    open('q.sql', 'w').write(sql + ';')
    start = time.monotonic()
    r = subprocess.run([BIN, '--no-init', '--folder', 'lake', '--file', 'q.sql'], capture_output=True, text=True)
    took = time.monotonic() - start
    if r.returncode: sys.exit(f'{r.stderr[-300:]}\nin {sql[:300]}')
    lines = [x for x in r.stdout.splitlines() if not x.startswith('time_us=')]
    return took, sorted(tuple(x) for x in csv.reader(io.StringIO('\n'.join(lines[1:]))))


run("create table lake.t (k bigint, g int, i int, s varchar, d double, p int) partitioned by (p) with ('format-version' = '3')")
run(f'insert into lake.t {ROWS}')
run('delete from lake.t where k // 330 % 10 = 3')
db = duckdb.connect()
db.execute(f'create table t as from ({ROWS}) where k // 330 % 10 <> 3')
bad = 0
for name, (n, make) in KINDS.items():
    times = []
    for size in (n, n * 4):
        sql = make(size)
        some = [run(re.sub(r'\b(from|join) t\b', r'\1 lake.t', sql)) for _ in range(ROUNDS)]
        want = sorted(tuple('NULL' if v is None else str(v) for v in x) for x in db.execute(sql).fetchall())
        if any(rows != want for _, rows in some): bad += 1; print('DIFFERS', name, size, some[0][1][:3], want[:3])
        times.append(min(t for t, _ in some))
    slow = times[1] > times[0] * 8 and times[1] > 0.3
    bad += slow
    print(f"{'SLOW ' if slow else ''}{name}: {n} {times[0] * 1000:.0f} ms, {n * 4} {times[1] * 1000:.0f} ms, {times[1] / times[0]:.1f}x")
print(f'{len(KINDS)} kinds, {bad} bad')
sys.exit(bad > 0)
