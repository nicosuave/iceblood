"""Texts that a join only carries along from its build side, of which a part repeats, and that something above the join compares, against DuckDB:
grouped, sorted, joined again, numbered by windows, put together with others. With 1 and all workers, and with little memory. Makes its own files:
python3 tests/sql-compare/carried_texts.py BIN SEED [N]"""
import csv, io, os, random, subprocess, sys, tempfile
import duckdb

BIN, SEED, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]) if len(sys.argv) > 3 else 3
R = random.Random(SEED)
QUERIES = ['select b.t, count(*) n, sum(a.v) from a join b on a.k = b.k group by 1 order by 1 nulls last limit 500',
           'select count(*), max(n) from (select b.t, count(*) n from a join b on a.k = b.k group by 1)',
           'select count(distinct b.t), min(b.t), max(b.t) from a join b on a.k = b.k',
           'select count(*) from (select distinct b.t, b.u from a join b on a.k = b.k)',
           'select b.t, b.u, a.v from a join b on a.k = b.k order by 1 nulls last, 2 nulls last, 3 limit 300',
           'select count(*), sum(a.v) from a join b on a.k = b.k where b.t = b.u or b.t = a.t',
           'select count(*), sum(a.v) from a join b on a.k = b.k join c on c.t = b.t',
           'select count(*), sum(a.v) from a join b on a.k = b.k where b.t in (select t from c)',
           'select sum(r), count(distinct d) from (select row_number() over (partition by b.t order by a.v, b.k) r, dense_rank() over (order by b.t) d from a join b on a.k = b.k)',
           'select count(*) from (select b.t from a join b on a.k = b.k union select t from c)',
           'select count(*) from (select b.t from a join b on a.k = b.k except select t from c)',
           'select count(*), sum(length(b.t)), count(b.t), sum(a.v) from a left join b on a.k = b.k and a.v % 3 = 0',
           "select upper(b.t) x, count(*) from a join b on a.k = b.k where b.t like '%1%' group by 1 order by 2 desc, 1 limit 50"]


def run(sql, *flags):
    p = subprocess.run([BIN, '--no-init', *flags, sql], capture_output=True, text=True)
    if p.returncode: raise SystemExit(f'{p.stderr}\n{sql}')
    return [r for r in csv.reader(io.StringIO(p.stdout)) if r and not r[0].startswith('time_us')][1:]


checked, bad = 0, 0
with tempfile.TemporaryDirectory() as d:
    for turn in range(N):
        c = duckdb.connect()
        rows, kinds = R.choice([9_000, 60_000, 250_000]), R.choice([.3, .55, .8, 1.])
        long = R.choice(["", "' and the rest of a longer title that goes on for a while'"]) or "''"
        text = f"case when hash({{k}}, {SEED + turn}) % 37 = 0 then null when hash({{k}}) % 41 = 0 then '' else 'n' || hash({{k}}) % {int(rows * kinds)} || {long} end"
        c.execute(f"create table b as select k, {text.format(k='k')} t, {text.format(k='k // 2')} u from range({rows}) r(k) order by hash(k)")
        c.execute(f"create table a as select hash(i, 7)::ubigint % {rows * 5 // 4} k, (i % 1000)::int v, {text.format(k='i')} t from range({rows * 3}) r(i)")
        c.execute(f"create table c as select {text.format(k='i * 3')} t from range({rows // 3}) r(i)")
        for t in 'abc': c.execute(f"copy {t} to '{d}/{t}.parquet' (row_group_size 20000, dictionary_size_limit {R.choice([1, 1_000_000])})")
        for q in QUERIES:
            want = [['' if v is None else str(v) for v in r] for r in c.execute(q).fetchall()]
            q = 'with ' + ', '.join(f"{t} as (select * from '{d}/{t}.parquet')" for t in 'abc') + ' ' + q
            for flags in ([], ['--workers', '1'], ['--memory', '64']):
                got = run(q, *flags)
                checked += 1
                if got != want:
                    bad += 1
                    print('DIFFERENT', flags, rows, kinds, q, got[:3], want[:3])
print(f'{checked} answers, {bad} different')
sys.exit(bad > 0)
