"""UPDATE, MERGE and DELETE of more rows than a row group holds, by random statements, compared with DuckDB.

    changes_large.py ICEBLOOD [SEED [ROUNDS [ROWS]]]

New versions of rows are encoded while the query runs, or taken from an answer that may be on disk, in pieces. Which it is
depends on the table's version, its partitions, the branches of a MERGE, RETURNING and the memory limit, so each round draws
them all. Statements that fail after row groups were written must leave no file, and rows of version 3 tables keep their ids.
"""
import json, os, random, shutil, subprocess, sys, tempfile
import duckdb

ice, seed, rounds, rows = os.path.abspath(sys.argv[1]), *[int(sys.argv[i]) if len(sys.argv) > i else d for i, d in ((2, 1), (3, 40), (4, 1_000_000))]
rnd = random.Random(seed)
home = tempfile.mkdtemp(prefix="changes_large")
db = duckdb.connect()
T = f"""select i as id, i * 7919 % 1000003 as k, (i % 100000)::decimal(15,2) / 100 as price, case when i % 7 = 0 then null else 'note ' || i % 1000 end as note, i % 3 as g from range({rows}) t(i)"""
# Every id of `s` once, a tenth of them past those of `t`, in no order. `twice` has two rows for some.
S = f"select (i * 48271 + 11) % {rows} + {rows // 10} as id, i % 977 as p, 'from ' || i % 77 as w from range({rows}) t(i)"
TWICE = f"select i % {rows * 3 // 4} as id, i as p from range({rows}) t(i)"
wrong = 0


def run(sql, *more):
    p = subprocess.run([ice, "--no-init", "--folder", home, "--temp", home, *more, sql], capture_output=True, text=True)
    return p.returncode, p.stdout, p.stderr


def must(sql):
    code, out, err = run(sql)
    if code: raise SystemExit(f"{sql[:80]}: {err[-400:]}")
    return out


def bad(what, *more):
    global wrong
    wrong += 1; print(what, *more, flush=True)


def files(t): return sorted(os.path.join(d, f) for d, _, fs in os.walk(f"{home}/{t}/data") for f in fs)


def named(t):
    """The data and delete files that the current snapshot has."""
    return sorted(set(json.loads(x)["p"].removeprefix("file://") for x in must(f"copy (select file_path as p from {t}.files) to '{home}/files.json' (format json)") and open(f"{home}/files.json")))


def digest(con, rel):
    cols = [c[0] for c in con.execute(f"describe select * from {rel}").fetchall()]
    return con.execute(f"select count(*), {', '.join(f'sum(hash(coalesce({c}::varchar, chr(126)))::hugeint % 1000000007), sum(hash(id, {c}::varchar)::hugeint % 1000000007)' for c in cols)} from {rel}").fetchone()


def same(what):
    must(f"copy (select * from t) to '{home}/now.parquet'")
    a, b = digest(db, "t"), digest(db, f"read_parquet('{home}/now.parquet')")
    if a != b: bad("DIFFERENT", what, "\n ", a, "\n ", b)


def cond(t): return rnd.choice(["true", f"{t}.k % 10 < {rnd.randint(1, 9)}", f"{t}.id >= {rnd.randint(0, rows)}", f"{t}.note is not null", f"{t}.g = 1", f"{t}.k % 1000 = 3"])


def statement():
    kind = rnd.choice(["update", "update", "update from", "delete", "delete using", "merge", "merge", "merge", "merge all"])
    if kind == "update": return f"update t set {rnd.choice(['price = price + 1', 'note = null', 'note = note || g, g = 7 - g', 'price = 0, k = k + 1'])} where {cond('t')}"
    if kind == "update from": return f"update t set price = s.p, note = s.w from s where t.id = s.id and {cond('t')}"
    if kind == "delete": return f"delete from t where {cond('t')}"
    if kind == "delete using": return f"delete from t using s where t.id = s.id and {cond('t')}"
    if kind == "merge all": return "merge into t using s on t.id = s.id when matched and t.g = 0 then delete when matched then update set price = s.p when not matched then insert (id, price, note) values (s.id, s.p, s.w) when not matched by source then update set note = 'alone'"
    whens = [rnd.choice([f"when matched and {cond('t')} then delete when matched then update set price = s.p, note = s.w", "when matched then update set price = t.price + s.p", "when matched then delete", f"when matched and {cond('t')} then update set note = 'm' || s.w"])]
    if rnd.random() < .5: whens.append("when not matched then insert (id, price, note) values (s.id, s.p, s.w)")
    if rnd.random() < .3: whens.append(rnd.choice([f"when not matched by source and {cond('t')} then delete", "when not matched by source then update set g = -1"]))
    return "merge into t using s on t.id = s.id " + " ".join(whens)


try:
    db.execute(f"create table t0 as {T}"); db.execute(f"create table s as {S}")
    must(f"create table s as {S}"); must(f"create table twice as {TWICE}")
    for n in range(rounds):
        version, part = rnd.choice([2, 3, 3]), rnd.choice(["", "", " partitioned by (bucket(4, id))", " partitioned by (bucket(60, id))"])
        memory = rnd.choice([[], ["--memory", "60"], ["--memory", "250"]])
        make = f"create or replace table t{part} with ('format-version' = '{version}') as {T}"
        must(make); db.execute("create or replace table t as from t0")
        if version == 3:
            ids = f"read_parquet({named('t')}, filename=true, file_row_number=true)"
            must(f"copy (select file_path as p, first_row_id as f from t.files) to '{home}/first.parquet'")
            db.execute(f"create or replace table was as select d.id, f.f + d.file_row_number as row from {ids} d join read_parquet('{home}/first.parquet') f on replace(f.p, 'file://', '') = d.filename")
        what = f"round {n}, version {version}{part} {' '.join(memory)}"
        ran = []
        for _ in range(2):
            q = statement(); ran.append(q)
            mode = rnd.choice(["", "", "", " returning t.id"])
            code, out, err = run(q + mode, *memory)
            if code: bad("FAILED", what, q + mode, "\n ", err.strip()[-300:]); break
            count = db.execute(q).fetchone()[0]
            got = len([x for x in out.splitlines() if x and "time_us" not in x]) - 1 if mode else int([x for x in out.splitlines() if x.strip().isdigit()][-1])
            if got != count: bad("COUNT", what, q + mode, got, count)
            same(f"{what}: {q}{mode}")
        lost = set(files("t")) ^ set(named("t"))
        # Files of rows that all went away stay for the older snapshots.
        if [f for f in lost if not os.path.exists(f)]: bad("NO FILE", what, lost)
        if version == 3:
            kept = [f for f in named("t") if f.endswith(".parquet")]
            has = [f for f in kept if db.execute(f"select count(*) from parquet_schema('{f}') where name = '_row_id'").fetchone()[0]]
            if has:
                off, none = db.execute(f"select count(*) filter (where d._row_id <> was.row), count(*) filter (where d._row_id is null) from read_parquet({has}) d join was using (id)").fetchone()
                # A row that was deleted and inserted again is a new one, which has no id here.
                if off or none and not any("delete" in q for q in ran): bad("ROW IDS", what, off, none, ran)

    for version, part in ((2, ""), (3, ""), (2, " partitioned by (bucket(4, id))")):
        what = f"version {version}{part}"
        for memory in ([], ["--memory", "60"]):
            must(f"create or replace table t{part} with ('format-version' = '{version}') as {T}")
            before = files("t")
            for q in ("merge into t using twice s on t.id = s.id when matched then update set price = s.p",
                      f"update t set price = case when k = {rows // 2 * 7919 % 1000003} then error('late') else 1 end",
                      f"merge into t using s on t.id = s.id when matched and s.p = 976 then error 'no' when matched then update set price = 1"):
                code, _, err = run(q, *memory)
                if not code: bad("NOT REFUSED", what, q)
                if files("t") != before: bad("FILES LEFT", what, memory, q, len(files("t")) - len(before)); before = files("t")
            code, out, err = run("update t set price = s.p from twice s where t.id = s.id", *memory)
            if code: bad("FAILED", what, "update from twice", err[-300:]); continue
            must(f"copy (select * from t) to '{home}/now.parquet'")
            # Any of a row's two new values is right, but there must be one of them, and one row.
            got = db.execute(f"select count(*), count(distinct id), count(*) filter (where id < {rows * 3 // 4} and price::int not in (id, id + {rows * 3 // 4})) from read_parquet('{home}/now.parquet')").fetchone()
            if got != (rows, rows, 0) or f"\n{rows * 3 // 4}\n" not in out: bad("TWICE", what, memory, got, out)
            left = set(files("t")) - set(named("t")) - set(before)
            if left: bad("FILES LEFT", what, memory, "update from twice", left)
finally:
    shutil.rmtree(home)
print(f"{rounds} rounds, {wrong} wrong")
sys.exit(wrong > 0)
