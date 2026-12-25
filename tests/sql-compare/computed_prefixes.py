"""Random conditions on the first bytes of texts and computed texts, on what they contain, and on where it starts, against DuckDB:
python3 tests/sql-compare/computed_prefixes.py BIN SEED N
With `speed` for SEED it times them on N million rows instead."""
import os, random, subprocess, sys, tempfile, time, duckdb

BIN, SEED, N = sys.argv[1], sys.argv[2], int(sys.argv[3])
speed = SEED == "speed"
rnd = random.Random(7 if speed else int(SEED))
db = duckdb.connect()
dir = tempfile.mkdtemp()
path = os.path.join(dir, "t.parquet")
rows = N * 1_000_000 if speed else 60_000
db.sql(f"""copy (select i, case when i % 5 = 0 then 'http' else 'https' end || '://ex.' || (case when i % 3 = 0 then 'com' else 'org' end) || '/' || i || '?q=' || i % 7 url,
  'Name ' || i % 2000 r,
  case i % 11 when 0 then null when 1 then '' when 2 then 'é' || i when 3 then 'aé' || i % 50 else substr(md5(i::text), 1, i % 20) end u
  from range({rows}) x(i)) to '{path}' (format parquet, row_group_size {200_000 if speed else 9_000})""")


def ours(q, out=None):
    q = q if out is None else f"copy ({q}) to '{out}' (format parquet)"
    start = time.time()
    p = subprocess.run([BIN, "--no-init", "--workers", "4", q], capture_output=True, text=True)
    return p.returncode, p.stderr, time.time() - start


def text(depth=0):
    c = rnd.choice(["url", "r", "u", "u"])
    if depth < 2 and rnd.random() < 0.3:
        c = text(depth + 1)
    return rnd.choice([
        f"lower({c})", f"upper({c})", f"reverse({c})", f"replace({c}, 'e', 'zz')", f"substr({c}, {rnd.randint(1, 9)})", f"{c} || r",
        f"'aé' || {c}", f"concat({c}, '-', i % 90)", f"coalesce(nullif({c}, 'Name 5'), u)", f"split_part({c}, '/', 3)", f"trim({c})",
        f"case when i % 2 = 0 then {c} else r end"])


def heads():
    """Several prefixes or ranges of a stored column, which are looked for in its pages."""
    c = rnd.choice(["u", "u", "url", "r"])
    part = lambda: rnd.choice(["", "a", "b", "0", "9", "aé", "é", "\x01", "f7"]) + rnd.choice(["", "", "1", "e", "é1", "c4", "0a9"])
    parts = [part() for _ in range(rnd.randint(2, 7))]
    size = rnd.randint(1, 3)
    return rnd.choice([
        f"substr({c}, 1, {size}) in ({', '.join(repr(p[:size]) for p in parts)})",
        "(" + " or ".join(f"{c} like '{p}%'" for p in parts) + ")",
        "(" + " or ".join(f"({c} >= '{min(p, q)}' and {c} < '{max(p, q)}')" for p, q in zip(parts, parts[1:])) + ")",
        "(" + " or ".join(f"{c} >= '{p}'" if i else f"{c} < '{p}'" for i, p in enumerate(parts[:2])) + ")"]), rnd.choice([c, "r"])


def condition():
    if rnd.random() < 0.3:
        return heads()
    t = text()
    part = rnd.choice(["a", "aé", "é", "name 1", "NAME 1", "https", "https://ex.c", "5", "ex", "Name 199", "zz", "", "-7", "?", "e", "%", "_", "?q=5"])
    within = rnd.choice([t, t, "url", "u", "r"])
    return rnd.choice([
        f"{t} like '{part}%'", f"starts_with({t}, '{part}')", f"{t} not like '{part}%'", f"strpos({t}, '{part}') > {rnd.randint(0, 3)}",
        f"strpos({t}, '{part}') = {rnd.randint(0, 12)}", f"position('{part}' in {t}) < 4",
        f"contains({within}, '{part}')", f"not contains({within}, '{part}')", f"{within} like '%{part}%'", f"{within} not like '%{part}%'",
        f"{within} like '%{part}'", f"strpos({within}, '{part}') {rnd.choice(['> 0', '= 0', '>= 1', '< 1', '<> 0', '!= 1', '<= 0'])}",
        f"not (strpos({within}, '{part}') > 0)", f"contains({within}, '{part}') is not true"]), t


if speed:
    db.sql("set threads = 4")
    for c in ["lower(url) like 'https%'", "replace(url, 'ex', 'zz') like 'http%'", "starts_with(upper(url), 'HTTPS')", "u || r like 'ab%'",
              "strpos(url, '?') > 0", "contains(url, '?')", "url like '%?%'", "contains(u, '%')", "concat(r, '-', i) like '%-77'"]:
        q = f"select count(*) from '{path}' where {c}"
        mine = min(ours(q)[2] for _ in range(5))
        theirs = []
        for _ in range(5):
            start = time.time()
            db.sql(q).fetchall()
            theirs.append(time.time() - start)
        print(f"{c:42} {mine * 1000:6.0f} ms, DuckDB {min(theirs) * 1000:6.0f} ms")
    sys.exit()

bad = 0
for k in range(N):
    (a, t), (b, _) = condition(), condition()
    q = rnd.choice([
        f"select count(*) n, min(i) lo, max(i) hi from '{path}' where {a} {rnd.choice(['and', 'or'])} {b}",
        f"select {t} x, count(*) n, count(*) filter ({b}) m from '{path}' where {a} group by 1 order by 1, 2, 3 limit 500",
        f"select {a} x, {b} y, count(*) n, count(distinct {t}) m from '{path}' group by 1, 2 order by 1, 2",
        f"select strpos({t}, '?') x, strpos({t}, '?') > 0 y, count(*) n from '{path}' where strpos({t}, '?') > 0 or {b} group by strpos({t}, '?') order by 1",
        f"select i, {t} x, {b} y from '{path}' where {a} order by i limit 300"])
    out = os.path.join(dir, "o.parquet")
    code, err, _ = ours(q, out)
    want = db.sql(q).fetchall()
    if code or db.sql(f"from '{out}'").fetchall() != want:
        bad += 1
        print("BAD", q, err[:300])
print(f"seed {SEED}: {N} queries, {bad} wrong")
sys.exit(bad > 0)
