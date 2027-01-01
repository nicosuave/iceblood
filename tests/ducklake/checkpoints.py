"""Compares catalogs in DuckDB files with DuckDB after random changes, with checkpoints of the catalog in between.

    python3 tests/ducklake/checkpoints.py ICEBLOOD [--seeds N] [--steps N]

DuckDB makes all changes and keeps the file open, so iceblood reads what is in the file, in the logs beside it, or in both. Needs the
Python package `duckdb`.
"""
import argparse, os, random, shutil, subprocess, sys, tempfile

import duckdb


def ask(iceblood, folder, sql):
    p = subprocess.run([iceblood, "--no-init", f"ATTACH 'ducklake:{folder}/c.ducklake' AS lake; {sql}"], capture_output=True, text=True, timeout=60)
    return p.stdout.split()[1:] if p.returncode == 0 else [p.stderr.strip()[:300]]


def open_lake(folder):
    db = duckdb.connect()
    db.sql("SET checkpoint_threshold = '1GB'")
    db.sql(f"ATTACH 'ducklake:{folder}/c.ducklake' AS lake (DATA_PATH '{folder}/data/')")
    return db


def changes(iceblood, seed, steps):
    """Rows that are inlined, flushed to files and deleted leave gaps in the row ids of the catalog's tables, and unused blocks in its file."""
    pick, folder = random.Random(seed), tempfile.mkdtemp(prefix="ducklake")
    db, tables, next_id, asked, wrong = open_lake(folder), [], 0, 0, 0
    for step in range(steps):
        what = pick.random()
        if what < 0.15 or not tables:
            tables.append(f"t{step}")
            db.sql(f"CREATE TABLE lake.t{step} (id INTEGER, s VARCHAR)")
        elif what < 0.5:
            db.sql(f"INSERT INTO lake.{pick.choice(tables)} SELECT i, repeat('ab', {pick.randint(1, 300)}) FROM range({next_id}, {next_id + 3}) r(i)")
            next_id += 3
        elif what < 0.65:
            db.sql(f"DELETE FROM lake.{pick.choice(tables)} WHERE id % 5 = {pick.randint(0, 4)}")
        elif what < 0.7 and len(tables) > 2:
            db.sql(f"DROP TABLE lake.{tables.pop(pick.randrange(len(tables)))}")
        elif what < 0.75:
            db.sql("CALL ducklake_flush_inlined_data('lake')")
        else:
            db.sql("CHECKPOINT __ducklake_metadata_lake")
        if what >= 0.75 or step % 7 == 0:
            each = " UNION ALL ".join(f"SELECT '{t}' AS t, count(*) AS n, coalesce(sum(id), 0) AS s FROM lake.{t}" for t in tables)
            sql = f"SELECT * FROM ({each}) ORDER BY t"
            want = [",".join(map(str, row)) for row in db.sql(sql).fetchall()]
            got = ask(iceblood, folder, sql)
            asked += 1
            if got != want:
                wrong += 1
                print(f"  seed {seed}, step {step}: iceblood {[x for x in got if x not in want][:3]}, DuckDB {[x for x in want if x not in got][:3]}")
    db.close()
    shutil.rmtree(folder)
    print(f"seed {seed}: {asked} comparisons, {wrong} wrong")
    return wrong


def main():
    a = argparse.ArgumentParser()
    a.add_argument("iceblood")
    a.add_argument("--seeds", type=int, default=6)
    a.add_argument("--steps", type=int, default=120)
    args = a.parse_args()
    raise SystemExit(sum(changes(os.path.abspath(args.iceblood), 11 + i, args.steps) for i in range(args.seeds)) > 0)


if __name__ == "__main__":
    main()
