#!/usr/bin/env python3
"""waiting_texts.py ICEBLOOD [SEED [ROUNDS]]: INSERT, CREATE TABLE AS and COPY into 400 or 1,000 partitions, from stored tables and WITH queries whose
texts several steps and UNION ALL branches share. With so many partitions rows wait until the statement has run, longer than the dictionaries of its
steps. Each row's number says what its text must be, and the number of rows is compared with the same query's without a write. The first rounds are fixed."""
import os, random, subprocess, sys, tempfile

ICE, SEED, ROUNDS = os.path.abspath(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else 1, int(sys.argv[3]) if len(sys.argv) > 3 else 24
bad = 0


def run(folder, sql, more):
    p = subprocess.run([ICE, '--no-init', '--folder', folder, '--temp', folder + '/temp', '--mode', 'json', *more, sql], capture_output=True, text=True, timeout=120)
    return p.returncode, p.stdout, p.stderr


SOURCES = ["select (i % {p})::int k, {t} s, i n from range({n}) r(i)", "select max(i % {p})::int k, {t} s, max(i) n from range({n}) r(i) group by 2",
    "select (i % {p})::int k, {t} s, i n from range({n}) r(i) order by s, i limit {n} // 2", "select (i % {p})::int k, min({t}) s, i n from range({n}) r(i) group by 1, 3"]
BRANCHES = ["select k, s, n from c", "select k, s, -n n from c where n % 3 = 1", "select max(k) k, s, max(n) n from c group by s", "select k, min(s) s, max(n) n from c group by k, n",
    "select k, max(s) s, n from c group by k, n", "select a.k, b.s, b.n from c a join c b on a.n = b.n where a.n % 2 = 0", "select distinct k, s, n from c",
    "select k, s, n from (select *, row_number() over (partition by s order by n) q from c) where q = 1", "select k, s, n from (select * from c order by s, n limit 200000)"]
FIXED = [(0, [2]), (1, [0]), (0, [2]), (3, [0]), (0, [5]), (0, [2, 4, 0])]

for at in range(ROUNDS):
    R = random.Random(SEED * 1000 + at)
    source, branches = FIXED[at] if at < len(FIXED) else (R.randrange(len(SOURCES)), [R.randrange(len(BRANCHES)) for _ in range(R.choice([1, 2, 2, 3, 4]))])
    parts, rows, texts = R.choice([400, 1000]), R.choice([300_000, 600_000]), R.choice([1_000_003, 50_021, 997])
    if at < len(FIXED): parts, rows, texts = 1000, 600_000, 1_000_003
    made = SOURCES[source].format(p=parts, n=rows, t=f"'text number ' || (i * 7919 % {texts})::varchar")
    query = ' union all '.join(BRANCHES[b] for b in branches)
    more = ['--workers', str(R.choice([1, 2, 4]))] + (R.choice([[], [], ['--memory', '150'], ['--memory', '400']]) if at >= len(FIXED) else [])
    check = f"select count(*) c, count(*) filter (where s is distinct from 'text number ' || (abs(n) * 7919 % {texts})::varchar) w from"
    with tempfile.TemporaryDirectory(prefix='waiting-texts-') as d:
        stored = R.random() < .5
        first, given = (f'create table c as {made}; ', '') if stored else ('', f'with c as materialized ({made}) ')
        props = "partitioned by (k) with ('write.target-file-size-bytes' = '300000')"
        write, back = R.choice([(f'create table t (k int, s varchar, n bigint) {props}; insert into t {given}{query}', 't'), (f'create table t {props} as {given}{query}', 't'),
            (f"copy ({given}{query}) to '{d}/out' (format parquet, partition_by (k))", f"read_parquet('{d}/out/**/*.parquet', hive_partitioning = true)")])
        code, out, err = run(d, first + write, more)
        what = f'seed {SEED} round {at} {more}: {first}{write}'
        if code != 0:
            bad += 1; print('FAILED', what, '\n', err[:600], flush=True)
            continue
        _, got, err = run(d, f'{check} {back}', [])
        _, want, _ = run(d, f"select count(*) c, 0 w from ({given}{query})", [])
        if got != want or not got.strip():
            bad += 1; print('WRONG', what, '\n', got[-300:], want[-300:], err[:300], flush=True)
print(f'{ROUNDS} rounds, {bad} bad')
sys.exit(bad > 0)
