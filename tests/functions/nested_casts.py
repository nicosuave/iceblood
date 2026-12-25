"""nested_casts.py BIN SEED N [OLDER]: CAST and TRY_CAST of columns between all types, plain and inside lists, structs, maps, JSON and
VARIANT, in several time zones, against DuckDB. With OLDER, a build from before a change, only what that one had right is counted as bad."""
import csv, io, os, random, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
import duckdb

BINS = [os.path.abspath(b) for b in [sys.argv[1], *sys.argv[4:]]]
SEED, N = int(sys.argv[2]), int(sys.argv[3])
R = random.Random(SEED)
C = R.choice
csv.field_size_limit(1 << 30)
VALUES = {
    "tinyint": ["-128", "0", "1", "127"], "smallint": ["-32768", "300", "7"], "integer": ["-2147483648", "0", "5", "70000"],
    "bigint": ["9223372036854775807", "-5", "3", "5000000000"], "hugeint": ["170141183460469231731687303715884105727", "-1", "12"],
    "utinyint": ["255", "0", "9"], "usmallint": ["65535", "4"], "uinteger": ["4294967295", "2"], "ubigint": ["18446744073709551615", "9223372036854775808", "1"],
    "float": ["1.5", "-0.25", "3e38", "'nan'", "'inf'"], "double": ["1e300", "2.5", "3.5", "-7", "0.1", "'-inf'"],
    "decimal(5,2)": ["999.99", "-1.25", "2.5", "0"], "decimal(18,3)": ["123456789012345.678", "1.5", "-2"], "decimal(38,10)": ["1234567890123456789012345678.0123456789", "0.5"],
    "boolean": ["true", "false"], "date": ["'2024-02-29'", "'1969-12-31'", "'0001-01-01'"], "time": ["'02:30:00'", "'23:59:59.999999'"],
    "timestamp": ["'2024-07-01 02:30:00.6'", "'1969-12-31 23:59:59.999999'", "'2024-03-10 02:30:00'"], "timestamptz": ["'2024-07-01 02:30:00-04'", "'1950-01-01 00:00:00+00'"],
    "timestamp_s": ["'2024-07-01 02:30:00'"], "timestamp_ms": ["'2024-07-01 02:30:00.125'"], "interval": ["'1 month 2 days'", "'25 hours'"], "timetz": ["'12:00:00+01:30'"],
    "uuid": ["'0b5b1a2e-1111-4222-8333-444455556666'"], "blob": ["'ab'", "'\\xAA'"], "bit": ["'0101'", "'00000001'"],
    "varchar": ["'12'", "'-3.7'", "' 5 '", "'true'", "'2024-02-29'", "'2024-07-01 02:30:00'", "'02:30:00'", "'a b'", "''", "'1e400'", "'[1, 2]'", "'[\"1\", null]'", "'{\"a\": 1}'", "'{''a'': x}'", "'null'", "'99999999999999999999'", "'\"q\"'"],
    "json": ["'1'", "'\"12\"'", "'[127, 128]'", "'[1.5, null]'", "'{\"a\": 5, \"b\": \"x\"}'", "'null'", "'true'", "'[[1], []]'", "'\"2024-02-29\"'"],
}
PLAIN = list(VALUES)
db = duckdb.connect()
W = tempfile.TemporaryDirectory(prefix="nested-casts-")
# Not all are stored in Parquet as they are, so those are cast from text there.
def lit(t): return f"{C(VALUES[t])}::{t}"
def value(t, d):
    if R.random() < .12: return "null"
    if isinstance(t, str): return lit(t)
    if t[0] == "list": return "[" + ", ".join(value(t[1], d + 1) for _ in range(R.randrange(4))) + "]"
    if t[0] == "struct": return "{" + ", ".join(f"'{n}': {value(x, d + 1)}" for n, x in t[1]) + "}"
    ks = R.sample(VALUES[t[1]], R.randrange(min(3, len(VALUES[t[1]]) + 1)))
    return "map([" + ", ".join(f"{k}::{t[1]}" for k in ks) + "], [" + ", ".join(value(t[2], d + 1) for _ in ks) + "])"
def name(t):
    if isinstance(t, str): return t
    if t[0] == "list": return name(t[1]) + "[]"
    if t[0] == "struct": return "struct(" + ", ".join(f"{n} {name(x)}" for n, x in t[1]) + ")"
    return f"map({t[1]}, {name(t[2])})"
def some(d=2):
    r = R.random()
    if d == 0 or r < .4: return C(PLAIN)
    if r < .65: return ("list", some(d - 1))
    if r < .85: return ("struct", [(n, some(d - 1)) for n in R.sample(["a", "b", "c d"][:2], R.randrange(1, 3))])
    return ("map", C(["integer", "varchar", "bigint", "date", "double"]), some(d - 1))
def like(t):
    """A type of the same form with some parts changed, as others can't be cast at all."""
    if R.random() < .08: return C(["varchar", "json", "variant"])
    if isinstance(t, str): return C(PLAIN) if R.random() < .9 else "variant"
    if t[0] == "list": return ("list", like(t[1]))
    if t[0] == "struct": return ("struct", R.sample([(n, like(x)) for n, x in t[1]], len(t[1])))
    return ("map", C([t[1], "varchar", "bigint", "decimal(5,2)"]), like(t[2]))
def query():
    t = some(); rows = [value(t, 0) for _ in range(R.randrange(1, 5))] + (["null"] if R.random() < .3 else [])
    to, cast = like(t), C(["cast", "try_cast"])
    x = C(["x", "x", "x", "x::variant", "x::json", "x::variant::json", "x::varchar", f"x::{name(like(t))}"])
    one = f"{cast}({x} as {name(to)})"
    back = C([f"({one})::varchar", f"({one})::varchar", f"({one})::json::varchar", f"({one})::variant::varchar", f"({one})::variant::{name(to)}::varchar", f"({one}) is null"])
    return f"select i, {back} v from (values " + ", ".join(f"({i}, ({v})::{name(t)})" for i, v in enumerate(rows)) + f") t(i, x) {C(['', '', 'where i >= 0'])}"
def ours(b, zone, q):
    p = subprocess.run([b, "--no-init", *C([[], ["--workers", "1"]]), f"set timezone = '{zone}'; {q}"], capture_output=True, text=True, timeout=60)
    if p.returncode < 0 or "panic" in p.stderr: return "CRASH " + p.stderr[-200:]
    return None if p.returncode else sorted(r for r in csv.reader(io.StringIO(p.stdout)) if r and r[0].isdigit())
def shown(v): return "" if v is None else str(v).lower() if isinstance(v, bool) else str(v)
def alike(a, b):
    return a == b or a is not None and b is not None and len(a) == len(b) and all(x[0] == y[0] and (x[1] == y[1] or {x[1], y[1]} == {"", "NULL"}) for x, y in zip(a, b))
asked = []
for _ in range(N):
    q, zone = query(), C(["UTC", "UTC", "America/New_York", "Asia/Kathmandu"])
    try:
        db.execute(f"set timezone = '{zone}'")
        asked.append((q, zone, sorted([shown(v) for v in r] for r in db.execute(q).fetchall())))
    except duckdb.Error as e: asked.append((q, zone, None))
count = dict.fromkeys(["same", "differs", "refused by us", "refused by DuckDB", "refused by both", "crash"], 0)
bad = 0
def kind(got, want):
    if isinstance(got, str): return "crash"
    if got is None and want is None: return "refused by both"
    if got is None: return "refused by us"
    if want is None: return "refused by DuckDB"
    return "same" if alike(got, want) else "differs"
with ThreadPoolExecutor(3) as pool:
    for (q, zone, want), got in zip(asked, pool.map(lambda a: [ours(b, a[1], a[0]) for b in BINS], asked)):
        kinds = [kind(g, want) for g in got]
        count[kinds[0]] += 1
        worse = kinds[0] == "crash" or (kinds[0] != "same" and kinds[0] != "refused by DuckDB" and kinds[1] in ("same", "refused by both") if len(BINS) > 1 and kinds[0] != "refused by both" else kinds[0] == "differs")
        if worse: bad += 1; print("BAD", kinds, zone, q, "\n   DuckDB", str(want)[:300], "\n   ours  ", str(got)[:600], flush=True)
print(SEED, count, bad, "bad")
sys.exit(bad > 0)
