"""short_texts.py BIN [SEED [N]]: N random queries with count(DISTINCT) of and GROUP BY short texts against DuckDB.

The tables are Parquet in a temporary directory: decimal numbers of up to 18 digits, texts of up to 7 and up to 15 bytes, UUIDs, and the
same with some texts that no 64- or 128-bit number stands for (longer, leading zeros, signs, 0 bytes) or that differ from another in one of
those. Random groupings, by those texts too, filters, FILTERs, joins below, several groupings side by side, HAVING, ORDER BY a count, workers, memory limits and
`--without id-texts,id-keys`."""
import random
import subprocess
import sys
import tempfile

import duckdb

binary = sys.argv[1]
seed = int(sys.argv[2]) if len(sys.argv) > 2 else 1
count = int(sys.argv[3]) if len(sys.argv) > 3 else 100
rng = random.Random(seed)
ODD = {'clean': 'false', 'one': 'i = 77777', 'many': 'i % 20 = 7'}
TEXTS = {
    'num': '(hash(i, 1) % {n})::varchar',
    'big': '(100000000 + hash(i, 2) % {n} * 1000003)::varchar',
    'brief': "chr(97 + (hash(i, 3) % 26)::int) || (hash(i, 4) % {n})::varchar",
    'mid': "'user-' || (hash(i, 5) % {n})::varchar",
    'uid': "md5((hash(i, 6) % {n})::varchar)::uuid::varchar",
}
KEYS = ['k', 'v % 7', 't', 'w']

with tempfile.TemporaryDirectory() as d:
    con = duckdb.connect()
    con.execute(f"copy (select k, 'name' || k as name from range(4) r(k)) to '{d}/dim.parquet' (format parquet)")
    for name, odd in ODD.items():
        for part in range(2):
            texts = []
            for c, e in TEXTS.items():
                e = e.format(n=rng.choice([300, 9000, 90000, 900000]))
                strange = f"""['', '0' || {e}, '-' || {e}, {e} || chr(0), {e} || ' ', '12345678', '012345678', '123456789012345678', '1234567890123456789', 'seven77',
                    'eight888', 'fifteen-letters', 'sixteen-letters!', 'x' || {e} || repeat('y', (i % 30)::int), '1234567' || chr(58), '9999999' || chr(47)][1 + (hash(i, 9) % 16)::int]"""
                texts.append(f"case when hash(i, 8) % {rng.choice([7, 50])} = 0 then null when {odd} then {strange} else {e} end {c}")
            con.execute(f"""copy (select i, (hash(i, 13) % 100)::int v, (hash(i, 14) % 5)::int k, 't' || hash(i, 15) % 1000 t, (i // 5000)::int w, {', '.join(texts)}
                from range({part * 100000}, {(part + 1) * 100000}) r(i)) to '{d}/{name}{part}.parquet' (format parquet, row_group_size 40000)""")
    wrong = 0

    def counts(n):
        out = []
        for _ in range(n):
            only = rng.choice(['', '', '', ' filter (where v < 40)', ' filter (where i % 3 = 0)', f' filter (where {rng.choice(list(TEXTS))} is not null)'])
            out.append(rng.choice([f'count(distinct {rng.choice(list(TEXTS))})', f'count(distinct {rng.choice(list(TEXTS))})', f'count({rng.choice(list(TEXTS))})', 'sum(v)', 'max(mid)', 'count(*)', 'count(distinct v)']) + only)
        return [f'count(distinct {rng.choice(list(TEXTS))}) a0'] + [f'{a} a{i + 1}' for i, a in enumerate(out)]

    for n in range(count):
        t = f"'{d}/{rng.choice(list(ODD))}*.parquet'"
        where = rng.choice(['', '', ' where v < 60', " where num <> ''", ' where i > 150000', ' where i < 0'])
        key = rng.choice(KEYS)
        aggs = counts(rng.randint(0, 3))
        side = f"select {key} g, {', '.join(aggs)} from {t}{where} group by 1"
        more = [f"select {key} g, {rng.choice(['count(*)', 'sum(v)', 'count(distinct mid)', 'count(distinct num) filter (where v > 9)'])} b{i} from {t} where v > {i * 20} group by 1" for i in range(rng.randint(1, 3))]
        text = rng.choice(list(TEXTS))
        both = rng.choice([text, text, f'{text}, k', f"{text}, {rng.choice(list(TEXTS))}", f'v, {text}'])
        mine = f"select {text} g, count(*) c, {', '.join(aggs)} from {t}{where} group by {both}"
        q = rng.choice([
            f'{mine} order by all limit 300',
            f"select * from ({mine}) order by c desc, {', '.join(str(i + 1) for i in range(len(aggs) + 2))} limit 20",
            f'select count(*), count(g), count(distinct g), min(g), max(g), sum(length(g)), sum(a0) from ({mine})',
            f"select name, count(*), min(g), sum(c) from (select {text} g, d.name, count(*) c from {t} join '{d}/dim.parquet' d using (k){where} group by all) group by 1 order by 1",
            f"select k, count(*), max(g) from ({mine}) x join (select distinct k, {text} h from {t} where v < 5) y on x.g = y.h group by k order by k",
            f'select g, count(*) n, sum(c) from ({mine}) group by g order by n desc, g limit 20',
            f"select {', '.join(aggs)} from {t}{where}",
            f'{side} order by all limit 300',
            f'{side} having count(*) > 100 order by all limit 300',
            f'select * from ({side}) order by a0 desc, g limit 10',
            f"select d.name, {', '.join(aggs)} from {t} x join '{d}/dim.parquet' d using (k){where} group by 1 order by 1",
            f"select r.a, count(distinct num) n, count(distinct mid) m from {t} join (select a * 40000 a from range(5) s(a)) r on i >= r.a and i < r.a + 30000 group by 1 order by 1",
            f"select count(distinct x.num), count(distinct y.big) from {t} x join {t} y on x.i = y.i + 1",
            f"with s as ({side}), " + ', '.join(f'm{i} as ({m})' for i, m in enumerate(more)) + ' select * from s ' + ' '.join(f'left join m{i} using (g)' for i in range(len(more))) + ' order by all limit 300',
            f"select * from ({side}) union all select * from ({side}) order by all limit 300",
        ])
        want = [','.join('NULL' if v is None else str(v) for v in r) for r in con.execute(q).fetchall()]
        options = rng.choice([[], [], [], ['--memory', '40'], ['--memory', '8']]) + ['--workers', rng.choice('1249')] + rng.choice([[], [], [], [], ['--without', rng.choice(['id-texts', 'id-keys', 'id-texts,id-keys'])]])
        r = subprocess.run([binary, '--no-init', *options, q], capture_output=True, text=True)
        got = [x for x in r.stdout.splitlines()[1:] if not x.startswith('time_us')]
        if r.returncode or got != want:
            wrong += 1
            print(f'{options} {q}\n  ours   {got[:3]} {r.stderr[:300]}\n  DuckDB {want[:3]}')
    print(f'{count} queries, seed {seed}, {wrong} different')
    sys.exit(wrong > 0)
