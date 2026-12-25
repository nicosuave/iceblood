"""filtered_keys.py BIN SEED N: GROUP BY and DISTINCT over texts that the query computes and its filter reads too, against DuckDB. A million
rows whose texts come in runs, come back later or are new, so that the tables of groups that a worker fills end in each of their ways. The
filter drops rows in which a text is new, which leaves gaps in the numbers of the texts."""
import os, random, shutil, subprocess, sys, tempfile
import duckdb

BIN, SEED, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R, W, C = random.Random(SEED), tempfile.mkdtemp(prefix="filtered-keys-"), duckdb.connect()
ROWS = R.choice([600000, 1000000])
C.execute(f"""copy (select x::bigint id, 'T' || x // {R.choice([10, 50, 300])} run, case when x % {R.choice([2, 5, 20])} = 0 then '' else 'é' || hash(x, 1) % 100 || repeat('Z', (x % 40)::int) end part,
  case when x % 17 = 0 then null else 'Name ' || hash(x, 2) % {R.choice([5000, 200000, 900000])} end name, case when x // 200000 % 2 = 0 then 'Few ' || hash(x, 3) % 40 else md5(x::varchar) end mixed
  from range({ROWS}) r(x)) to '{W}/t.parquet' (row_group_size {R.choice([20480, 122880])})""")
bad = 0
try:
    for i in range(N):
        some = R.sample(["run", "part", "name", "mixed"], 2)
        key = R.choice([f"{some[0]} || {some[1]}", f"concat({some[0]}, {some[1]})", f"lower({some[0]}) || {some[1]}", f"upper({some[0]})", f"replace({some[0]}, 'e', '') || {some[1]}"])
        test = R.choice([f"{key} like '%{R.randrange(10)}%'", f"{key} not like '%{R.randrange(10)}'", f"length({key}) % {R.randrange(2, 9)} > 0", f"{key} > '{R.choice('ENTf')}'", f"{key} like '%{R.randrange(10)}%' or name like '%{R.randrange(100)}%'"])
        aggs = R.choice(["count(*)", "count(*), sum(id)", "min(id), max(id)", "count(*), max(name)", "count(distinct part)", ""])
        more = R.choice(["", "", "", ", id % 3 m"])
        q = f"select {key} s{more}{', ' * bool(aggs)}{aggs} from '{W}/t.parquet' where {test} group by all"
        # The names of the columns, for EXCEPT ALL and the file.
        n = 1 + bool(more) + (aggs.count("(") if aggs else 0)
        q = f"select * from ({q}) g({', '.join(f'c{k}' for k in range(n))})"
        how = ["--workers", R.choice(["1", "1", "2", "4"]), "--memory", R.choice(["200", "400", "4000"]), "--temp", f"{W}/spill"]
        r = subprocess.run([BIN, "--no-init", *how, f"copy ({q}) to '{W}/out{i}.parquet'"], capture_output=True, text=True, timeout=300)
        if r.returncode: bad += 1; print("ERROR", how, r.stderr[-300:], q, flush=True); continue
        C.execute(f"create or replace temp table want as {q}")
        d = C.execute(f"select (select count(*) from (from want except all from '{W}/out{i}.parquet')), (select count(*) from (from '{W}/out{i}.parquet' except all from want))").fetchone()
        if d != (0, 0): bad += 1; print("WRONG", how, d, q, flush=True)
        os.remove(f"{W}/out{i}.parquet")
finally: shutil.rmtree(W)
print(f"{N} queries, {bad} bad")
sys.exit(bad > 0)
