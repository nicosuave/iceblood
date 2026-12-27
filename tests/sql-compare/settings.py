"""settings.py BIN SEED ROUNDS [BIN2]: a query gives the same rows whatever the settings are. BIN2 is a second build, such as one of tiny.sh.

Each round makes a table by random statements (inserts, updates, deletes, triggers, indexes, compaction), once on the disk and, if S3SIM names a built s3sim, once in a store,
each time under other settings. Then sessions with 1 to 8 workers, much or very little --memory, no cache or one on the disk, small fetch buffers, optimizations left out, and either build
ask the same random queries, each of them twice and in another order. All have to give what a session with one worker and plenty of memory gives.
Nothing else is compared with, so that the queries can be about what only iceblood has: MATCH_RECOGNIZE and row patterns in windows, text and vector search,
triggers, older snapshots and changes, NEAREST joins, VARIANT. Too little memory may be an error that says so. With LIMIT=60 no round begins after a minute. ONLY=17 asks one query of a round, KEEP=1 leaves the files."""
import collections, concurrent.futures, decimal, json, math, os, random, re, shutil, socket, subprocess, sys, tempfile, threading, time

BIN, SEED, ROUNDS = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
BINS = [BIN] + [os.path.abspath(x) for x in sys.argv[4:5]]
os.environ['ICEBLOOD_BINARY'] = BIN
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '../../python/src'))
import iceblood

S3SIM, ONLY = os.environ.get('S3SIM'), os.environ.get('ONLY')
LONGEST = 60
QUERIES, SESSIONS = int(os.environ.get('QUERIES', 40)), int(os.environ.get('SESSIONS', 7))
NAMES = re.findall(r'^\| `([a-z-]+)` \|', open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '../../docs/performance.md')).read().split('### Optimizations for `--without`')[1], re.M)
NAMES = [x for x in NAMES if x not in os.environ.get('SKIP', '').split(',')]
WORDS = ['disk', 'failure', 'node', 'network', 'ssd', 'new', 'the', 'quick', 'brown', 'garbage', 'collector', 'install', 'érable', 'slow', 'a', 'of', 'failing', 'disks', 'nvme', 'zeta']
WORK = tempfile.mkdtemp(prefix='settings-'); os.makedirs(f'{WORK}/s3/lake')
seen, wrong, BEGAN = collections.Counter(), 0, time.time()
lock = threading.Lock()


def bad(what, *more):
    global wrong
    with lock: wrong += 1; print('BAD', what, *(f'\n    {str(x)[:1500]}' for x in more), flush=True)


store = None
if S3SIM:
    with socket.socket() as s: s.bind(('127.0.0.1', 0)); PORT = s.getsockname()[1]
    store = subprocess.Popen([S3SIM, '--port', str(PORT), '--latency-us', '300', f'{WORK}/s3'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    os.environ.update(AWS_ENDPOINT_URL=f'http://127.0.0.1:{PORT}', AWS_ACCESS_KEY_ID='x', AWS_SECRET_ACCESS_KEY='y', AWS_REGION='us-east-1')
    time.sleep(.5)


class Session:
    def __init__(s, r, folder, i, how=None):
        s.folder, s.binary, o = folder, BIN, ['--no-init', '--folder', folder, '--temp', f'{WORK}/temp']
        if how is None:
            s.binary = r.choice(BINS); how = ['--workers', r.choice([1, 2, 3, 4, 8])]
            m = r.choice([None, None, 400, 60, 25, 12, 6]); how += ['--memory', m] if m else []
            if r.random() < .4: how += ['--cache-memory', r.choice([0, 1, 20])]
            if r.random() < .3: how += ['--payload', r.choice(['early', 'late'])]
            if r.random() < .2: how += ['--no-page-index']
            if r.random() < .2: how += ['--fetch-memory', r.choice([1, 100_000])]
            if r.random() < .25: how += ['--disk-cache', f'{WORK}/cache{r.randrange(2)}']
            k = r.random()
            if k < .15: how += ['--without', ','.join(NAMES)]
            elif k < .6: how += ['--without', ','.join(r.sample(NAMES, r.choice([1, 3, 10, 30])))]
        s.how = [str(x) for x in how]; s.options = o + s.how; s.open()
    def open(s):
        was = os.environ['ICEBLOOD_BINARY']
        with lock:
            os.environ['ICEBLOOD_BINARY'] = s.binary
            try: s.db = iceblood.connection.Connection(s.options)
            finally: os.environ['ICEBLOOD_BINARY'] = was
    def __str__(s): return f'{os.path.basename(s.binary)} --folder {os.path.basename(s.folder)} {" ".join(s.how)}'


# ---- Tables

def text(r): return ' '.join(r.choices(WORDS, [1 / (i + 1) for i in range(len(WORDS))], k=r.randint(1, 3)))


def rows(r, at, n):
    """SELECT for `n` rows of `t` from id `at`. Prices move up and down in runs, so that patterns match."""
    a, m = r.randrange(1, 1000, 2), r.choice([3, 17, 100])
    h = lambda k, of: f'(hash(range * {a} + {k}) % {of})::BIGINT'
    # Words by a skewed number, so that some are in most texts and some in few.
    words = '[' + ', '.join(f"'{w}'" for w in WORDS) + ']'
    body = " || ' ' || ".join(f"{words}[1 + ({h(k, 20)} * {h(k + 50, 20)}) // 20]" for k in range(20, 20 + r.choice([3, 8])))
    flat = r.choice([1, 5, 200])
    return f"""SELECT range AS id, CASE WHEN {h(1, 10)} < 3 THEN 1 ELSE {h(2, m)} END AS g, TIMESTAMP '2026-01-01' + to_seconds(range // {r.choice([1, 4])} * 60) AS ts,
      (100 + ({h(3, 7)} + (range // {flat}) % 23) * CASE WHEN (range // {r.choice([7, 50])}) % 2 = 0 THEN 1 ELSE -1 END)::DECIMAL(9, 2) AS price,
      CASE WHEN {h(4, 30)} = 0 THEN NULL ELSE {body} END AS body, [{', '.join(f'({h(60 + k, 2001)} - 1000) / 64' for k in range(4))}]::FLOAT[] AS v,
      {{'k': {h(5, 40)}, 's': 's' || {h(6, 300)}, 'l': [{h(7, 3)}, {h(8, 3)}]}}::VARIANT AS j, CASE WHEN {h(9, 5)} = 0 THEN NULL ELSE 'c' || {h(10, r.choice([5, 1000, 100000]))} END AS c, {h(11, 1000)} / 8.0 AS x
      FROM range({at}, {at + n})"""


def statements(r, n):
    """What makes the tables: `t`, `u` by key, and `audit`, which triggers write."""
    parted = r.choice(['', '', ' PARTITIONED BY (bucket(3, g))', ' PARTITIONED BY (month(ts))'])
    v = r.choice([2, 3, 3]); props = f"WITH ('format-version' = '3', 'write.parquet.row-group-limit' = '{r.choice([2048, 10000, 1000000])}')"
    out = [f'CREATE TABLE t (id BIGINT, g BIGINT, ts TIMESTAMP, price DECIMAL(9, 2), body VARCHAR, v FLOAT[], j VARIANT, c VARCHAR, x DOUBLE){parted} {props}',
           'CREATE TABLE audit (id BIGINT, what VARCHAR, was DECIMAL(9, 2), now DECIMAL(9, 2))',
           f"CREATE TABLE u AS SELECT range AS g, 'name ' || range % 7 AS name, (range * 37 % 101)::DECIMAL(9, 2) AS w FROM range({r.choice([5, 60])})"]
    at = 0
    def put(n):
        nonlocal at
        at += n; return f'INSERT INTO t {rows(r, at - n, n)}'
    out.append(put(n // 2))
    if r.random() < .7: out.append('CREATE INDEX ON t USING text (body)')
    if r.random() < .5: out.append('CREATE INDEX ON t USING ivf (v)')
    if r.random() < .8: out.append("CREATE TRIGGER t1 AFTER UPDATE ON t REFERENCING OLD TABLE AS o NEW TABLE AS n FOR EACH STATEMENT INSERT INTO audit SELECT n.id, 'update', o.price, n.price FROM o JOIN n ON o.id = n.id")
    if r.random() < .8: out.append("CREATE TRIGGER t2 AFTER DELETE ON t FOR EACH ROW INSERT INTO audit VALUES (OLD.id, 'delete', OLD.price, NULL)")
    if r.random() < .5: out.append("CREATE TRIGGER t3 AFTER INSERT ON t REFERENCING NEW TABLE AS n FOR EACH STATEMENT INSERT INTO audit SELECT g, 'insert', min(price), sum(price) FROM n GROUP BY g")
    for _ in range(r.randint(2, 7)):
        k = r.randrange(9); m = r.choice([3, 50, 997]); w = r.choice([f'id % {m} = {r.randrange(3)}', f'g = {r.randrange(4)} AND id % 3 = 0', f"hasToken(body, '{r.choice(WORDS)}') AND id % {m} < 2", f'id BETWEEN {r.randrange(n)} AND {r.randrange(n)}', f"j.k::BIGINT = {r.randrange(40)}"])
        if k < 3: out.append(put(r.choice([10, 3000, n // 5])))
        elif k < 5: out.append(f"UPDATE t SET price = price + {r.randrange(1, 9)}, body = {r.choice(['body', repr(text(r)), 'c'])} WHERE {w}")
        elif k == 5: out.append(f'DELETE FROM t WHERE {w}')
        elif k == 6: out.append(f'UPDATE t SET price = u.w FROM u WHERE t.g = u.g AND {w.replace("id", "t.id").replace("g =", "t.g =").replace("body", "t.body").replace("j.k", "t.j.k")}')
        elif k == 7: out.append("CALL system.rewrite_data_files('t')" if r.random() < .6 else "CALL system.rewrite_data_files(table => 't', strategy => 'sort', sort_order => 'g, id')")
        elif any(x.startswith('CREATE INDEX') for x in out): out.append('REINDEX t')
    return out


# ---- Queries

class Ask:
    """Random queries. Each source gives the columns `id`, `g`, `n` (a whole number) and `s` (a text)."""
    def __init__(s, r, n, snapshots): s.r, s.n, s.snapshots, s.near = r, n, snapshots, False

    def where(s):
        r = s.r; a, b = sorted(r.randrange(s.n) for _ in range(2)); w = r.choice(WORDS)
        one = lambda: r.choice([f'id BETWEEN {a} AND {b}', f'g = {r.randrange(5)}', f"hasToken(body, '{w}')", f"hasAllTokens(body, '{text(r)}')", f"hasAnyTokens(body, '{text(r)}')", f"hasPhrase(body, '{r.choice(WORDS[:6])} {r.choice(WORDS[:6])}')",
            f"hasTokenPrefix(body, '{w[:3]}')", f"hasTokenFuzzy(body, '{w[:2] + w[3:] or 'a'}')", f"body LIKE '%{w}{r.choice(['', ' ', ' d', '%s'])}%'", f"body ILIKE '{w.upper()}%'", f"NOT hasToken(body, '{w}')", f"hasAllTokens(body, '{w}', 'english')", 'body IS NULL', f"regexp_matches(body, '{w}|{r.choice(WORDS)} n')",
            f'j.k::BIGINT < {r.randrange(40)}', f"j.s::VARCHAR = 's{r.randrange(300)}'", f'price > {r.randrange(75, 125)}', f"c < 'c{r.randrange(9)}'", f"c = 'c{r.randrange(6)}'", f'array_distance(v, [1, 2, 3, 4]::FLOAT[]) < {r.choice([4, 10, 20])}', f'x < {r.randrange(125)}', f'g IN (SELECT g FROM u WHERE w > {r.randrange(100)})', f'ts >= TIMESTAMP \'2026-01-01\' + INTERVAL {r.randrange(1, 900)} HOUR'])
        k = r.randrange(5)
        return 'true' if k == 0 else one() if k < 3 else f'{one()} AND {one()}' if k == 3 else f'({one()} OR {one()})'

    def base(s):
        """`t` now or at an earlier time, as something for FROM with all its columns."""
        return 't' if s.r.random() < .8 or not s.snapshots else f't VERSION AS OF {{s{s.r.randrange(s.snapshots)}}}'

    def some(s):
        w = s.where(); return s.base() if w == 'true' and s.r.random() < .5 else f'(SELECT * FROM {s.base()} WHERE {w})'

    def pattern(s, window=False):
        """PATTERN and DEFINE, and the names of the variables."""
        r = s.r; q = lambda: r.choice(['', '+', '*', '?', '{2,}', '{1,3}', '+?', '*?'])
        d = {'a': r.choice(['price > PREV(price)', 'price >= PREV(price)', 'price > 100', 'price > 90', 'a.price - FIRST(a.price) < 8', "body LIKE '%disk%'"]),
             'b': r.choice(['price < PREV(price)', 'price <= PREV(price)', 'price < 100', 'price < NEXT(price)', 'price < FIRST(a.price)', 'count(b.*) < 4' if not window else 'price < 95']),
             'd': r.choice(['g = 1', 'x > 60', 'price = PREV(price)', "c IS NULL", 'id % 3 = 0'])}
        p = r.choice([f'z a{q()} b{q()}', f'a+ b{q()}', f'(a | b){r.choice(["+", "{2,5}", "+?"])} d', f'a b{q()} d{q()} a', f'(a b)+', f'z (a+ | b+) d?', 'z a{2,} (b+ a+)*', *([] if window else ['PERMUTE(a, b, d)', '^ z* a b', 'a+ {- b+ -} d', '(a | b)+ $'])])
        used = [x for x in 'abd' if re.search(rf'\b{x}\b', p)]
        for x in used:
            if 'a.price' in d[x] and 'a' not in used: d[x] = 'price < 100'
        return p, 'DEFINE ' + ', '.join(f'{x} AS {d[x]}' for x in used), used

    def match(s):
        r = s.r; p, define, used = s.pattern(); part = r.choice(['PARTITION BY g ', 'PARTITION BY g ', 'PARTITION BY c ', '']); last = used[-1]
        skip = r.choice(['', ' AFTER MATCH SKIP TO NEXT ROW', ' AFTER MATCH SKIP PAST LAST ROW'])
        if part == 'PARTITION BY g ' or part == '': top = 'g' if part else 'NULL::BIGINT'
        else: top = 'NULL::BIGINT'
        # A match from every row up to the last one takes time, and rows, by the square of their number.
        if '$' in p or not part: skip = skip.replace('TO NEXT', 'PAST LAST')
        src = s.some()
        if r.random() < .6: return f"(SELECT i AS id, {top} AS g, n, s FROM {src} MATCH_RECOGNIZE ({part}ORDER BY {r.choice(['ts, id', 'id', 'id DESC'])} MEASURES first(id) AS i, count(*) + sum({last}.id) AS n, {r.choice(['CLASSIFIER()', f'max({last}.price)::VARCHAR', 'last(c)', 'MATCH_NUMBER()::VARCHAR'])} AS s ONE ROW PER MATCH{skip} PATTERN ({p}) {define}))"
        rows = r.choice(['ALL ROWS PER MATCH', 'ALL ROWS PER MATCH OMIT EMPTY MATCHES', 'ALL ROWS PER MATCH WITH UNMATCHED ROWS'])
        if 'UNMATCHED' in rows: skip = r.choice(['', ' AFTER MATCH SKIP PAST LAST ROW'])
        if '{-' in p: p = p.replace('{- ', '').replace(' -}', '')
        return f"(SELECT id, g, n, s FROM {src} MATCH_RECOGNIZE ({part}ORDER BY ts, id MEASURES {r.choice(['RUNNING', 'FINAL'])} count(*) AS n, CLASSIFIER() AS s {rows}{skip} PATTERN ({p}) {define}))"

    def windowed(s):
        r = s.r; p, define, used = s.pattern(True); end = r.choice(['UNBOUNDED FOLLOWING', '5 FOLLOWING', '100 FOLLOWING'])
        what, as_text, part = r.choice(['count(*)', 'sum(id)', 'max(id)']), r.choice(['m', 'NULL::BIGINT']), r.choice(['PARTITION BY g ', 'PARTITION BY c ', ''])
        skip = r.choice(['PAST LAST ROW', 'TO NEXT ROW'])
        # As in match().
        if not part and end[0] == 'U': skip = 'PAST LAST ROW'
        return f"(SELECT id, g, {what} OVER w AS n, {as_text}::VARCHAR AS s FROM (SELECT *, 0 AS m FROM {s.some()}) q WINDOW w AS ({part}ORDER BY ts, id ROWS BETWEEN CURRENT ROW AND {end} AFTER MATCH SKIP {skip} PATTERN ({p}) {define}))"

    def ranked(s):
        r = s.r; k = r.choice([1, 10, 100, 3000]); q = text(r); f = r.choice(['', f' WHERE {s.where()}']); b = s.base()
        of = f"bm25(body, '{q}'{r.choice(['', '', chr(44) + chr(32) + chr(39) + 'english' + chr(39)])})" if r.random() < .8 else f"bm25f([body, c], '{q}', [{r.choice([1, 2])}, 1])"
        return f"(SELECT id, g, round(score * 10000)::BIGINT AS n, left(body, 12) AS s FROM (SELECT *, {of} AS score FROM {b}{f} ORDER BY score DESC NULLS LAST, id LIMIT {k}))"

    def vector(s, k=None, about=False):
        r = s.r; k = k or r.choice([1, 10, 100, 2000]); p = '[' + ', '.join(str(r.randrange(-1000, 1000) / 64) for _ in range(4)) + ']'
        if about: s.near = True; return f"(SELECT id, g, (dist * 1000)::BIGINT AS n, c AS s FROM (SELECT *, approx_array_distance(v, {p}) AS dist FROM {s.base()} ORDER BY dist LIMIT {min(k, 100)}))"
        f = r.choice(['array_distance', 'array_cosine_distance', 'array_negative_inner_product'])
        return f"(SELECT id, g, (dist * 1000)::BIGINT AS n, c AS s FROM (SELECT *, {f}(v, {p}::FLOAT[]) AS dist FROM {s.base()}{r.choice(['', f' WHERE {s.where()}'])} ORDER BY dist, id LIMIT {k}))"

    def fused(s):
        r = s.r; p = '[' + ', '.join(str(r.randrange(-1000, 1000) / 64) for _ in range(4)) + ']'
        return f"""(SELECT id, NULL::BIGINT AS g, round(score * 100000)::BIGINT AS n, round(first_score, 3)::VARCHAR AS s FROM fuse((SELECT id, bm25(body, '{text(r)}') AS b FROM t ORDER BY b DESC, id LIMIT 50),
          (SELECT id, array_distance(v, {p}::FLOAT[]) AS d FROM t ORDER BY d, id LIMIT 50){r.choice(['', ", method := 'rrf'", ', weight := 0.2'])}))"""

    def changed(s):
        r = s.r
        if s.snapshots < 2: return s.source()
        a, b = sorted(r.sample(range(s.snapshots), 2)); net = r.choice(['true', 'true', 'false'])
        return f"(SELECT id, g, {'_change_ordinal' if net == 'false' else 'price::BIGINT'} AS n, _change_type || coalesce(c, '') AS s FROM table_changes('t', start_snapshot_id => {{s{a}}}, end_snapshot_id => {{s{b}}}, net_changes => {net}))"

    def source(s, deep=0):
        r = s.r; k = r.randrange(16)
        if k < 3: return f"(SELECT id, g, {r.choice(['price::BIGINT', 'j.k::BIGINT', 'length(body)', 'x::BIGINT', 'id % 7'])} AS n, {r.choice(['c', 'body', 'j.s::VARCHAR', 'left(body, 3)', 'ts::DATE::VARCHAR'])} AS s FROM {s.some()})"
        if k < 7: return s.match()
        if k == 7: return s.windowed()
        if k < 10: return s.ranked()
        if k == 10: return s.vector(about=r.random() < .3)
        if k == 11: return s.fused()
        if k == 12: return s.changed()
        if k == 13: return "(SELECT id, NULL::BIGINT AS g, coalesce(now, was)::BIGINT AS n, what AS s FROM audit)"
        if k == 14: return f"(SELECT l.id, r.g, r.g AS n, r.name AS s FROM (SELECT * FROM {s.some()} WHERE id % 40 = 0) l {r.choice(['', 'LEFT '])}JOIN u r NEAREST {r.choice([1, 3])} BY DISTANCE abs(l.price - r.w) * 1000 + r.g)"
        return f"(SELECT a.id, a.g, b.id AS n, b.c AS s FROM {s.some()} a ASOF {r.choice(['', 'LEFT '])}JOIN (SELECT * FROM {s.some()} WHERE id % {r.choice([2, 30])} = 0) b ON a.g = b.g AND a.id {r.choice(['>=', '>', '<'])} b.id)"

    def query(s):
        """The query, and whether its rows have an order."""
        r = s.r; s.near = False; a = s.source(); every = 'id, g, n, s'; k = r.randrange(14); j = r.choice(['', 'LEFT ', 'FULL ', 'SEMI ', 'ANTI '])
        order = ', '.join(f'{x} {r.choice(["ASC", "DESC"])} NULLS {r.choice(["FIRST", "LAST"])}' for x in r.sample(['id', 'g', 'n', 's'], 4)); lim = f'LIMIT {r.choice([1, 10, 500, 5000])} OFFSET {r.choice([0, 0, 3, 700])}'
        q, o = [lambda: (f'SELECT {every} FROM {a}', 0), lambda: (f'SELECT {every} FROM {a} ORDER BY {order}', 1), lambda: (f'SELECT {every} FROM {a} ORDER BY {order} {lim}', 1),
            lambda: (f'SELECT g, count(*), sum(n), min(s), max(id), count(DISTINCT s), median(n) FROM {a} GROUP BY g', 0), lambda: (f'SELECT s, count(*), sum(id), max(n), list(id ORDER BY {order})[:3] FROM {a} GROUP BY s ORDER BY count(*) DESC, s {lim}', 1),
            lambda: (f'SELECT count(*), sum(id), count(DISTINCT id), count(DISTINCT s), min(n), max(s), avg(g) FROM {a}', 0),
            lambda: (f'SELECT {every}, row_number() OVER (PARTITION BY g ORDER BY {order}) AS k, sum(n) OVER (PARTITION BY s) AS w FROM {a} QUALIFY k <= {r.choice([1, 5, 1000])}', 0),
            lambda: (f'SELECT p.*{", q.*" if j in ("", "LEFT ", "FULL ") else ""} FROM {a} p {j}JOIN {s.source()} q ON p.id = q.id', 0),
            lambda: (f'SELECT count(*), sum(p.id), sum(q.n), max(q.s) FROM {a} p {r.choice(["", "LEFT ", "FULL "])}JOIN u q2 USING (g) LEFT JOIN {s.source()} q ON p.id = q.id AND p.n <> q.n', 0),
            lambda: (f'SELECT {every} FROM {a} {r.choice(["UNION ALL", "UNION", "EXCEPT", "INTERSECT", "EXCEPT ALL"])} SELECT {every} FROM {s.source()}', 0),
            lambda: (f'WITH q AS MATERIALIZED (SELECT * FROM {a}) SELECT {every} FROM q WHERE n >= (SELECT avg(n) FROM q) OR id IN (SELECT max(id) FROM q GROUP BY g)', 0),
            lambda: (f'SELECT g, s, count(*), sum(n) FROM {a} GROUP BY ROLLUP (g, s)', 0),
            lambda: (f'SELECT DISTINCT ON (g) {every} FROM {a} ORDER BY g, {order}', 0),
            lambda: (f'SELECT t.id, t.price, t.body, q.n, q.s FROM {a} q JOIN t ON t.id = q.id ORDER BY q.n DESC NULLS LAST, t.id, q.s, q.g {lim}', 1)][k]()
        return q, bool(o), s.near


# ---- Comparison

def plain(x):
    if isinstance(x, float): return 'nan' if math.isnan(x) else float(f'{x:.9g}') + 0.0
    if isinstance(x, (list, tuple)): return tuple(plain(y) for y in x)
    if isinstance(x, dict): return tuple((k, plain(v)) for k, v in x.items())
    return x


def ask(s, q, ordered, ids):
    """The rows, or an error as text. A session that ended is opened again."""
    late, began = [], time.time()
    def end(): late.append(1); s.db._engine._process.kill()
    watch = threading.Timer(LONGEST, end); watch.daemon = True; watch.start()
    try: got = [plain(x) for x in s.db.execute(re.sub(r'\{s(\d+)\}', lambda m: str(ids[int(m[1])]), q)).fetchall()]
    except iceblood.Error as e:
        text = str(e)
        if late: s.open(); return f'error: no answer within {LONGEST} s'
        try: s.db.execute('SELECT 1').fetchall()
        except iceblood.Error: s.open(); text = f'ENDED {text}'
        # Where nothing can be spilled the engine ends, and says so.
        return 'memory' if 'out of memory: ' in text and '--memory' in s.how else f'error: {text}'
    finally: watch.cancel()
    if time.time() - began > 10: seen['answers after over 10 s'] += 1; print(f'{time.time() - began:.0f} s for {s}\n    {q[:1500]}', flush=True)
    return got if ordered else sorted(got, key=repr)


def differ(a, b):
    if isinstance(a, str) or isinstance(b, str): return f'{str(a)[:700]}\n    and not {str(b)[:700]}'
    if len(a) != len(b): x, y = collections.Counter(a), collections.Counter(b); return f'{len(a)} rows and not {len(b)}; only there {list((x - y).items())[:4]}, only in the first {list((y - x).items())[:4]}'
    i = next(i for i in range(len(a)) if a[i] != b[i]); return f'row {i} is {a[i]} and not {b[i]}'


def build(r, folder, i, todo):
    """Runs the statements under other settings, at times with a new session, and returns a session and the snapshots of `t`."""
    s = Session(r, folder, i); said = []
    for q in todo:
        if r.random() < .15: s.db.close(); s = Session(r, folder, i)
        for again in range(2):
            try: s.db.execute(q).fetchall(); break
            except iceblood.Error as e:
                if 'memory' not in str(e).lower() or again: bad('a statement fails', s, q, e); raise
                seen['statements out of memory'] += 1; s.db.close(); s = Session(r, folder, i, ['--workers', r.choice([1, 4])])
    s.db.close(); s = Session(r, folder, i, ['--workers', 1, '--memory', 3000])
    # From the first to the last, without those that only move rows.
    after = {parent: (id, how) for id, parent, how in s.db.execute('SELECT snapshot_id, parent_id, operation FROM t.snapshots').fetchall()}; ids, at = [], None
    while at in after: at, how = after[at]; ids += [at] if how != 'replace' else []
    return s, ids


def round_(n):
    global seen
    r = random.Random(f'{SEED} {n}'); size = r.choice([3000, 20_000, 60_000, 150_000]); todo = statements(r, size); at = f'round {n} of seed {SEED}'
    folders = [f'{WORK}/r{n}'] + ([f's3://lake/r{n}'] if S3SIM else []); os.makedirs(folders[0])
    firsts = [build(random.Random(f'{SEED} {n} {i}'), f, i, todo) for i, f in enumerate(folders)]
    counts = {len(ids) for _, ids in firsts}
    if len(counts) > 1: seen['other numbers of snapshots'] += 1
    asked = Ask(r, size, min(counts) if len(counts) == 1 else 0); queries = [asked.query() for _ in range(QUERIES)]
    if ONLY: queries = [queries[int(ONLY)]]
    # Every table, whole.
    queries += [(q, False, False) for q in ('SELECT id, g, ts, price, body, v, j::JSON::VARCHAR, c, x FROM t', 'SELECT * FROM audit', 'SELECT * FROM u')]
    want = []
    for f, (s, ids) in enumerate(firsts):
        got = [ask(s, q, o, ids) for q, o, _ in queries]
        if not want: want = [got]; continue
        for i, (a, b) in enumerate(zip(got, want[0])):
            if a != b and not queries[i][2]: bad(f'{at}, query {i}: the store and the disk differ', differ(a, b), queries[i][0], *todo)
        want.append(got)
    for i, x in enumerate(want[0]):
        if isinstance(x, str): seen['refused'] += 1; print(f'{at}, query {i} refused: {x[:300]}\n    {queries[i][0][:1500]}', flush=True)
        else: seen['queries with rows' if len(x) else 'queries without rows'] += 1
    for s, _ in firsts: s.db.close()
    def session(k):
        p = random.Random(f'{SEED} {n} session {k}'); f = p.randrange(len(folders)); ids = firsts[f][1]; s = Session(p, folders[f], k)
        turns = list(range(len(queries))) * 2; p.shuffle(turns); told = set()
        for t, i in enumerate(turns):
            if p.random() < .03: s.db.execute('SET preserve_insertion_order = ' + p.choice(['true', 'false']))
            q, o, near = queries[i]; got = ask(s, q, o, ids)
            with lock: seen['answers'] += 1
            if got == 'memory':
                with lock: seen['out of memory'] += 1
            elif got != want[f][i] and i not in told and not (isinstance(got, str) and isinstance(want[f][i], str)):
                told.add(i); time_ = 'second' if i in turns[:t] else 'first'
                bad(f'{at}, query {i}, asked for the {time_} time by {s}', differ(got, want[f][i]), q, *(todo if os.environ.get('KEEP') else []))
        s.db.close()
    with concurrent.futures.ThreadPoolExecutor(int(os.environ.get('JOBS', 3))) as pool:
        for x in [pool.submit(session, k) for k in range(SESSIONS)]: x.result()
    if not os.environ.get('KEEP'): shutil.rmtree(folders[0], True); shutil.rmtree(f'{WORK}/s3/lake/r{n}', True); [shutil.rmtree(f'{WORK}/cache{c}', True) for c in range(2)]


try:
    os.makedirs(f'{WORK}/temp')
    for n in ([int(os.environ['ROUND'])] if 'ROUND' in os.environ else range(ROUNDS)):
        t = time.time(); was = wrong
        if t - BEGAN > float(os.environ.get('LIMIT', 1e9)): break
        try: round_(n)
        except iceblood.Error as e:
            if wrong == was: bad(f'round {n}', e)
        print(f'round {n}: {time.time() - t:.0f} s', flush=True)
    left = [x for _, _, fs in os.walk(f'{WORK}/temp') for x in fs]
    if left: bad('files left in --temp', left[:5])
finally:
    if store: store.kill()
    if not os.environ.get('KEEP'): shutil.rmtree(WORK, True)
print(dict(seen)); print(f'{wrong} wrong'); sys.exit(bool(wrong))
