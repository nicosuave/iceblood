"""Random groupings over small tables with NULLs, sums past 64 bits, empty inputs and text keys: two workers against one node.

    python3 random_queries.py --binary PATH [--seed 1] [--queries 150]

Every query runs with and without `--distributed`. Both must give the same rows, or both must fail.
"""
import argparse, csv, os, random, re, shutil, signal, socket, subprocess, tempfile, time

ap = argparse.ArgumentParser()
ap.add_argument('--binary', required=True); ap.add_argument('--seed', type=int, default=1)
ap.add_argument('--queries', type=int, default=150); ap.add_argument('--port', type=int, default=7601)
ap.add_argument('--rows', type=int, default=4000, help='of each of the 3 files; above 60000 some answers are partitioned in parallel')
ap.add_argument('--flags', default='--replicated-joins --always-split')
ap.add_argument('--attributes', type=float, default=.15, help='the share of queries with joins that add to a grouping key')
ap.add_argument('--shuffled', action='store_true', help='each file has every third id, so that no file is in the order of a column')
ap.add_argument('--s3sim', help='serve tables from an object-store bucket through this s3sim program (one store per node, --latency-us 2000)')
a = ap.parse_args()
rnd = random.Random(a.seed)
root = tempfile.mkdtemp(prefix='random-', dir='/dev/shm'); os.chmod(root, 0o700)
ENV = {**os.environ, 'ICEBLOOD_EVERYWHERE': '1'}
S3_PORT = a.port + 100


def node_env(idx):
    if not a.s3sim: return ENV
    return {**ENV, 'AWS_ENDPOINT_URL': f'http://127.0.0.1:{S3_PORT + idx}', 'AWS_ACCESS_KEY_ID': 'x', 'AWS_SECRET_ACCESS_KEY': 'x', 'AWS_REGION': 'us-east-1'}


def one(sql, *flags):
    return subprocess.run([a.binary, '--no-init', '--workers', '2', *flags, sql], capture_output=True, text=True, timeout=60, env=node_env(0))


def start_store(port):
    p = subprocess.Popen([a.s3sim, '--port', str(port), '--latency-us', '2000', f'{root}/s3'],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, preexec_fn=os.setpgrp)
    for _ in range(200):
        try: socket.create_connection(('127.0.0.1', port), 1).close(); return p
        except OSError: time.sleep(.05)
    raise SystemExit('s3sim did not start')


def table(name, select, files=3):
    """An Iceberg table of several files, by inserting a part at a time."""
    folder = 's3://lake' if a.s3sim else f'{root}/lake'
    base_dir = f'{root}/s3/lake' if a.s3sim else f'{root}/lake'
    for i in range(files):
        # Several row groups in each file, between which workers may share it.
        begin = f"CREATE TABLE lake.s.{name} WITH ('write.parquet.row-group-limit' = '{max(a.rows // 7, 100)}') AS" if i == 0 else f'INSERT INTO lake.s.{name}'
        what = f"{begin} {select.replace('$F', str(i))}"
        r = subprocess.run([a.binary, '--no-init', '--folder', folder, what.replace('lake.s.', '')], capture_output=True, text=True, env=node_env(0))
        assert r.returncode == 0, r.stderr
    found = sorted((os.path.join(d, f) for d, _, fs in os.walk(base_dir) for f in fs if f.endswith('.metadata.json') and f'/{name}/' in d + '/'), key=os.path.getmtime)
    if a.s3sim:
        rel = os.path.relpath(found[-1], base_dir).replace(os.sep, '/')
        return f"'s3://lake/{rel}'"
    return "'" + found[-1] + "'"


def serve(port, idx):
    p = subprocess.Popen([a.binary, 'serve', '--no-init', '--listen', f'127.0.0.1:{port}', '--allow-paths', '--trials', '0', '--workers', '2', '--exchange-root', f'{root}/x'],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, preexec_fn=os.setpgrp, env=node_env(idx))
    for _ in range(200):
        try: socket.create_connection(('127.0.0.1', port), 1).close(); return p
        except OSError: time.sleep(.05)
    raise SystemExit('the server did not start')


a_rows = a.rows
FACT = """SELECT CASE WHEN i % 11 = 0 THEN NULL ELSE i % 7 END AS k, CASE WHEN i % 13 = 0 THEN NULL ELSE 'text ' || (i % 5) END AS t,
  CASE WHEN i % 17 = 0 THEN NULL ELSE i % 50 END AS d, CASE WHEN i % 5 = 0 THEN NULL ELSE 9000000000000000000 - i END AS big,
  CAST(CASE WHEN i % 3 = 0 THEN NULL ELSE (i % 1000) * 1234567.89 - 500000000 END AS DECIMAL(15,2)) AS m, CAST(NULL AS BIGINT) AS nothing,
  CAST(i % 97 AS DOUBLE) / 3 AS f, DATE '2020-01-01' + CAST(i % 900 AS INTEGER) AS day, i % 2 = 0 AS b, i AS id, CASE WHEN i % 19 = 0 THEN NULL ELSE i // 3 + 5 END AS ref
  FROM range($F * ROWS, $F * ROWS + ROWS) AS r(i)""".replace('ROWS', str(a.rows))
if a.shuffled: FACT = re.sub(r'range\(.*\)( AS r\(i\))', f'range($F, {3 * a.rows} + $F, 3)\\1', FACT)
DIM = """SELECT CASE WHEN i % 9 = 0 THEN NULL ELSE i % 60 END AS d, 'name ' || (i % 4) AS n, CAST(i * 3 AS DECIMAL(9,1)) AS w FROM range($F * 40, $F * 40 + 40) AS r(i)"""
# Three dimension tables for --attributes: two with unique keys, one (a third) with repeated keys (equal and different attributes).
DIM_UNIQ_A = """SELECT CASE WHEN i = 0 THEN NULL ELSE i END AS d, 'ua ' || (i % 7) AS n, CAST(i * 3 AS DECIMAL(9,1)) AS w FROM range($F * 20, $F * 20 + 20) AS r(i)"""
DIM_UNIQ_B = """SELECT CASE WHEN i = 0 THEN NULL ELSE i END AS d, 'ub ' || (i % 5) AS n, CAST(i * 5 AS DECIMAL(9,1)) AS w FROM range($F * 20, $F * 20 + 20) AS r(i)"""
DIM_REP = """SELECT CASE WHEN i % 9 = 0 THEN NULL ELSE i % 35 END AS d, CASE WHEN i % 10 < 5 THEN 'eq ' || (i % 35) ELSE 'diff ' || (i % 4) END AS n, CAST((i % 35) * 3 AS DECIMAL(9,1)) AS w FROM range($F * 40, $F * 40 + 40) AS r(i)"""
KEYS = ['k', 't', 'b', 'd', 'year(day)', 'k % 3', 'id % 2000', 'day']
COMPUTED = ['CASE WHEN id % 3 > 0 THEN id // 2 END', 'CASE WHEN b THEN 7 ELSE id END', 'id // 4', "'{} ' || ref", 'upper(t)', 'm * 2', 'CAST(f AS DECIMAL(9, 2))', 'big - 5', 'day', 'ref', 'coalesce(ref, id)', 'f / 2']
if a.rows > 60000: KEYS += ['id', 'id', "'key ' || id", 'm * id', 'CAST(id AS DOUBLE) / 7']
AGGS = ['count(*)', 'count(k)', 'sum(big)', 'sum(k)', 'sum(m)', 'avg(m)', 'avg(big)', 'avg(k)', 'min(t)', 'max(t)', 'min(big)', 'max(m)', 'min(m * 2)', 'sum(nothing)', 'avg(nothing)', 'max(nothing)',
        'min(day)', 'max(day)', 'sum(m * k)', 'sum(CASE WHEN b THEN 1 ELSE 0 END)', 'count(*) FILTER (WHERE k > 2)', 'sum(k) FILTER (WHERE b)', 'round(sum(f), 3)', 'min(f)', 'max(b)', 'sum(-big)', 'avg(m * 2)']
WHERE = ['k > 2', "t <> 'text 1'", 'd < 20', 'm > 0', 'b', 'k IS NULL', 'id < 0', "day >= DATE '2021-01-01'", 'big IS NOT NULL', 'id < 4000', "t LIKE '%3'", 'd IN (1, 2, 3)']


def by_id(fact, dim, keys, aggs):
    """Joins and groupings on a column that files are in the order of, which workers share by ranges."""
    f = lambda x: re.sub(r'\b(k|t|b|d|big|m|nothing|f|day|id)\b(?![.(\'])', r'f.\1', x)
    keys = [k for k in keys if "'" not in k]
    text = lambda x: x if "'" in x else f(x)
    keys, aggs = [text(k) for k in keys], [f(x) for x in aggs]
    if rnd.random() < .5: keys.append(rnd.choice(['f.id', 'f.id', 'f.ref']))
    from_, where = f'{fact} AS f', []
    for i in range(rnd.randint(1, 3)):
        a, c = f'g{i}', rnd.choice(['id', 'id', 'ref', 'ref'])
        mine = rnd.choice(['f.id', 'f.id', 'f.ref'])
        more = rnd.choice(['', f' AND {a}.k > {rnd.randrange(6)}', f" AND {a}.t = 'text {rnd.randrange(5)}'", f' AND {a}.id < {rnd.randrange(3 * a_rows)}', f' AND {a}.d <> f.k'])
        kind = rnd.randrange(9)
        if kind < 3: from_ += f' JOIN {fact} AS {a} ON {a}.{c} = {mine}{more}'; aggs += rnd.choice([[], [f'sum({a}.m)'], [f'max({a}.t)']])
        elif kind == 3: from_ += f' LEFT JOIN {fact} AS {a} ON {a}.{c} = {mine}{more}'; aggs += rnd.choice([[f'count({a}.k)'], [f'sum({a}.big)']]); keys += rnd.choice([[], [], [f'{a}.{c}']])
        elif kind == 4: where.append(f"{rnd.choice(['', 'NOT '])}EXISTS (SELECT 1 FROM {fact} AS {a} WHERE {a}.{c} = {mine}{more})")
        elif kind == 5: where.append(f"{mine} {rnd.choice(['', 'NOT '])}IN (SELECT {c} FROM {fact} AS {a} WHERE {a}.k > {rnd.randrange(6)}{rnd.choice(['', f' AND {c} IS NOT NULL'])})")
        elif kind == 6: where.append(f'{mine} IN (SELECT {c} FROM {fact} AS {a} GROUP BY {c} HAVING sum(m) > {rnd.randrange(-9**9, 9**9)})')
        elif kind == 7: from_ += f' JOIN (SELECT {c} AS x, count(*) AS n, max(day) AS z FROM {fact} GROUP BY {c}) AS {a} ON {a}.x = {mine}'; aggs += rnd.choice([[], [f'sum({a}.n)'], [f'max({a}.z)']])
        else: from_ += f' JOIN {dim} AS {a} ON {a}.d = f.d'; aggs += rnd.choice([[], [f'sum({a}.w)']])
    if rnd.random() < .4: where.append(rnd.choice(['f.k > 2', 'f.b', 'f.m > 0', f'f.id < {rnd.randrange(3 * a_rows)}', 'f.k IS NULL']))
    sql = f"SELECT {', '.join(keys + aggs)} FROM {from_}"
    if where: sql += ' WHERE ' + ' AND '.join(where)
    if keys: sql += ' GROUP BY ' + ', '.join(str(i + 1) for i in range(len(keys)))
    if keys and rnd.random() < .3: sql += ' HAVING ' + rnd.choice(['count(*) > 1', 'sum(f.k) > 3', 'avg(f.m) > 0', 'max(f.t) IS NOT NULL'])
    # All keys are in the order, so that there is one right answer.
    if keys and rnd.random() < .5:
        order = [str(len(keys) + 1)] * (rnd.random() < .6) + [str(i + 1) for i in rnd.sample(range(len(keys)), len(keys))]
        sql += ' ORDER BY ' + ', '.join(x + rnd.choice(['', ' DESC', ' NULLS FIRST', ' DESC NULLS LAST']) for x in order) + f' LIMIT {rnd.choice([1, 10, 100])}' + rnd.choice(['', '', ' OFFSET 7'])
    return sql


def counts(fact):
    """A grouping of groupings on a joined column, as TPC-H Q13 has it: the right side can be grouped before it joins, or moves."""
    c, mine = rnd.choice(['ref', 'ref', 'id', 'k', 'd']), rnd.choice(['id', 'id', 'id', 'ref'])
    more = rnd.choice(['', " AND g.t LIKE '%1'", ' AND g.k > 2', ' AND g.b', ' AND g.id < 0'])
    inner = rnd.sample(['count(g.k)', 'count(g.id)', 'min(g.day)', 'max(g.m)', 'sum(g.m)', 'max(g.t)', 'count(g.nothing)', 'min(g.big)'], rnd.randint(1, 3))
    if rnd.random() < .4:
        side = f"(SELECT {c} AS x, {', '.join(f'{e} AS v{i}' for i, e in enumerate(inner))} FROM {fact} AS g{' WHERE ' + more[5:] if more else ''} GROUP BY {c})"
        sql = f"SELECT f.{mine} AS x, {', '.join(f'g.v{i}' for i in range(len(inner)))} FROM {fact} AS f {rnd.choice(['', 'LEFT '])}JOIN {side} AS g ON g.x = f.{mine}"
    else: sql = f"SELECT f.{mine} AS x, {', '.join(f'{e} AS v{i}' for i, e in enumerate(inner))} FROM {fact} AS f LEFT JOIN {fact} AS g ON g.{c} = f.{mine}{more} GROUP BY f.{mine}"
    return f"SELECT v0, count(*), min(x), max(v{len(inner) - 1}) FROM ({sql}) GROUP BY v0" + rnd.choice(['', '', ' HAVING count(*) > 1', ' ORDER BY 1 DESC NULLS LAST LIMIT 5'])


def twice(fact):
    """A grouping of groupings by a computed key, which each worker can make for its own keys."""
    keys, aggs = rnd.sample(COMPUTED, rnd.choice([1, 1, 1, 2])), rnd.sample(['count(*)', 'sum(m)', 'max(day)', 'min(big)', 'count(f)', 'max(t)'], rnd.randint(1, 3))
    where = rnd.choice(['', '', ' WHERE id % 4 <> 1', ' WHERE k > 2', " WHERE t <> 'text 1'"])
    sql = f"SELECT {', '.join(f'{k} AS x{i}' for i, k in enumerate(keys))}, {', '.join(f'{e} AS v{i}' for i, e in enumerate(aggs))} FROM {fact}{where} GROUP BY {', '.join(map(str, range(1, len(keys) + 1)))}"
    outer = ', '.join(rnd.sample(['count(*)', 'count(x0)', 'min(x0)', 'max(x0)', 'min(v0)', f'max(v{len(aggs) - 1})'], rnd.randint(1, 4)))
    kind = rnd.randrange(4)
    if kind == 0: return sql
    if kind == 1: return f'SELECT {outer} FROM ({sql})'
    return f"SELECT {'v0' if kind == 2 else 'x0'}, {outer} FROM ({sql}) GROUP BY 1"


def rows_of(fact, dim):
    """Rows without a grouping: scans that few rows pass run on the workers, with the keys of other inputs."""
    items = rnd.sample(['f.id', 'f.k', 'f.t', 'f.m', 'f.day', 'f.big', 'f.b', 'f.ref', 'f.f'], rnd.randint(1, 4))
    from_, where = f'{fact} AS f', rnd.sample(['f.k > 2', "f.t LIKE '%3'", 'f.d < 20', 'f.b', 'f.id % 7 = 1', f'f.id < {rnd.randrange(3 * a_rows)}', 'f.k IS NULL', 'f.d IN (1, 2, 3)'], rnd.randint(0, 2))
    kind, c = rnd.randrange(6), rnd.choice(['id', 'ref', 'k'])
    some = f"SELECT {c} FROM {fact} AS g WHERE g.id % {rnd.choice([5, 50, 900])} = 3{rnd.choice(['', " AND g.t LIKE '%1'"])}"
    if kind == 0: where.append(f'f.{c} IN ({some})')
    if kind == 1: where.append(f'f.{c} NOT IN ({some} AND {c} IS NOT NULL)')
    if kind == 2: from_ += f' JOIN {dim} AS g ON g.d = f.d AND g.w > {rnd.randrange(300)}'; items += rnd.choice([[], ['g.n']])
    if kind == 3: from_ += f' JOIN (SELECT {c} AS x, sum(m) AS v FROM {fact} GROUP BY {c}) AS g ON g.x = f.id'; items.append('g.v')
    sql = f"SELECT {', '.join(items)} FROM {from_}" + (' WHERE ' + ' AND '.join(where) if where else '')
    if rnd.random() < .3: sql += ' ORDER BY ' + ', '.join(str(i + 1) for i in range(len(items))) + rnd.choice(['', ' LIMIT 20'])
    return sql


def attributes(fact, dim, dims):
    """A grouping by a key and by what a join adds to it, as TPC-H Q10 has it: the join can follow the exchange. Partners may be missing, filtered or many."""
    chosen_dim = rnd.choice(dims)
    x, (side, y) = rnd.choice(['d', 'd', 'ref', 'k', 'id']), rnd.choice([(chosen_dim, 'd'), (chosen_dim, 'd'), (fact, 'id'), (fact, 'ref'), (fact, 'k')])
    mine = ['n'] if side == chosen_dim else ['t', 'b', 'day', 'm']
    join_key = rnd.choice([f'f.{x}', f'g.{y}'])
    keys = [join_key] + [f'g.{c}' for c in rnd.sample(mine, rnd.randint(0, min(2, len(mine))))]
    early_aggs = ['count(*)', 'count(f.k)', 'sum(f.m)', 'sum(f.m * 2)', 'min(f.day)', 'max(f.t)', 'min(f.big)']
    rank_agg = rnd.random() < (1.0 / 3.0)
    if rank_agg:
        # Order by an early aggregate (no HAVING) with LIMIT 5..50 so the owner can rank before reading wide columns.
        if len(keys) == 1:
            keys.append(f'g.{mine[0]}')
        aggs = rnd.sample(early_aggs, rnd.randint(1, 3))
    else:
        aggs = rnd.sample(early_aggs + ['avg(f.m)', 'sum(f.k)'], rnd.randint(1, 3))
        aggs += rnd.choice([[], [], ['min(g.w)' if side == chosen_dim else 'max(g.big)'], ['sum(g.w)' if side == chosen_dim else 'sum(g.m)']])
    from_, where = f'{fact} AS f JOIN {side} AS g ON g.{y} = f.{x}', rnd.sample(['f.b', 'f.k > 2', 'f.id % 3 = 1', f"g.{'w' if side == chosen_dim else 'm'} > {rnd.randrange(100)}", f"g.{'n' if side == chosen_dim else 't'} LIKE '%{rnd.randrange(4)}'"], rnd.choice([0, 0, 1, 2]))
    if side == fact and rnd.random() < .5: from_ += f' JOIN {chosen_dim} AS h ON h.d = g.{rnd.choice(["k", "d"])}'; keys += rnd.choice([[], ['h.n'], ['h.n']])
    if rnd.random() < .3: from_ += f' JOIN {fact} AS e ON e.id = f.ref'; aggs.append(rnd.choice(['sum(e.m)', 'count(e.k)']))
    rnd.shuffle(keys)
    key_pos = keys.index(join_key) + 1
    sql = f"SELECT {', '.join(keys + aggs)} FROM {from_}" + (' WHERE ' + ' AND '.join(where) if where else '') + ' GROUP BY ' + ', '.join(str(i + 1) for i in range(len(keys)))
    if rank_agg:
        order_dir = rnd.choice(['', ' DESC', ' NULLS FIRST', ' DESC NULLS FIRST', ' DESC NULLS LAST'])
        order = [f'{len(keys) + 1}{order_dir}', f'{key_pos} ASC']
        sql += ' ORDER BY ' + ', '.join(order) + f' LIMIT {rnd.randint(5, 50)}'
        return sql, True
    if rnd.random() < .25: sql += ' HAVING ' + rnd.choice(['count(*) > 1', 'sum(f.k) > 3', 'avg(f.m) > 0', f'min({keys[-1]}) IS NOT NULL'])
    if rnd.random() < .5:
        order = [str(len(keys) + 1) + rnd.choice(['', ' DESC', ' DESC NULLS LAST'])] * (rnd.random() < .7) + [str(i + 1) for i in range(len(keys))]
        sql += ' ORDER BY ' + ', '.join(order) + f' LIMIT {rnd.choice([1, 10, 100])}'
    return sql, False


def query(fact, dim, dims):
    if rnd.random() < a.attributes: return attributes(fact, dim, dims)
    if rnd.random() < .15: return rows_of(fact, dim), False
    if rnd.random() < .2: return counts(fact), False
    if rnd.random() < .2: return twice(fact), False
    shape = rnd.randrange(9)
    keys = rnd.sample(KEYS, rnd.choice([0, 1, 1, 1, 2, 2, 3]))
    aggs = rnd.sample(AGGS, rnd.randint(1, 5))
    if keys and rnd.random() < .12: aggs = [f'count(DISTINCT {rnd.choice(["k", "t", "d", "m", "big", "day"])})' for _ in range(rnd.choice([1, 1]))]
    if rnd.random() < .4: return by_id(fact, dim, keys, aggs), False
    conditions = rnd.sample(WHERE, rnd.choice([0, 1, 1, 2]))
    from_ = f'{fact} AS f'
    clear = lambda x: re.sub(r'\bd\b', 'f.d', x)
    if shape in (3, 4): from_ += f' JOIN {dim} AS g ON f.d = g.d'; keys += rnd.choice([[], ['n']]); aggs += rnd.choice([[], ['sum(w)'], ['sum(w * m)']])
    if shape == 5: from_ += f' LEFT JOIN {dim} AS g ON f.d = g.d AND w > 30'; keys += rnd.choice([[], ['n']]); aggs += ['count(w)']
    if shape == 6: conditions.append(f"{rnd.choice(['', 'NOT '])}EXISTS (SELECT 1 FROM {dim} AS g WHERE g.d = f.d AND w > {rnd.randrange(300)})")
    if shape == 7: conditions.append(f"f.d {rnd.choice(['', 'NOT '])}IN (SELECT d FROM {dim} AS g WHERE w > {rnd.randrange(300)}{rnd.choice(['', ' AND d IS NOT NULL'])})")
    if shape == 8: conditions.append(f'f.k IN (SELECT k FROM {fact} AS h GROUP BY k HAVING sum(m) > {rnd.randrange(-9**9, 9**9)})')
    items = [clear(k) for k in keys] + [clear(x) for x in aggs]
    sql = f"SELECT {', '.join(items)} FROM {from_}"
    if conditions: sql += ' WHERE ' + ' AND '.join(clear(c) if 'SELECT' not in c else c for c in conditions)
    if keys: sql += ' GROUP BY ' + ', '.join(str(i + 1) for i in range(len(keys)))
    if keys and rnd.random() < .35: sql += ' HAVING ' + ' AND '.join(rnd.sample([f'count(*) > {rnd.randrange(500)}', 'sum(k) > 300', 'avg(m) > 0', 'max(t) IS NOT NULL', 'sum(big) IS NULL', "min(t) < 'text 3'", 'sum(nothing) IS NULL'], rnd.choice([1, 1, 2])))
    return sql, False


os.mkdir(f'{root}/x', 0o700)
if a.s3sim: os.makedirs(f'{root}/s3/lake')
else: os.mkdir(f'{root}/lake')
stores, servers, seen, wrong = [], [], {'distributed': 0, 'by ranges': 0, 'moved': 0, 'moved as groups': 0, 'sent to all': 0, 'joined late': 0, 'reduced': 0, 'scans sent out': 0, 'files cut': 0, 'one node': 0, 'failed on both': 0}, 0
try:
    if a.s3sim: stores = [start_store(S3_PORT + i) for i in range(3)]
    fact, dim = table('fact', FACT), table('dim', DIM)
    dims = [table('dim_u0', DIM_UNIQ_A), table('dim_u1', DIM_UNIQ_B), table('dim_rep', DIM_REP)]
    servers = [serve(a.port, 1), serve(a.port + 1, 2)]
    far = ['--stats', '--distributed', f'http://127.0.0.1:{a.port},http://127.0.0.1:{a.port + 1}', '--exchange-dir', f'{root}/x', '--worker-writes', *a.flags.split()]
    for i in range(a.queries):
        sql, partial_order = query(fact, dim, dims)
        want, got = one(sql), one(sql, *far)
        rows = lambda r: sorted(r.stdout.splitlines())
        ran = re.search(r'fragments: \d+ workers', got.stderr)
        if want.returncode and got.returncode: seen['failed on both'] += 1; print('both fail:', want.stderr.strip()[-100:], '|', sql.replace(root, '')[:200]); continue
        seen['by ranges'] += 'ranges of' in got.stderr
        seen['moved'] += 'fragments: moved' in got.stderr
        if 'fragments: moved' in got.stderr:
            seen['sent to all'] += bool(re.search(r'[1-9]\d* sent, ', got.stderr)); seen['reduced'] += bool(re.search(r'after [1-9]\d* reductions', got.stderr))
        seen['joined late'] += 'after the exchange' in got.stderr
        seen['scans sent out'] += 'workers scanned' in got.stderr
        seen['files cut'] += bool(re.search(r'[1-9]\d* parts of cut files', got.stderr) and re.search(r'by rows|workers scanned|fragments: moved', got.stderr))
        seen['moved as groups'] += bool(re.search(r'[1-9]\d* as groups', got.stderr))
        seen['distributed' if ran else 'one node'] += 1
        same = (want.returncode, got.returncode) == (0, 0) and rows(want) == rows(got)
        if not same and partial_order and (want.returncode, got.returncode) == (0, 0):
            # When ORDER BY has only (agg, join_key) and a repeated key with different attributes ties at the LIMIT cutoff,
            # verify both results have the same length, identical sort-key tuples, and are valid subsets of the unlimited query.
            w_lines = [l for l in want.stdout.splitlines()[1:] if not l.startswith('time_us=')]
            g_lines = [l for l in got.stdout.splitlines()[1:] if not l.startswith('time_us=')]
            if len(w_lines) == len(g_lines):
                m = re.search(r' ORDER BY (\d+)[^,]*, (\d+) ASC LIMIT \d+$', sql)
                if m:
                    c_agg, c_key = int(m.group(1)) - 1, int(m.group(2)) - 1
                    key_of = lambda ls: sorted((row[c_agg], row[c_key]) for row in csv.reader(ls))
                    if key_of(w_lines) == key_of(g_lines):
                        full_rows = set(one(sql[:m.start()]).stdout.splitlines()[1:])
                        if set(g_lines) <= full_rows:
                            same = True
        if not same:
            wrong += 1
            print(f'DIFFERENT ({i}): {sql}\n  one node: {want.stderr[-200:] if want.returncode else rows(want)[:4]}\n  workers:  {got.stderr[-300:] if got.returncode else rows(got)[:4]}')
finally:
    for p in servers: os.killpg(p.pid, signal.SIGKILL); p.wait()
    for p in stores: os.killpg(p.pid, signal.SIGKILL); p.wait()
    shutil.rmtree(root, ignore_errors=True)
print(f'seed {a.seed}:', ', '.join(f'{n} {k}' for k, n in seen.items()), f'- {wrong} different')
raise SystemExit(1 if wrong else 0)
