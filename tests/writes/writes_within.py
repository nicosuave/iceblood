"""Statements with INSERT, UPDATE and DELETE inside WITH, made up at random over two tables, against DuckDB.

    writes_within.py ICEBLOOD SEED [STEPS]

Every answer and both tables after each statement must be DuckDB's. Some statements fail in their last part, after which nothing may have changed, and some
run in a transaction that is rolled back. The tables are in the catalog of rest_catalog.py, as two tables change together only there. That one needs PyIceberg:
without it both names stand for one table in a folder. Needs duckdb.
"""

import collections
import os
import pathlib
import random
import socket
import subprocess
import sys
import tempfile
import time

import duckdb

os.environ["ICEBLOOD_BINARY"] = os.path.abspath(sys.argv[1])
HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "python" / "src"))
import iceblood  # noqa: E402

SEED, STEPS = int(sys.argv[2]), int(sys.argv[3]) if len(sys.argv) > 3 else 150
R = random.Random(SEED)
COLUMNS = "i INTEGER, s VARCHAR, d DECIMAL(9,2), l INTEGER[]"
ROW = "{k} AS i, 'v' || {k} % 5 AS s, ({k} / 4)::DECIMAL(9,2) AS d, CASE WHEN {k} % 3 > 0 THEN [{k}, NULL] END AS l"
# DuckDB 2.0.1 mixes up the columns if one that nobody reads stands before one that is read, so i comes first and s second.
RETURNED = ["*", "i, s", "i + 1 AS i, upper(s) AS s", "i, s, l, d * 2 AS e", "i, s, struct_pack(a := i, b := l) AS both"]
TABLES = ["a", "b"]


def catalog(folder):
    """The environment that finds a catalog, or None."""
    try:
        import boto3  # noqa: F401
        import pyiceberg  # noqa: F401
    except ImportError:
        return None
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = subprocess.Popen([sys.executable, str(HERE / "rest_catalog.py"), str(port), folder, "lake"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(200):
        try:
            socket.create_connection(("127.0.0.1", port), 1).close()
            break
        except OSError:
            time.sleep(0.05)
    return server, {"ICEBERG_CATALOG_URI": f"http://127.0.0.1:{port}"}


def rows(k):
    return f"SELECT {ROW.format(k='k')} FROM range({k}, {k + R.choice([0, 1, 3, 40])}) r(k)"


def condition(names):
    """A condition on a row's `i`, which may ask what an earlier part of the statement returned."""
    if names and R.random() < 0.6:
        return f"i {R.choice(['IN', 'NOT IN'])} (SELECT i FROM {R.choice(names)})"
    return R.choice([f"i % {R.randint(2, 6)} = 0", f"i < {R.randint(0, 200)}", "s = 'v2'", "l IS NULL"])


def change(names, returning):
    """A statement that writes. `names` are those before it that have a column i."""
    t = R.choice(TABLES)
    kind = R.choice(["insert", "insert", "from", "update", "delete"])
    if kind == "from" and names:
        s = f"INSERT INTO {t} (i, s) SELECT i + {R.randint(0, 3)}, s || 'w' FROM {R.choice(names)}"
    elif kind in ("insert", "from"):
        s = f"INSERT INTO {t} {rows(R.randint(0, 200))}"
    elif kind == "update":
        s = f"UPDATE {t} SET {R.choice(['i = i + 1', 's = s || 1', 'd = 1.5, l = [i]'])} WHERE {condition(names)}"
    else:
        s = f"DELETE FROM {t} WHERE {condition(names)}"
    return s + (f" RETURNING {returning}" if returning else "")


def statement():
    parts, names = [], []
    for k in range(R.randint(1, 4)):
        name = f"w{k}"
        # Of a table it would be read before a later change here, and in DuckDB before or after, as its plan has it.
        if names and R.random() < 0.3:
            t = R.choice(names)
            parts.append(f"{name} AS (SELECT i, s FROM {t} WHERE {condition(names)})")
            names.append(name)
            continue
        back = R.choice(RETURNED + ["", ""])
        parts.append(f"{name} AS {R.choice(['', '', 'MATERIALIZED '])}({change(names, back)})")
        if back:
            names.append(name)
    last = R.random()
    if last < 0.25:
        end = change(names, R.choice(["", "i, s"]))
    elif last < 0.35:
        end = f"SELECT error('no') FROM range({R.randint(1, 3)})"
    elif names:
        end = R.choice([
            f"SELECT * FROM {R.choice(names)}",
            f"SELECT count(*), sum(i), (SELECT count(*) FROM a), (SELECT sum(i) FROM b) FROM {R.choice(names)}",
            f"SELECT x.i, y.s FROM {R.choice(names)} x JOIN {R.choice(names)} y ON x.i = y.i",
            " UNION ALL ".join(f"SELECT i, s FROM {n}" for n in names),
        ])
    else:
        end = f"SELECT * FROM {parts[0].split()[0]}, (SELECT count(*) FROM a)"
    return f"WITH {', '.join(parts)} {end}"


def ask(connection, sql):
    """The rows in no order, or None for an error, and its words."""
    try:
        return collections.Counter(map(repr, connection.execute(sql).fetchall())), ""
    except (iceblood.Error, duckdb.Error) as e:
        return None, str(e)


def main():
    global TABLES
    home = tempfile.mkdtemp(prefix="iceblood-within-")
    server, found = catalog(home) or (None, None)
    if found:
        os.environ.update(found)
    else:
        TABLES = ["a"]
    try:
        mine, theirs = iceblood.connect(folder=None if found else home, init=False, workers=2), duckdb.connect()
        for c in (mine, theirs):
            for t in ("a", "b"):
                c.execute(f"CREATE TABLE {t} ({COLUMNS})")
                c.execute(f"INSERT INTO {t} SELECT {ROW.format(k='k')} FROM range(100) r(k)")
        failed = 0
        for step in range(STEPS):
            turn = R.choice(["", "", "", "COMMIT", "ROLLBACK"])
            all_of = [statement() for _ in range(R.randint(1, 3) if turn else 1)]
            if turn:
                all_of = ["BEGIN", *all_of, turn]
            broken = False
            for sql in all_of:
                (got, why), (want, reason) = ask(mine, sql), ask(theirs, sql)
                if want is None:
                    failed, broken = failed + 1, True
                # What BEGIN and COMMIT answer is each engine's own. After a failure DuckDB rolls back without a word.
                if sql == "COMMIT" and broken:
                    continue
                if (got is None) != (want is None) or sql.startswith("WITH") and got != want:
                    sys.exit(f"seed {SEED}, step {step}: {sql}\n  got  {why or got}\n  want {reason or want}")
            for t in ("a", "b"):
                (got, why), (want, _) = ask(mine, f"SELECT * FROM {t}"), ask(theirs, f"SELECT * FROM {t}")
                if got != want:
                    sys.exit(f"seed {SEED}, step {step}: table {t} differs after {all_of}\n  {why}\n  only here {got and got - want}\n  only there {got and want - got}")
            size = theirs.execute("SELECT count(*) FROM a").fetchone()[0] + theirs.execute("SELECT count(*) FROM b").fetchone()[0]
            if size > 2000:
                for c in (mine, theirs):
                    for t in TABLES:
                        c.execute(f"DELETE FROM {t} WHERE i % 4 > 0")
        left = mine.execute("SELECT count(*) FROM duckdb_tables() WHERE temporary").fetchone()[0]
        if left:
            sys.exit(f"{left} temporary tables are left")
        mine.close()
        print(f"seed {SEED}: {STEPS} steps are the same, {failed} statements failed in both{'' if found else ', without a catalog'}")
    finally:
        if server:
            server.kill()


main()
