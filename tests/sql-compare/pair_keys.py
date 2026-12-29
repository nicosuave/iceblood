# pair_keys.py BIN SEED N [ROWS]: GROUP BY two integers with sums, counts and averages on Parquet files, all groups or the first by a count, with 2, 4 and 16 workers.
# One key often has a small range, at the ends of what fits a packed slot, and late rows bring NULL, 2^40 or a value just outside of that range. A filter
# leaves few or most rows of INT32 columns with dictionaries. For Groups.try_pack_frozen: run it on a build of tiny.sh too, with ROWS near 20000.
import csv, io, os, random, subprocess, sys, tempfile
from collections import Counter
import duckdb

BIN, SEED, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
ROWS = int(sys.argv[4]) if len(sys.argv) > 4 else 400_000
db = duckdb.connect(); bad = 0

def norm(row): return tuple('NULL' if v is None else f'{v:.9g}' if isinstance(v, float) else str(v) for v in row)

with tempfile.TemporaryDirectory(prefix='iceblood-pair-') as d:
    for s in range(SEED, SEED + N):
        R = random.Random(s); C = R.choice; n = R.randint(ROWS // 2, ROWS * 2); files = C([1, 3])
        span, low = C([1, 90, 1023, 1024, 2047, 2048, 2049, 70_000]), C([0, 0, 1, -5, -1024, 2**31 - 80_000, -2**31, 10**12])
        small = f"({low} + hash(i, 1) % {span})::bigint"
        wide = C([f"(hash(i, 2) % {C([500, n // 4 + 1, n])})::bigint", f"(hash(i, 2) % {n // 3 + 1})::bigint - {n // 6}", f"i // {C([1, 3, 40])}", f"(hash(i, 2) % {n})::bigint * {C([1, 4000, 10**7])} - 2147483648"])
        def late(k, others):
            if R.random() > .4: return k
            return f"case when i > {int(n * R.random())} and hash(i, 5) % {C([3, 1000, 20000])} = 0 then {C(others)} else {k} end"
        a, b = late(small, ['null', 2**40, low - 1, low - 600, low + 2048, low + 1600, -1]), late(wide, ['null', 2**40, 2**31, -2**31 - 1, -1])
        value = lambda j: late(f"(hash(i, {j}) % {C([1, 2, 1000, 10**6])})::{C(['int', 'int', 'bigint'])}", ['null', -7, 2**29])
        for f in range(files):
            db.execute(f"copy (select {a} a, {b} b, {value(11)} x, {value(12)} y, (hash(i, 13) % 200)::int f from range({n * f // files}, {n * (f + 1) // files}) t(i)) to '{d}/{f}.parquet' (row_group_size {C([2048, 20000, 122880])}, compression {C(['zstd', 'snappy'])})")
        src = '[' + ', '.join(f"'{d}/{f}.parquet'" for f in range(files)) + ']'
        where = C(['', '', 'where f < 100', 'where f < 12', 'where f <> 3', 'where f = 5'])
        keys = C(['a, b', 'b, a'])
        aggs = ', '.join(R.sample(['sum(x)', 'sum(y)', 'avg(x)', 'avg(y)', 'min(y)', 'count(x)', 'sum(x + y)', f'sum(y) filter (where f < {C([3, 90])})'], C([0, 1, 2, 3, 5])) + ['count(*) c'])
        body = f"select {keys}, {aggs} from read_parquet({src}) {where} group by {keys}"
        by = C(['', 'c desc', 'c desc', 'sum(x) desc nulls last'])
        q = body + (f" order by {by}, a nulls first, b nulls first limit {C([1, 10, 10, 64, 65, 1000])}" if by else '')
        want = [norm(r) for r in db.execute(q).fetchall()]
        for w in (2, 4, 16):
            p = subprocess.run([BIN, '--no-init', '--mode', 'csv', '--workers', str(w), '--cache-memory', C(['0', '500']), q], capture_output=True, text=True, timeout=120)
            got = []
            for r in list(csv.reader(io.StringIO(p.stdout)))[1:]: got.append(tuple(f'{float(v):.9g}' if '.' in v or 'e' in v else v for v in r))
            if p.returncode or (got != want if by else Counter(got) != Counter(want)):
                bad += 1
                if bad < 4: print('seed', s, 'workers', w, 'rows', n, a, b, q, 'got', len(got), 'want', len(want), list((Counter(got) - Counter(want)).items())[:3], list((Counter(want) - Counter(got)).items())[:3], p.stderr[:300], sep='\n  ')
        for f in range(files): os.unlink(f'{d}/{f}.parquet')
print('bad', bad, 'of', N * 3)
sys.exit(bool(bad))
