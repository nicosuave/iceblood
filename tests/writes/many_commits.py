"""How the time of a statement that changes one row grows with the commits before it.

    many_commits.py ICEBLOOD [COMMITS [KIND.. [--catalog]]]

KIND is delete, update, merge or insert, all of them if none is named. Each runs COMMITS times (720) on a table of 10,000 rows of
its own, in format versions 2 and 3. Prints the median of each eighth of the statements in milliseconds, and that of a SELECT of all rows
afterwards. The rows are compared with a model in Python, now and in a snapshot halfway, and no data file may have more than 16 delete files.
With --catalog the tables are in the REST catalog that ICEBERG_CATALOG_URI names.
"""

import os
import pathlib
import random
import statistics
import sys
import tempfile
import time

os.environ["ICEBLOOD_BINARY"] = os.path.abspath(sys.argv[1])
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "python" / "src"))
import iceblood  # noqa: E402

CATALOG = "--catalog" in sys.argv
WORDS = [a for a in sys.argv[2:] if a != "--catalog"]
COMMITS = int(WORDS[0]) if WORDS else 720
KINDS = WORDS[1:] or ["delete", "update", "merge", "insert"]
ROWS = 10_000
SQL = {
    "delete": "DELETE FROM {t} WHERE id = {k}",
    "update": "UPDATE {t} SET v = v + 1 WHERE id = {k}",
    "merge": "MERGE INTO {t} USING (SELECT {k} AS id) s ON t.id = s.id WHEN MATCHED THEN UPDATE SET v = t.v + 1 WHEN NOT MATCHED THEN INSERT VALUES (s.id, 1)",
    "insert": "INSERT INTO {t} VALUES ({k}, 1)",
}


def model(kind, rows, k):
    if kind == "delete":
        rows.pop(k, None)
    elif kind == "insert" or k not in rows:
        if kind != "update":
            rows[k] = 1
    else:
        rows[k] += 1


def timed(connection, sql):
    began = time.perf_counter()
    found = connection.execute(sql).fetchall()
    return (time.perf_counter() - began) * 1000, found


def measure(folder, kind, version):
    name = f"many_{kind}_{version}_{os.getpid()}"
    connection = iceblood.connect(folder=None if CATALOG else folder, init=False, workers=2)
    connection.execute(f"CREATE TABLE {name} WITH ('format-version' = '{version}') AS SELECT range AS id, range * 2 AS v FROM range({ROWS})")
    chance = random.Random(1)
    # Inserted ids are new, so that each is there once.
    keys = range(ROWS, ROWS + COMMITS) if kind == "insert" else [chance.randrange(ROWS * 21 // 20) for _ in range(COMMITS)]
    rows, times, half = {i: i * 2 for i in range(ROWS)}, [], None
    for n, k in enumerate(keys):
        times.append(timed(connection, SQL[kind].format(t=name if kind != "merge" else f"{name} t", k=k))[0])
        model(kind, rows, k)
        if n == COMMITS // 2:
            _, found = timed(connection, f"SELECT snapshot_id FROM {name}.snapshots WHERE snapshot_id NOT IN (SELECT parent_id FROM {name}.snapshots WHERE parent_id IS NOT NULL)")
            half = (found[0][0], dict(rows))
    selects = [timed(connection, f"SELECT id, v FROM {name}") for _ in range(5)]
    assert sorted(selects[0][1]) == sorted(rows.items()), "the table has other rows"
    _, then = timed(connection, f"SELECT id, v FROM {name} FOR VERSION AS OF {half[0]}")
    assert sorted(then) == sorted(half[1].items()), "the snapshot halfway has other rows"
    _, beside = timed(connection, f"SELECT coalesce(max(n), 0) FROM (SELECT count(*) AS n FROM {name}.delete_files GROUP BY referenced_data_file) c")
    assert beside[0][0] <= 16, f"{beside[0][0]} delete files of one data file"
    connection.execute(f"DROP TABLE {name}")
    eighth = max(1, COMMITS // 8)
    medians = [round(statistics.median(times[i : i + eighth]), 1) for i in range(0, COMMITS - eighth + 1, eighth)]
    print(f"version {version} {kind:6} {medians}, SELECT {statistics.median(t for t, _ in selects):.1f}", flush=True)


with tempfile.TemporaryDirectory() as folder:
    for version in (2, 3):
        for kind in KINDS:
            measure(folder, kind, version)
