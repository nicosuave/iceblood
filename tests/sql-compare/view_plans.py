# view_plans.py BIN: the plans of all TPC-H and TPC-DS queries over views against those over the tables themselves, and their rows. A view
# only gives columns other names, so rules that compare scans have to find the same ones: TPC-H Q21 over views once read lineitem three times
# and not once. The views select everything, stand on one another, rename the columns or name some of them twice. Needs duckdb with its tpch and
# tpcds extensions.
import os, re, shutil, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
import duckdb

BIN = os.path.abspath(sys.argv[1])
T = tempfile.mkdtemp(prefix='iceblood-views-')


def ice(lake, *sql):
    return subprocess.run([BIN, '--no-init', '--workers', '2', '--folder', lake, ';'.join(sql)], capture_output=True, text=True, timeout=300)


def same_names(plan):
    """The plan with columns and tables numbered as they come up, a column that is only passed on called as where it comes from."""
    plan = re.sub(r"'(?:[^']|'')*'", lambda m: m[0].replace('#', '%'), plan)
    plan = '\n'.join(l for l in plan.split('\n') if l not in ('', 'Success'))
    passed = {}
    for line in plan.split('\n'):
        if line.lstrip().startswith('project '): passed.update((a, b) for a, b in re.findall(r'(#\d+) = (#\d+)(?=,|$)', line) if a != b)

    def source(x):
        while x in passed: x = passed[x]
        return x
    columns, tables = {}, {}
    plan = re.sub(r'#\d+', lambda m: columns.setdefault(source(m[0]), f'#{len(columns)}'), plan)
    return re.sub(r'\bscan \d+', lambda m: tables.setdefault(m[0], f'scan {len(tables)}'), plan)


bad = count = 0
for suite, make in (('tpch', 'CALL dbgen(sf = 0.01)'), ('tpcds', 'CALL dsdgen(sf = 0.01)')):
    D = duckdb.connect()
    D.execute(f'INSTALL {suite}; LOAD {suite}; {make}')
    columns = {}
    for t, c in D.execute('SELECT table_name, column_name FROM duckdb_columns() WHERE NOT internal ORDER BY table_name, column_index').fetchall(): columns.setdefault(t, []).append(c)
    lake = f'{T}/{suite}'
    os.makedirs(lake + '/m')
    for t in columns: D.execute(f"COPY {t} TO '{T}/{suite}_{t}.parquet'")
    p = ice(lake, *(f"CREATE TABLE m.{t} AS SELECT * FROM read_parquet('{T}/{suite}_{t}.parquet')" for t in columns))
    if p.returncode: sys.exit(p.stderr)
    KINDS = {
        'plain': [f'CREATE TEMP VIEW {t} AS SELECT * FROM m.{t}' for t in columns],
        'on one another': [s for t in columns for s in (f'CREATE TEMP VIEW {t}_1 AS SELECT * FROM m.{t}', f'CREATE TEMP VIEW {t} AS SELECT * FROM {t}_1')],
        'renamed': [s for t, cs in columns.items() for s in (
            f"CREATE TEMP VIEW {t}_1 AS SELECT {', '.join(f'{c} AS x{i}' for i, c in reversed(list(enumerate(cs))))} FROM m.{t}",
            f"CREATE TEMP VIEW {t} AS SELECT {', '.join(f'x{i} AS {c}' for i, c in enumerate(cs))} FROM {t}_1")],
        'named twice': [f'CREATE TEMP VIEW {t} AS SELECT *, {cs[0]} AS once_more FROM m.{t}' for t, cs in columns.items()],
    }
    queries = [(n, q.strip().rstrip(';')) for n, q in D.execute(f'SELECT query_nr, query FROM {suite}_queries()').fetchall()]

    def check(job):
        (n, q), (kind, views) = job
        table, over = ice(lake, 'USE m', 'EXPLAIN ' + q), ice(lake, *views, 'EXPLAIN ' + q)
        if table.returncode or over.returncode: return f'{suite} Q{n}, views {kind}: {table.stderr[-300:]}{over.stderr[-300:]}'
        a, b = same_names(table.stdout), same_names(over.stdout)
        if a != b: return f'{suite} Q{n}, views {kind}, another plan\n--- tables\n{a}\n--- views\n{b}'
        runs = [ice(lake, *s, q) for s in (['USE m'], views)]
        if any(r.returncode for r in runs): return f'{suite} Q{n}, views {kind}: {runs[0].stderr[-300:]}{runs[1].stderr[-300:]}'
        rows = [r.stdout.replace('Success\n', '') for r in runs]
        if rows[0] != rows[1]: return f'{suite} Q{n}, views {kind}, other rows\n{rows[0][:500]}\n---\n{rows[1][:500]}'

    with ThreadPoolExecutor(os.cpu_count()) as pool:
        for said in pool.map(check, [(q, k) for q in queries for k in KINDS.items()]):
            count += 1
            if said:
                bad += 1
                print('BAD', said)
shutil.rmtree(T)
print(f'{count} plans over views, {bad} bad')
sys.exit(bad > 0)
