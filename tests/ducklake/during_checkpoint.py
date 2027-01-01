"""Reads a DuckLake catalog in a DuckDB file while DuckDB writes a checkpoint of it and commits beside that.

    python3 tests/ducklake/during_checkpoint.py ICEBLOOD

DuckDB keeps the commits of that time in `.wal.checkpoint`. A setting of its own makes the checkpoint wait, so that iceblood reads the files then,
and a copy of them as a crash would leave them. Needs the Python package `duckdb`.
"""
import glob, os, shutil, subprocess, sys, tempfile, threading, time

import duckdb

SQL = "SELECT (SELECT count(*) FROM lake.t) AS t, (SELECT count(*) FROM lake.u) AS u"


def by_iceblood(iceblood, folder):
    p = subprocess.run([iceblood, "--no-init", f"ATTACH 'ducklake:{folder}/c.ducklake' AS lake; {SQL}"], capture_output=True, text=True, timeout=60)
    return p.stdout.split()[1] if p.returncode == 0 else p.stderr.strip()


def during(iceblood, is_first):
    """Whether the checkpoint is the first one of the file. The one before the first is an empty file, and all tables are in the log."""
    folder = tempfile.mkdtemp(prefix="ducklake")
    db = duckdb.connect()
    db.sql("SET checkpoint_threshold = '1GB'")
    db.sql(f"ATTACH 'ducklake:{folder}/c.ducklake' AS lake (DATA_PATH '{folder}/data/')")
    db.sql("CREATE TABLE lake.t (id INTEGER)")
    db.sql("CREATE TABLE lake.u (id INTEGER)")
    db.sql("INSERT INTO lake.t VALUES (1)")
    if not is_first:
        db.sql("CHECKPOINT __ducklake_metadata_lake")
        db.sql("INSERT INTO lake.t VALUES (2)")
    # Commits wait for a checkpoint unless a transaction still reads what was there before the last one.
    reader = db.cursor()
    reader.sql("BEGIN")
    reader.sql("SELECT count(*) FROM lake.t").fetchall()
    db.cursor().sql("CREATE SCHEMA lake.s")
    db.sql("SET debug_checkpoint_sleep_ms = 5000")
    checkpoint = threading.Thread(target=lambda: db.cursor().sql("CHECKPOINT __ducklake_metadata_lake"))
    checkpoint.start()
    time.sleep(0.5)
    db.cursor().sql("INSERT INTO lake.u VALUES (1)")
    want = "1,1" if is_first else "2,1"
    assert os.path.exists(f"{folder}/c.ducklake.wal.checkpoint"), "DuckDB has made the commit wait, or named its log otherwise"
    crashed = tempfile.mkdtemp(prefix="ducklake")
    for name in glob.glob(f"{folder}/c.ducklake*"):
        shutil.copy(name, crashed)
    got = {"during": by_iceblood(iceblood, folder), "after a crash": by_iceblood(iceblood, crashed)}
    assert checkpoint.is_alive(), "the checkpoint was over too early"
    checkpoint.join()
    got["afterwards"] = by_iceblood(iceblood, folder)
    db.close()
    shutil.rmtree(folder)
    shutil.rmtree(crashed)
    for when, rows in got.items():
        print(f"{'first' if is_first else 'later'} checkpoint, {when}: {rows}" + ("" if rows == want else f", but DuckDB has {want}"))
    return any(rows != want for rows in got.values())


if __name__ == "__main__":
    raise SystemExit(sum([during(os.path.abspath(sys.argv[1]), first) for first in (True, False)]) > 0)
