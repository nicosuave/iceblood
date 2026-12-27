"""Random writes to tables with PRIMARY KEY, UNIQUE, CHECK and unique indexes over expressions, against DuckDB tables without them.

    constraints_random.py ICEBLOOD SEED [TABLES [STATEMENTS]]

Each statement also runs in a DuckDB transaction on a table with the same rows and no constraints. If the table then breaks one, DuckDB rolls
back and iceblood must have refused the statement; otherwise iceblood must have taken it. (DuckDB's own constraints wouldn't do: they also refuse
an UPDATE that only moves keys around.) ON CONFLICT and its kin run on tables with the same keys in both. The rows are compared after every statement, those of transactions after COMMIT. At the end three sessions at once
insert the same keys, by INSERT, UPDATE and MERGE: each key must be there once. They also add to one row by ON CONFLICT, and no addition may be lost.
"""

import os
import pathlib
import random
import sys
import tempfile
import threading

import duckdb

os.environ["ICEBLOOD_BINARY"] = os.path.abspath(sys.argv[1])
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "python" / "src"))
import iceblood  # noqa: E402

SEED, TABLES, STATEMENTS = int(sys.argv[2]), int(sys.argv[3]) if len(sys.argv) > 3 else 20, int(sys.argv[4]) if len(sys.argv) > 4 else 40
R = random.Random(SEED)

VALUES = {
    "INTEGER": ["1", "2", "3", "4", "-1", "0", "NULL"],
    "BIGINT": ["1", "2", "3", "4", "5000000000", "NULL"],
    "TINYINT": ["1", "2", "3", "127", "-128", "NULL"],
    "UBIGINT": ["1", "2", "18446744073709551615", "NULL"],
    "VARCHAR": ["'a'", "'b'", "'A'", "''", "' a'", "'é'", "'a string that is longer than others'", "NULL"],
    "DOUBLE": ["0.0", "-0.0", "'nan'::DOUBLE", "1.5", "'inf'::DOUBLE", "NULL"],
    "DECIMAL(9,2)": ["1.50", "1.51", "0", "NULL"],
    "DATE": ["DATE '2020-01-01'", "DATE '2020-01-02'", "DATE '1960-05-05'", "NULL"],
    "TIMESTAMP": ["TIMESTAMP '2020-01-01 00:00:00.000001'", "TIMESTAMP '2020-01-01'", "NULL"],
    "BOOLEAN": ["true", "false", "NULL"],
    "INTEGER[]": ["[1]", "[1, 2]", "[]", "[NULL]", "NULL"],
    "STRUCT(p INTEGER, q VARCHAR)": ["{'p': 1, 'q': 'a'}", "{'p': 1, 'q': NULL}", "{'p': 2, 'q': 'a'}", "NULL"],
}
CHECKS = {
    "INTEGER": ["{c} > 0", "{c} % 2 = 1 OR {c} > 2", "{c} IS NOT NULL", "{c} IN (1, 2, NULL)"],
    "BIGINT": ["{c} < 10"], "TINYINT": ["{c} BETWEEN 0 AND 100"], "VARCHAR": ["length({c}) < 5", "{c} LIKE '%a%'", "{c} <> ''"], "DOUBLE": ["{c} < 2"],
    "DATE": ["{c} >= DATE '2000-01-01'"], "INTEGER[]": ["len({c}) > 0"], "STRUCT(p INTEGER, q VARCHAR)": ["{c}.p < 2"], "BOOLEAN": ["{c}"],
}  # fmt: skip
COMPUTED = {
    "INTEGER": ["({c} % 3)", "({c} // 2)"], "BIGINT": ["({c} % 4)", "({c}::VARCHAR)"], "TINYINT": ["({c} % 3)"], "UBIGINT": ["({c} // 2)"], "VARCHAR": ["lower({c})", "length({c})", "(trim({c}) || 'x')"],
    "DOUBLE": ["round({c})", "abs({c})"], "DECIMAL(9,2)": ["floor({c})"], "DATE": ["year({c})"], "TIMESTAMP": ["date_trunc('day', {c})", "({c}::DATE)"], "BOOLEAN": ["(NOT {c})"], "INTEGER[]": ["len({c})"], "STRUCT(p INTEGER, q VARCHAR)": ["({c}.p)", "(lower({c}.q))"],
}  # fmt: skip


class Table:
    def __init__(self, n):
        self.name = f"t{n}"
        self.columns = [(f"c{i}" if R.random() < 0.8 else f'"C {i}"', R.choice(list(VALUES))) for i in range(R.randint(2, 5))]
        self.rules, words = [], [[c, t] for c, t in self.columns]
        others = []
        names = [c for c, _ in self.columns]
        for i, (c, t) in enumerate(self.columns):
            if t in CHECKS and R.random() < 0.4:
                rule = R.choice(CHECKS[t]).format(c=c)
                self.rules.append(("check", rule))
                words[i].append(f"CHECK ({rule})")
        for k in range(R.randint(1, 2)):
            key = R.sample(names, 1 if R.random() < 0.5 else min(2, len(names)))
            kind = "PRIMARY KEY" if k == 0 and R.random() < 0.6 else "UNIQUE"
            self.rules.append(("primary" if kind == "PRIMARY KEY" else "unique", key))
            if len(key) == 1 and R.random() < 0.5:
                words[names.index(key[0])].append(kind)
            else:
                others.append(f"{kind} ({', '.join(key)})")
        parts = [c for c, t in self.columns if t in ("INTEGER", "VARCHAR", "BIGINT")]
        # Added later, they are held against the rows that are there.
        self.create = f"CREATE TABLE {self.name} ({', '.join([' '.join(w) for w in words] + others)})"
        self.create += f" PARTITIONED BY ({R.choice(parts)})" if parts and R.random() < 0.3 else ""
        self.create += f" WITH ('format-version' = '{R.choice([2, 3])}')"
        self.plain = f"CREATE TABLE {self.name} ({', '.join(f'{c} {t}' for c, t in self.columns)})"

    def index(self, n):
        """A unique index over one to three expressions, and the constraint that it is."""
        items = [R.choice(COMPUTED[t]).format(c=c) for c, t in R.sample(self.columns, R.randint(1, min(3, len(self.columns))))]
        plain = [c for c, t in self.columns if t in ("INTEGER", "VARCHAR", "DATE", "DOUBLE")]
        if plain and R.random() < 0.4:
            items.insert(R.randrange(2), R.choice(plain))
        return f"CREATE UNIQUE INDEX {self.name}_{n} ON {self.name} ({', '.join(items)})", ("unique", items)

    def broken(self, duck):
        """Which constraints the rows in DuckDB break."""
        out = []
        for kind, what in self.rules:
            if kind == "check":
                sql = f"SELECT count(*) FROM {self.name} WHERE NOT ({what})"
            else:
                keys = ", ".join(what)
                full = " AND ".join(f"{c} IS NOT NULL" for c in what)
                sql = f"SELECT count(*) FROM (SELECT 1 FROM {self.name} WHERE {full} GROUP BY {keys} HAVING count(*) > 1)"
                if kind == "primary":
                    sql = f"SELECT ({sql}) + (SELECT count(*) FROM {self.name} WHERE NOT ({full}))"
            if duck.execute(sql).fetchone()[0]:
                out.append((kind, what))
        return out

    def row(self):
        return "(" + ", ".join(R.choice(VALUES[t][:-1] if R.random() < 0.9 else VALUES[t]) for _, t in self.columns) + ")"

    def where(self):
        c, t = R.choice(self.columns)
        return R.choice([f"{c} = {R.choice(VALUES[t])}", f"{c} IS DISTINCT FROM {R.choice(VALUES[t])}", f"{c} IS NULL", "true"])

    def change(self):
        kind = R.choice(["insert"] * 5 + ["update"] * 4 + ["merge", "merge", "delete", "copy", "numbers"])
        names = [c for c, _ in self.columns]
        c, t = R.choice(self.columns)
        if kind == "insert":
            return f"INSERT INTO {self.name} VALUES {', '.join(self.row() for _ in range(R.choice([1, 1, 1, 2, 3])))}"
        if kind == "copy":
            return f"INSERT INTO {self.name} SELECT * FROM {self.name} WHERE {self.where()}"
        if kind == "delete":
            return f"DELETE FROM {self.name} WHERE {self.where()}"
        if kind == "numbers" or kind == "update" and R.random() < 0.4:
            whole = [(c, t) for c, t in self.columns if t in ("INTEGER", "BIGINT")]
            if whole:
                c, t = R.choice(whole)
                by = R.choice(["+ 1", "* -1", "% 2"])
                return f"UPDATE {self.name} SET {c} = {c} {by} WHERE {c} < 1000 AND {self.where()}"
        if kind != "merge":
            return f"UPDATE {self.name} SET {c} = {R.choice(VALUES[t])} WHERE {self.where()}"
        rows = ", ".join(self.row() for _ in range(R.randint(1, 3)))
        types = ", ".join(f"{c}::{t} AS {c}" for c, t in self.columns)
        source = f"(SELECT DISTINCT ON ({c}) {types} FROM (VALUES {rows}) v({', '.join(names)}) ORDER BY ALL)"
        other, kept = R.choice(self.columns)
        found = R.choice([f"WHEN MATCHED THEN UPDATE SET {other} = s.{other}", "WHEN MATCHED THEN DELETE", ""])
        new = f"WHEN NOT MATCHED THEN INSERT VALUES ({', '.join('s.' + n for n in names)})"
        return f"MERGE INTO {self.name} USING {source} s ON {self.name}.{c} = s.{c} {found} {new}"


def rows(at, table):
    return sorted(map(repr, at.execute(f"SELECT {', '.join(c if '(' not in t and '[' not in t else f'{c}::VARCHAR' for c, t in table.columns)} FROM {table.name}").fetchall()))


def race(folder):
    """Three sessions insert the same keys."""
    sessions = [iceblood.connect(folder=folder, init=False, workers=2) for _ in range(3)]
    sessions[0].execute("CREATE TABLE race (k INTEGER PRIMARY KEY, who INTEGER)")
    sessions[0].execute("INSERT INTO race VALUES (-1, 0), (-2, 1), (-3, 2)")
    sessions[0].execute("CREATE TABLE counted (k INTEGER PRIMARY KEY, n INTEGER)")
    counts, wrong = [0, 0], []

    def run(who):
        try:
            for _ in range(8):
                sessions[who].execute("INSERT INTO counted VALUES (1, 1) ON CONFLICT (k) DO UPDATE SET n = counted.n + excluded.n")
            for k in range(20):
                sql = [f"INSERT INTO race VALUES ({k}, {who})", f"MERGE INTO race USING (SELECT {k} AS k) s ON false WHEN NOT MATCHED THEN INSERT VALUES (s.k, {who})", f"UPDATE race SET k = {k} WHERE k = {-1 - who}"][(k + who) % 3]
                try:
                    sessions[who].execute(sql)
                    counts[0] += 1
                except iceblood.Error as e:
                    assert "race_k_pkey" in str(e), str(e)
                    counts[1] += 1
                    continue
                if sql.startswith("UPDATE"):
                    sessions[who].execute(f"UPDATE race SET k = {-1 - who} WHERE k = {k} AND who = {who}")
        except Exception as e:
            wrong.append(e)

    threads = [threading.Thread(target=run, args=(i,)) for i in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not wrong, wrong
    assert sessions[0].execute("SELECT count(*) - count(DISTINCT k) FROM race").fetchall() == [(0,)]
    assert sessions[0].execute("SELECT * FROM counted").fetchall() == [(1, 24)]
    return counts


def upserts(folder, rounds):
    """ON CONFLICT, OR REPLACE and OR IGNORE on tables with the same keys in both, where the first row of a key counts."""
    ours, duck = iceblood.connect(folder=folder, init=False, workers=2), duckdb.connect()
    duck.execute("SET threads = 1")
    done = refused = 0
    for n in range(rounds):
        kinds = [t for t in VALUES if t not in ("INTEGER[]", "STRUCT(p INTEGER, q VARCHAR)")]
        types = [R.choice(kinds) for _ in range(4)]
        keys = R.choice([[["a"]], [["a", "b"]], [["b", "a"]], [["a"], ["b"]]])
        # With two keys DuckDB takes some rows with a null in the PRIMARY KEY for conflicts and refuses others.
        kind = "UNIQUE" if len(keys) > 1 else R.choice(["PRIMARY KEY", "UNIQUE"])
        words = [f"{kind if i == 0 else 'UNIQUE'} ({', '.join(k)})" for i, k in enumerate(keys)]
        d = f" DEFAULT {VALUES[types[2]][0]}"
        create = f"CREATE TABLE u{n} (a {types[0]}, b {types[1]}, c {types[2]}{d}, d {types[3]}, {', '.join(words)})"
        ours.execute(create)
        duck.execute(create)
        history = [create]
        for _ in range(12):
            given = R.choice([["a", "b", "c", "d"], ["a", "b", "d"], ["d", "b", "a"], ["a", "b"]])
            rows = [[R.choice(VALUES[types["abcd".index(c)]]) for c in given] for _ in range(R.choice([1, 2, 3, 6]))]
            values = ", ".join("(" + ", ".join(r) + ")" for r in rows)
            source = f"VALUES {values}"
            if R.random() < 0.4:
                source = f"SELECT {', '.join(f'x{i}::{types['abcd'.index(c)]}' for i, c in enumerate(given))} FROM (VALUES {', '.join('(' + str(i) + ', ' + ', '.join(r) + ')' for i, r in enumerate(rows))}) v(n, {', '.join(f'x{i}' for i in range(len(given)))}) ORDER BY n"
            target = f" ({', '.join(R.choice(keys))})" if len(keys) > 1 or R.random() < 0.5 else ""
            how = R.randrange(5)
            head, tail = "INSERT INTO", ""
            if len(keys) > 1 and how in (0, 2):
                # Which of several rows stays that share different keys depends on the key that DuckDB happens to check first.
                values, source = values.split("), (")[0].rstrip(")") + ")", None
                source = f"VALUES {values}"
            if how == 0:
                head = "INSERT OR IGNORE INTO"
            elif how == 1:
                head = "INSERT OR REPLACE INTO"
            elif how == 2:
                tail = f"ON CONFLICT{target if R.random() < 0.6 else ''} DO NOTHING"
            else:
                sets = R.choice(["d = excluded.d", "c = excluded.c, d = excluded.d", "c = DEFAULT", f"d = CASE WHEN u{n}.d IS NULL THEN excluded.d ELSE d END", "(c, d) = (excluded.c, excluded.d)"])
                where = R.choice(["", "", " WHERE d IS DISTINCT FROM excluded.d", f" WHERE c = {R.choice(VALUES[types[2]])}"])
                tail = f"ON CONFLICT{target} DO UPDATE SET {sets}{where}"
            sql = f"{head} u{n} ({', '.join(given)}) {source} {tail}{' RETURNING a, b, c, d' if R.random() < 0.3 else ''}"
            history.append(sql)
            got = []
            for c in (ours, duck):
                try:
                    got.append(sorted(map(repr, c.execute(sql).fetchall())))
                except (iceblood.Error, duckdb.Error) as e:
                    got.append("refused")
                    said = str(e)
                got.append(sorted(map(repr, c.execute(f"SELECT * FROM u{n}").fetchall())))
            assert got[:2] == got[2:], ("\n".join(history), got, said if "refused" in got else "")
            refused += got[0] == "refused"
            done += got[0] != "refused"
    return done, refused


def main():
    taken = refused = 0
    with tempfile.TemporaryDirectory(prefix="constraints-") as folder:
        ours, duck = iceblood.connect(folder=folder, init=False, workers=2), duckdb.connect()
        duck.execute("SET threads = 1")
        for n in range(TABLES):
            table = Table(n)
            try:
                ours.execute(table.create)
            except iceblood.Error as e:
                assert "can't be part of a key" in str(e), (table.create, str(e))
                continue
            duck.execute(table.plain)
            history = [table.create]
            step = 0
            late = R.randrange(STATEMENTS)
            for k in range(R.choice([0, 0, 1, 2])):
                sql, rule = table.index(k)
                ours.execute(sql)
                table.rules.append(rule)
                history.append(sql)
            while step < STATEMENTS:
                if late <= step and R.random() < 0.5:
                    # On the rows that are there.
                    late = STATEMENTS
                    sql, rule = table.index("late")
                    table.rules.append(rule)
                    broken = table.broken(duck)
                    try:
                        ours.execute(sql)
                        history.append(sql)
                        error = None
                    except iceblood.Error as e:
                        error = str(e)
                        table.rules.pop()
                    assert bool(broken) == (error is not None), ("\n".join(history), sql, broken, error)
                together = R.choice([1, 1, 1, 3])
                step += together
                changes = [table.change() for _ in range(together)]
                history += changes
                duck.execute("BEGIN")
                error = None
                if together > 1:
                    ours.execute("BEGIN")
                broken = []
                for sql in changes:
                    try:
                        duck.execute(sql)
                    except duckdb.Error as e:
                        broken = [("duckdb", str(e))]
                    broken = broken or table.broken(duck)
                    try:
                        ours.execute(sql)
                    except iceblood.Error as e:
                        error = str(e)
                    # The statement itself has to be refused, not the COMMIT.
                    assert bool(broken) == (error is not None), ("\n".join(history), sql, broken, error)
                    if broken:
                        break
                if together > 1:
                    ours.execute("ROLLBACK" if broken else "COMMIT")
                duck.execute("ROLLBACK" if broken else "COMMIT")
                refused += bool(broken)
                taken += not broken
                a, b = rows(ours, table), rows(duck, table)
                assert a == b, ("\n".join(history), a, b)
        upserted = upserts(folder, TABLES)
        counts = race(folder)
    print(f"seed {SEED}: {TABLES} tables, {taken} changes taken and {refused} refused, as they should be; {upserted[0]} upserts taken and {upserted[1]} refused as in DuckDB; three sessions wrote {counts[0]} keys, {counts[1]} were there already")


main()
