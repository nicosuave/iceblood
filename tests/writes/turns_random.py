"""Transactions of several sessions that interleave at random on one table, against a model of snapshot isolation in Python.

    turns_random.py ICEBLOOD SEED [STEPS [--catalog]]

Every query in a transaction must see the snapshot that the transaction first read, with its own changes. A COMMIT may fail for
a conflict, and then leaves nothing. One that comes through must not have changed a row that another commit changed since that
snapshot, and the table must then have the changes of both. Some drop the table and make it again, and then no other change may come between.
At the end three sessions at once add one to the same row, by UPDATE and
by MERGE, each after it has read the row in its transaction: the row must have the sum of what was committed. With --catalog the table is in the REST catalog that
ICEBERG_CATALOG_URI names.
"""

import os
import pathlib
import random
import sys
import tempfile
import threading

os.environ["ICEBLOOD_BINARY"] = os.path.abspath(sys.argv[1])
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "python" / "src"))
import iceblood  # noqa: E402

SEED, STEPS = int(sys.argv[2]), int(sys.argv[3]) if len(sys.argv) > 3 else 300
CATALOG = "--catalog" in sys.argv
R = random.Random(SEED)
FAR = 1_000_000
ALL = "SELECT id, g, x FROM t ORDER BY id"


class Session:
    def __init__(self, folder):
        self.connection = iceblood.connect(folder=None if CATALOG else folder, init=False, workers=2)
        self.open, self.base, self.view = False, None, None

    def ask(self, sql):
        return self.connection.execute(sql).fetchall()

    def rows(self):
        found = self.ask(ALL)
        rows = {i: (g, x) for i, g, x in found}
        assert len(rows) == len(found), "a row is there twice"
        return rows


def model(rows, change):
    """`rows` after a statement, as id: (g, x)."""
    kind, a, b, x = change
    if kind == "insert":
        return rows | {i: (i % 4, x) for i in range(a, b)}
    if kind == "update":
        return {i: (g, x if a <= i < b else y) for i, (g, y) in rows.items()}
    if kind == "add":
        return {i: (g, y + 1 if a <= i < b else y) for i, (g, y) in rows.items()}
    if kind in ("merge", "match"):
        new = {} if kind == "match" else {i: (i % 4, x) for i in range(a, b) if i not in rows}
        return {i: (g, y + x if a <= i < b else y) for i, (g, y) in rows.items()} | new
    if kind == "part":
        return {i: (g, x if g == a else y) for i, (g, y) in rows.items()}
    return {i: v for i, v in rows.items() if not a <= i < b}


def spelled(change):
    kind, a, b, x = change
    merge = f"MERGE INTO t USING (SELECT i, {x}::BIGINT AS n FROM range({a}, {b}) r(i)) s ON t.id = s.i WHEN MATCHED THEN UPDATE SET x = t.x + s.n"
    return {
        "add": f"UPDATE t SET x = x + 1 WHERE id >= {a} AND id < {b}",
        "match": merge,
        "merge": f"{merge} WHEN NOT MATCHED THEN INSERT VALUES (s.i, s.i % 4, s.n)",
        "insert": f"INSERT INTO t SELECT i, i % 4, {x} FROM range({a}, {b}) r(i)",
        "update": f"UPDATE t SET x = {x} WHERE id >= {a} AND id < {b}",
        "part": f"UPDATE t SET x = {x} WHERE g = {a}",
        "delete": f"DELETE FROM t WHERE id >= {a} AND id < {b}",
    }[kind]


def race(sessions):
    """Adds one to a row in transactions that read it first, from all sessions at once. None may be lost."""
    sessions[0].ask("INSERT INTO t VALUES (-1, 0, 0)")
    added, wrong = [0] * len(sessions), []
    how = ["UPDATE t SET x = x + 1 WHERE id = -1", "MERGE INTO t USING (SELECT -1 AS i) s ON t.id = s.i WHEN MATCHED THEN UPDATE SET x = t.x + 1"]

    def run(k):
        try:
            for n in range(12):
                s = sessions[k]
                s.ask("BEGIN")
                before = s.ask("SELECT x FROM t WHERE id = -1")[0][0]
                s.ask(how[(k + n) % 2])
                assert s.ask("SELECT x FROM t WHERE id = -1") == [(before + 1,)]
                try:
                    s.ask("COMMIT")
                    added[k] += 1
                except iceblood.Error as e:
                    assert "another writer changed" in str(e), str(e)
        except Exception as e:
            wrong.append(e)

    threads = [threading.Thread(target=run, args=(k,)) for k in range(len(sessions))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not wrong, wrong
    found = sessions[0].ask("SELECT x FROM t WHERE id = -1")
    assert found == [(sum(added),)], (found, added)
    return sum(added), 12 * len(sessions) - sum(added)


def main():
    with tempfile.TemporaryDirectory(prefix="turns-") as folder:
        sessions = [Session(folder) for _ in range(3)]
        isolation = R.choice(["serializable", "snapshot"])
        props = ", ".join(f"'write.{k}.isolation-level' = '{isolation}'" for k in ("update", "delete", "merge"))
        parts = R.choice(["", " PARTITIONED BY (g)"])
        if CATALOG:
            sessions[0].ask("DROP TABLE IF EXISTS t")
        table = f"CREATE TABLE t (id BIGINT, g BIGINT, x BIGINT){parts} WITH ({props}, 'format-version' = '{R.choice([2, 3])}')"
        sessions[0].ask(table)
        now, following, counts = {}, 0, {"commits": 0, "conflicts": 0, "late": 0, "renewed": 0}

        def written(before, after):
            return {i for i in before.keys() | after.keys() if before.get(i) != after.get(i)}

        for step in range(STEPS):
            s = R.choice(sessions)
            doing = R.random()
            if not s.open:
                if doing < 0.5:
                    s.ask("BEGIN")
                    s.open, s.base = True, None
                    continue
            elif doing < 0.2:
                ours = s.ours if s.base is not None else set()
                try:
                    s.ask("COMMIT")
                except iceblood.Error as e:
                    assert "another writer changed" in str(e), (step, str(e))
                    counts["conflicts"] += 1
                else:
                    if ours:
                        assert s.renewals == counts["renewed"], (step, "a change of a table that is gone")
                        assert not s.renews or s.base == now, (step, "dropped with another's changes")
                        counts["renewed"] += s.renews
                        both = ours & written(s.base, now)
                        assert not both, (step, "changed by both", sorted(both)[:9])
                        counts["commits"] += 1
                        counts["late"] += s.late and s.base != now
                        now = {i: v for i, v in now.items() if i not in ours} | {i: s.view[i] for i in ours if i in s.view}
                s.open = False
                assert s.rows() == now, (step, "after COMMIT")
                continue
            elif doing < 0.25:
                s.ask("ROLLBACK")
                s.open = False
                continue
            if s.open and s.base is None:
                s.base, s.view, s.ours, s.late = now, now, set(), False
                s.renews, s.renewals = False, counts["renewed"]
            seen = s.view if s.open else now
            if doing < 0.6:
                assert s.rows() == seen, (step, "query")
                continue
            if s.open and doing < 0.63:
                s.rows()
                s.ask("DROP TABLE t")
                assert ("t",) not in s.ask("SHOW TABLES"), (step, "after DROP")
                s.ask(table)
                s.ask(f"INSERT INTO t SELECT i, i % 4, {step} FROM range({following}, {following + 30}) r(i)")
                s.view = {i: (i % 4, step) for i in range(following, following + 30)}
                following += 30
                s.ours |= set(s.base) | set(s.view)
                s.renews = True
                continue
            # Under snapshot isolation two MERGEs may both insert a row that neither found.
            kind = R.choice(["insert", "insert", "update", "add", "delete", "part", "match", "merge" if isolation == "serializable" else "match"])
            a = following if kind == "insert" else R.randrange(4) if kind == "part" else R.randrange(following + 1)
            if kind == "merge" or kind not in ("insert", "part") and R.random() < 0.4:
                # MERGE inserts ids of its own. An INSERT of the same ids would be right to come through beside it, as there are no keys.
                a = FAR + R.randrange(60)
            b = a + R.choice([1, 2, 10, 50])
            if kind == "insert":
                following = b
            change = (kind, a, b, step)
            if s.open:
                s.late = s.late or not s.ours and s.base != now
            try:
                s.ask(spelled(change))
            except iceblood.Error as e:
                # The table that the transaction read is no more.
                assert s.open and s.renewals < counts["renewed"] and "since this transaction first read it" in str(e), (step, str(e))
                s.ask("ROLLBACK")
                s.open = False
                continue
            after = model(seen, change)
            if s.open:
                s.ours |= written(seen, after)
                s.view = after
            else:
                now = after
        for s in sessions:
            if s.open:
                s.ask("ROLLBACK")
        added, lost = race(sessions)
        print(f"seed {SEED}: {counts['commits']} commits, {counts['late']} of a table that was behind when it was first changed, {counts['conflicts']} conflicts, {counts['renewed']} times made again, {len(now)} rows, {isolation}{parts}; one added {added} times to one row, {lost} times refused")


main()
