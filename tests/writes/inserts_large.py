"""Inserts of more rows than a row group holds, by random queries, compared with DuckDB.

    inserts_large.py ICEBLOOD [SEED [ROUNDS [ROWS]]]

Such rows are written while the query runs, and by other ways when it sorts, joins or groups, when the table has
partitions, or when they don't fit in memory. So each round takes a query and a memory limit at random, inserts its
rows with `CREATE TABLE AS` or `INSERT`, and compares every column. Queries that fail halfway must leave no file.
"""
import os, random, subprocess, sys, tempfile
import duckdb

ice, seed, rounds, rows = os.path.abspath(sys.argv[1]), *[int(sys.argv[i]) if len(sys.argv) > i else d for i, d in ((2, 1), (3, 40), (4, 1_500_000))]
rnd = random.Random(seed)
home = tempfile.mkdtemp(prefix="inserts_large")
db = duckdb.connect()
db.execute("select setseed(0.5)")
# `wide` has a few keys past 64 bits, which make a query that groups or joins by it start over.
db.execute(f"""create table src as select i as id, (random() * 1000)::int as k, case when i % 11 = 0 then null else (random() * 1e6)::bigint end as v,
    case when i % 400000 = 399999 then 123456789012345678901234567890::decimal(38,0) else (i * 7 % 5000)::decimal(38,0) end as wide,
    (random() * 1e4)::decimal(15,2) as price, random() as d, case when i % 5 = 0 then null else 'word ' || (random() * 1e6)::int end as s,
    ['red', 'green', 'blue', ''][1 + i % 4] as c, date '2020-01-01' + (random() * 900)::int as day, timestamp '2021-05-05' + to_seconds(i) as moment, i % 3 = 0 as b
    from range({rows}) t(i)""")
db.execute("create table dim as select i as k, 'name ' || i % 40 as name from range(0, 1000, 3) t(i)")
for part in range(3): db.execute(f"copy (select * from src where id % 3 = {part}) to '{home}/src{part}.parquet' (row_group_size 50000)")
db.execute(f"copy dim to '{home}/dim.parquet'")
SRC, DIM = f"'{home}/src*.parquet'", f"'{home}/dim.parquet'"


def query():
    some = rnd.sample(["id", "k", "v", "wide", "price", "d", "s", "c", "day", "moment", "b"], rnd.randint(2, 8))
    if "id" not in some: some[0] = "id"
    where = rnd.choice(["", "", "where k < 700", "where v is not null", "where c <> 'red'", "where day < date '2021-06-01' and k % 2 = 0"])
    kind = rnd.choice(["plain", "plain", "computed", "join", "sorted", "sorted", "distinct", "grouped", "union", "twice", "limit", "wide join"])
    cols = ", ".join(some)
    return {
        "plain": f"select {cols} from S {where}",
        "computed": f"select id, k + v as kv, upper(s) as us, price * 2 as p2, c || s as cs, day + 1 as tomorrow from S {where}",
        "join": f"select {', '.join('S.' + c for c in some)}, name from S left join D on S.k = D.k {where.replace(' k', ' S.k')}",
        "wide join": f"select S.id, S.wide, u.n from S join (select wide, count(*) as n from S group by wide) u on S.wide = u.wide",
        "sorted": f"select {cols} from S {where} order by {rnd.choice(['id', 'day, id', 's desc, id', 'k, price, id', 'd'])}",
        "distinct": f"select distinct k * 1000 + day(day) as id, c, day from S {where}",
        "grouped": f"select id // 2 as id, count(*) as n, max(s) as s, sum(price) as p from S {where} group by id // 2",
        "union": f"select {cols} from S {where} union all select {cols} from S where k > 900",
        "twice": f"select id, id as again, s, s as word from S {where}",
        "limit": f"select id from (select id from S order by id limit {rows // 2})",
    }[kind].replace("day + 1 as", "(day + 1)::date as")


def named(q, src, dim, alias=True):
    q = q.replace("S.", "src.").replace("D.", "dim.")
    return q.replace("from S", f"from {src}" + (" src" if alias else "")).replace("join D", f"join {dim}" + (" dim" if alias else ""))


def run(sql, *more):
    p = subprocess.run([ice, "--no-init", "--folder", home, *more, sql], capture_output=True, text=True)
    return p.returncode, p.stdout, p.stderr


def digest(con, rel):
    cols = con.execute(f"describe select * from {rel}").fetchall()
    # A table keeps whole sums as bigint, so numbers are compared as text of one type.
    one = lambda n, t: f"sum(hash(coalesce({n}::{'double' if t.startswith(('DEC', 'DOUBLE', 'HUGE', 'BIG', 'INT')) else 'varchar'}::varchar, '~')) % 1000000007)::hugeint"
    parts = [one('"' + c[0] + '"', c[1]) + ', count("' + c[0] + '")' for c in cols]
    return con.execute(f"select count(*), {', '.join(parts)} from {rel}").fetchone()


wrong = 0
for n in range(rounds):
    q = query()
    memory = rnd.choice([[], [], ["--memory", "60"], ["--memory", "250"], ["--memory", "16000", "--workers", "8"]])
    how = rnd.choice(["ctas", "insert", "partitioned"])
    ours = named(q, SRC, DIM)
    by = f" partitioned by (bucket({rnd.choice([4, 60])}, id))" if how == "partitioned" else ""
    # Small files, so that several of them grow side by side.
    if not by and rnd.random() < 0.6: by = f" with ('write.target-file-size-bytes' = '{rnd.choice([200_000, 2_000_000])}')"
    if how == "insert":
        run(f"create table t{n}{by} as select * from ({ours}) limit 0")
        code, _, err = run(f"insert into t{n} {ours}", *memory)
    else: code, _, err = run(f"create table t{n}{by} as {ours}", *memory)
    if code:
        wrong += 1; print(f"FAILED {how} {memory} {q}\n  {err.strip()[:300]}"); continue
    db.execute(f"create or replace view want as {named(q, 'src', 'dim', False)}")
    files = f"read_parquet('{home}/t{n}/data/**/*.parquet')"
    want, got = digest(db, "want"), digest(db, files)
    if want != got: wrong += 1; print(f"DIFFERENT {how} {memory} {q}\n  {want}\n  {got}")
    if " order by" in q and " limit " not in q and how != "partitioned":
        a = db.execute(f"select id from (from read_parquet('{home}/t{n}/data/*.parquet', filename=true, file_row_number=true)) order by filename, file_row_number").fetchnumpy()["id"]
        if (a != db.execute(named(q, "src", "dim", False)).fetchnumpy()["id"]).any(): wrong += 1; print(f"ORDER {memory} {q}")
    count = run(f"select count(*) from t{n}")[1].split()[1]
    if int(count) != want[0]: wrong += 1; print(f"COUNT {count}, not {want[0]}: {q}")
    subprocess.run(["rm", "-r", f"{home}/t{n}"])

# A failure in the last rows, after row groups have been written.
run("create table broken with ('write.target-file-size-bytes' = '500000') as select id, k from " + SRC + " limit 0")
code, _, err = run(f"insert into broken select id, case when id = {rows - 1} then error('late') else k end from {SRC}")
left = [f for _, _, fs in os.walk(f"{home}/broken/data") for f in fs]
if code == 0 or left: wrong += 1; print("a failed insert:", code, err.strip()[-200:], left)
run("create or replace table must (id bigint, v bigint not null)")
code, _, err = run(f"insert into must select id, v from {SRC}")
left = [f for _, _, fs in os.walk(f"{home}/must/data") for f in fs]
if code == 0 or "null" not in err or left: wrong += 1; print("nulls in a column without:", code, err.strip()[-200:], left)
subprocess.run(["rm", "-r", home])
print(f"{rounds} inserts, {wrong} wrong")
sys.exit(wrong > 0)
