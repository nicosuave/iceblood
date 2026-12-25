# many_texts.py BIN: groupings, distinct counts and joins of 3M rows by over a million texts against DuckDB, with and without little memory,
# so that the workers' dictionaries are merged by partitioned strings (`unite_by_share`). Texts are null, empty, not ASCII, and of 0 to 180 bytes.
import csv, io, os, subprocess, sys, tempfile, duckdb

QUERIES = [
    "select count(*), sum(c), sum(length(t)), max(t), min(t) from (select t, count(*) c from {f} group by 1)",
    "select t, count(*) c from {f} group by 1 order by c desc, t limit 200",
    "select t, k, count(*) c, min(i) from {f} group by 1, 2 order by 4 limit 500",
    "select count(*), sum(a), max(m) from (select k, count(distinct t) a, max(t) m from {f} group by 1)",
    "select count(*), sum(length(m)), sum(length(n)) from (select u || k q, min(t) m, max(k) n from {f} group by 1)",
    "select count(*) from (select distinct t from {f}) a join (select distinct k t from {f}) b using (t)",
    "select u, count(distinct t), max(t), min(k) from {f} group by 1 order by 1 limit 100",
    "select t, sum(i) s from {f} group by 1 having count(*) = 3 order by t limit 300",
    # A window gives the strings of a stored table new numbers, and rows with nulls are then read from it by their places.
    "select count(t), count(p), sum(length(t)), max(p) from (select *, lag(t) over (partition by u order by i) p from {f} where i % 7 <> 0) where i % 5 > 0",
]


def plain(rows): return [tuple('' if v is None or v == 'NULL' else str(v) for v in r) for r in rows]


bad = 0
with tempfile.TemporaryDirectory() as d:
    f = "'" + os.path.join(d, 't.parquet') + "'"
    db = duckdb.connect()
    db.execute(f"""copy (select i, case when hash(i) % 50 = 0 then null when hash(i) % 50 = 1 then '' when hash(i) % 3 = 0 then (hash(i + 1) % 2000000)::varchar
        when hash(i) % 3 = 1 then 'https://example.com/some/longer/path/of/pages/' || (hash(i + 2) % 1500000) else repeat('ß', (hash(i) % 90)::int) || (hash(i + 3) % 700000) end t,
        (hash(i + 4) % 3000)::varchar u, 'k' || (hash(i + 5) % 900000) k from range(3000000) t(i)) to {f} (format parquet, row_group_size 100000)""")
    for q in QUERIES:
        q = q.format(f=f)
        want = plain(db.execute(q).fetchall())
        for more in (['--workers', '4'], ['--workers', '3', '--memory', '300']):
            p = subprocess.run([sys.argv[1], '--no-init', '--mode', 'csv', *more, q], capture_output=True, text=True)
            if plain(csv.reader(io.StringIO(p.stdout)))[1:] != want:
                bad += 1
                print('WRONG', more, q, p.stderr[-300:])
print(f'{len(QUERIES) * 2} runs, {bad} bad')
sys.exit(bad > 0)
