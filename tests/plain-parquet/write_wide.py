"""COPY of rows of 6 KB: a scan, a left join and ten fields taken out of a JSON column, into one Parquet file, or with
--spread into a file for each thread. Shows seconds, CPU time,
peak anonymous memory, the file's size and its row groups for builds and DuckDB, and compares the rows. Linux only.

    python3 write_wide.py [--rows 480000] [--workers 4] [--memory 12000] [--rounds 2] [--spread] path/to/iceblood ..
"""

import argparse
import os
import resource
import shutil
import subprocess
import sys
import tempfile
import time

import duckdb

WORDS = "['cart','checkout','payment','shipping','discount','warehouse','return','invoice','customer','session','browser','mobile','desktop','campaign','newsletter','coupon']"
ITEM = f"""'{{"sku":"' || substr(md5((r * 50 + i)::varchar), 1, 12) || '","kind":"' || ({WORDS})[1 + (hash(r + i) % 16)::int] ||
    '","quantity":' || (hash(r * i) % 9) || ',"unit_price":' || (hash(i + r * 3) % 100000) / 100.0 || '}}'"""
EVENT = f"""'{{"device":"' || ({WORDS})[1 + (r % 16)::int] || '","country":"' || chr(65 + (r % 26)::int) || '","amount":' || (r % 9973) ||
    ',"ref":"' || md5(r::varchar) || '","plan":{{"name":"p' || (r % 7) || '","seats":' || (r % 50) || '}},"items":[' ||
    array_to_string(list_transform(range(45), lambda i: {ITEM}), ',') || ']}}'"""
NOTE = f"array_to_string(list_transform(range(180), lambda i: ({WORDS})[1 + (hash(r * 7 + i) % 16)::int] || (hash(r + i * 11) % 90)), ' ')"
FACTS = f"""select r id, hash(r) % 20000 k, timestamp '2026-01-01' + to_seconds(r) made, 's' || r % 50 shop, {EVENT} event, {NOTE} note,
    list_transform(range(60), lambda i: (hash(r * 61 + i) % 1000000000)::bigint) ids from range(ROWS) t(r)"""
FIELDS = {"device": "varchar", "country": "varchar", "amount": "double", "ref": "varchar", "plan.name": "varchar", "plan.seats": "int",
          "items[0].sku": "varchar", "items[1].kind": "varchar", "items[2].quantity": "int", "missing": "varchar"}
DUCK = "import duckdb, sys; c = duckdb.connect(); c.execute(f'set threads = {sys.argv[2]}'); c.execute(f\"set memory_limit = '{sys.argv[3]}MB'\"); c.execute(sys.argv[1])"


def run(command, out):
    if os.path.isdir(out):
        shutil.rmtree(out)
    elif os.path.exists(out):
        os.remove(out)
    before, began, peak = resource.getrusage(resource.RUSAGE_CHILDREN), time.time(), 0
    p = subprocess.Popen(command, stdout=subprocess.DEVNULL)
    while p.poll() is None:
        try:
            with open(f"/proc/{p.pid}/status") as f:
                peak = max([peak] + [int(line.split()[1]) // 1024 for line in f if line.startswith("RssAnon")])
        except OSError:
            pass
        time.sleep(0.01)
    wall, after = time.time() - began, resource.getrusage(resource.RUSAGE_CHILDREN)
    if p.returncode:
        sys.exit(f"FAILED {command[0]}")
    files = [os.path.join(out, f) for f in os.listdir(out)] if os.path.isdir(out) else [out]
    c = duckdb.connect()
    groups, rows = c.execute(f"select count(*), median(n)::bigint from (select min(row_group_num_rows) n from parquet_metadata({files}) group by file_name, row_group_id)").fetchone()
    same = c.execute(f"select count(*), bit_xor(hash(x::varchar)) from read_parquet({files}) x").fetchone()
    cpu = after.ru_utime + after.ru_stime - before.ru_utime - before.ru_stime
    return f"{wall:6.2f} s  {cpu:6.1f} CPU s  {peak:6} MB  {sum(map(os.path.getsize, files)) / 1e9:.2f} GB  {len(files)} files, {groups} row groups, median {rows} rows", same


a = argparse.ArgumentParser()
a.add_argument("--rows", type=int, default=480_000)
a.add_argument("--workers", type=int, default=4)
a.add_argument("--memory", type=int, default=12_000)
a.add_argument("--rounds", type=int, default=2)
a.add_argument("--spread", action="store_true")
a.add_argument("builds", nargs="+")
a = a.parse_args()
with tempfile.TemporaryDirectory() as d:
    c = duckdb.connect()
    facts = FACTS.replace("ROWS", str(a.rows))
    c.execute("set preserve_insertion_order = false")
    c.execute(f"copy ({facts}) to '{d}/facts.parquet' (compression zstd)")
    c.execute(f"copy (select r k, 'n' || r name, r % 5 tier from range(15000) t(r)) to '{d}/names.parquet'")
    c.close()
    fields = ", ".join(f"cast(json_extract_string(event, '$.{f}') as {t}) f{i}" for i, (f, t) in enumerate(FIELDS.items()))
    s = f"copy (select f.*, n.name, n.tier, {fields} from '{d}/facts.parquet' f left join '{d}/names.parquet' n on f.k = n.k) to '{d}/out.parquet'" + (" (per_thread_output)" if a.spread else "")
    limits = [str(a.workers), str(a.memory)]
    sides = [(b, [os.path.abspath(b), "--no-init", "--workers", limits[0], "--memory", limits[1], s]) for b in a.builds]
    sides.append(("DuckDB", [sys.executable, "-c", DUCK, s, *limits]))
    seen = set()
    for _ in range(a.rounds):
        for name, command in sides:
            said, same = run(command, f"{d}/out.parquet")
            seen.add(same)
            print(f"{said}  {name}", flush=True)
    print("same rows" if len(seen) == 1 else f"WRONG {seen}")
    sys.exit(len(seen) > 1)
