"""any_texts.py ICEBLOOD [SEED] [QUERIES]: any_value and first of strings, compared with DuckDB.

Which row they take is free, so one half of the queries takes columns that are the same in a whole group, maybe with nulls in between,
and compares the results. The other half takes any column and asks DuckDB whether each group really has the value it got, and whether a
null means that it has none.
"""
import os, random, subprocess, sys, tempfile
import duckdb

BIN, SEED, COUNT = os.path.abspath(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else 1, int(sys.argv[3]) if len(sys.argv) > 3 else 60
rnd = random.Random(SEED)
con = duckdb.connect()
con.execute(f"SELECT setseed({SEED % 100 / 100})")


def run(sql, *more):
    r = subprocess.run([BIN, "--no-init", "--workers", str(rnd.choice([1, 4])), *more, sql], capture_output=True, text=True, timeout=60)
    return sorted(r.stdout.replace("\t", ",").splitlines()[1:]) if r.returncode == 0 else r.stderr.strip()[:400]


with tempfile.TemporaryDirectory() as d:
    groups = rnd.choice([1, 5, 40, 90, 3000, 20000])
    # `same`: one text a group. `maybe`: that or null. `few`: from a dictionary. `long`: unique. `gone`: all of a group's, or none.
    con.execute(f"""CREATE TABLE t AS SELECT g, h, i, 'text ' || (g * 7919 % 1009) || repeat('é', g % 5) AS same, CASE WHEN random() < 0.7 THEN NULL ELSE 'g' || g END AS maybe,
        CASE WHEN random() < 0.2 THEN NULL ELSE 'w' || (random() * 30)::INTEGER END AS few, CASE WHEN random() < 0.2 THEN NULL ELSE 'https://example.com/' || i || repeat('/p', g % 7) END AS long,
        CASE WHEN g % 3 = 0 THEN NULL ELSE 'x' || g % 100 END AS gone, 'n' || g AS name
        FROM (SELECT (random() * {groups})::INTEGER AS g, (random() * 3)::INTEGER AS h, range AS i FROM range(60000)) {rnd.choice(['', 'ORDER BY g', 'ORDER BY i'])}""")
    con.execute(f"COPY t TO '{d}/t.parquet' (ROW_GROUP_SIZE {rnd.choice([5000, 20000, 100000])}{rnd.choice(['', ', DICTIONARY_SIZE_LIMIT 1'])})")
    src, bad = f"'{d}/t.parquet'", 0
    for k in range(COUNT):
        where = rnd.choice(["", "", " WHERE i % 5 = 1", " WHERE few LIKE 'w1%'", " WHERE i > 1000000"])
        if k % 2:
            col = rnd.choice(["same", "maybe", "gone", "upper(same)", "name", "maybe || '!'"])
            f = rnd.choice(["any_value"] + ["first"] * (not col.startswith("maybe")))
            agg = f"{f}({col})" + rnd.choice(["", "", " FILTER (WHERE h < 2)"] if f == "any_value" else [""])
            more = rnd.choice(["", ", count(*) AS n", ", count(maybe) AS n, max(name) AS m", ", any_value(name) AS o, min(few) AS m", f", count({col}) AS n"])
            inner = f"SELECT g, {agg} AS v{more} FROM {src}{where} GROUP BY g"
            sql = rnd.choice([inner, inner + ", h", f"SELECT v, count(*) AS n FROM ({inner}) GROUP BY v", f"SELECT {agg} AS v FROM {src} WHERE g = 2", inner + " HAVING count(*) > 2",
                              f"SELECT a.g, b.name FROM ({inner}) a JOIN (SELECT DISTINCT name, g FROM {src}) b ON a.v = b.name", f"SELECT g, v FROM ({inner}) ORDER BY g, v LIMIT 20", f"SELECT DISTINCT v FROM ({inner})"])
            got, want = run(sql, *rnd.choice([[], [], ["--memory", "60"]])), sorted(",".join("NULL" if v is None else str(v) for v in r) for r in con.execute(sql).fetchall())
            wrong = got != want
        else:
            col = rnd.choice(["few", "long", "lower(long)"])
            sql = f"SELECT g, any_value({col}) AS v, count({col}) AS n FROM {src}{where} GROUP BY g"
            got, want = run(sql), []
            wrong = isinstance(got, str)
            if not wrong:
                rows = [tuple(r.split(",")) for r in got]
                has = {}
                for g, v in con.execute(f"SELECT DISTINCT g, {col} FROM {src}{where}").fetchall():
                    has.setdefault(str(g), set()).add(v)
                want = [(g, v, n) for g, v, n in rows if g not in has or (None if v == "NULL" else v) not in has[g] or (v == "NULL") != (n == "0")]
                wrong = len(want) > 0 or len(rows) != len(has)
        if wrong:
            bad += 1
            print("DIFFERS", sql, got if isinstance(got, str) else [x for x in got if x not in want][:3], [x for x in want if x not in got][:3], sep="\n  ")
print(f"{COUNT} queries, {bad} bad")
sys.exit(bad > 0)
