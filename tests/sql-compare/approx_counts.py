"""approx_counts.py ICEBLOOD [SEED] [QUERIES]: approx_count_distinct by group against DuckDB's exact count(DISTINCT).

Up to 512 values a group must be counted exactly, and more within 10%, 6 standard deviations of a sketch with 4096 registers. Keys have from
one to thousands of values, so that some queries take sketches and some exact counts. With nulls, FILTER, CASE, ROLLUP, HAVING, unions, two
in one query, other aggregates beside them, and a small memory limit.
"""
import csv, io, os, random, subprocess, sys, tempfile
import duckdb

BIN, SEED, COUNT = os.path.abspath(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else 1, int(sys.argv[3]) if len(sys.argv) > 3 else 60
rnd = random.Random(SEED)
pick = rnd.choice
con = duckdb.connect()


def near(got, want):
    if got == want or got in ("", "NULL") and want is None:
        return True
    try:
        x, y = float(got), float(want)
    except (TypeError, ValueError):
        return False
    return y > 512 and abs(x - y) <= 0.1 * y


with tempfile.TemporaryDirectory() as d:
    n, h = pick([3000, 200000, 400000, 1500000]), lambda q: f"(hash(i * {rnd.randrange(1, 9999, 2)}) % {q})"
    con.execute(f"""COPY (SELECT i, {h(pick([1, 7, 90]))}::BIGINT AS g, {h(pick([700, 5000, 60000]))}::INTEGER AS many, 'k' || {h(40)} AS name, DATE '2024-01-01' + {h(300)}::INTEGER AS day,
        {h(1 << 40)}::BIGINT AS a, CASE WHEN {h(3)} <> 0 THEN {h(9000)}::INTEGER END AS b, {h(300)}::BIGINT AS few, CASE WHEN {h(5)} <> 0 THEN 'text ' || {h(30000)} END AS s, {h(20000)}::DOUBLE / 4 - 100 AS d,
        {h(1 << 50)}::HUGEINT * 1000000007 * 4096 AS w, CASE WHEN {h(9)} < 0 THEN 1 END AS none FROM range({n}) r(i)) TO '{d}/t.parquet' (ROW_GROUP_SIZE {pick([20000, 122880])})""")
    bad = 0
    for _ in range(COUNT):
        t = f"'{d}/t.parquet'"
        src = pick([t, t, t, f"(SELECT * FROM {t} WHERE i % 3 = 1)", f"(SELECT * FROM {t} UNION ALL SELECT * FROM {t})", f"(SELECT * FROM {t} WHERE i < 0)"])
        by = pick([["g"], ["g"], ["name"], ["day"], ["many"], ["g", "name"], ["day", "g"], ["i % 5"], ["few"], ["date_trunc('month', day)"]])
        aggs = []
        for _ in range(pick([1, 1, 2, 3])):
            x, c = pick(["a", "a", "b", "few", "s", "d", "w", "none", "i", "day", "a % 100000"]), f"i % {pick([2, 40])} = 0"
            aggs.append(pick([f"approx_count_distinct({x})", f"approx_count_distinct({x})", f"approx_count_distinct({x}) FILTER (WHERE {c})", f"approx_count_distinct(CASE WHEN {c} THEN {x} END)"]))
        aggs += pick([[], ["count(*)"], ["sum(few)", "max(s)"], ["count(DISTINCT few)"]])
        keys = ", ".join(by)
        # Compared by group, so the counts themselves don't sort or cut the rows.
        end = pick([f"GROUP BY {keys}"] * 4 + [f"GROUP BY ROLLUP ({keys})", f"GROUP BY {keys} HAVING count(*) > 10", f"GROUP BY {keys} ORDER BY {keys} LIMIT 9"])
        sql = f"SELECT {keys}, grouping({by[0]}) AS z, {', '.join(aggs)} FROM {src} q {end}" if "ROLLUP" in end else f"SELECT {keys}, {', '.join(aggs)} FROM {src} q {end}"
        opts = pick([[], [], ["--workers", "1"], ["--memory", "3"]])
        p = subprocess.run([BIN, "--no-init", *opts, sql], capture_output=True, text=True, timeout=120)
        k = len(by) + ("ROLLUP" in end)
        got = {tuple(r[:k]): r[k:] for r in list(csv.reader(io.StringIO(p.stdout)))[1:]}
        rows = con.execute(sql.replace("approx_count_distinct(", "count(DISTINCT ")).fetchall()
        text = lambda v: "NULL" if v is None else str(v)
        want = {tuple(text(v) for v in r[:k]): [v if v is None else str(v) for v in r[k:]] for r in rows}
        off = [(g, got.get(g), r) for g, r in want.items() if g not in got or not all(near(x, y) for x, y in zip(got[g], r))]
        if p.returncode or off or len(got) != len(want):
            bad += 1
            print("BAD", sql, opts, len(got), len(want), off[:3], p.stderr[-300:], sep="\n  ", flush=True)
print(f"{COUNT} queries, {bad} bad")
sys.exit(bad > 0)
