"""Files that COPY writes while the query runs, against DuckDB's answer to the same query: rows, order after ORDER BY,
numbers that outgrow the type their column was given at first.

    python3 write_running.py path/to/iceblood
    python3 write_running.py --memory path/to/iceblood ..    # seconds and peak memory of builds and DuckDB, on Linux
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

import duckdb

QUERIES = [  # a query, options of COPY, what the rows are ordered by
    ("select r, s from {t}", "", None),
    ("select r, r * 3 a, s || 'x' b from {t} where r % 7 = 3", "", None),
    ("select r % 1000 k, sum(r) t from {t} group by all", "", None),
    ("select r k, r * 0.5 h from {t} order by r desc", "", "-k"),
    ("select r + 1 k, s from {t} order by r", "", "k"),
    ("select r k from {t} order by r limit 1000000", "", "k"),
    ("select r k, row_number() over (order by r) n from {t}", "", None),
    ("select case when r = 1999999 then 9223372036854775807::hugeint * 4 else r end k from {t}", "", None),
    ("select case when r % 1000000 = 999999 then 99.9 else 1.5 end::decimal(3, 1) * r::decimal(18, 0) k from {t}", "", None),
    ("select r::hugeint * r k from {t}", "", None),
    ("select {{'a': r, 'b': [r::varchar, null]}} k from {t}", "", None),
    ("select r from {t} limit 0", "", None),
    ("select r from {t} where r < 0", "", None),
    ("select * from {t} a join (select r r2, s s2 from {t} where r % 3 = 0) b on a.r = b.r2", "", None),
    ("select r from {t}", "(row_group_size 5000)", None),
    ("select r from {t}", "(row_group_size 1000000)", None),
    ("select r, s from {t}", "(row_group_size 100, compression zstd)", None),
    ("select cast(case when r = 1999999 then 'x' else '1' end as int) x from {t}", "", None),
]
UNIONS = [  # branches that have to be written while they are read
    ["select r, s from {t}", "select r + 5, 'q' from {t}"],
    ["select r, r::decimal(9, 2) d from {t}", "select r, 0 from {t}", "select null, r::decimal(18, 2) / 4 from {t}"],
    ["select r a, 'x' b from {t}", "select r::int, null from {t}", "select r::hugeint, s from {t}"],
    ["select a.r, b.s from {t} a left join {t} b on a.r = b.r + 3", "select r, s from {t} where r % 5 > 0"],
    ["select r k, count(*) n from {t} group by all", "select r, r::decimal(9, 0) from {t}"],
    ["select s a, s b, s || 'x' c, null d from {t}", "select null, null, s, 'y' from {t}", "select 'z', s, null, s from {t}"],
    ["select r::double a, timestamptz '2026-01-01' + to_seconds(r) b from {t}", "select r::decimal(10, 2), date '2026-01-01' from {t}", "select null, timestamp '2026-01-01' from {t}"],
    ["select r::decimal(5, 0) / 1000 k from {t} where r < 99999", "select r * 1000000 from {t}"],
]
DUCK = "import duckdb, sys; c = duckdb.connect(); c.execute('set threads = 4'); c.execute(f\"set memory_limit = '{sys.argv[2]}MB'\"); c.execute(sys.argv[1])"


def check(binary, d):
    c = duckdb.connect()
    t, out = f"'{d}/t.parquet'", f"{d}/out.parquet"
    c.execute(f"copy (select range r, 'p' || range s from range(2000000)) to {t}")
    wrong = 0
    for q, options, order in QUERIES:
        q = q.format(t=t)
        said = subprocess.run([binary, "--no-init", "--workers", "4", f"copy ({q}) to '{out}' {options}"], capture_output=True, text=True)
        total = "select count(*), bit_xor(hash(x::varchar)) from {} x"
        try:
            want = c.execute(total.format(f"({q})")).fetchone()
        except duckdb.Error:
            want = None
        got = c.execute(total.format(f"read_parquet('{out}')")).fetchone() if said.returncode == 0 else None
        ok = got == want
        if ok and order:
            ok = c.execute(f"""select count(*) from (select {order} k, lag({order}) over (order by file_row_number) l
                from read_parquet('{out}', file_row_number = true)) where k < l""").fetchone() == (0,)
        wrong += not ok
        if not ok:
            print("WRONG", q, options, want, got, said.stderr[-300:])
    for branches in UNIONS:
        q = " union all ".join(branches).format(t=t)
        said = subprocess.run([binary, "--no-init", "--workers", "4", "--profile", f"copy ({q}) to '{out}'"], capture_output=True, text=True)
        same = "select count(*), bit_xor(hash(x::varchar)) from {} x"
        want = c.execute(same.format(f"({q})")).fetchone()
        got = c.execute(same.format(f"read_parquet('{out}')")).fetchone() if said.returncode == 0 else None
        # Each worker keeps less than a row group for the end.
        kept = [int(n.replace(",", "")) for n in re.findall(r"into a table .*?([\d,]+) rows", said.stdout + said.stderr)]
        if got != want or not kept or kept[-1] > 4 * 122880:
            wrong += 1
            print("WRONG", q, want, got, "rows kept", kept, said.stderr[-300:])
    spread = [q.format(t=t) for q, options, order in QUERIES if not options and not order]
    for q in spread:
        shutil.rmtree(f"{d}/files", ignore_errors=True)
        said = subprocess.run([binary, "--no-init", "--workers", "4", f"copy ({q}) to '{d}/files' (format parquet, per_thread_output)"], capture_output=True, text=True)
        total = "select count(*), bit_xor(hash(x::varchar)) from {} x"
        try:
            want = c.execute(total.format(f"({q})")).fetchone()
        except duckdb.Error:
            want = None
        left = os.listdir(f"{d}/files") if os.path.exists(f"{d}/files") else []
        got = c.execute(total.format(f"read_parquet('{d}/files/*.parquet')")).fetchone() if said.returncode == 0 else None
        names = sorted(left) == sorted(f"data_{i}.parquet" for i in range(len(left)))
        if got != want or not names or (want is None and left):
            wrong += 1
            print("WRONG", "per_thread_output", q, want, got, left, said.stderr[-300:])
    # A killed process leaves nothing under the file's name.
    for target, options in [("killed.parquet", ""), ("killed", "(format parquet, per_thread_output)")]:
        p = subprocess.Popen([binary, "--no-init", "--workers", "4", f"copy (select r, repeat(s, 600) w from {t}) to '{d}/{target}' {options}"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        begun = lambda: any(".killed" in f or f.startswith(".data") for _, _, files in os.walk(d) for f in files)
        while p.poll() is None and not begun():
            time.sleep(0.005)
        p.kill()
        died = p.wait() != 0
        there = [f for f in (os.listdir(f"{d}/killed") if os.path.isdir(f"{d}/killed") else os.listdir(d)) if f.startswith(("killed.", "data_"))]
        if not died or there:
            wrong += 1
            print("WRONG", "killed", target, died, there)
    # 500 MB in 122,880 rows: a worker sends them as smaller row groups, also those it has at the end.
    wide = f"select r, repeat(s, 600) w from {t} where r < 300000"
    said = subprocess.run([binary, "--no-init", "--workers", "4", "--memory", "8000", f"copy ({wide}) to '{out}'"], capture_output=True, text=True)
    same = "select count(*), bit_xor(hash(x::varchar)) from {} x"
    want = c.execute(same.format(f"({wide})")).fetchone()
    got = c.execute(same.format(f"read_parquet('{out}')")).fetchone() if said.returncode == 0 else None
    largest = c.execute(f"select max(n) from (select sum(total_uncompressed_size) n from parquet_metadata('{out}') group by row_group_id)").fetchone()[0]
    if got != want or largest > 300 << 20:
        wrong += 1
        print("WRONG", wide, want, got, "largest row group", largest, said.stderr[-300:])
    print(f"{len(QUERIES) + len(UNIONS) + len(spread) + 3} queries, {wrong} wrong")
    return wrong


def spent(command):
    began, peak = time.time(), 0
    p = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    while p.poll() is None:
        try:
            with open(f"/proc/{p.pid}/status") as f:
                peak = max([peak] + [int(line.split()[1]) // 1024 for line in f if line.startswith("RssAnon")])
        except OSError:
            pass
        time.sleep(0.01)
    return f"{time.time() - began:.2f} s {peak} MB" + (" FAILED" if p.returncode else "")


def memory(binaries, d):
    t = f"'{d}/t.parquet'"
    duckdb.connect().execute(f"""copy (select range r, md5(range::varchar) a, 'user-' || (range % 100000) b, range * 1.5 c,
        random() d from range(20000000)) to {t}""")
    for q in [f"select * from {t}", f"select * from {t} order by d"]:
        for limit in ["8000", "1000"]:
            s = f"copy ({q}) to '{d}/out.parquet'"
            for _ in range(2):
                each = [spent([os.path.abspath(b), "--no-init", "--workers", "4", "--memory", limit, s]) for b in binaries]
                print("sorted" if "order" in q else "all", limit, "|", " | ".join(each), "| DuckDB", spent([sys.executable, "-c", DUCK, s, limit]))


with tempfile.TemporaryDirectory() as d:
    if sys.argv[1] == "--memory":
        memory(sys.argv[2:], d)
    else:
        sys.exit(check(os.path.abspath(sys.argv[1]), d) > 0)
