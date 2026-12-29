"""Rows of VALUES against DuckDB: constants of all types, lists and structs, computed cells, in a query and in a table.
usage: literal_rows.py ICEBLOOD SEED N"""
import csv, io, random, subprocess, sys, tempfile
import duckdb

binary, seed, n = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])

R = random.Random(seed)
r = lambda a, b: R.randint(a, b)
day = lambda: f"{r(1, 3000):04}-{r(1, 12):02}-{r(1, 28):02}"
clock = lambda: f"{r(0, 23):02}:{r(0, 59):02}:{r(0, 59):02}.{r(0, 999999):06}"
word = lambda: "".join(R.choice("ab c',é%\\") for _ in range(r(0, 6))).replace("'", "''")

CELLS = {
    "bigint": lambda: R.choice([str(r(-9, 9)), str(r(-2**63 + 1, 2**63 - 1)), f"{r(1, 9)} + {r(1, 9)}"]),
    "integer": lambda: str(r(-2**31, 2**31 - 1)),
    "utinyint": lambda: str(r(0, 255)),
    "hugeint": lambda: R.choice([str(r(-9, 9)), str(r(-2**126, 2**126))]),
    "uhugeint": lambda: R.choice([str(r(0, 9)), str(r(0, 2**127))]),
    "double": lambda: R.choice([f"{r(-99, 99)}.{r(0, 99)}", "'nan'", "'-inf'", "-0.0", f"{r(1, 9)}e{r(-300, 300)}", str(r(-9, 9))]),
    "float": lambda: R.choice([str(r(-99, 99) / 4), "'nan'", "'inf'"]),
    "decimal(10,2)": lambda: R.choice([f"{r(-999, 999)}.{r(0, 99):02}", str(r(-99, 99)), f"{r(0, 9)}.{r(0, 9)}"]),
    "decimal(38,5)": lambda: R.choice([f"{r(-10**30, 10**30)}.{r(0, 9)}", f"{r(0, 9)}.{r(0, 9)}"]),
    "boolean": lambda: R.choice(["true", "false", f"{r(0, 9)} > 4"]),
    "varchar": lambda: R.choice([f"'{word()}'", f"concat('{word()}', {r(0, 9)})", f"upper('{word()}')"]),
    "blob": lambda: R.choice(["'a\\x00\\xFFb'", f"'x{r(0, 99)}'", "''"]) + "::blob",
    "bit": lambda: f"'{r(1, 2**20):b}'::bit",
    "uuid": lambda: f"'{r(0, 2**32 - 1):08x}-0000-4000-8000-{r(0, 2**48 - 1):012x}'::uuid",
    "date": lambda: f"'{day()}'::date",
    "timestamp": lambda: R.choice([f"'{day()} {clock()}'::timestamp", f"'{day()}'::timestamp + interval '{r(1, 99)}' hour"]),
    "timestamptz": lambda: f"'{day()} {clock()}+0{r(0, 9)}'::timestamptz",
    "timestamp_ns": lambda: f"'{r(1700, 2200)}-01-01 {clock()}'::timestamp_ns",
    "time": lambda: f"'{clock()}'::time",
    "interval": lambda: f"interval '{r(-99, 99)}' {R.choice(['day', 'month', 'second'])}",
}


def cell(kind):
    if isinstance(kind, str):
        x = CELLS[kind]()
        return "null" if R.random() < 0.15 else f"({x})::{kind}" if R.random() < 0.3 else x
    if R.random() < 0.1:
        return "null"
    if kind[0] == "union":
        return typed(R.choice(kind[1])[1])
    if kind[0] == "list":
        return "[" + ", ".join(typed(kind[1]) for _ in range(r(0, 3))) + f"]::{name(kind)}"
    return "{" + ", ".join(f"'{f}': {typed(k)}" for f, k in kind[1]) + "}"


def typed(kind):
    return f"({cell(kind)})::{name(kind)}"


def name(kind):
    if isinstance(kind, str):
        return kind
    return name(kind[1]) + "[]" if kind[0] == "list" else kind[0] + "(" + ", ".join(f"{f} {name(k)}" for f, k in kind[1]) + ")"


def some_kind(depth=0):
    x = R.random()
    if depth < 2 and x < 0.15:
        return ("list", some_kind(depth + 1))
    if depth < 2 and x < 0.2:
        return ("union", [(f, k) for f, k in zip("xyz", R.sample(["bigint", "varchar", "date", "boolean"], r(2, 3)))])
    if depth < 2 and x < 0.3:
        return ("struct", [(f, some_kind(depth + 1)) for f in "xyz"[: r(1, 3)]])
    return R.choice(list(CELLS))


def duck(sql):
    c = duckdb.connect()
    c.execute("set timezone = 'UTC'")
    try:
        for s in sql[:-1]:
            c.execute(s)
        return [tuple(x) for x in c.execute(sql[-1]).fetchall()]
    except duckdb.Error as e:
        return str(e).splitlines()[0]


def ours(sql):
    with tempfile.TemporaryDirectory() as d:
        p = subprocess.run([binary, "--no-init", "--folder", d, "--mode", "csv"], input="set timezone = 'UTC';\n" + ";\n".join(sql) + ";", capture_output=True, text=True, timeout=60)
    if "rror" in p.stderr or p.returncode:
        return p.stderr.strip()
    out = list(csv.reader(io.StringIO(p.stdout)))
    at = max((i for i, x in enumerate(out) if x[:1] == ["i"]), default=0)
    return [tuple(x) for x in out[at + 1 :]]


bad = refused = failed = 0
for q in range(n):
    kinds = [some_kind() for _ in range(r(1, 4))]
    rows = [[str(i)] + [cell(k) for k in kinds] for i in range(R.choice([1, 2, 3, 20, 200]))]
    values = "values " + ", ".join("(" + ", ".join(x) + ")" for x in rows)
    names = ["i"] + [f"c{i}" for i in range(len(kinds))]
    # Both write their own text, so that only values differ.
    shown = ", ".join(["i"] + [f"coalesce({c}::{name(k)}::varchar, 'none') as {c}" for c, k in zip(names[1:], kinds)])
    asked = R.choice(["", f" where i % {r(2, 3)} = 0", f" where {names[1]} is not null"])
    storable = not any(t in name(k) for k in kinds for t in ("bit", "interval", "_ns"))
    if storable and R.random() < 0.5:
        sql = ["create table t (i bigint, " + ", ".join(f"{c} {name(k)}" for c, k in zip(names[1:], kinds)) + ")", f"insert into t {values}", f"select {shown} from t{asked} order by i"]
    else:
        sql = [f"select {shown} from ({values}) t({', '.join(names)}){asked} order by i"]
    want, got = duck(sql), ours(sql)
    if isinstance(want, str) or isinstance(got, str):
        if isinstance(want, str) and isinstance(got, str):
            failed += 1
        else:
            refused += 1
            print(f"ONE FAILS {q}\n  {';'.join(sql)[:700]}\n  duckdb {str(want)[:200]}\n  ours   {str(got)[:200]}")
        continue
    want = [tuple(str(x) for x in w) for w in want]
    if want != got:
        bad += 1
        pair = next(((a, b) for a, b in zip(want, got) if a != b), (len(want), len(got)))
        print(f"DIFFERS {q}\n  {';'.join(sql)[:700]}\n  duckdb {str(pair[0])[:300]}\n  ours   {str(pair[1])[:300]}")
print(f"{n} statements, {bad} differ, {refused} fail in one only, {failed} in both")
sys.exit(bad + refused > 0)
