"""Random groupings over files whose rows are sorted, clustered or scattered by their keys, against DuckDB.

GROUPING SETS, ROLLUP, CUBE and their products, with HAVING, FILTER, DISTINCT, ordered aggregates, windows and top-N over
the groups, and aggregates of aggregates. The table has many row groups, so sorted keys take the paths of streamed groups.

    python set_shapes.py BIN SEED N [--refused]
"""
import collections, csv, io, json, os, random, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
import duckdb

iceblood, seed, many = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
rnd = random.Random(seed)
place = tempfile.mkdtemp()
con = duckdb.connect()
con.execute("SET timezone = 'UTC'")
ROWS = 60000
con.execute(f"""CREATE TABLE t AS SELECT i::INTEGER AS id, (i // 7)::INTEGER AS run, (i // 9000)::INTEGER AS block, DATE '2024-01-01' + (i // 500)::INTEGER AS day,
    lpad((i // 40)::VARCHAR, 6, '0') AS code, (hash(i) % 5)::INTEGER AS few, (hash(i, 1) % 20000)::BIGINT * 1000003 AS wide, 'n' || (hash(i, 2) % 3000) AS name,
    CASE WHEN hash(i, 3) % 4 = 0 THEN NULL ELSE (hash(i, 4) % 6)::SMALLINT END AS gap, CASE WHEN i // 6000 % 2 = 0 THEN NULL ELSE 'z' || (i // 3000) END AS part,
    hash(i, 5) % 2 = 0 AS yes, CASE WHEN hash(i, 6) % 10 = 0 THEN NULL ELSE (hash(i, 7) % 100000)::DECIMAL(12, 2) / 100 END::DECIMAL(12, 2) AS price,
    CASE WHEN hash(i, 8) % 8 = 0 THEN NULL ELSE (hash(i, 9) % 1000)::DOUBLE / 8 END AS x, CASE WHEN hash(i, 10) % 6 = 0 THEN NULL ELSE 'text ' || (hash(i, 11) % 50) END AS s
    FROM range({ROWS}) r(i)""")
# One file with small row groups, and three files with rows of all keys in each.
con.execute(f"COPY (SELECT * FROM t ORDER BY id) TO '{place}/one.parquet' (ROW_GROUP_SIZE 4096)")
for k in range(3): con.execute(f"COPY (SELECT * FROM t WHERE id % 3 = {k} ORDER BY id) TO '{place}/three{k}.parquet' (ROW_GROUP_SIZE 6000)")

KEYS = ["run", "block", "day", "code", "few", "wide", "name", "gap", "part", "yes", "id // 100", "id % 3", "month(day)", "upper(part)", "wide % 1000", "date_trunc('week', day)", "s", "code[1:4]", "coalesce(part, name)", "id"]
SMALL = ["block", "few", "gap", "part", "yes", "id % 3", "month(day)", "upper(part)", "s"]


def call():
    over = " FILTER (" + rnd.choice(["WHERE yes", "WHERE few = 1", "WHERE x > 50", "WHERE s IS NULL", "WHERE id < 0", "WHERE price > 900"]) + ")" if rnd.random() < .3 else ""
    distinct = rnd.random()
    if distinct < .25: return f"{rnd.choice(['count', 'count', 'sum', 'min', 'avg'])}(DISTINCT {rnd.choice(['few', 'wide', 'run', 'gap', 'price', 'id'])}){over}"
    if distinct < .4: return f"count(DISTINCT {rnd.choice(['s', 'name', 'code', 'part', 'day', 'x', '(few, gap)', 'wide % 77'])}){over}"
    if distinct < .5: return rnd.choice([f"string_agg(DISTINCT s, ',' ORDER BY s)", "list(few ORDER BY id DESC)[1:3]", "string_agg(name, '/' ORDER BY wide, id)[1:40]", "first(name ORDER BY id)", "last(s ORDER BY id)", "arg_max(name, id)", "arg_min(price, (x, id))", "arg_max(id, id, 2)", "max(name, 3)", "min(wide, 2)"])
    return rnd.choice(["count(*)", "count(*)", "count(s)", "sum(few)", "sum(price)", "sum(x)", "avg(x)", "avg(price)", "min(day)", "max(name)", "min(s)", "max(wide)", "max(price)", "bool_and(yes)", "sum(wide)", "median(few)", "round(stddev(few), 6)", "bit_xor(wide)", "min(code)", "max(x)", "count(gap)", "quantile_disc(id, 0.3)", "sum(few * 2 + 1)", "sum(id) - sum(few)", "product(few % 2 + 1)", "histogram(few)", "max(id) - min(id)", "sum(price) / count(*)"])


def grouping():
    """The clause and its keys."""
    kind = rnd.randrange(9)
    if kind < 2:
        keys = rnd.sample(KEYS, rnd.choice([1, 1, 2, 3]))
        return ", ".join(keys), keys
    keys = rnd.sample(KEYS if rnd.random() < .5 else SMALL, rnd.choice([1, 2, 2, 3, 3, 4]))
    if kind < 4: return f"ROLLUP ({', '.join(keys)})", keys
    if kind == 4: return f"CUBE ({', '.join(keys[:3])})", keys[:3]
    if kind == 5 and len(keys) > 1: return f"{keys[0]}, {rnd.choice(['ROLLUP', 'CUBE'])} ({', '.join(keys[1:3])})", keys[:3]
    if kind == 6 and len(keys) > 2: return f"ROLLUP ({keys[0]}), CUBE ({keys[1]}, {keys[2]})", keys[:3]
    if kind == 7 and len(keys) > 2: return f"ROLLUP (({keys[0]}, {keys[1]}), {keys[2]})", keys[:3]
    sets = [rnd.sample(keys, rnd.randrange(len(keys) + 1)) for _ in range(rnd.randrange(1, 5))]
    used = [k for k in keys if any(k in s for s in sets)]
    return "GROUPING SETS (" + ", ".join("(" + ", ".join(s) + ")" for s in sets) + ")", used


def source():
    where = rnd.choice(["", "", "", " WHERE few < 3", " WHERE id BETWEEN 5000 AND 9000", " WHERE block IN (1, 4)", " WHERE id < 0", " WHERE part IS NOT NULL", " WHERE name LIKE 'n1%'", " WHERE day >= DATE '2024-02-10' AND yes", " WHERE run % 50 = 3"])
    return rnd.choice(["one", "one", "three"]), where


def query():
    file, where = source()
    clause, keys = grouping()
    calls = [call() for _ in range(rnd.randrange(1, 4))]
    names = [f"k{i}" for i in range(len(keys))]
    marks = [f"grouping({k})" for k in keys if clause != ", ".join(keys) and rnd.random() < .4]
    items = [f"{k} AS {n}" for k, n in zip(keys, names)] + [f"{c} AS c{i}" for i, c in enumerate(calls)] + [f"{m} AS g{i}" for i, m in enumerate(marks)]
    having = " HAVING " + rnd.choice(["count(*) > 3", "count(*) > 5000", "sum(few) > 20", "count(DISTINCT s) > 4", "count(DISTINCT name) > 30", "max(id) % 2 = 0", f"{calls[0]} IS NOT NULL", "min(x) < 3", "sum(price) > 1000 OR min(few) = 0", f"count({rnd.choice(['s', 'gap'])}) = count(*)"] + ([f"{keys[0]} IS NOT NULL", f"grouping({keys[0]}) = 1"] if keys and clause != ", ".join(keys) else [])) if rnd.random() < .4 else ""
    base = f"SELECT {', '.join(items)} FROM {{{file}}}{where} GROUP BY {clause}{having}"
    shape = rnd.randrange(10)
    if shape == 0: return f"SELECT count(*), {rnd.choice(['max', 'min', 'count'])}(c0), count(DISTINCT c0) FROM ({base})"
    if shape == 1 and names: return f"SELECT {names[0]}, count(*), max(c0) FROM ({base}) GROUP BY {names[0]}"
    if shape == 2 and names: return f"SELECT * FROM ({base}) WHERE {names[-1]} IS {rnd.choice(['', 'NOT '])}NULL"
    if shape == 3: return f"SELECT c0 FROM (SELECT c0 FROM ({base})) ORDER BY c0 {rnd.choice(['DESC', 'ASC'])} NULLS LAST LIMIT {rnd.choice([1, 5, 50])}"
    if shape == 4: return f"SELECT count(*), sum(rank) FROM (SELECT rank() OVER ({'PARTITION BY ' + names[0] if names else ''} ORDER BY c0) AS rank FROM ({base}))"
    if shape == 5 and names: return f"SELECT a.{names[0]}, count(*) FROM ({base}) a JOIN (SELECT DISTINCT {keys[0]} AS j FROM {{one}} WHERE few = 2) b ON a.{names[0]} = b.j GROUP BY ALL"
    if shape == 6: return f"SELECT DISTINCT c0 FROM ({base})"
    if shape == 7 and names: return f"{base} ORDER BY {', '.join(n + rnd.choice(['', ' DESC']) for n in names)}, {', '.join(str(i + 1) for i in range(len(names), len(items)))} LIMIT {rnd.choice([1, 10, 100])}"
    return base


def text(v):
    if isinstance(v, bool) or v is None: return str(v)
    if isinstance(v, (int, float)) and not isinstance(v, bool): return "0" if v == 0 else f"{float(v):.9g}"
    if isinstance(v, dict): return "{" + ", ".join(f"{k}: {text(x)}" for k, x in sorted(v.items())) + "}"
    if isinstance(v, list): return "[" + ", ".join(text(x) for x in v) + "]"
    try: return f"{float(v) + 0.0:.9g}"
    except ValueError: return v


def filled(sql):
    for name, files in (("one", f"'{place}/one.parquet'"), ("three", f"read_parquet('{place}/three*.parquet')")): sql = sql.replace("{" + name + "}", files)
    return sql


def answer(sql, c):
    kinds = [d[0] for d in c.execute(f"DESCRIBE {sql}").fetchall()]
    c.execute(f"SELECT to_json(COLUMNS(*)) FROM ({sql})")
    return collections.Counter(tuple(text(json.loads(v)) if v is not None else "None" for v in row) for row in c.fetchall())


def check(sql):
    full = filled(sql)
    flags = rnd.choice([[], [], ["--memory", "2"]]) if "BY id" not in sql else []
    ours = subprocess.run([iceblood, "--no-init", "--mode", "csv", *flags, f"SELECT to_json(COLUMNS(*)) FROM ({full})"], capture_output=True, text=True)
    try: theirs = answer(full, con.cursor())
    except Exception as e: return ("both refuse" if ours.returncode else "duckdb refuses"), sql, str(e)[:200]
    if ours.returncode: return "refused", sql, ours.stderr.strip()[:300]
    rows = [r for r in csv.reader(io.StringIO(ours.stdout))][1:]
    mine = collections.Counter(tuple("None" if v in ("", "NULL") else text(json.loads(v)) for v in r) for r in rows if r and not r[0].startswith("time_us"))
    if mine == theirs: return "equal", sql, ""
    return "differs", sql, f"{' '.join(flags)} {sum(mine.values())} rows, DuckDB {sum(theirs.values())}; only here {list((mine - theirs))[:3]}, only DuckDB {list((theirs - mine))[:3]}"


queries = [query() for _ in range(many)]
found = collections.Counter()
with ThreadPoolExecutor(4) as pool:
    for kind, sql, why in pool.map(check, queries):
        found[kind] += 1
        if kind == "differs" or kind != "equal" and "--refused" in sys.argv: print(f"-- {kind}: {why}\n{sql};")
print(dict(found))
subprocess.run(["rm", "-r", place])
sys.exit(1 if found["differs"] else 0)
