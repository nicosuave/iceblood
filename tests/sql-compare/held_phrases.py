# held_phrases.py BIN SEED N [ROWS]: texts of which many are empty or NULL, grouped, counted and filtered from pages that stay in the page cache, against DuckDB.
# Each case runs its queries three times in one process, so the later ones take plain and dictionary pages from the cache in place, with another filter
# beside the text's, with dictionaries that end in plain pages, over several row groups and files. For parquet.cursor_lend_holding and lend_dictionary.
import csv, io, os, random, subprocess, sys, tempfile, time
from collections import Counter
import duckdb
import pyarrow.parquet as pq

BIN, SEED, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
ROWS = int(sys.argv[4]) if len(sys.argv) > 4 else 150_000
db = duckdb.connect(); bad = runs = 0

def norm(row): return tuple('NULL' if v is None else str(v) for v in row)

with tempfile.TemporaryDirectory(prefix='iceblood-phrase-') as d:
    for s in range(SEED, SEED + N):
        R = random.Random(s); C = R.choice; n = R.randint(ROWS // 2, ROWS * 2); files = C([1, 2, 3])
        def text(j):
            m = C([50, 6_000, 30_000, n]); k = C([f"hash(i, {j}) % {m}", f"least(hash(i, {j}) % {m}, hash(i, {j + 1}) % {m})", f"i // {C([1, 3, 200])}"])
            pad = C(["''", f"repeat('x', (hash({k}) % {C([20, 90, 400])})::int)", "'é'"])
            return f"case when hash(i, {j + 2}) % 100 < {C([0, 5, 80, 97])} then '' when hash(i, {j + 3}) % 100 < {C([0, 0, 10])} then null else 'p' || ({k}) || {pad} end"
        cols = f"{text(10)} s, {text(20)} r, (hash(i, 31) % {C([3, 90, 100000])})::int k, i::bigint i, (hash(i, 32) % 1000)::int v"
        for f in range(files):
            t = db.sql(f"select {cols} from range({n * f // files}, {n * (f + 1) // files}) t(i)").to_arrow_table()
            pq.write_table(t, f'{d}/{f}.parquet', compression=C(['zstd', 'snappy', 'lz4', 'none']), use_dictionary=C([True, True, False, ['s'], ['r', 'k']]), dictionary_pagesize_limit=C([100_000, 400_000, 4_000_000]), data_page_version=C(['1.0', '1.0', '2.0']), data_page_size=C([20_000, 120_000, 1_000_000]), row_group_size=C([9_000, 50_000, 120_000]))
            os.utime(f'{d}/{f}.parquet', (time.time() - 60,) * 2)
        src = 'read_parquet([' + ', '.join(f"'{d}/{f}.parquet'" for f in range(files)) + '])'
        def query():
            where = C(["s <> ''", "s <> ''", "s <> ''", "s <> '' and r <> ''", f"s <> '' and v < {C([5, 500])}", "r <> '' and k = 1", "s is not null", "s <> '' and i % 7 = 3", "s <> '' and s like '%1%'", "s > 'p5' and r <> ''", f"s <> '' and i > {n // 2}", "true"])
            shape = C(['group', 'group', 'group', 'two', 'two', 'texts', 'rows', 'agg', 'distinct', 'join', 'top'])
            if shape in ('group', 'two', 'texts'):
                keys = {'group': 's', 'two': C(['k, s', 's, k', 'v, s']), 'texts': 's, r'}[shape]
                agg = C(['', '', ', max(r)', ', sum(v)', ', count(distinct k)', ', min(s)', ', sum(length(r))'])
                tail = C(['', f" order by c desc, {', '.join(x + ' nulls last' for x in keys.split(', '))} limit {C([1, 10, 500])}"])
                return f"select {keys}, count(*) c{agg} from {src} where {where} group by {keys}{C(['', '', ' having count(*) > 1'])}{tail}", bool(tail)
            if shape == 'rows': return f"select s, r, i from {src} where {where} and v < 40", False
            if shape == 'agg': return f"select count(*), count(distinct s), max(s), min(r), sum(length(s)), count(r) from {src} where {where}", False
            if shape == 'distinct': return f"select distinct {C(['s', 'r, k', 'upper(s)'])} from {src} where {where}", False
            if shape == 'join': return f"select a.s, count(*) c, max(b.i) from {src} a join (select s, min(i) i from {src} where {where} group by s) b on a.s = b.s where a.s <> '' group by a.s", False
            return f"select s, i, r from {src} where {where} order by {C(['s', 'r', 'i'])} nulls last, i limit {C([5, 300])}", True
        qs = [query() for _ in range(4)]; want = [[norm(r) for r in db.execute(q).fetchall()] for q, _ in qs]
        order = [j for _ in range(3) for j in R.sample(range(4), 4)]
        # A row between two answers tells them apart.
        sql = ';'.join(f"{qs[j][0]}; select '=={j}'" for j in order)
        for w in (1, 4):
            args = [BIN, '--no-init', '--mode', 'csv', '--workers', str(w), '--cache-memory', C(['20', '500', '500']), '--memory', C(['150', '2000', '2000']), sql]
            p = subprocess.run(args, capture_output=True, text=True, timeout=300)
            got, at, ends = [], 0, 0
            for r in csv.reader(io.StringIO(p.stdout)):
                if len(r) == 1 and r[0].startswith('==') and len(r[0]) == 3 and r[0][2].isdigit():
                    # The line before it is the name of its column.
                    j = order[at]; q, ordered = qs[j]; mine = [tuple(x) for x in got if x][1:]
                    if mine and mine[-1] and mine[-1][0].startswith("'=="): mine.pop()
                    runs += 1; at += 1
                    if mine != want[j] if ordered else Counter(mine) != Counter(want[j]):
                        bad += 1
                        if bad < 4: print('seed', s, 'run', at, 'workers', w, q, 'got', len(mine), 'want', len(want[j]), list((Counter(mine) - Counter(want[j])).items())[:3], list((Counter(want[j]) - Counter(mine)).items())[:3], sep='\n  ')
                    got = []
                else: got.append(r if r else [''])
            if p.returncode or at != len(order): bad += 1; print('seed', s, 'workers', w, 'answers', at, 'of', len(order), p.returncode, p.stderr[-500:])
        for f in range(files): os.unlink(f'{d}/{f}.parquet')
print('bad', bad, 'of', runs)
sys.exit(bool(bad))
