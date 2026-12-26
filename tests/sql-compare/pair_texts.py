"""pair_texts.py ICEBLOOD SEED N: joins that test `<>`, LIKE, `<` or an OR of texts for each pair of rows, below everything that may take equal texts for one
number: GROUP BY, DISTINCT, windows, set operations, further joins on the text, IN, extremes, top-N, lists and changes of type. The build side keeps such texts as each
worker read them, so the files give every row group a dictionary of its own, some without one. Compared with DuckDB."""
import duckdb, random, subprocess, sys, tempfile

B, SEED, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(SEED); C = R.choice; db = duckdb.connect()
tmp = tempfile.TemporaryDirectory(prefix='pair-texts-')
F = [f'{tmp.name}/t{i}.parquet' for i in range(4)]
for k, path in enumerate(F):
    few, many = C([3, 40, 700]), C([500, 9000])
    text = lambda m, s: f"case when hash(i, {s}) % 23 = 0 then null when hash(i, {s + 1}) % {C([2, 9])} = 0 then 'w' || hash(i, {s + 2}) % {m} else {C([chr(39) + 'a longer text than twelve bytes ' + chr(39), chr(39) * 2])} || hash(i, {s + 3}) % {m} end"
    db.execute(f"copy (select i, (hash(i, {k}) % {C([200, 3000])})::int g, {text(few, k * 10)} v, {text(many, k * 10 + 5)} w from range({C([3000, 20000, 60000])}) r(i)) to '{path}' (row_group_size {C([2048, 6000, 100000])}, dictionary_size_limit {C([1, 300, 100000])})")


def ran(q):
    p = subprocess.run([B, '--no-init', '--mode', 'tabs', '--workers', str(C([1, 4, 4, 4])), '--memory', str(C([4000, 4000, 100])), q], capture_output=True, text=True, timeout=120)
    return (None, p.stderr[:300]) if p.returncode else (sorted(tuple(x.split('\t')) for x in p.stdout.split('\n')[1:-1]), '')


def query():
    a, b, c = (f"'{C(F)}'" for _ in range(3))
    t, u = C(['v', 'v', 'w']), C(['v', 'v', 'w'])
    test = C([f'x.{t} <> y.{u}', f'x.{t} <> y.{u}', f'(x.{t} <> y.{u} or x.g = 3)', f'x.{t} <> y.{u} and y.v <> x.w', f'not (x.{t} <> y.{u})', f'x.{t} < y.{u}', f"(x.{t} <> y.{u} or y.w like '%7%')", f'x.{t} is distinct from y.{u}'])
    on = C(['x.g = y.g', 'x.i = y.i + 1', 'x.i % 500 = y.g']) + ' and ' + test
    kind = C(['join', 'join', 'left join', 'left join', 'right join', 'full join'])
    pairs = f"(select x.i, y.i j, x.v, x.w, y.v yv, y.w yw from (from {a} where i < {C([300, 3000])}) x {kind} (from {b} where i < {C([2000, 60000])}) y on {on})"
    if R.random() < .3:
        pairs = f"(select p.*, z.g z from {pairs} p {C(['join', 'join', 'left join'])} (select v, w, min(g) g from {c} where i < 900 group by all) z on p.{C(['yv', 'v'])} = z.v and p.{C(['yw', 'w'])} <> z.w)"
    k, l = C(['yv', 'yv', 'yw', 'v', 'w']), C(['yv', 'yw', 'yw', 'v', 'w'])
    more = f"count(*), sum(i), {C([f'min({l})', f'max({l})', f'count(distinct {l})', f'count({l})', f'sum(length({l}))', f'arg_max({l}, (j, i))'])}"
    return C([lambda: f'select {k}, {more} from {pairs} group by 1',
              lambda: f'select {k}, {l}, count(*) from {pairs} group by all',
              lambda: f'select upper({k}), {more} from {pairs} group by 1',
              lambda: f'select {more} from {pairs}',
              lambda: f'select count(distinct {k}), count(distinct ({k}, {l})) from {pairs}',
              lambda: f'select count(*), sum(length({k})) from (select distinct {k} from {pairs})',
              lambda: f'select {k}, i, j, {l} from {pairs} order by {k} desc nulls last, i, j, {l} limit {C([10, 300])}',
              lambda: f'select n, count(*), sum(i) from (select i, row_number() over (partition by {k} order by {l}, i, j) n, * exclude (i) from {pairs}) group by n',
              lambda: f'select count(*), sum(r), max(m) from (select dense_rank() over (order by {k}) r, max({l}) over (partition by {k}) m from {pairs})',
              lambda: f'select count(*), min({k}) from (select {k} from {pairs} {C(["except", "intersect", "union"])} select v from {c})',
              lambda: f'select count(*), sum(i) from {pairs} where {k} {C(["in", "not in"])} (select v from {c} where i < {C([5, 300])} and v is not null)',
              lambda: f'select count(*), sum(p.i) from {pairs} p where {C(["", "not "])}exists (from {c} z where z.v = p.{k} and z.w <> p.{l})',
              lambda: f'select count(*) filter ({k} = {l}), count(*) filter ({k} <> {l}), count(*) filter ({k} < {l}) from {pairs}',
              lambda: f'select {k}, md5(string_agg({l}, chr(10) order by {l}, i, j)) from {pairs} group by 1',
              lambda: f'select {k}, {l}, grouping({k}), count(*) from {pairs} group by {C(["rollup", "cube"])} ({k}, {l})',
              lambda: f'select a.{k}, count(*) from (select distinct {k} from {pairs}) a join (select {k}, i from {pairs} where i < 200) b on a.{k} = b.{k} group by 1',
              lambda: f'select case when {k} = {l} then {k} else coalesce({l}, {k}) end t, count(*) from {pairs} group by 1'])()


bad = rows = both = 0
for _ in range(N):
    q = query()
    try:
        theirs = sorted(tuple('NULL' if v is None else str(v) for v in r) for r in db.execute(q).fetchall())
    except duckdb.Error as e:
        theirs = None
    ours, why = ran(q)
    if ours is None and theirs is None:
        both += 1
    elif ours != theirs:
        bad += 1
        print('BAD', q, '\n  ', why or ours[:3], len(ours or []), '\n  ', theirs and theirs[:3], len(theirs or []), flush=True)
    else:
        rows += len(ours) > 1 or ours != [] and ours[0][0] not in ('0', 'NULL')
print(f'{SEED}: {N} queries, {rows} with rows, {both} refused by both, {bad} bad')
sys.exit(bad > 0)
