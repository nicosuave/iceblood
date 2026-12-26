"""Times EXISTS, NOT EXISTS, IN and ANY with conditions beside the equality, by matches a row, against DuckDB on the same Parquet files.

usage: exists_speed.py ICEBLOOD DIR [CASE...]     DIR keeps the generated files. A case runs if its name contains a CASE.

Both get 4 threads and LIMIT seconds a query. Times are the best of 3, iceblood's less that of `SELECT 1`.
"""
import os, subprocess, sys, threading, time

import duckdb

exe, home, only = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3:]
os.makedirs(home, exist_ok=True)
LIMIT = float(os.environ.get("LIMIT", 6))
con = duckdb.connect()
con.execute("SET threads=4")


def make(name, sql):
    path = f"{home}/{name}.parquet"
    if not os.path.exists(path):
        con.execute(f"COPY ({sql}) TO '{path}.part' (FORMAT parquet)")
        os.rename(path + ".part", path)
    con.execute(f"CREATE VIEW {name} AS FROM '{path}'")


# `one` is the same for all rows of a key, so that no pair differs in it. `t` rises with the rows, `r` is random.
for n, keys in (("k100", 100), ("k1000", 1000), ("k100k", 100000)):
    make(n, f"""SELECT (hash(i) % {keys})::BIGINT AS k, (hash(i, 1) % 3)::BIGINT AS s, (hash(i) % {keys} % 7)::BIGINT AS one, i AS t,
                (hash(i, 2) % 1000000)::BIGINT AS r, 'state ' || (hash(i, 1) % 3) AS name, i::DOUBLE / 8 AS d FROM range(1000000) x(i)""")
# Two keys that most rows share with no other.
make("k5m", "SELECT (hash(i) % 500000)::INTEGER AS k, (hash(i, 3) % 40)::INTEGER AS j, (hash(i, 1) % 3)::BIGINT AS s, i AS t FROM range(5000000) x(i)")
make("small", "SELECT (hash(i) % 100)::BIGINT AS k, (hash(i, 1) % 3)::BIGINT AS s, (hash(i) % 100 % 7)::BIGINT AS one, i * 100 AS t, (hash(i, 2) % 1000000)::BIGINT AS r, 'state ' || (hash(i, 1) % 3) AS name FROM range(20000) x(i)")

E = "SELECT count(*) FROM {0} a WHERE {1} (SELECT 1 FROM {2} b WHERE b.k = a.k AND {3})"
CASES = {}
for t in ("k100k", "k1000", "k100"):
    CASES[f"exists_ne_{t}"] = E.format(t, "EXISTS", t, "b.s <> a.s")
    CASES[f"not_exists_ne_never_{t}"] = E.format(t, "NOT EXISTS", t, "b.one <> a.one")
    CASES[f"not_exists_later_{t}"] = E.format(t, "NOT EXISTS", t, "b.t > a.t")
    CASES[f"exists_within_{t}"] = E.format(t, "EXISTS", t, "b.r > a.r AND b.r <= a.r + 10")
    CASES[f"exists_two_{t}"] = E.format(t, "EXISTS", t, "b.s <> a.s AND b.r > a.r")
CASES |= {
    "exists_ne_many_keys": E.format("k5m", "EXISTS", "k5m", "b.j = a.j AND b.s <> a.s"),
    "exists_other_row_many_keys": E.format("k5m", "EXISTS", "k5m", "b.j = a.j AND b.t <> a.t"),
    "exists_ne_many_keys_few_rows": E.format("k5m", "EXISTS", "k5m", "b.j = a.j AND b.s <> a.s") + " AND a.t < 1000",
    "exists_text_ne": E.format("k100", "EXISTS", "k100", "b.name <> a.name"),
    "exists_computed": E.format("k100", "NOT EXISTS", "k100", "b.t + 1 > a.t + 5"),
    "exists_real": E.format("k100", "NOT EXISTS", "k100", "b.d > a.d"),
    "swapped_ne": E.format("small", "EXISTS", "k100", "b.s <> a.s"),
    "swapped_never": E.format("small", "NOT EXISTS", "k100", "b.one <> a.one"),
    "swapped_later": E.format("small", "NOT EXISTS", "k100", "b.t > a.t"),
    "swapped_text": E.format("small", "NOT EXISTS", "k100", "b.name <> a.name"),
    "swapped_two": E.format("small", "EXISTS", "k100", "b.s <> a.s AND b.r > a.r"),
    "swapped_within": E.format("small", "EXISTS", "k100", "b.r > a.r AND b.r <= a.r + 10"),
    "small_inner": E.format("k100", "EXISTS", "small", "b.s <> a.s"),
    "mark": "SELECT count(*) FROM k100 a WHERE a.t < 10 OR EXISTS (SELECT 1 FROM k100 b WHERE b.k = a.k AND b.s <> a.s)",
    "in": "SELECT count(*) FROM k100 a WHERE a.s IN (SELECT b.s FROM k100 b WHERE b.k = a.k AND b.r > a.r)",
    "not_in": "SELECT count(*) FROM k1000 a WHERE a.s NOT IN (SELECT b.s FROM k1000 b WHERE b.k = a.k AND b.r > a.r)",
    "any": "SELECT count(*) FROM k100 a WHERE a.r < ANY (SELECT b.r FROM k100 b WHERE b.k = a.k)",
    "all": "SELECT count(*) FROM k100 a WHERE a.r >= ALL (SELECT b.r FROM k100 b WHERE b.k = a.k)",
    "any_all_rows": "SELECT count(*) FROM k100 a WHERE a.r < ANY (SELECT b.r FROM k100 b)",
    "keyless": "SELECT count(*) FROM k100 a WHERE EXISTS (SELECT 1 FROM k100 b WHERE b.r < a.t)",
    "left_is_null": "SELECT count(*) FROM k100 a LEFT JOIN k100 b ON b.k = a.k AND b.t > a.t WHERE b.k IS NULL",
    "left_is_null_plain": "SELECT count(*) FROM k100 a LEFT JOIN small b ON b.k = a.k WHERE b.k IS NULL",
    "semi_plain": "SELECT count(*) FROM k100 a WHERE EXISTS (SELECT 1 FROM k100 b WHERE b.k = a.k)",
}


def named(sql):
    for t in ("k100k", "k1000", "k100", "k5m", "small"):
        for w in ("FROM", "JOIN"):
            sql = sql.replace(f"{w} {t} ", f"{w} '{home}/{t}.parquet' ")
    return sql


def ours(sql):
    best, out = None, ""
    for _ in range(3):
        t = time.perf_counter()
        try:
            r = subprocess.run([exe, "--no-init", "--workers", "4", named(sql)], capture_output=True, text=True, timeout=LIMIT)
        except subprocess.TimeoutExpired:
            return None, "late"
        if r.returncode:
            return None, r.stderr.strip()[:200]
        took = time.perf_counter() - t
        best, out = min(best or took, took), r.stdout.strip().split("\n")[-1]
        if took > 1:
            break
    return best, out


def theirs(sql):
    best, out = None, ""
    for _ in range(3):
        stop = threading.Timer(LIMIT, con.interrupt)
        stop.start()
        t = time.perf_counter()
        try:
            out = ",".join(str(x) for x in con.execute(sql).fetchone())
        except duckdb.InterruptException:
            return None, "late"
        finally:
            stop.cancel()
        took = time.perf_counter() - t
        best = min(best or took, took)
        if took > 1:
            break
    return best, out


base, wrong = ours("SELECT 1")[0], 0
print(f"{'case':<28}{'iceblood':>10}{'DuckDB':>10}")
for name, sql in CASES.items():
    if only and not any(x in name for x in only):
        continue
    (a, x), (b, y) = ours(sql), theirs(sql)
    show = lambda s, less=0: f"> {LIMIT:.0f} s" if s is None else f"{(s - less) * 1000:.0f} ms"
    bad = x != y and "late" not in (x, y)
    wrong += bad
    print(f"{name:<28}{show(a, base):>10}{show(b):>10}  {f'ours {x!r}, DuckDB {y!r}' if bad else ''}", flush=True)
sys.exit(bool(wrong))
