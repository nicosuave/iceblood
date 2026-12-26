"""Random triggers and the statements that fire them, against DuckDB.

    triggers_random.py ICEBLOOD SEED [ROUNDS [STATEMENTS]] [--catalog]

Each round has a chain of tables, some with keys and CHECK constraints, and triggers of every kind that both engines have: BEFORE and AFTER,
FOR EACH ROW and STATEMENT, transition tables, UPDATE OF. Their bodies write to later tables of the chain, so that triggers fire triggers, and may
fail on a constraint, which has to undo the whole statement. INSERT, ON CONFLICT, UPDATE, DELETE, TRUNCATE and RETURNING, alone and in transactions,
and changes of the triggers then run in both engines. All tables are compared after each statement outside a transaction.
With --catalog the tables are in the REST catalog of ICEBERG_CATALOG_URI, and transactions change several of them, triggers included.
DuckDB refuses some statements that only move keys around: there iceblood's keys are checked for repeats instead.
"""

import os
import pathlib
import random
import sys
import tempfile

import duckdb

os.environ["ICEBLOOD_BINARY"] = os.path.abspath(sys.argv[1])
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "python" / "src"))
import iceblood  # noqa: E402

CATALOG = "--catalog" in sys.argv
numbers = [int(x) for x in sys.argv[2:] if x != "--catalog"]
SEED, ROUNDS, STATEMENTS = numbers + [20, 40][len(numbers) - 1 :]
R = random.Random(SEED)
TABLES = ["t0", "t1", "t2", "t3"]
ENDS = [None, "PRIMARY KEY (id)", "CHECK (v < 60)", "CHECK (v IS NOT NULL)", "UNIQUE (s)", "g BIGINT AS (v * 2)", "g BIGINT AS (id + 1), CHECK (v < 60)"]


def one(*xs):
    return R.choice(xs)


def number():
    return one("1", "2", "3", "7", "20", "NULL", str(R.randrange(100)))


def word():
    return one("'a'", "'b'", "'é'", "''", "NULL", "'a longer text than others'", f"'w{R.randrange(50)}'")


def condition(p=""):
    return one(f"{p}id % 3 = 1", f"{p}v > 10", f"{p}v IS NULL", f"{p}s = 'a'", f"{p}id < 5", "true", "false", f"{p}s LIKE 'w%'", f"{p}id IN (1, 2, 3, 50)")


def body(k, event, each, old, new):
    """What a trigger of table `k` does: something to a later table."""
    to = R.choice(TABLES[k + 1 :])
    if each == "ROW":
        # A body for each row is one statement here, and one for each row in DuckDB, which statement triggers of its table would show.
        to = TABLES[-1]
        x = "NEW" if event == "INSERT" else "OLD"
        return one(
            f"INSERT INTO {to} VALUES ({x}.id + {R.randrange(60)}, {x}.v, {x}.s)",
            f"INSERT INTO {to} (id, s) VALUES ({x}.id, {x}.s || '!')",
            f"INSERT INTO {to} SELECT {x}.id, coalesce({x}.v, 5) * 2, 'row'",
            f"DELETE FROM {to} WHERE id = {x}.id",
        )
    rows = [n for n in (old, new) if n]
    if rows and R.random() < 0.85:
        x = R.choice(rows)
        return one(
            f"INSERT INTO {to} SELECT id + {R.randrange(60)}, v, s FROM {x} WHERE {condition()}",
            f"INSERT INTO {to} SELECT count(*), sum(v), max(s) FROM {x}",
            f"INSERT INTO {to} SELECT id % 5, sum(v), min(s) FROM {x} GROUP BY 1",
            f"DELETE FROM {to} WHERE id IN (SELECT id FROM {x})",
            f"UPDATE {to} SET v = coalesce(v, 0) + (SELECT count(*) FROM {x})",
            f"UPDATE {to} SET v = q.v, s = q.s FROM {x} q WHERE q.id = {to}.id" if x == new and event == "INSERT" else f"DELETE FROM {to} WHERE EXISTS (SELECT 1 FROM {x} q WHERE q.id = {to}.id AND q.v IS NOT NULL)",
            f"INSERT INTO {to} SELECT o.id, n.v - o.v, o.s || n.s FROM {old} o JOIN {new} n ON o.id = n.id" if old and new else f"INSERT INTO {to} SELECT * FROM {x} ORDER BY id LIMIT 1000",
            f"INSERT INTO {to} SELECT q.id, t.v, q.s FROM {x} q LEFT JOIN {TABLES[k]} t ON t.id = q.id AND t.id < 0",
        )
    return one(
        f"INSERT INTO {to} VALUES ({R.randrange(60)}, {number()}, {word()})",
        f"INSERT INTO {to} SELECT count(*), sum(v), '{event}' FROM {TABLES[k]}",
        f"UPDATE {to} SET v = v + 1 WHERE {condition()}",
        f"DELETE FROM {to} WHERE {condition()}",
    )


def trigger():
    k = R.randrange(len(TABLES) - 1)
    event, when = one("INSERT", "UPDATE", "DELETE"), one("AFTER", "AFTER", "AFTER", "BEFORE")
    each = "ROW" if event != "UPDATE" and when == "AFTER" and R.random() < 0.35 else "STATEMENT"
    of = f" OF {one('v', 's', 'v, s', 'id')}" if event == "UPDATE" and R.random() < 0.3 else ""
    old = "gone" if when == "AFTER" and each == "STATEMENT" and not of and event != "INSERT" and R.random() < 0.7 else None
    new = "made" if when == "AFTER" and each == "STATEMENT" and not of and event != "DELETE" and R.random() < 0.7 else None
    named = f" REFERENCING{' OLD TABLE AS gone' if old else ''}{' NEW TABLE AS made' if new else ''}" if old or new else ""
    return f"CREATE {one('', '', '', 'OR REPLACE ')}TRIGGER g{R.randrange(5)} {when} {event}{of} ON {TABLES[k]}{named} FOR EACH {each} {body(k, event, each, old, new)}"


def change(t=None):
    t = t or one("t0", "t0", "t0", "t1", "t1", "t2", "t3")
    k = R.randrange(12)
    back = one("", "", "", "", " RETURNING id, v")
    if k < 3:
        return f"INSERT INTO {t} VALUES " + ", ".join(f"({R.randrange(120)}, {number()}, {word()})" for _ in range(R.randint(1, 4))) + back
    if k == 3:
        a = R.randrange(1000)
        return f"INSERT INTO {t} SELECT i, i % 50, 'w' || i FROM range({a}, {a + one(0, 1, 30, 3000)}) x(i)"
    if k == 4:
        return f"INSERT INTO {t} SELECT id + 1000, v, s || 'x' FROM {R.choice(TABLES)} WHERE {condition()}{back}"
    if k == 5:
        return f"INSERT INTO {t} VALUES ({R.randrange(9)}, {number()}, {word()}), ({R.randrange(200)}, 3, NULL) ON CONFLICT DO NOTHING"
    if k in (6, 7, 8):
        what = one(f"v = {number()}", "v = v + 1", f"s = {word()}", "v = v, s = s", f"id = id + {R.randrange(3) * 500}", "v = length(s), s = 'u' || v")
        return f"UPDATE {t} SET {what} WHERE {condition()}{back}"
    if k == 9:
        return f"UPDATE {t} SET v = q.n FROM (SELECT id % 7 g, count(*) n FROM {R.choice(TABLES)} GROUP BY 1) q WHERE q.g = {t}.id"
    if k == 10:
        return f"DELETE FROM {t} WHERE {condition()}{back}"
    return one(f"TRUNCATE {t}", f"DELETE FROM {t}", f"DELETE FROM {t} USING {R.choice(TABLES)} q WHERE q.id = {t}.id + 1")


def told(db, sql):
    """The rows of `sql`, sorted, or its error."""
    try:
        got = db.execute(sql).fetchall()
        return sorted(got, key=repr) if "RETURNING" in sql or sql.startswith("FROM") else None
    except (duckdb.Error, iceblood.Error) as e:
        return f"error: {str(e).strip().splitlines()[0][:200]}"


def failed(x):
    return isinstance(x, str)


count = dict.fromkeys(["same", "refused by both", "only iceblood refuses", "only DuckDB refuses"], 0)
bad = 0
for n in range(ROUNDS):
    with tempfile.TemporaryDirectory() as folder:
        ours, duck, log = iceblood.connect(folder), duckdb.connect(), []
        if CATALOG:
            ours.close()
            ours = iceblood.connect(init=False)
            ours.execute(f"CREATE SCHEMA tr{SEED}_{n}_{os.getpid()}")
            ours.close()
            ours = iceblood.connect(init=False, namespace=f"tr{SEED}_{n}_{os.getpid()}")

        def both(sql, compare=True):
            """Runs `sql` in both. What only one refuses is undone in the other by leaving out the statement there."""
            global bad
            log.append(sql)
            if inside:
                return told(duck, sql), told(ours, sql)
            # DuckDB goes first in a transaction, to be undone if iceblood refuses.
            duck.execute("BEGIN")
            want = told(duck, sql)
            got = told(ours, sql)
            if failed(want) or failed(got):
                duck.execute("ROLLBACK")
                if failed(want) != failed(got):
                    count["only iceblood refuses" if failed(got) else "only DuckDB refuses"] += 1
                    seen.setdefault((got if failed(got) else want)[:110], sql)
                    return want, None if failed(got) else "again"
                count["refused by both"] += 1
            else:
                duck.execute("COMMIT")
                count["same"] += 1
                if want != got:
                    bad += 1
                    print("BAD rows returned", sql, "\n  DuckDB", str(want)[:300], "\n  ours  ", str(got)[:300], flush=True)
            return want, got

        seen = globals().setdefault("seen", {})
        inside = False
        for t in TABLES:
            end = R.choice(ENDS)
            both(f"CREATE TABLE {t} (id INTEGER, v BIGINT, s VARCHAR{', ' + end if end else ''})")
        for _ in range(R.randint(1, 6)):
            made = trigger().replace(" OR REPLACE", "")
            if both(made)[1] == "again":
                # DuckDB lacks some, such as rows' triggers that fire each other.
                ours.execute(f"DROP TRIGGER {made.split()[2]} ON {made.split(' ON ')[1].split()[0]}")
        for _ in range(STATEMENTS):
            inside = R.random() < 0.15
            if inside:
                both("BEGIN")
                only = None if CATALOG else one("t3", "t3", "t0", "t1")
                results = [both(change(only) if only or R.random() < 0.8 else trigger()) for _ in range(R.randint(1, 4))]
                ok = not any(failed(x) for r in results for x in r) and R.random() < 0.7
                results.append(both("COMMIT" if ok else "ROLLBACK"))
                inside = False
                if ok and failed(results[-1][0]) != failed(results[-1][1]):
                    print("BAD commit", results[-1], log[-6:])
                    bad += 1
                    break
                odd = [r for r in results if failed(r[0]) != failed(r[1])]
                if odd:
                    seen.setdefault(next(x for x in odd[0] if failed(x))[:110], "; ".join(log[-len(results) - 1 :]))
                count["only iceblood refuses" if odd and failed(odd[0][1]) else "only DuckDB refuses" if odd else "same" if ok else "refused by both"] += 1
            else:
                r = both(one(*[change] * 12, trigger, lambda: f"DROP TRIGGER IF EXISTS g{R.randrange(5)} ON {R.choice(TABLES[:3])}")())
                if r[1] == "again":
                    # Only iceblood took it: the tables go apart on purpose.
                    break
            wrong = [(t, a, b) for t in TABLES for a, b in [(told(duck, f"FROM {t}"), told(ours, f"FROM {t}"))] if a != b]
            if wrong:
                bad += 1
                t, a, b = wrong[0]
                a, b = list(a), list(b)
                print(f"BAD round {n}, table {t} after {log[-1]}\n  only DuckDB {[x for x in a if x not in b][:4]} of {len(a)}\n  only ours   {[x for x in b if x not in a][:4]} of {len(b)}\n  ", ";\n   ".join(log), flush=True)
                break
        for t in TABLES:
            for key in ("id", "s"):
                kept = [c for c in log if c.startswith(f"CREATE TABLE {t} ") and f"({key})" in c]
                twice = told(ours, f"FROM (SELECT {key}, count(*) FROM {t} WHERE {key} IS NOT NULL GROUP BY 1 HAVING count(*) > 1)")
                if kept and twice:
                    bad += 1
                    print("BAD keys twice", t, twice[:5], ";\n   ".join(log))
        names = [sorted(db.execute("SELECT trigger_name, table_name, action_timing, event_manipulation, for_each FROM duckdb_triggers() WHERE schema_name = current_schema()").fetchall()) for db in (duck, ours)]
        if names[0] != names[1] and not (log and r[1] == "again"):
            bad += 1
            print("BAD triggers", names)
        ours.close()
for why, sql in seen.items():
    print("one refuses:", why, "|", sql[:500])
print(f"{SEED}: {ROUNDS} rounds, {count}, {bad} bad")
sys.exit(bad > 0)
