"""Random triggers and random statements that fire them, against DuckDB.

    triggers_random.py ICEBLOOD SEED [ROUNDS] [-v]

Each round makes up to seven triggers over the tables t, u and p: before and after, for each statement and for each row, with and without transition
tables, some that fire each other, some that fail for certain rows. Then come INSERT, UPDATE, DELETE, TRUNCATE, upserts and changes inside WITH,
alone or in a transaction, some rolled back. What RETURNING answers and all tables after each statement must be DuckDB's. The tables are in the catalog
of rest_catalog.py, where several tables change together. Needs duckdb, PyIceberg and boto3. -v prints what only one of the two refuses.
"""

import collections
import importlib.util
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

SEED, ROUNDS = int(sys.argv[2]), int(sys.argv[3]) if sys.argv[3:4] and sys.argv[3].isdigit() else 12
R = random.Random(SEED)
C = R.choice
TABLES = {
    "t": "i INTEGER, s VARCHAR, v INTEGER",
    "u": "i INTEGER, s VARCHAR, v INTEGER",
    "p": "i INTEGER PRIMARY KEY, s VARCHAR, v INTEGER",
    "m": "i INTEGER, s VARCHAR, v INTEGER",
    "l": "tag VARCHAR, i BIGINT, s VARCHAR, v BIGINT",
}
# Triggers of a table write to those after it, so that none fires itself.
WRITTEN = {"t": ["u", "p", "m", "l", "l"], "p": ["u", "m", "l"], "u": ["m", "l", "l"]}

# What DuckDB 2.0.1 refuses that iceblood can do.
LIMITS = ["not yet supported", "is not supported on tables with triggers", "data-modifying statement must be at the top level"]


def condition(prefix=""):
    a = prefix
    return C([f"{a}i % {R.randint(2, 5)} = {R.randint(0, 1)}", f"{a}i < {R.randint(0, 60)}", f"{a}s = 'v{R.randint(0, 4)}'", f"{a}s IS NULL", f"{a}v > {R.randint(0, 9)}", "true", "false"])


def body(name, table, rows):
    """A statement that writes what `rows`, the transition tables, hold, or else what the table does."""
    to = C(WRITTEN[table])
    of = C(rows) if rows else table
    x = R.random()
    if to == "l":
        both = f"(FROM {' UNION ALL FROM '.join(rows)})" if len(rows) == 2 else of
        return C([
            f"INSERT INTO l SELECT '{name}', i, s, v FROM {both} q WHERE {condition()}",
            f"INSERT INTO l SELECT '{name}', count(*), max(s), sum(v) FROM {of}",
            f"INSERT INTO l SELECT '{name}', (SELECT count(*) FROM {table}), min(s), sum(i) FROM {of}",
            f"INSERT INTO l (tag, i) SELECT '{name}', q.i FROM {of} q LEFT JOIN m ON m.i = q.i WHERE m.i IS NULL",
            f"INSERT INTO l SELECT '{name}', CASE WHEN count(*) > {R.randint(20, 40)} THEN error('too many') ELSE count(*) END, NULL, NULL FROM {of}",
        ])
    if to == "p":
        return f"INSERT INTO p SELECT i, any_value(s ORDER BY s), max(v) FROM {of} WHERE i IS NOT NULL AND i NOT IN (SELECT i FROM p) GROUP BY i"
    if to == "m" and x < 0.4:
        return f"MERGE INTO m USING (SELECT i, count(*)::INTEGER c FROM {of} GROUP BY i) q ON m.i = q.i WHEN MATCHED THEN UPDATE SET v = m.v + q.c WHEN NOT MATCHED THEN INSERT VALUES (q.i, 'made', q.c)"
    return C([
        f"INSERT INTO {to} SELECT i + 1, s || '{name[-1]}', v FROM {of} WHERE {condition()}",
        f"UPDATE {to} SET v = coalesce(v, 0) + (SELECT count(*) FROM {of})::INTEGER WHERE i IN (SELECT i FROM {of})",
        f"UPDATE {to} SET s = q.s FROM (SELECT i, max(s) s FROM {of} GROUP BY i) q WHERE {to}.i = q.i",
        f"DELETE FROM {to} WHERE i IN (SELECT i FROM {of} WHERE {condition()})",
        f"DELETE FROM {to} USING {of} q WHERE {to}.i = q.i AND {condition('q.')}",
    ])


def row_body(name, table, row):
    # Not to a table with triggers: how often DuckDB fires those depends on whether they have transition tables (docs/sql.md).
    to = C(["l", "m"])
    if to == "l":
        return C([
            f"INSERT INTO l VALUES ('{name}', {row}.i, {row}.s, {row}.v)",
            f"INSERT INTO l (tag, i) VALUES ('{name}', {row}.i), ('{name}', {row}.v + 1)",
            f"INSERT INTO l SELECT '{name}', {row}.i, upper({row}.s), {row}.i * 2 WHERE {row}.v > 3",
            f"INSERT INTO l SELECT '{name}', m.i, {row}.s, m.v FROM m WHERE m.i = {row}.i",
        ])
    return C([f"INSERT INTO {to} VALUES ({row}.i, {row}.s || 'r', {row}.v)", f"DELETE FROM {to} WHERE i = {row}.i", f"DELETE FROM {to} WHERE i = {row}.i AND s IS NOT DISTINCT FROM {row}.s"])


def trigger(k, wholes):
    """A trigger. `wholes` remembers whether those of an event are for each row, as they can't be mixed."""
    table, event, when, name = C(["t", "t", "t", "u", "p"]), C(["INSERT", "UPDATE", "DELETE"]), C(["BEFORE", "AFTER", "AFTER", "AFTER"]), f"{C('abcxyz')}{k}"
    row = event != "UPDATE" and wholes.setdefault((table, event), R.random() < 0.3)
    head = f"CREATE TRIGGER {name} {'AFTER' if row else when} {event}"
    if event == "UPDATE" and R.random() < 0.5:
        head += f" OF {C(['i', 's', 'v', 's, v'])}"
    head += f" ON {table}"
    if row:
        return f"{head} FOR EACH ROW {row_body(name, table, 'NEW' if event == 'INSERT' else 'OLD')}"
    given = [("NEW", "n")] * (event != "DELETE") + [("OLD", "o")] * (event != "INSERT")
    given = [g for g in given if R.random() < 0.8] if when == "AFTER" and " OF " not in head else []
    named = f" REFERENCING {' '.join(f'{a} TABLE AS {b}' for a, b in given)}" if given else ""
    return f"{head}{named} FOR EACH STATEMENT {body(name, table, [b for _, b in given])}"


def made(n):
    """Rows for one of the tables, each `i` once."""
    k = R.randint(0, 60)
    return f"SELECT k::INTEGER AS i, CASE WHEN k % 7 > 0 THEN 'v' || k % 5 END AS s, (k % 11)::INTEGER AS v FROM range({k}, {k + n}) r(k)"


def statement():
    t = C(["t", "t", "t", "u", "p"])
    back = C(["", "", " RETURNING *", " RETURNING i, s"])
    kind = C(["insert", "insert", "insert", "update", "update", "delete", "delete", "truncate", "with"])
    n = C([0, 1, 1, 3, 10, 45])
    if kind == "with":
        inner = f"INSERT INTO t {made(n)} RETURNING i, s, v" if R.random() < 0.6 else f"DELETE FROM t WHERE {condition()} RETURNING i, s, v"
        return f"WITH w AS ({inner}) INSERT INTO u SELECT i, s, v FROM w WHERE {condition()}"
    if kind == "insert" and t == "p":
        return f"INSERT {C(['OR IGNORE INTO', 'OR IGNORE INTO', 'INTO', 'OR REPLACE INTO'])} p {made(n)}"
    if kind == "insert":
        return C([f"INSERT INTO {t} {made(n)}", f"INSERT INTO {t} (s, i) VALUES ('v1', {R.randint(0, 60)}), (NULL, 7)", f"INSERT INTO {t} BY NAME SELECT i, s FROM ({made(n)})", f"INSERT INTO {t} SELECT * FROM m WHERE {condition()}"]) + back
    if kind == "update":
        sets = C(["s = s || 'x'", "v = v + 1", "s = 'v2', v = 1", "v = i"] + ["i = i + 1", "i = i"] * (t != "p"))
        if R.random() < 0.2:
            return f"UPDATE {t} SET v = q.v FROM (SELECT i, max(v) v FROM m GROUP BY i) q WHERE {t}.i = q.i"
        return f"UPDATE {t} SET {sets} WHERE {condition()}{back}"
    return f"TRUNCATE {t}" if kind == "truncate" and R.random() < 0.5 else f"DELETE FROM {t} WHERE {condition()}{back}"


def ask(connection, sql):
    """The rows in no order, or None for an error, and its words."""
    try:
        return collections.Counter(map(repr, connection.execute(sql).fetchall())), ""
    except (iceblood.Error, duckdb.Error) as e:
        return None, str(e)[:600]


def catalog(folder):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = subprocess.Popen([sys.executable, str(HERE / "rest_catalog.py"), str(port), folder, "lake"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    os.environ["ICEBERG_CATALOG_URI"] = f"http://127.0.0.1:{port}"
    for _ in range(200):
        try:
            socket.create_connection(("127.0.0.1", port), 1).close()
            break
        except OSError:
            time.sleep(0.05)
    return server


class Over(Exception):
    """The round can't go on: an internal error of DuckDB's, or what iceblood refuses on purpose."""


def main():
    if not all(importlib.util.find_spec(m) for m in ("pyiceberg", "boto3")):
        print("not run: needs PyIceberg and boto3")
        return
    seen, verbose = collections.Counter(), "-v" in sys.argv
    with tempfile.TemporaryDirectory(prefix="iceblood-triggers-") as home:
        server = catalog(home)
        mine = iceblood.connect(init=False, workers=2)
        try:
            for _ in range(ROUNDS):
                try:
                    one_round(mine, duckdb.connect(), seen, verbose)
                except Over as e:
                    seen["round cut short"] += 1
                    ask(mine, "ROLLBACK")
                    if verbose:
                        print(e)
            mine.close()
        finally:
            server.kill()
    print(f"seed {SEED}: the same after each statement, {dict(seen)}")


def one_round(mine, theirs, seen, verbose):
    history, wholes = [], {}

    def wrong(*lines):
        sys.exit("\n".join([f"seed {SEED}: {lines[0]}", *history, *lines[1:]]))

    def both(sql):
        """Runs `sql` in both: whether they took it, or None if DuckDB can't do it, and it wasn't run here."""
        want, reason = ask(theirs, sql)
        if "INTERNAL Error" in reason:
            raise Over(f"{sql}\n  {reason}")
        if any(x in reason for x in LIMITS):
            seen["DuckDB can't"] += 1
            return None
        got, why = ask(mine, sql)
        if verbose and (got is None or want is None):
            print(f"{sql}\n  iceblood {why or 'took it'}\n  DuckDB   {reason or 'took it'}")
        if "not supported yet" in why:
            raise Over(why)
        if (got is None) != (want is None):
            wrong("only one fails", sql, f"  iceblood {why or 'took it'}", f"  DuckDB   {reason or 'took it'}")
        if "RETURNING" in sql and not sql.startswith("WITH") and got != want:
            wrong("RETURNING differs", sql, f"  only here  {got - want}", f"  only there {want - got}")
        history.append(sql)
        return got is not None

    for t, columns in TABLES.items():
        for c in (mine, theirs):
            c.execute(f"DROP TABLE IF EXISTS {t}")
            c.execute(f"CREATE TABLE {t} ({columns})")
    for t in "tupm":
        both(f"INSERT INTO {t} {made(20)}")
    for k in range(R.randint(1, 7)):
        seen["trigger" if both(trigger(k, wholes)) else "trigger refused"] += 1
    for _ in range(14):
        turn = C(["", "", "", "COMMIT", "ROLLBACK"])
        failed = False
        if turn:
            both("BEGIN")
        for _ in range(R.randint(1, 3) if turn else 1):
            took = both(statement())
            seen["statement" if took else "failed in both"] += took is not None
            failed = took is not True
            if failed:
                break
        if turn:
            both("ROLLBACK" if failed else turn)
        for t in TABLES:
            (got, why), (want, _) = ask(mine, f"SELECT * FROM {t}"), ask(theirs, f"SELECT * FROM {t}")
            if got != want:
                wrong(f"table {t} differs", why, f"  only here  {got and got - want}", f"  only there {got and want - got}")


main()
