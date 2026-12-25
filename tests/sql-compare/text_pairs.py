# text_pairs.py BIN SEED N: N random comparisons of two text columns against DuckDB: =, <>, <, <=, >, >=, IS NOT DISTINCT FROM, in filters,
# results, and conditions of inner, left, semi and anti joins beside a number, with nulls, empty strings, shared prefixes and computed sides.
import csv, io, os, random, subprocess, sys, tempfile, duckdb

BIN, R, N = sys.argv[1], random.Random(int(sys.argv[2])), int(sys.argv[3])
db = duckdb.connect()


def text(salt):
    few = R.choice([3, 40, 5000, 10 ** 9])
    v = R.choice([f"(hash(i + {salt}) % {few})::varchar", f"'a prefix that all share ' || (hash(i + {salt}) % {few})", f"repeat('é', (hash(i + {salt}) % 12)::int)", f"substr('abcabcabcabcabcabcabcabcabc', 1, (hash(i + {salt}) % 27)::int)"])
    if R.random() < .5: v = f"case when hash(i + {salt + 50}) % {R.choice([2, 9, 100])} = 0 then {R.choice(['null', repr('')])} else {v} end"
    return v


def rows(q, bin=False):
    if not bin: return sorted(tuple('' if v is None else str(v).lower() for v in r) for r in db.execute(q).fetchall())
    p = subprocess.run([BIN, '--no-init', '--mode', 'csv', '--workers', str(R.choice([1, 3])), q], capture_output=True, text=True)
    if p.returncode: return p.stderr[-300:]
    return sorted(tuple('' if v == 'NULL' else v.lower() for v in r) for r in csv.reader(io.StringIO(p.stdout)))


bad = 0
with tempfile.TemporaryDirectory() as d:
    for n in range(N):
        if n % 8 == 0:
            for t in 'ab':
                same = R.random() < .6
                x = text(1) if same else text(R.randrange(9))
                db.execute(f"copy (select (hash(i) % {R.choice([50, 3000, 10 ** 9])})::bigint k, i, {x} s, {R.choice([x, text(3)])} t from range({R.choice([40, 3000, 30000])}) r(i)) to '{d}/{t}.parquet' (row_group_size {R.choice([2048, 100000])})")
        a, b = f"'{d}/a.parquet' a", f"'{d}/b.parquet' b"
        op = R.choice(['=', '=', '<>', '<', '<=', '>', '>=', 'is not distinct from', 'is distinct from'])
        side = lambda t: R.choice([f'{t}.s', f'{t}.s', f'{t}.t', f"{t}.s || 'x'", f'upper({t}.t)'])
        on = f"a.i = b.i and {side('a')} {op} {side('b')}"
        q = R.choice([
            f"select count(*) c, min(i) m, sum(i) s from {a} where {side('a')} {op} {side('a')}",
            f"select i, {side('a')} {op} {side('a')} y from {a} where i % 7 < 3",
            f"select count(*) c, sum(a.i) s, max(b.t) m from {a} join {b} on {on}",
            f"select a.t, count(*) c, count(b.i) n from {a} left join {b} on {on} group by 1",
            f"select count(*) c, sum(i) s from {a} where {R.choice(['', 'not '])}exists (select 1 from {b} where {on})",
        ])
        want, got = rows(q), rows(q, True)
        if isinstance(got, list): got = [r for r in got if r not in {('c', 'm', 's'), ('i', 'y'), ('c', 's', 'm'), ('t', 'c', 'n'), ('c', 's')}]
        if got != want:
            bad += 1
            print('WRONG', q, str(got)[:200], str(want)[:200])
print(f'{sys.argv[2]}: {N} queries, {bad} bad')
sys.exit(bad > 0)
