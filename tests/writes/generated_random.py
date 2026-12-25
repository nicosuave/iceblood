"""Random changes of tables with generated columns, in iceblood and in DuckDB.

    generated_random.py ICEBLOOD SEED [TABLES [STATEMENTS]]

Each statement has to be taken by both or refused by both, and then all rows, a filter and an aggregate over the generated columns have to be the same. At the end PyIceberg, which doesn't know of generated columns, renames
the stored columns and appends rows: iceblood must read them all with the values that their expressions have.
"""

import os
import pathlib
import random
import sys
import tempfile

import duckdb
from pyiceberg.catalog.sql import SqlCatalog

os.environ["ICEBLOOD_BINARY"] = os.path.abspath(sys.argv[1])
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "python" / "src"))
import iceblood  # noqa: E402

SEED, TABLES, STATEMENTS = int(sys.argv[2]), int(sys.argv[3]) if len(sys.argv) > 3 else 8, int(sys.argv[4]) if len(sys.argv) > 4 else 25
R = random.Random(SEED)

# Values of each type, and expressions with their types over columns of it.
VALUES = {
    "INTEGER": ["1", "2", "-3", "40", "2147483647", "NULL"],
    "BIGINT": ["5", "0", "5000000000", "NULL"],
    "UTINYINT": ["0", "7", "200", "NULL"],
    "VARCHAR": ["'a'", "'Bc'", "'12'", "''", "NULL"],
    "DATE": ["DATE '2024-01-31'", "DATE '1960-05-05'", "NULL"],
    "INTERVAL": ["INTERVAL 1 MONTH", "INTERVAL '3 days'", "NULL"],
    "DECIMAL(9,2)": ["1.50", "-0.01", "NULL"],
}
SHAPES = {
    "INTEGER": ["{c} * 2", "{c} + 1", "abs({c})", "{c} % 3", "CASE WHEN {c} > 1 THEN 'x' ELSE 'y' END", "{c} IS NULL"],
    "BIGINT": ["{c} // 2", "{c} - 1", "{c} > 3"],
    "UTINYINT": ["{c} + 60", "{c}::INTEGER * 1000"],
    "VARCHAR": ["upper({c})", "{c} || '!'", "length({c})", "{c} LIKE '%c'"],
    "DATE": ["{c} + 1", "year({c})", "date_trunc('month', {c})"],
    "INTERVAL": ["{c} + INTERVAL 1 DAY", "{c} > INTERVAL '4 days'"],
    "DECIMAL(9,2)": ["{c} * 2", "round({c}, 1)"],
}


class Table:
    def __init__(self, n):
        self.name = f"t{n}"
        self.fresh = 0
        self.stored = [(self.new("c"), R.choice(list(VALUES))) for _ in range(R.randint(2, 4))]
        self.made, words = [], [f"{c} {t}" for c, t in self.stored]
        for _ in range(R.randint(1, 3)):
            g = self.new("g")
            c, t = R.choice(self.stored)
            e = R.choice(SHAPES[t]).format(c=c)
            if self.made and R.random() < 0.3:
                e = R.choice(["{c} IS NULL", "{c}::VARCHAR", "coalesce({c}::VARCHAR, '-')"]).format(c=R.choice(self.made))
            self.made.append(g)
            words.insert(R.randint(0, len(words)), f"{g} {R.choice(['', '', 'VARCHAR '])}{R.choice(['', 'GENERATED ALWAYS '])}AS ({e})")
        self.create = f"CREATE TABLE {self.name} ({', '.join(words)})"

    def new(self, front):
        self.fresh += 1
        return f"{front}{self.fresh}" if R.random() < 0.7 else f'"{front.upper()} {self.fresh}"'

    def row(self):
        return "(" + ", ".join(R.choice(VALUES[t]) for _, t in self.stored) + ")"

    def where(self):
        if R.random() < 0.5:
            g = R.choice(self.made or ["1"])
            return R.choice([f"{g} IS NULL", f"{g}::VARCHAR > '3'", f"{g} IS NOT NULL"])
        c, t = R.choice(self.stored)
        return f"{c} IS DISTINCT FROM {R.choice(VALUES[t])}"

    def change(self):
        """A statement, and what to do if it is taken."""
        kind = R.choice(["insert"] * 6 + ["update"] * 3 + ["delete", "merge", "copy", "rename", "rename", "drop", "cascade", "add", "bad"])
        c, t = R.choice(self.stored)
        if kind == "insert":
            return f"INSERT INTO {self.name} VALUES {', '.join(self.row() for _ in range(R.randint(1, 4)))}", None
        if kind == "copy":
            return f"INSERT INTO {self.name} BY NAME SELECT {', '.join(n for n, _ in self.stored)} FROM {self.name} WHERE {self.where()}", None
        if kind == "update":
            return f"UPDATE {self.name} SET {c} = {R.choice(VALUES[t])} WHERE {self.where()}", None
        if kind == "delete":
            return f"DELETE FROM {self.name} WHERE {self.where()} AND {self.where()}", None
        if kind == "merge":
            other, kept = R.choice(self.stored)
            return f"MERGE INTO {self.name} USING (SELECT {R.choice(VALUES[t])}::{t} AS k) s ON {self.name}.{c} = s.k WHEN MATCHED THEN UPDATE SET {other} = {R.choice(VALUES[kept])} WHEN NOT MATCHED THEN INSERT ({c}) VALUES (s.k)", None
        if kind == "bad" and self.made:
            g = R.choice(self.made)
            return R.choice([f"UPDATE {self.name} SET {g} = NULL", f"INSERT INTO {self.name} ({g}) VALUES (NULL)", f"ALTER TABLE {self.name} ALTER {g} TYPE VARCHAR", f"ALTER TABLE {self.name} RENAME {g} TO {c}"]), None
        if kind == "add":
            n, t = self.new("c"), R.choice(list(VALUES))
            return f"ALTER TABLE {self.name} ADD COLUMN {n} {t}", lambda: self.stored.append((n, t))
        if kind == "rename":
            old, new = R.choice([n for n, _ in self.stored] + self.made), self.new("r")

            def renamed():
                self.stored = [(new if n == old else n, t) for n, t in self.stored]
                self.made = [new if n == old else n for n in self.made]

            return f"ALTER TABLE {self.name} RENAME {old} TO {new}", renamed
        gone = R.choice([n for n, _ in self.stored] + self.made)
        return f"ALTER TABLE {self.name} DROP {gone}{' CASCADE' if kind == 'cascade' else ''}", "look"


def read(at, sql):
    return sorted(map(repr, at.execute(sql).fetchall()))


def columns(duck, table):
    return [f'"{n}"' for (n,) in duck.execute(f"SELECT column_name FROM (DESCRIBE {table.name})").fetchall()]


def compare(ice, duck, table, after):
    names = columns(duck, table)
    texts = ", ".join(f"{n}::VARCHAR" for n in names)
    sqls = [f"SELECT {texts} FROM {table.name}", f"SELECT * EXCLUDE ({names[0]}) FROM (SELECT COLUMNS(*)::VARCHAR FROM {table.name})" if len(names) > 1 else f"SELECT count(*) FROM {table.name}"]
    if table.made:
        g = R.choice(table.made)
        sqls += [f"SELECT count(*), count(DISTINCT {g}), min({g})::VARCHAR FROM {table.name}", f"SELECT count(*) FROM {table.name} WHERE {table.where()}", f"SELECT {g}::VARCHAR, count(*) FROM {table.name} GROUP BY 1"]
    for sql in sqls:
        got, wanted = read(ice, sql), read(duck, sql)
        assert got == wanted, f"after {after}\n{sql}\niceblood: {got[:5]}\nDuckDB:   {wanted[:5]}"


def tried(at, sql):
    try:
        at.execute(sql).fetchall()
        return None
    except Exception as e:  # noqa: BLE001
        return str(e)


def elsewhere(folder, ice, table):
    """PyIceberg changes the table."""
    place = pathlib.Path(folder) / table.name
    newest = max((place / "metadata").glob("*.metadata.json"), key=lambda p: (p.stat().st_mtime_ns, p.name))
    catalog = SqlCatalog("c", uri=f"sqlite:///{folder}/c.db", warehouse=f"file://{folder}/other")
    catalog.create_namespace("n")
    t = catalog.register_table(f"n.{table.name}", str(newest))
    before = ice.execute(f"SELECT * FROM {table.name}").fetchall()
    order = [d[0] for d in ice.execute(f"SELECT * FROM {table.name} LIMIT 0").description]
    stored = [f.name for f in t.schema().fields]
    # Each name goes to another column, so a generated column that went by names would read a wrong one.
    if len(stored) > 1:
        with t.update_schema() as u:
            for i, n in enumerate(stored):
                u.rename_column(n, f"moved {i}")
        with t.update_schema() as u:
            for i in range(len(stored)):
                u.rename_column(f"moved {i}", stored[(i + 1) % len(stored)])
    t = catalog.load_table(f"n.{table.name}")
    rows = t.scan().to_arrow()
    t.append(rows)
    where = catalog.load_table(f"n.{table.name}").metadata_location
    now = ice.execute(f"SELECT * FROM iceberg_scan('{where}')").fetchall()
    named = [d[0] for d in ice.execute(f"SELECT * FROM iceberg_scan('{where}') LIMIT 0").description]
    assert len(order) == len(named) and [n for n in named if n not in stored] == [n for n in order if n not in stored], (order, named)
    assert sorted(map(repr, now)) == sorted(map(repr, before + before)), f"{table.create}\n{now[:4]}\n{before[:4]}"


def main():
    taken = refused = 0
    with tempfile.TemporaryDirectory() as folder:
        ice, duck = iceblood.connect(folder=folder, init=False), duckdb.connect()
        for n in range(TABLES):
            table = Table(n)
            a, b = tried(ice, table.create), tried(duck, table.create)
            assert (a is None) == (b is None), f"{table.create}\niceblood: {a}\nDuckDB: {b}"
            if a:
                continue
            log = [table.create]
            for _ in range(STATEMENTS):
                sql, then = table.change()
                log.append(sql)
                a, b = tried(ice, sql), tried(duck, sql)
                if a and not b and ("INSERT" in sql or "UPDATE" in sql) :
                    # DuckDB only looks at what a cast to the declared type gives, and then can't read the table.
                    assert tried(duck, f"SELECT * FROM {table.name}"), f"{chr(10).join(log)}\niceblood alone refuses it: {a}"
                    duck.execute(f"DROP TABLE {table.name}")
                    break
                assert (a is None) == (b is None), f"{chr(10).join(log)}\niceblood: {a}\nDuckDB: {b}"
                taken, refused = taken + (a is None), refused + (a is not None)
                if a is None and then == "look":
                    left = columns(duck, table)
                    table.stored = [(c, t) for c, t in table.stored if f'"{c.strip(chr(34))}"' in left]
                    table.made = [g for g in table.made if f'"{g.strip(chr(34))}"' in left]
                elif a is None and then:
                    then()
                compare(ice, duck, table, "\n".join(log))
            else:
                if n == 0:
                    elsewhere(folder, ice, table)
    print(f"seed {SEED}: {taken} changes taken and {refused} refused, as in DuckDB")


main()
