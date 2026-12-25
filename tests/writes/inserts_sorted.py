"""Inserts with ORDER BY, whose rows must be in the data files in that order, compared with DuckDB.

    inserts_sorted.py ICEBLOOD [SEED [ROUNDS [ROWS]]]

Each round makes a Parquet file of columns of all kinds, some with nulls, and inserts its rows sorted by random keys.
The files are then read in the order of their names: the keys must come as DuckDB sorts them, and the rows must be the same.
In a table with partitions that holds for the files of each.
From about a million rows on, rows are brought near their neighbours before they are written (exec/cluster.blood).
"""
import glob, random, shutil, subprocess, sys, tempfile
import duckdb

ice, seed, rounds, rows = sys.argv[1], *[int(sys.argv[k]) if len(sys.argv) > k else d for k, d in ((2, 1), (3, 6), (4, 1_500_000))]
rnd, db = random.Random(seed), duckdb.connect()
COLUMNS = {
    "id": ("bigint", "i"),
    "few": ("int", "(h % 9)::int"),
    "many": ("bigint", "h - 4611686018427387904"),
    "gaps": ("int", "case when h % 5 = 0 then null else (h % 100000)::int end"),
    "wide": ("decimal(38,2)", "case when h % 7 = 0 then null else (h::decimal(38,2) * 1000000000 * (case when h % 2 = 0 then 1 else -1 end))::decimal(38,2) end"),
    "real": ("double", "case when h % 11 = 0 then null else (h % 1000003) / 7.0 - 50000 end"),
    "day": ("date", "date '1990-01-01' + (h % 5000)::int"),
    "tag": ("varchar", "case when h % 13 = 0 then null else 'tag ' || (h % 40) end"),
    "note": ("varchar", "case when h % 17 = 0 then null else 'note ' || h || repeat('x', (h % 20)::int) end"),
    "twice": ("varchar", "'text ' || (h % (n // 2 + 1))"),
    "yes": ("boolean", "case when h % 19 = 0 then null else h % 2 = 0 end"),
}
dir = tempfile.mkdtemp(prefix="iceblood-sorted-")
bad = 0
for round in range(rounds):
    n = rnd.choice([rows, rows, rows // 40, 1000])
    # Rows in no order, or nearly in the order of some keys already.
    h = rnd.choice([f"hash(i + {rnd.randrange(1000)}) >> 2", f"(hash(i // 50 + {seed}) >> 2)", "i * 1000"])
    db.execute(f"copy (select {', '.join(f'({e})::{t} as {c}' for c, (t, e) in COLUMNS.items())} from (select i, {n} as n, ({h})::bigint as h from range({n}) r(i))) to '{dir}/in.parquet' (format parquet)")
    keys = rnd.sample([c for c in COLUMNS if c != "id"], rnd.choice([1, 1, 2, 3]))
    by = [f"{k} {rnd.choice(['asc', 'desc'])} nulls {rnd.choice(['first', 'last'])}" for k in keys]
    # With small files several of them grow at once, if there is memory for them.
    memory = rnd.choice([12000, 4000, 300, 120])
    size = rnd.choice([0, 100_000, 3_000_000, 20_000_000])
    small = f" with ('write.target-file-size-bytes' = '{size}')" if size else ""
    split = rnd.choice(["", "", " partitioned by (few)", " partitioned by (bucket(16, id))", " partitioned by (month(day), yes)"])
    sql = f"create table t ({', '.join(f'{c} {t}' for c, (t, _) in COLUMNS.items())}){split}{small}; insert into t select * from '{dir}/in.parquet' order by {', '.join(by)}"
    p = subprocess.run([ice, "--no-init", "--folder", dir, "--memory", str(memory), sql], capture_output=True, text=True)
    what = f"{n} rows, {memory} MB, files of {size} bytes, order by {', '.join(by)}{split}"
    if p.returncode:
        sys.exit(f"{what}\n{p.stderr}")
    files = sorted(glob.glob(f"{dir}/t/data/**/*.parquet", recursive=True))
    subprocess.run([ice, "--no-init", "--folder", dir, f"copy (select replace(file_path, 'file://', '') as file_path, {'partition::varchar' if split else repr('')} as home from t.files) to '{dir}/homes.parquet' (format parquet)"], capture_output=True, check=True)
    db.execute(f"create or replace temp table homes as select file_path, coalesce(home, '') as home from '{dir}/homes.parquet'")
    db.execute(f"create or replace temp table got as select row_number() over (order by filename, file_row_number) as place, home, * exclude (filename, file_row_number, file_path, home) from read_parquet({files}, filename=true, file_row_number=true) join homes on filename = file_path")
    count = db.execute("select count(*) from got").fetchone()[0]
    # The keys in the files against the keys that DuckDB sorts.
    source = f"'{dir}/in.parquet'" if not split else "got"
    home = "'' as home" if not split else "home"
    each = "" if not split else "partition by home "
    wrong = db.execute(f"""select count(*) from (select {', '.join(keys)}, {home}, row_number() over ({each}order by place) as place from got) a full join
        (select {', '.join(keys)}, {home}, row_number() over ({each}order by {', '.join(by)}) as place from {source}) b using (home, place)
        where {' or '.join(f'a.{k} is distinct from b.{k}' for k in keys)}""").fetchone()[0]
    apart = db.execute(f"select count(*) from (select {', '.join(COLUMNS)} from got except all select * from '{dir}/in.parquet')").fetchone()[0]
    ok = count == n and wrong == 0 and apart == 0
    bad += not ok
    print("ok  " if ok else f"BAD {count} rows, {wrong} keys out of place, {apart} rows that weren't there:", what, flush=True)
    shutil.rmtree(f"{dir}/t")
shutil.rmtree(dir)
print(f"seed {seed}: {rounds} rounds, {bad} bad")
sys.exit(bad > 0)
