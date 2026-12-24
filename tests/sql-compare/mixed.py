"""mixed.py BIN SEED N [BIN2..]: random queries that mix features which were built apart, over tables with position deletes, deletion
vectors and equality deletes (mixed_mk.py makes them), against DuckDB. Joins on =, IS NOT DISTINCT FROM, OR and ranges of every kind,
ANY, ALL, IN and EXISTS, repeated groupings, count(DISTINCT), conditional totals, ROLLUP, windows, first groups, UNION ALL, set operations, JSON, quantiles, whole results in order, and results written by COPY to
Parquet, which DuckDB reads, or into tables, some of them sorted or partitioned.

Each query runs with one of the binaries, 1 to 16 workers, no memory limit or one of 1 to 64 MB, from local files or, if S3SIM names the
built s3sim, from a simulated store that answers late, stalls and refuses. A query that takes 60 s counts as hung. ONLY=17 runs one
query, SHOW=1 prints queries, FAR=1 has all of them read the store. A build of tiny.sh as BIN or BIN2 takes the ways of large tables."""
import collections, concurrent.futures, csv, io, os, random, shutil, subprocess, sys, threading, urllib.request
import duckdb
from place import TESTS

SEED, N = int(sys.argv[2]), int(sys.argv[3])
BINS = [sys.argv[1]] + sys.argv[4:]
OUT = f'{TESTS}/mixed'
LIMIT = 60
PORT = 9170 + SEED % 100
S3 = os.environ.get('S3SIM')
COLUMNS = ['id', 'k', 'g', 'n', 'd', 'ts', 'm', 'x', 's', 'p']


class Gen:
    def __init__(self, r): self.r, self.names, self.ordered = r, 0, 0

    def c(self, *a): return self.r.choice(a)

    def chance(self, p): return self.r.random() < p

    def name(self):
        self.names += 1
        return f'r{self.names}'

    def table(self, large=True): return self.c(*('ffggguuvv' if large else 'uuuvv')) if not self.chance(.03) else 'z'

    def const(self, col):
        r = self.r
        return {'id': lambda: str(r.choice([0, 7, 100, 1500, 11000, 40000, 119999, r.randrange(3000)])), 'k': lambda: str(r.choice([0, 1, 2, 3, r.randrange(3000), r.randrange(60)])),
                'g': lambda: str(r.randrange(7)), 'n': lambda: str(r.randrange(3000) * 1000003 - 900000000),
                'd': lambda: f"date '2024-{r.randrange(1, 8):02}-{r.randrange(1, 28):02}'", 'ts': lambda: f"timestamp '2024-{r.randrange(1, 8):02}-{r.randrange(1, 28):02} 06:30:00'",
                'm': lambda: r.choice(['0', '12.5', '-7.25', '100']), 'x': lambda: r.choice(['0', '1.5', '-10', '60']),
                's': lambda: r.choice(["''", "'a1'", "'mm'", "'zzz'"]), 'p': lambda: r.choice(["'ios'", "'web'", "'Web'", "'none'"]), 'j': lambda: "'{}'"}[col]()

    def pred(self, a, depth=1):
        """A filter on the columns of `a`, which has those of the tables."""
        r = self.r
        if depth and self.chance(.25): return f"({self.pred(a, 0)} {self.c('and', 'or', 'or')} {self.pred(a, 0)})"
        col = r.choice(['id', 'k', 'k', 'g', 'n', 'd', 'ts', 'm', 'x', 's', 'p'])
        kinds = [f'{a}.{col} {self.c("<", ">=", "=", "<>", "<>", "<=", ">")} {self.const(col)}', f'{a}.{col} is {self.c("", "not ")}null',
                 f"{a}.{col} {self.c('', 'not ')}in ({', '.join(self.const(col) for _ in range(r.randrange(1, 5)))}{self.c('', '', ', null')})",
                 f"{a}.p {self.c('like', 'ilike', 'not like')} {self.c(chr(39) + 'w%' + chr(39), chr(39) + '%o%' + chr(39))}",
                 f"{a}.k % {self.c(3, 10)} = {self.c(0, 1)}", f"date_trunc('month', {a}.ts) = timestamp '2024-0{r.randrange(1, 7)}-01'",
                 f"json_extract_string({a}.j, '$.b.c') = '{self.c('x', 'zz')}'", f"({a}.j->>'$.a')::int < {self.c(5, 40)}",
                 f"{a}.{col} is {self.c('', 'not ')}distinct from {self.c(self.const(col), 'null')}"]
        return r.choice(kinds)

    def range(self, a):
        """A filter that leaves files or pages out."""
        d = self.r.randrange(1, 7)
        return self.c(f"{a}.ts >= timestamp '2024-0{d}-05' and {a}.ts < timestamp '2024-0{d}-{self.c(6, 20, 28):02}'", f"{a}.d between date '2024-0{d}-01' and date '2024-0{d}-20'",
                      f'{a}.id < {self.c(500, 9000, 50000)}', f'{a}.k < {self.c(5, 40, 700)}')

    def match(self, a, b, kind):
        """A condition that joins two relations. Loose ones only where few rows meet."""
        eq = self.c('=', '=', 'is not distinct from')
        key = self.c('k', 'k', 'n', 'n', 'id', 's')
        one = f'{a}.{key} {eq} {b}.{key}'
        if key == 'k' and self.chance(.2): one = self.c(f'{a}.k + 1 = {b}.k', f'{a}.k = {b}.id', f'{a}.k::varchar = {b}.k::varchar', f'{a}.id = {b}.k')
        k = self.r.randrange(8)
        if k == 0: return f"({one} or {a}.{self.c('n', 'id')} = {b}.{self.c('n', 'id')})"
        if k == 1: return f"{one} and {a}.g {self.c('=', 'is not distinct from')} {b}.g"
        if k == 2: return f"{one} and {a}.{(c := self.c('d', 'ts', 'm', 'x', 'id'))} {self.c('<', '>=', '<>')} {b}.{c}"
        if k == 3 and kind in ('join', 'left join'): return f'{one} and {self.pred(b, 0)}'
        if k == 4 and kind in ('join', 'left join', 'right join'): return f'({one} or ({a}.id = {b}.id and {a}.g is not distinct from {b}.g) or {a}.n = {b}.n)'
        return one

    def subquery(self, a, depth):
        """A condition on `a` that another table decides."""
        b, t = self.name(), self.table()
        near = self.c(f'{b}.k = {a}.k', f'{b}.n = {a}.n', f'{b}.k is not distinct from {a}.k', f'{b}.id = {a}.id', f'({b}.k = {a}.k or {b}.n = {a}.n)', f'{b}.n is not distinct from {a}.n and {b}.g = {a}.g')
        col = self.c('k', 'n', 'id', 's', 'd', 'g')
        w = f' where {self.pred(b)}' if self.chance(.7) else ''
        k = self.r.randrange(11)
        if k == 10:
            # Two that may be answered from one grouping, if they differ in their filters alone.
            b2, less, more = self.name(), self.pred(b, 0), self.pred(b, 0)
            other = self.c('', *(f' and {b}.{x} <> {a}.{x}' for x in ('m', 'id', 'g', 's')))
            wide, narrow = f'{near}{other}{self.c("", f" and {less}")}', f'{near}{other} and {more}'
            return f"({self.c('', 'not ')}exists (select 1 from {t} {b} where {wide}) {self.c('and', 'and', 'or')} {self.c('', 'not ', 'not ')}exists (select 1 from {t} {b2} where {narrow.replace(b + '.', b2 + '.')}))"
        if k < 3:
            more = f" and {self.c(self.pred(b), f'{b}.ts < {a}.ts', f'{b}.m <> {a}.m')}" if self.chance(.6) else ''
            return f"{self.c('', 'not ', 'not ')}exists (select 1 from {t} {b} where {near}{more})"
        if k < 5: return f"{a}.{col} {self.c('in', 'not in')} (select {b}.{col} from {t} {b}{w})"
        if k < 7: return f"{a}.{col} {self.c('=', '<>', '<', '>=', '>')} {self.c('any', 'all')} (select {b}.{col} from {t} {b}{w})"
        if k == 7: return f"{a}.{col} {self.c('=', '<', '>=')} (select {self.c('max', 'min')}({b}.{col}) from {t} {b}{w})"
        if k == 8: return f"{a}.{self.c('m', 'id')} {self.c('<', '>')} (select {self.c('avg', 'max', 'min')}({b}.m) from {t} {b} where {b}.{(c := self.c('k', 'n', 'g'))} {self.c('=', 'is not distinct from')} {a}.{c})"
        return f"(select count({self.c('*', f'distinct {b}.s')}) from {t} {b} where {near}) {self.c('=', '>', '<')} {self.c(0, 1, 3)}"

    def relation(self, depth, large=True):
        """Something with the columns of the tables, and what it is called."""
        a, t = self.name(), self.table(large)
        if depth == 0 or self.chance(.4): return f'{t} {a}', a
        b, k = self.name(), self.r.randrange(8)
        inner, i = self.relation(depth - 1, large)
        if k < 3: q = f'select {i}.* from {inner} where {self.c(self.pred(i), self.range(i), self.subquery(i, depth))}'
        elif k == 3:
            other, o = self.relation(0, large)
            q = f'select {i}.* from {inner} where {self.pred(i)} union all select {o}.* from {other} where {self.pred(o)}'
        elif k == 4: q = f"select * exclude (rk) from (select {i}.*, {self.c('row_number', 'rank')}() over (partition by {i}.{self.c('k', 'n', 'p', 's')} order by {i}.{self.c('ts', 'm')} desc nulls last, {i}.id) rk from {inner}) where rk <= {self.c(1, 1, 2)}"
        elif k == 5: q = f"select max({i}.id) id, {i}.k, max({i}.g) g, max({i}.n) n, min({i}.d) d, max({i}.ts) ts, sum({i}.m)::decimal(18, 2) m, max({i}.x) x, min({i}.s) s, max({i}.p) p, max({i}.j) j from {inner} where {self.pred(i)} group by {i}.k"
        elif k == 6 and self.chance(.4): q = f"select t.v.id id, t.v.k k, t.v.g g, t.v.n n, t.v.d d, t.v.ts ts, t.v.m m, t.v.x x, t.v.s s, t.v.p p, t.v.j j from (select {{'id': {i}.id, 'k': {i}.k, 'g': {i}.g, 'n': {i}.n, 'd': {i}.d, 'ts': {i}.ts, 'm': {i}.m, 'x': {i}.x, 's': upper({i}.s), 'p': {i}.p || '', 'j': {i}.j}} v from {inner} where {self.pred(i)}) t"
        elif k == 6: q = f'select distinct {i}.* from {inner} where {self.range(i)}'
        else: q = f"select {i}.* from {inner} order by {i}.{self.c('ts', 'm', 'x', 'n')} {self.c('', 'desc ')}nulls {self.c('first', 'last')}, {i}.id, {i}.k limit {self.c(1, 50, 3000)}"
        return f'({q}) {a}', a

    def aggregate(self, xs, keys):
        a, r = self.r.choice(xs), self.r
        col = self.c('k', 'n', 's', 'p', 'd', 'm', 'id', 'x')
        only = f' filter (where {self.pred(a, 0)})' if self.chance(.2) else ''
        g = r.randrange(6)
        # The small number moves quotients off the ties of round, where the last digit of a sum decides.
        return r.choice([f'count(*){only}', f'count({a}.{col}){only}', f'count(distinct {a}.{col}){only}', f'count(distinct {a}.{self.c("s", "n", "id")}){only}', f'count(distinct {a}.{self.c("s", "n", "id")})',
                         f"sum({a}.{self.c('m', 'k', 'n')}){only}", f'{self.c("min", "max")}({a}.{col}){only}', f'avg({a}.k){only}', f'sum(distinct {a}.k){only}',
                         f"sum(case when {a}.g = {g} then {a}.m {self.c('', 'else 0 ')}end)", f"count(case when {a}.p = 'web' then 1 end)", f"arg_max({a}.id, ({a}.ts, {a}.id)){only}",
                         f"max(json_extract_string({a}.j, '$.b.c'))", f"sum(({a}.j->>'a')::int)",
                         f"median({a}.{self.c('k', 'id', 'x')}){only}", f"quantile_disc({a}.{self.c('id', 'm', 'd')}, {self.c('0.1', '0.5', '0.9')}){only}", f"mode({a}.g % 1){only}", f"bool_or({a}.k > 5){only}",
                         f"md5(string_agg({a}.s, ',' order by {a}.id, {a}.k, {a}.s))", f"len(list(distinct {a}.p))", f"sum(len(list_filter([{a}.k, {a}.g, {a}.id], lambda e: e > 3)))",
                         f"max({{'k': {a}.k, 's': {a}.s, 'm': {a}.m}}.{self.c('k', 's', 'm')}){only}", f"count(distinct {a}.{self.c('k', 'n', 'm', 'x')}){only}", f"sum(distinct {a}.m){only}",
                         f"quantile_cont({a}.{self.c('k', 'id', 'x', 'm')}::double, [0.9, 0.05, 0.5]){only}[{self.c(1, 2, 3)}]", f"quantile_disc({a}.{self.c('k', 'n', 'd')}, [0.75, 0.25]){only}[{self.c(1, 2)}]",
                         f"round({self.c('stddev', 'var_pop', 'var_samp')}({a}.{self.c('k', 'g')}){only} + 0.0000123, 4)", f"round(corr({a}.k, {a}.id){only} + 0.0000123, 4)", f"round(covar_pop({a}.g, {a}.k){only} + 0.0000123, 4)",
                         f"sum({a}.g::tinyint){only}", f"sum(({a}.k % 100)::{self.c('utinyint', 'smallint', 'integer')}){only}", f"max({a}.k::integer){only}"])

    def select(self, depth):
        r, xs = self.r, []
        first, a = self.relation(depth)
        xs.append(a)
        q = first
        for _ in range(self.c(0, 1, 1, 1, 2, 2, 3)):
            kind = self.c('join', 'join', 'left join', 'left join', 'right join', 'full join', 'semi join', 'anti join')
            other, b = self.relation(depth - 1 if depth else 0, large=len(xs) == 1)
            q += f' {kind} {other} on {self.match(r.choice(xs), b, kind)}'
            if kind not in ('semi join', 'anti join'): xs.append(b)
        where = [self.pred(r.choice(xs)) for _ in range(self.c(0, 0, 1))]
        if self.chance(.2): where.append(self.range(r.choice(xs)))
        if self.chance(.35): where.append(self.subquery(r.choice(xs), depth))
        if self.chance(.12): where.append(f'({self.subquery(r.choice(xs), depth)} or {self.pred(r.choice(xs), 0)})')
        return q + (' where ' + ' and '.join(where) if where else ''), xs

    def grouped(self, depth):
        """A grouping, its keys and its values by name."""
        body, xs = self.select(depth)
        r = self.r
        keys = [f'{r.choice(xs)}.{c}' for c in r.sample(['k', 'g', 'p', 'n', 's', 'd', 'id'], self.c(0, 1, 1, 2))]
        if keys and self.chance(.15): keys[0] = self.c(f"date_trunc('month', {xs[0]}.ts)", f'{xs[0]}.k % 7', f'lower({xs[0]}.p)')
        vals = [self.aggregate(xs, keys) for _ in range(self.c(1, 2, 3))]
        if self.chance(.12):
            # Sums that one sum and a count give.
            x = f"{r.choice(xs)}.{self.c('k', 'n', 'm', 'g::tinyint', 'id::integer')}"
            only = f' filter (where {self.pred(r.choice(xs), 0)})' if self.chance(.2) else ''
            vals += [f"{self.c('sum', 'sum', 'sum', 'avg')}({self.c(f'{x} + {i}', f'{x} - {i}', f'{i} - {x}', f'{x} * {i}', x)}){only}" for i in range(1, self.c(3, 5))]
        if keys and self.chance(.1): vals.append(f'sum(count(*)) over (partition by {keys[0]})')
        sets = self.c('rollup', 'cube') if keys and self.chance(.12) else ''
        if sets and self.chance(.5): vals.append(f"grouping({', '.join(r.sample(keys, r.randrange(1, len(keys) + 1)))})")
        cols = [f'{k} c{i}' for i, k in enumerate(keys)] + [f'{v} v{i}' for i, v in enumerate(vals)]
        q = f"select {', '.join(cols)} from {body}"
        if keys: q += ' group by ' + (f"{sets}({', '.join(keys)})" if sets else ', '.join(keys))
        if keys and self.chance(.15): q += f' having count(*) {self.c(">", "<=")} {self.c(1, 5)}'
        return q, len(keys), len(vals)

    def query(self):
        r, k = self.r, self.r.randrange(14)
        depth = self.c(0, 1, 1, 2)
        if k < 5:
            q, n, m = self.grouped(depth)
            if self.chance(.4):
                # The values may decide before the keys. All columns are in the order, so that a limit cuts it in one place.
                by = r.sample(range(n + m), n + m) if self.chance(.6) else range(n + m)
                q += f" order by {', '.join(str(i + 1) + self.c('', ' desc') + ' nulls ' + self.c('first', 'last') for i in by)} limit {self.c(1, 10, 500)}"
            return q
        if k == 5:
            # Any groups will do, but they have to be right.
            q, n, m = self.grouped(depth)
            if n == 0: return q
            same = ' and '.join(f'l.{c} is not distinct from w.{c}' for c in [f'c{i}' for i in range(n)] + [f'v{i}' for i in range(m)])
            return f'select count(*) from (select * from ({q}) q limit {self.c(1, 7, 100)}) l join (select distinct * from ({q}) q) w on {same}'
        if k == 6:
            q, n, m = self.grouped(depth)
            if n == 0: return q
            on = self.c('a.c0 = b.c0', 'a.c0 is not distinct from b.c0', 'a.v0 = b.v0 and a.c0 is not distinct from b.c0')
            return f"with w as {self.c('', 'materialized ')}({q}) select count(*), count(a.c0), count(b.v0), min(a.v0), max(b.v0) from w a {self.c('join', 'left join', 'full join')} w b on {on}"
        if k == 7:
            q, n, _ = self.grouped(depth)
            return f'select count(*), count(c0), max(v0)::varchar from ({q}) q' if n else q
        if k == 8:
            c, d = self.c('k', 'n', 's', 'g', 'd'), self.c('g', 'p', 'k')
            (p, a), (q, b) = self.select(depth), self.select(0)
            return f"select {a[0]}.{c}, {a[-1]}.{d} from {p} {self.c('union', 'union all', 'union all', 'intersect', 'except', 'intersect all', 'except all')} select {b[0]}.{c}, {b[-1]}.{d} from {q}"
        body, xs = self.select(depth)
        cols = [f'{r.choice(xs)}.{c}' for c in r.sample(COLUMNS, self.c(1, 2, 3, 4))]
        if self.chance(.2): cols.append(f"{self.c('sum', 'max', 'count')}({xs[0]}.k) over (partition by {xs[-1]}.{self.c('g', 'n', 'p')})")
        if self.chance(.1): cols.append(f"{self.c('sum', 'min', 'max', 'count')}({xs[0]}.m) over (partition by {xs[0]}.{self.c('g', 'p')} order by {xs[0]}.d range between interval {self.c(1, 20)} days preceding and {self.c('current row', 'interval 3 days following')})")
        if k > 11:
            # All rows or a large part of them. The columns that don't order them may come in any order among equal keys, unless a limit cuts there.
            cut = self.chance(.5)
            self.ordered = len(cols) if cut else r.randrange(1, len(cols) + 1)
            q = f"select {', '.join(cols)} from {body} order by {', '.join(str(i + 1) + self.c('', ' desc') + ' nulls ' + self.c('first', 'last') for i in range(self.ordered))}"
            return q + (f" limit {self.c(5000, 40000, 100000)}{self.c('', f' offset {self.c(1, 3000, 50000)}')}" if cut else '')
        if k == 9:
            ids = ', '.join(cols)
            return f"select {ids} from {body} order by {', '.join(str(i + 1) + self.c('', ' desc') + ' nulls ' + self.c('first', 'last') for i in range(len(cols)))} limit {self.c(1, 20, 1000)}"
        if k == 10: return f"select distinct {', '.join(cols)} from {body}"
        return f"select count(*), {', '.join(f'min(c{i}), max(c{i}), count(distinct c{i})' for i in range(len(cols)))} from (select {', '.join(f'{c} c{i}' for i, c in enumerate(cols))} from {body}) q"


def norm(v):
    if v is None: return 'NULL'
    if isinstance(v, bool): return str(v).lower()
    try: return '%.9g' % (float(v) + 0.0)
    except (ValueError, TypeError): return str(v)


def config(r):
    out = {'bin': r.choice(BINS), 'args': ['--workers', str(r.choice([1, 2, 3, 4, 7, 16]))], 'far': bool(S3) and r.random() < float(os.environ.get('FAR', .5))}
    if r.random() < .5: out['args'] += ['--memory', str(r.choice([1, 1, 4, 16, 64])), '--temp', f'{OUT}/temp']
    if r.random() < .1: out['args'] += ['--payload', r.choice(['early', 'late'])]
    if r.random() < .15: out['args'] += ['--cache-memory', '0']
    if out['far']: return out
    if r.random() < .12: out['copy'] = r.choice(['', ', row_group_size 5000', ', compression zstd'])
    elif r.random() < .12: out['table'] = [r.choice(['', '', ' partitioned by (bucket(4, c0))']), r.choice(['', ' write ordered by {}', ' write ordered by {} desc nulls last'])]
    return out


def ours(q, how, i, width):
    env = {k: v for k, v in os.environ.items() if k.upper() not in ('HTTPS_PROXY', 'HTTP_PROXY', 'ALL_PROXY')}
    env |= {'AWS_ENDPOINT_URL': f'http://127.0.0.1:{PORT}', 'AWS_ACCESS_KEY_ID': 'x', 'AWS_SECRET_ACCESS_KEY': 'y', 'AWS_REGION': 'us-east-1'}
    place = 's3://mixed' if how['far'] else f'{OUT}/lake'
    file = f'{OUT}/copied-{os.getpid()}-{i}.parquet'
    if 'copy' in how: q = f"copy ({q}) to '{file}' (format parquet{how['copy']})"
    if 'table' in how:
        made, (parts, order) = f'made_{os.getpid()}_{i}', how['table']
        q = f"from ({q}) q({', '.join(f'c{x}' for x in range(width))})"
        q = (f'create table {made}{parts} as select * {q}; ' + (f'alter table {made}{order.format(f"c{width - 1}")}; ' if order else '') + f'delete from {made} where true; '
             f'insert into {made} select * {q}; select * from {made}')
    try: p = subprocess.run([how['bin'], '--no-init', '--folder', place, *how['args'], q], env=env, capture_output=True, text=True, timeout=LIMIT)
    except subprocess.TimeoutExpired: return 'HUNG', None
    if p.returncode: return 'ERROR ' + p.stderr.strip()[-300:], None
    if 'copy' in how:
        try: return '', duck.cursor().execute(f"select * from read_parquet('{file}')").fetchall()
        except duckdb.Error as e: return f'ERROR in the copy: {e}', None
        finally:
            if os.path.exists(file): os.remove(file)
    rows = [x or [''] for x in csv.reader(io.StringIO(p.stdout))]
    if 'table' in how:
        # The other statements answer too, before it.
        shutil.rmtree(f'{OUT}/lake/{made}', ignore_errors=True)
        rows = rows[max(n for n, x in enumerate(rows) if x == [f'c{y}' for y in range(width)]):]
    return '', rows[1:]


def one(i):
    r = random.Random(SEED * 1_000_003 + i)
    gen = Gen(r)
    q, how = gen.query(), config(r)
    cur = duck.cursor()
    stop = threading.Timer(10, cur.interrupt)
    stop.start()
    try: want = cur.execute(q).fetchmany(200_001)
    except duckdb.Error as e: return i, q, how, 'slow in DuckDB' if 'INTERRUPT' in str(e) else 'refused by DuckDB', str(e)[:200]
    finally: stop.cancel()
    if len(want) > 200_000: return i, q, how, 'too large', ''
    # Doubles and booleans can't be partitioned by bucket.
    if 'table' in how and str(cur.description[0][1]) in ('DOUBLE', 'BOOLEAN'): how['table'][0] = ''
    error, got = ours(q, how, i, len(cur.description))
    if error == 'HUNG': return i, q, how, 'HUNG', ''
    if 'out of memory' in error and '--memory' in how['args']: return i, q, how, 'out of memory', ''
    if 'more than 512 MB into one list' in error: return i, q, how, 'list too large', ''
    if error: return i, q, how, 'ERROR', error
    a, b = (collections.Counter(tuple(norm(v) for v in x) for x in rows) for rows in (want, got))
    if a == b and gen.ordered and 'copy' not in how and 'table' not in how:
        at = next((n for n, (x, y) in enumerate(zip(want, got)) if [norm(v) for v in x[:gen.ordered]] != [norm(v) for v in y[:gen.ordered]]), None)
        if at is not None: return i, q, how, 'DIFFERS', f'in order, at row {at}: {want[at]} and {got[at]}'
    if a == b: return i, q, how, 'same' if any(v is not None and v != 0 for x in want[:50] for v in x) else 'same, empty', ''
    return i, q, how, 'DIFFERS', f'only DuckDB {list((a - b).items())[:3]} only ours {list((b - a).items())[:3]} rows {len(want)} and {len(got)}'


duck = duckdb.connect()
duck.execute("set threads = 2; set memory_limit = '3GB'; set temp_directory = '%s/duck'" % OUT)
for t in 'fguvz': duck.execute(f"create table {t} as from '{OUT}/{t}.parquet'")
os.makedirs(f'{OUT}/temp', exist_ok=True)
store = None
if S3:
    store = subprocess.Popen([S3, '--port', str(PORT), '--latency-us', '3000', '--jitter-us', '15000', '--tail-permille', '30', '--tail-us', '150000',
                              '--stall-permille', '60', '--stall-us', '300000', '--conn-mbps', '60', '--fail-every', '41', f'{OUT}/buckets'], stdout=subprocess.DEVNULL)
count = collections.Counter()
try:
    with concurrent.futures.ThreadPoolExecutor(int(os.environ.get('JOBS', 3))) as pool:
        for i, q, how, state, more in pool.map(one, [int(os.environ['ONLY'])] if 'ONLY' in os.environ else range(N)):
            count[state] += 1
            if state in ('HUNG', 'ERROR', 'DIFFERS') or 'SHOW' in os.environ:
                print(f"#{i} {state} {os.path.basename(how['bin'])} {' '.join(how['args'])}{' far' if how['far'] else ''}{' copy' + how['copy'] if 'copy' in how else ''}{' table' + ''.join(how['table']) if 'table' in how else ''}\n{q}\n{more}\n", flush=True)
            elif state == 'refused by DuckDB' and count[state] < 4: print(f'#{i} {state}: {more}\n', flush=True)
finally:
    if store: store.kill()
print(SEED, dict(count))
sys.exit(any(count[s] for s in ('HUNG', 'ERROR', 'DIFFERS')))
