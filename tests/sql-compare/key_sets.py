"""key_sets.py BIN SEED N [BIN2..]: random joins, IN and EXISTS, several of them on one column, whose keys reach the scan of a large Parquet table as
bitmaps, lists or Bloom filters: through projections, shared CTEs, unions, groupings and recursive queries, against DuckDB. Key ranges go up to 40 million,
as bitmaps over 2 million wide are copied, met and summarized by several workers. Makes its tables in a temporary directory."""
import random
import subprocess
import sys
import tempfile

import duckdb

binary, seed, count, others = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4:]
r = random.Random(seed)
db = duckdb.connect()
SPANS = [900, 70_000, 3_000_000, 40_000_000]
STEPS = [1, 1, 40, 700]  # Values are multiples of these, so that tables have many in common.

with tempfile.TemporaryDirectory() as d:
    def make(name, rows, sql, group=20_000):
        db.execute(f"COPY (SELECT {sql} FROM range({rows}) t(i)) TO '{d}/{name}.parquet' (ROW_GROUP_SIZE {group})")
        db.execute(f"CREATE VIEW {name} AS SELECT * FROM read_parquet('{d}/{name}.parquet')")

    db.execute(f"SELECT setseed({(seed % 100) / 100})")
    # Column k<s> has values up to SPANS[s], in about ascending order for odd s, with some nulls.
    keys = lambda rows: ", ".join(
        f"CASE WHEN random() < 0.02 THEN NULL ELSE {-17 * s} + ({f'(i * {span} // {rows}) + (random() * 50)::BIGINT' if s % 2 else f'(random() * {span})::BIGINT'}) // {STEPS[s]} * {STEPS[s]} END AS k{s}" for s, span in enumerate(SPANS))
    make("big", 400_000, f"i AS id, {keys(400_000)}, (random() * 1000)::INTEGER AS v")
    sides = []
    for n, rows in enumerate([3, 400, 9_000, 120_000]):
        make(f"side{n}", rows, f"i AS id, {keys(rows)}, (random() * 1000)::INTEGER AS v")
        sides.append(f"side{n}")

    def side():
        t, c = r.choice(sides), r.randrange(4)
        return f"(SELECT k{c} AS k FROM {t} WHERE {r.choice(['true', f'v < {r.choice([20, 300, 900])}', f'k{r.randrange(4)} > {r.choice([100, 30_000, 2_000_000])}'])})", c

    def filters(alias, k):
        out = []
        c = r.randrange(4)
        for i in range(k):
            s, own = side()
            if r.random() < 0.3:
                c = r.randrange(4)
            col = f"{alias}.k{c if r.random() < 0.6 else own}"
            out.append(r.choice([f"{col} IN {s}", f"EXISTS (FROM {s} x{i} WHERE x{i}.k = {col})", f"{col} + 1 IN {s}", f"{col} IN {s}", f"{col} NOT IN (SELECT k FROM {s} WHERE k IS NOT NULL)"]))
        return " AND ".join(out) or "true"

    def query():
        form, few = r.randrange(6), r.randint(1, 3)
        joins, on = "", r.randrange(4)
        for i in range(r.randint(1, 3)):
            s, own = side()
            joins += f" {r.choice(['JOIN', 'JOIN', 'LEFT JOIN'])} (SELECT DISTINCT k FROM {s}) j{i} ON j{i}.k = b.k{on if r.random() < 0.7 else own}"
        joined = f"SELECT b.* FROM big b{joins} WHERE {filters('b', r.randint(0, 2))}"
        total = "count(*), sum(v), min(k0), max(k1), sum(k2), sum(k3), count(DISTINCT id)"
        if form < 2:
            return f"SELECT {total} FROM ({joined})"
        if form == 2:
            return f"WITH c AS (SELECT k1, k3, k2, k0, id, v FROM big b WHERE {filters('b', 1)}) SELECT (SELECT count(*) FROM c b WHERE {filters('b', few)}), (SELECT sum(v) FROM c b WHERE {filters('b', few)})"
        if form == 3:
            return f"SELECT {total} FROM (SELECT * FROM big UNION ALL SELECT * FROM side3) b WHERE {filters('b', few)}"
        if form == 4:
            c = r.randrange(4)
            return f"SELECT count(*), sum(n), sum(g.k) FROM (SELECT k{c} AS k, count(*) AS n FROM big GROUP BY 1) g JOIN {side()[0]} x ON x.k = g.k"
        c, e = r.choice([2, 3]), r.randrange(4)
        turns = r.choice([3, 12])
        return (f"WITH RECURSIVE w(k, n) AS (SELECT k{c}, 0 FROM side1 WHERE k{c} IS NOT NULL UNION SELECT b.k{c}, w.n + 1 FROM w JOIN big b ON b.k{c} BETWEEN w.k AND w.k AND b.k{c} = w.k "
                f"WHERE w.n < {turns} AND {filters('b', 1)}) SELECT count(*), sum(k), max(n) FROM w")

    views = "".join(f"CREATE TEMP VIEW {t} AS SELECT * FROM read_parquet('{d}/{t}.parquet');\n" for t in ["big", *sides])
    queries = [query() for _ in range(count)]
    wrong = 0
    want = [[str(v) if v is not None else "NULL" for row in db.execute(q).fetchall() for v in row] for q in queries]
    for b in [binary, *others]:
        for more in ([], ["--memory", "600"]):
            for at in range(0, count, 20):
                p = subprocess.run([*b.split(), "--no-init", "--workers", "4", *more, views + ";\n".join(f"SELECT 'q{at + i}', * FROM ({q})" for i, q in enumerate(queries[at:at + 20])) + ";"], capture_output=True, text=True)
                got = {line.split(",")[0]: line.strip().split(",")[1:] for line in p.stdout.splitlines() if line.startswith("q")}
                for i in range(at, min(at + 20, count)):
                    if got.get(f"q{i}") != want[i]:
                        wrong += 1
                        print(f"{b} {' '.join(more)}: got {got.get(f'q{i}')}, want {want[i]}\n  {queries[i]}\n  {p.stderr[-300:] if f'q{i}' not in got else ''}")
    print(f"{count} queries, {sum(w[0] not in ('0', 'NULL') for w in want)} with rows, {wrong} wrong")
sys.exit(wrong > 0)
