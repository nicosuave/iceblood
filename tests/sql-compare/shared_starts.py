# shared_starts.py BIN SEED N: ORDER BY and windows over texts that start alike, with too little memory for all rows, against DuckDB. The first eight
# bytes tell nothing about such texts, so rows can only be split into ranges by what comes after. 400,000 rows; none may run out of memory.
import csv, io, os, random, subprocess, sys, tempfile
import duckdb

BIN, SEED, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(SEED); C = R.choice
T = tempfile.TemporaryDirectory(prefix='iceblood-starts-')
db = duckdb.connect()
db.execute(f"set threads = 4; set temp_directory = '{T.name}/duckdb'")
# One start for all, one with a few that differ, two starts, one longer than 63 bytes, few values, and starts that are texts themselves.
long = 'https://www.example.com/a/very/long/path/that/all/of/the/rows/have/in/common/'
db.execute(f"""copy (select i, 'customer number ' || hash(i, 1) % 10000000 one, case when hash(i, 2) % 300 = 0 then chr((33 + hash(i, 3) % 90)::int) else 'user_' || hash(i, 4) % 900000 end odd,
    case when hash(i, 5) % 2 = 0 then 'http://a.example/' else 'https://b.example/' end || md5(i::varchar) two, '{long}' || hash(i, 6) % 1000000 long, 'the same start ' || hash(i, 7) % 5 few,
    case when hash(i, 8) % 20 = 0 then null when hash(i, 8) % 3 = 0 then repeat('ab', (hash(i, 9) % 9)::int) else 'abababab' || hash(i, 10) % 50000 end part, repeat('wide ', 1 + (hash(i, 11) % 12)::int) || i pad,
    (hash(i, 12) % 1000)::int v from range(400000) r(i) order by hash(i, {SEED})) to '{T.name}/t.parquet'""")

bad = split = 0
for _ in range(N):
    key = C(['one', 'odd', 'two', 'long', 'few', 'part'])
    order = f"{key}{C(['', ' desc'])}{C([' nulls first', ' nulls last'])}{C(['', ', v', ', v desc'])}, i"
    keys = order.rsplit(', i', 1)[0]
    if R.random() < .5:
        # The whole order in one number: the sum tells it, and the rows needn't be printed.
        q = f"select count(*), sum(i * (n % 1009)), max({key}), sum(length(pad) * (n % 7)) from (select *, row_number() over () n from (select * from T order by {order}{C(['', ' limit 350000', ' limit 300000 offset 9000'])}))"
    else:
        call = C([f'row_number() over (order by {order})', f'rank() over (order by {keys})', f'dense_rank() over (order by {keys})', f'sum(v) over (order by {order} rows unbounded preceding)',
                  f'lag(v, {C([1, 40])}) over (order by {order})', f'count(*) over (order by {keys})', f'min({key}) over (order by {order} rows unbounded preceding)'])
        more = C(['', '', f", max({key}), sum(length(pad))"])
        value = 'length(w)' if call.startswith('min') else 'w'
        q = f"select count(*), sum({value} * (i % 1009)){more} from (select *, {call} w from T{C(['', ' where v > 100'])}) where w is not null"
    opts = ['--memory', C(['30', '45', '80']), '--workers', C(['1', '2', '4'])]
    want = [str(v) for v in db.execute(q.replace(' T', f" '{T.name}/t.parquet'", 1)).fetchone()]
    r = subprocess.run([BIN, '--no-init', *opts, 'explain analyze ' + q.replace(' T', f" '{T.name}/t.parquet'", 1)], capture_output=True, text=True)
    split += 'written to temporary files' in r.stdout
    r = subprocess.run([BIN, '--no-init', *opts, q.replace(' T', f" '{T.name}/t.parquet'", 1)], capture_output=True, text=True)
    got = (list(csv.reader(io.StringIO(r.stdout)))[1:] or [[]])[0]
    if r.returncode or got != want: bad += 1; print('BAD', opts, q, r.stderr[:600], got, want, flush=True)
print(f'{SEED}: {N} queries, {bad} bad, {split} spilled')
sys.exit(bad > 0)
