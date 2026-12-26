"""Which tables views read: views made at random in several schemas over tables that have the same names, against DuckDB.

    view_names.py ICEBLOOD SEED [VIEWS]

Tables a to e are in some of three schemas each, which in a folder include `main`, the folder itself, with other values in each, and any of the schemas is the current one. A view has a schema in its name or none,
and names tables and older views with or without theirs. It must give DuckDB's rows when it is made, and be refused where DuckDB refuses it. It must give the same
rows when another schema is the current one, where DuckDB looks up what isn't in the view's own schema in that one. Then the tables that were missing are made too,
which changes no view, and all views must read the same in a copy of the database and once exported and imported. Runs in a folder, and with PyIceberg also in the catalog of rest_catalog.py. Needs duckdb.
"""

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

SEED, VIEWS = int(sys.argv[2]), int(sys.argv[3]) if len(sys.argv) > 3 else 80
TABLES = "abcde"


def catalog(folder):
    """A server with a catalog and where it is, or None."""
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
    return server, f"http://127.0.0.1:{port}"


def answer(c, sql):
    """The rows in order, or None for an error."""
    try:
        r = c.sql(sql)
        return sorted(r.fetchall()) if r is not None else []
    except (duckdb.Error, iceblood.Error) as e:
        answer.why = str(e)
        return None


def query(r, views, schemas):
    """A query that gives one column x."""

    def named():
        if views and r.random() < 0.2:
            space, name = r.choice(views)
        else:
            space, name = r.choice(schemas), r.choice(TABLES)
        said = f'"{name}"' if r.random() < 0.2 else name
        return said if r.random() < 0.7 else f"{space}.{said}"

    kind = r.randrange(7)
    if kind == 0:
        return f"SELECT x FROM {named()}"
    if kind == 1:
        return f"SELECT p.x * 100 + q.x AS x FROM {named()} p, {named()} AS q"
    if kind == 2:
        return f"SELECT x + (SELECT max(x) FROM {named()}) AS x FROM {named()}"
    if kind == 3:
        return f"FROM {named()} UNION ALL (SELECT x FROM {named()})"
    if kind == 4:
        # The name of a WITH query hides a table.
        own = r.choice(TABLES)
        return f"WITH {own} AS (SELECT x + 1000 AS x FROM {named()}) SELECT {own}.x FROM {own} JOIN {named()} z ON z.x <> {own}.x"
    if kind == 5:
        return f"SELECT x /* from a */ FROM (SELECT 'from a' AS t, x FROM {named()}) WHERE x IN (SELECT x FROM {named()}) OR t > ''"
    name = r.choice(TABLES)
    return f"SELECT {name}.x FROM {name} WHERE EXISTS (FROM {named()} z WHERE z.x >= {name}.x)"


def run(ours, seed, what, schemas):
    r = random.Random(seed)
    theirs = duckdb.connect()
    bad = refused = 0
    steps = [f"CREATE SCHEMA IF NOT EXISTS {s}" for s in schemas]
    for k, (space, name) in enumerate((s, t) for s in schemas for t in TABLES):
        if r.random() < 0.8:
            steps.append(f"CREATE TABLE {space}.{name} AS SELECT {k + 1} AS x")
    for step in steps:
        ours.sql(step)
        theirs.sql(step)
    views = []
    for i in range(VIEWS):
        here, space = r.choice(schemas), r.choice([*schemas, ""])
        for c in (ours, theirs):
            c.sql(f"SET schema = '{here}'")
        name = f"v{i}"
        # DuckDB reads a view that is made in the same schema as this one the same way.
        near = [v[:2] for v in views if v[2] == here]
        make = f"CREATE VIEW {space + '.' if space else ''}{name} AS {query(r, near, schemas)}"
        full = f"{space or here}.{name}"
        want, got = answer(theirs, make), answer(ours, make)
        if want is None or got is None:
            refused += want is None
            if want != got:
                bad += 1
                print(f"BAD {what} seed {seed}, in {here}: {make}: {'refused: ' + answer.why if got is None else 'DuckDB refuses it'}")
                (ours if got is not None else theirs).sql(f"DROP VIEW {full}")
            continue
        want = answer(theirs, f"FROM {full}")
        for there in (here, r.choice(schemas)):
            ours.sql(f"SET schema = '{there}'")
            got = answer(ours, f"FROM {full}")
            if want is None or want != got:
                bad += 1
                print(f"BAD {what} seed {seed}, made in {here}, read in {there}: {make}: {got}, DuckDB {want}")
                break
        views.append((space or here, name, here))

    names = [f"{space}.{name}" for space, name, _ in views]
    before = [answer(ours, f"FROM {n}") for n in names]
    for space in schemas:
        for name in TABLES:
            ours.sql(f"CREATE TABLE IF NOT EXISTS {space}.{name} AS SELECT 77 AS x")
    database = ours.sql("SELECT current_database()").fetchall()[0][0]
    with tempfile.TemporaryDirectory() as d:
        ours.sql(f"EXPORT DATABASE '{d}/out'")
        ours.sql("ATTACH ':memory:' AS copied")
        ours.sql("ATTACH ':memory:' AS imported")
        ours.sql(f"COPY FROM DATABASE {database} TO copied")
        ours.sql("USE imported")
        ours.sql(f"IMPORT DATABASE '{d}/out'")
        for there in ("copied", "imported"):
            ours.sql(f"USE {there}")
            for n, want in zip(names, before):
                got = answer(ours, f"FROM {n}")
                if want is None or want != got:
                    bad += 1
                    print(f"BAD {what} seed {seed}, {n} {there}: {got or answer.why}, before {want}")
    return bad, refused


bad = refused = 0
kinds = ["folder"]
with tempfile.TemporaryDirectory() as d:
    with iceblood.connect(folder=d, init=False) as c:
        bad, refused = run(c, SEED, "folder", ["main", "s", "o"])
with tempfile.TemporaryDirectory() as d:
    found = catalog(d)
    if found:
        server, uri = found
        try:
            with iceblood.connect(init=False, env={"ICEBERG_CATALOG_URI": uri}) as c:
                more, no = run(c, SEED, "catalog", ["home", "s", "o"])
            bad, refused = bad + more, refused + no
            kinds.append("catalog")
        finally:
            server.kill()
print(f"{VIEWS} views in a {' and in a '.join(kinds)}, seed {SEED}, {refused} refused by both, {bad} wrong")
sys.exit(1 if bad else 0)
