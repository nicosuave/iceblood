"""speed.py BINARY [REGEX] [DIR]: times of queries over each type of number and time, iceblood's and DuckDB's, best of 5 with 4 threads.

Makes a Parquet file of 3 million rows with a column of each type, in DIR or the temporary directory. iceblood reads it with
the types that DuckDB wrote, those that a Parquet file can't have are cast in the query, for both."""
import duckdb, os, pathlib, re, subprocess, sys, tempfile, time

BINARY, ONLY = sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "."
DIR = pathlib.Path(sys.argv[3] if len(sys.argv) > 3 else tempfile.gettempdir()) / "iceblood-types"
FILE = DIR / "numbers.parquet"
con = duckdb.connect()
con.execute("set threads = 4; set timezone = 'UTC'")
if not FILE.exists():
    DIR.mkdir(parents=True, exist_ok=True)
    con.execute(f"""copy (select i::bigint i, (i * 7919 % 100)::tinyint i1, (i * 7919 % 30000)::smallint i2, (i * 7919 % 1000003)::integer i4, i * 7919 % 100000007 i8,
        (i * 7919 % 250)::utinyint u1, (i * 7919 % 60000)::usmallint u2, (i * 7919 % 1000003)::uinteger u4, (i * 7919)::ubigint u8, (i * 7919 % 1000003 / 7)::float f,
        timestamp '2020-01-01' + to_seconds(i * 7919 % 1000003) ts, (i * 7919 % 1000003)::varchar s from range(3000000) t(i)) to '{FILE}'""")
CASTS = {"i1": "i1", "i2": "i2", "i4": "i4", "i8": "i8", "u1": "u1", "u2": "u2", "u4": "u4", "u8": "u8", "f": "f", "hugeint": "i8::hugeint", "uhugeint": "i8::uhugeint",
         "timestamp_s": "ts::timestamp_s", "timestamp_ms": "ts::timestamp_ms", "time_ns": "ts::time::time_ns", "timetz": "ts::time::timetz", "enum": "(i1 % 4)::varchar::enum('0', '1', '2', '3')"}
NUMBERS = ["i1", "i2", "i4", "i8", "u1", "u2", "u4", "u8", "f", "hugeint", "uhugeint"]


def queries():
    for name, x in CASTS.items():
        t = f"(select i, {x} x from '{FILE}')"
        if name in NUMBERS:
            yield f"{name} arithmetic", f"select sum(x + 1), max(x % 7), min(x // 3) from {t}"
            yield f"{name} sum", f"select sum(x), avg(x) from {t}"
        yield f"{name} compared", f"select count(*) from {t} where x > (select min(x) from {t})"
        yield f"{name} grouped", f"select count(*), max(n) from (select x, count(*) n from {t} group by x)"
        yield f"{name} joined", f"select count(*) from {t} a join (select distinct x from {t} where i < 1000) b on a.x = b.x"
        yield f"{name} sorted", f"select x from {t} order by x desc, i limit 5"
    yield "md5_number", f"select max(md5_number(s)) from '{FILE}'"


def ours(q):
    p = subprocess.run([BINARY, "--repeat", "5", "--workers", "4", q], capture_output=True, text=True)
    if p.returncode: return None
    return min(int(t) for t in re.findall(r"time_us=(\d+)", p.stderr + p.stdout)) / 1000


def theirs(q):
    best = 1e9
    for _ in range(5):
        t = time.perf_counter()
        con.execute(q).fetchall()
        best = min(best, (time.perf_counter() - t) * 1000)
    return best


total = [0, 0]
print(f"{'':24} {'ours':>7} {'DuckDB':>7}  ms")
for name, q in queries():
    if not re.search(ONLY, name): continue
    a, b = ours(q), theirs(q)
    if a is None:
        print(f"{name:24} refused")
        continue
    total[0] += a
    total[1] += b
    print(f"{name:24} {a:7.0f} {b:7.0f}  {a / b:.2f}")
print(f"{'together':24} {total[0]:7.0f} {total[1]:7.0f}  {total[0] / total[1]:.2f}")
