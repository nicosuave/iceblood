"""Random CREATE TABLE AS, CREATE OR REPLACE, ALTER, DROP and changes of rows, in iceblood and in DuckDB, whose
rows are compared after each statement. At the end PyIceberg and DuckDB's iceberg extension read the tables.

    ddl_random.py ICEBLOOD SEED STEPS [--catalog]

With --catalog the tables are in the REST catalog that ICEBERG_CATALOG_URI names, such as rest_catalog.py's. They
go in the namespace `default`, which has to be there.
"""
import csv, io, os, random, subprocess, sys, tempfile
import duckdb
from pyiceberg.table import StaticTable
import duckdb_ext_dir

ice, seed, steps = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
catalog = "--catalog" in sys.argv
R = random.Random(seed)
root = tempfile.mkdtemp(prefix=f"iceblood-ddl-{seed}-")
duck = duckdb.connect()

TYPES = {"int": ["1", "-7", "2000000000"], "bigint": ["5", "9000000000"], "float": ["1.5", "-0.25"], "double": ["2.5", "1e10"], "decimal(9,2)": ["1.25", "-99"], "decimal(18,2)": ["1.25", "123456789012.5"], "varchar": ["'a'", "'ü b'", "''"], "date": ["date '2024-02-29'", "date '1960-01-01'"], "boolean": ["true", "false"], "int[]": ["[1, null]", "[]"]}
WIDER = {"int": "bigint", "float": "double", "decimal(9,2)": "decimal(18,2)"}
tables = {}  # name: [version, {column: type}, partition column]
serial = 0


def run_ice(sql):
    p = subprocess.run([ice, *([] if catalog else ["--folder", root]), sql], capture_output=True, text=True)
    if p.returncode:
        return p.stderr.strip() or "failed"
    # A line of nothing is a row of one empty text.
    return [r or [""] for r in csv.reader(io.StringIO(p.stdout)) if not r or not r[0].startswith("time_us")]


def run_duck(sql):
    try:
        c = duck.execute(sql)
        return [[d[0] for d in c.description]] + [["NULL" if v is None else str(v) for v in r] for r in c.fetchall()]
    except duckdb.Error as e:
        return str(e).split("\n")[0]


def stop(i, sql, *what):
    print(f"seed {seed}, step {i}: {sql}", *what, sep="\n  ")
    sys.exit(1)


def fresh(kind):
    global serial
    serial += 1
    return f"{kind}{serial}"


def value(t):
    return "null" if R.random() < 0.2 else R.choice(TYPES[t])


def options(version, part):
    return (f" partitioned by ({part})" if part else "") + f" with ('format-version' = '{version}')"


def part_for(columns):
    c, t = R.choice(list(columns.items()))
    ways = {"int": ["{}", "bucket(3, {})", "truncate(10, {})"], "bigint": ["{}", "bucket(3, {})"], "varchar": ["{}", "truncate(1, {})"], "date": ["{}", "year({})", "month({})"], "decimal(9,2)": ["{}"], "boolean": ["{}"]}
    return (c, R.choice(ways[t]).format(c)) if t in ways else (None, None)


def create():
    """A statement for each engine, and the table that it leaves."""
    name, version = R.choice(list(tables)) if tables and R.random() < 0.3 else fresh(f"t{seed}_"), 2 if catalog else R.choice([2, 3])
    verb = "create or replace table" if name in tables else "create table"
    if tables and R.random() < 0.6:
        source = R.choice(list(tables))
        items = R.sample(list(tables[source][1].items()), R.randint(1, len(tables[source][1])))
        columns = {(c if R.random() < 0.7 else fresh("c")): t for c, t in items}
        query = "select " + ", ".join(f"{old} as {new}" for (old, _), new in zip(items, columns)) + f" from {source}" + R.choice(["", " where false", ""])
        # An int column of a query is a bigint here, and a float a double.
        stored = {c: {"int": "bigint", "float": "double", "int[]": "int[]"}.get(t, t) for c, t in columns.items()}
        casts = "select " + ", ".join(f"cast({old} as {t}) as {new}" for (old, _), (new, t) in zip(items, stored.items())) + query[query.rindex(" from "):]
        col, part = part_for(stored) if R.random() < 0.4 else (None, None)
        if name in tables:
            version = max(version, tables[name][0])
        return name, f"{verb} {name}{options(version, part)} as {query}", f"{verb} {name} as {casts}", [version, stored, col]
    columns = {fresh("c"): R.choice(list(TYPES)) for _ in range(R.randint(1, 5))}
    col, part = part_for(columns) if R.random() < 0.4 else (None, None)
    body = f"({', '.join(f'{c} {t}' for c, t in columns.items())})"
    if name in tables:
        version = max(version, tables[name][0])
    return name, f"{verb} {name} {body}{options(version, part)}", f"{verb} {name} {body}", [version, columns, col]


def change(name):
    """A change of `name`: the statement for iceblood and for DuckDB, or none for DuckDB if it does nothing there."""
    version, columns, part = tables[name]
    k, c = R.random(), R.choice(list(columns))
    if k < 0.35:
        given = R.sample(list(columns), R.randint(1, len(columns)))
        rows = ", ".join(f"({', '.join(value(columns[g]) for g in given)})" for _ in range(R.randint(1, 5)))
        sql = f"insert into {name} ({', '.join(given)}) values {rows}"
        return sql, sql
    if k < 0.45:
        sql = R.choice([f"update {name} set {c} = {value(columns[c])} where {R.choice(list(columns))} is not null", f"delete from {name} where {c} = {R.choice(TYPES[columns[c]])}"])
        return sql, sql
    if k < 0.6:
        new, t = fresh("c"), R.choice(list(TYPES))
        default = f" default {R.choice(TYPES[t])}" if version == 3 and t != "int[]" and R.random() < 0.6 else ""
        columns[new] = t
        sql = f"alter table {name} add column {new} {t}{default}"
        return sql, sql
    if k < 0.7:
        sql = f"alter table {name} drop column {c}"
        if len(columns) > 1 and c != part:
            del columns[c]
        elif len(columns) > 1:
            return sql, "select error('the table is partitioned by it')"
        return sql, sql
    if k < 0.78:
        new = fresh("c")
        tables[name][1] = {new if x == c else x: t for x, t in columns.items()}
        tables[name][2] = new if part == c else part
        sql = f"alter table {name} rename column {c} to {new}"
        return sql, sql
    if k < 0.84 and columns[c] in WIDER:
        columns[c] = WIDER[columns[c]]
        sql = f"alter table {name} alter column {c} set data type {columns[c]}"
        return sql, sql
    if k < 0.9:
        sql = f"alter table {name} alter column {c} set not null"
        if run_duck(f"select count(*) from {name} where {c} is null")[1] == ["0"]:
            run_ice(sql)
            sql = f"alter table {name} alter column {c} drop not null"
            return sql, None
        return sql, "select error('it has nulls')"
    if k < 0.94 and version == 3 and columns[c] != "int[]":
        sql = f"alter table {name} alter column {c} set default {value(columns[c])}"
        return sql, sql
    if k < 0.96 and version == 2 and not catalog:
        tables[name][0] = 3
        return f"alter table {name} set ('format-version' = '3')", None
    col, p = part_for(columns)
    tables[name][2] = col
    return f"alter table {name} " + (f"set partitioned by ({p})" if p else "reset partitioned by"), None


def compare(i, sql, name):
    order = f"select * from {name} order by all"
    names = run_duck(f"select * from {name} limit 0")[0]
    order = f"select {', '.join(f'cast({c} as varchar) as {c}' if t == 'int[]' else c for c, t in tables[name][1].items())} from {name} order by {', '.join(str(k + 1) for k in range(len(names)))}"
    a, b = run_ice(order), run_duck(order)
    norm = lambda rows: [rows[0]] + [[{"True": "true", "False": "false"}.get(v, v) for v in r] for r in rows[1:]]
    if isinstance(a, str) or isinstance(b, str) or norm(a) != norm(b):
        stop(i, sql, f"iceblood {a}", f"DuckDB   {b}")
    if run_ice(f"select * from {name} limit 0")[0] != names:
        stop(i, sql, "the columns differ")


done = 0
for i in range(steps):
    if tables and R.random() < 0.03:
        name = R.choice(list(tables))
        a, b = run_ice(f"drop table {name}"), run_duck(f"drop table {name}")
        del tables[name]
        if isinstance(a, str) or not isinstance(run_ice(f"select * from {name}"), str):
            stop(i, f"drop table {name}", a)
        continue
    if not tables or R.random() < 0.2:
        name, mine, theirs, table = create()
    else:
        name = R.choice(list(tables))
        table = None
        mine, theirs = change(name)
    a, b = run_ice(mine), run_duck(theirs) if theirs else []
    if isinstance(a, str) != isinstance(b, str):
        stop(i, mine, f"iceblood {a}", f"DuckDB   {b}")
    if table and isinstance(a, list):
        tables[name] = table
        if " as select" in mine and a[1:] != b[1:]:
            stop(i, mine, f"iceblood {a}", f"DuckDB   {b}")
    done += isinstance(a, list)
    if name in tables:
        compare(i, mine, name)

other = duckdb_ext_dir.connect()
if catalog:
    from pyiceberg.catalog import load_catalog

    env = os.environ
    # A catalog that hands out storage keys needs none from us.
    s3 = {} if "AWS_ENDPOINT_URL" not in env else {"s3.endpoint": env["AWS_ENDPOINT_URL"], "s3.access-key-id": env["AWS_ACCESS_KEY_ID"], "s3.secret-access-key": env["AWS_SECRET_ACCESS_KEY"], "s3.region": env["AWS_REGION"]}
    for key in ("warehouse", "credential", "token", "scope"):
        if f"ICEBERG_CATALOG_{key.upper()}" in env:
            s3[key] = env[f"ICEBERG_CATALOG_{key.upper()}"]
    held = load_catalog("c", uri=env["ICEBERG_CATALOG_URI"], **s3)
for name, (version, columns, _) in tables.items():
    items = ", ".join(columns)
    want = duck.execute(f"select {items} from {name} order by all").fetchall()
    if catalog:
        p = held.load_table(f"default.{name}").scan().to_arrow()
    else:
        v = open(f"{root}/{name}/metadata/version-hint.text").read()
        file = f"{root}/{name}/metadata/v{v}.metadata.json"
        p = StaticTable.from_metadata(file).scan().to_arrow()
        got = other.execute(f"select {items} from iceberg_scan('{file}') order by all").fetchall()
        if got != want:
            stop("end", name, "DuckDB's extension reads other rows", got[:5], want[:5])
    got = duck.execute(f"select {items} from p order by all").fetchall()
    if got != want:
        stop("end", name, "PyIceberg reads other rows", got[:5], want[:5])
    print(f"{name}: {len(want)} rows of {len(columns)} columns", end="; ")
print(f"\nseed {seed}: {done} of {steps} statements succeeded in both")
