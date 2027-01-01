#!/usr/bin/env python3
"""Random filters and joins over attached SQLite, DuckDB and PostgreSQL tables with columns of many types.

Usage: typed.py BINARY [SEED [QUERIES]] [--engines sqlite,duckdb,postgres]

Each query runs on the attached table, where conditions and join keys are sent to the database, and on a local copy made
through the same attachment, where nothing is. Both have to give the same rows. SQLite's columns hold numbers beside texts.
A query that only one side refuses, with "out of range", isn't a fault: the other had no row left for that condition.
Engines whose ADBC driver (or PostgreSQL's server) is missing are skipped.
"""
import argparse
import collections
import os
import random
import re
import sqlite3
import subprocess
import tempfile
from pathlib import Path

import attach as A

PER_RUN = 50  # queries in one process

# column: (type in DuckDB, PostgreSQL and iceblood, values)
COMMON = {
    "r": ("real", ["0.1", "0.2", "0.3", "1.5", "-0.1", "16777216", "16777217", "3.4e38", "'NaN'", "'Infinity'", "'-Infinity'", "0", "1e-40"]),
    "f": ("double precision", ["0.1", "0.30000000000000004", "1e300", "9007199254740993", "'NaN'", "'Infinity'", "'-Infinity'", "0", "-2.5", "0.3"]),
    "m": ("decimal(9,2)", ["0.10", "1.5", "-3.33", "9999999.99", "0", "12.34"]),
    "w": ("decimal(30,10)", ["0.1", "12345678901234567890.0123456789", "-0.0000000001", "1", "100"]),
    "b": ("smallint", ["-32768", "32767", "0", "1", "-5", "42"]),
    "i": ("integer", ["-2147483648", "2147483647", "0", "1", "7", "42"]),
    "l": ("bigint", ["-9223372036854775807", "9223372036854775807", "9007199254740993", "0", "1", "42"]),
    "t": ("boolean", ["true", "false"]),
    "d": ("date", ["'1970-01-01'", "'1969-12-31'", "'2024-02-29'", "'0001-01-01'", "'9999-12-31'", "'1582-10-10'", "'2024-03-31'"]),
    "s": ("timestamp", ["'1970-01-01 00:00:00'", "'1969-12-31 23:59:59.999999'", "'2024-02-29 12:34:56.123456'", "'2024-03-31 02:30:00'", "'2024-03-31 00:00:00'", "'9999-12-31 23:59:59'", "'1900-01-01 00:00:00.5'"]),
    "z": ("timestamp with time zone", ["'1970-01-01 00:00:00+00'", "'2024-03-31 02:30:00+02'", "'2024-02-29 23:30:00.000001-05'", "'2024-03-31 00:00:00+00'", "'1900-01-01 00:00:00.5+00'"]),
    "c": ("varchar(20)", ["''", "'a'", "'A'", "'a '", "' a'", "'\u00e9'", "'e\u0301'", "'a\\b'", "'%'", "'O''Brien'", "'42'", "'zzz'"]),
    "h": ("char(4)", ["'a'", "'ab  '", "''", "'abcd'", "'42'"]),
    "u": ("uuid", ["'00000000-0000-0000-0000-000000000000'", "'ffffffff-ffff-ffff-ffff-ffffffffffff'", "'80000000-0000-4000-8000-000000000001'", "'7fffffff-0000-4000-8000-000000000001'"]),
}
DUCKDB = {
    "n": ("timestamp_ns", ["'2024-02-29 12:34:56.123456789'", "'2024-02-29 12:34:56.123456'", "'1969-12-31 23:59:59.999999999'"]),
    "y": ("utinyint", ["0", "255", "7"]),
    "q": ("ubigint", ["0", "18446744073709551615", "42"]),
    "g": ("hugeint", ["0", "99999999999999999999999999999999999999", "-5", "42"]),
    "k": ("timestamp_s", ["'2024-02-29 12:34:56'", "'1970-01-01 00:00:00'"]),
    "e": ("timestamp_ms", ["'2024-02-29 12:34:56.123'", "'1969-12-31 23:59:59.999'"]),
    "o": ("time", ["'00:00:00'", "'23:59:59.999999'", "'12:34:56.5'"]),
}
# The type is the one that iceblood reads; what the column is declared as in SQLite is in DECLARED.
SQLITE = {
    "i": ("bigint", ["-9223372036854775807", "9223372036854775807", "0", "1", "42", "9007199254740993"]),
    "f": ("double", ["0.1", "1e300", "0", "-2.5", "0.3", "9007199254740992"]),
    "c": ("varchar", COMMON["c"][1]),
    "x": ("varchar", ["'42'", "42", "'a'", "4.5", "'4.5'", "'042'", "' 42'", "''"]),
    "m": ("double", ["1", "2.5", "'3'", "1e10"]),
    "j": ("varchar", ["'7'", "'x'", "7", "'07'"]),
    "d": ("varchar", ["'2024-02-29'", "'1969-12-31'"]),
}
DECLARED = {"i": "integer", "f": "real", "c": "text", "x": "", "m": "numeric", "j": "integer", "d": "date"}

NUMBERS = ["0.1", "0.3", "1.5", "42", "0.100000001", "16777217", "0.105", "-0.5"]
MOMENTS = ["date '2024-02-29'", "timestamp '2024-02-29 12:34:56.123456'", "timestamp '2024-03-31 00:00:00'", "timestamptz '2024-03-31 00:30:00+00'", "date '1969-12-31'", "timestamp_ns '2024-02-29 12:34:56.123456500'"]


class Queries:
    def __init__(self, rng: random.Random, cols: dict):
        self.rng, self.cols = rng, cols

    def literal(self, col: str) -> str:
        typ, values = self.cols[col]
        v = self.rng.choice(values)
        if typ == "boolean" or typ == "uuid":
            return f"{v}::{typ}"
        if "char" in typ:
            return v if v.startswith("'") else f"({v})::varchar"
        if not v.startswith("'") and self.rng.random() < 0.6:
            return self.rng.choice([v, v, v + "::double"] + NUMBERS)
        if ("date" in typ or "timestamp" in typ) and self.rng.random() < 0.4:
            return self.rng.choice(MOMENTS)
        return f"{v}::{typ}" if v.startswith("'") else f"({v})::{typ}"

    def condition(self, prefix: str = "") -> str:
        r = self.rng
        col = r.choice(list(self.cols))
        name, lit = prefix + col, lambda: self.literal(col)
        kind = r.randrange(10)
        if kind < 4:
            return f"{name} {r.choice(['=', '=', '<>', '<', '<=', '>', '>='])} {lit()}"
        if kind == 4:
            return f"{name} in ({', '.join(lit() for _ in range(r.randint(1, 4)))})"
        if kind == 5:
            return f"{name} between {lit()} and {lit()}"
        if kind == 6:
            return f"{name} is {r.choice(['', 'not '])}null"
        if kind == 7:
            return f"not ({name} {r.choice(['=', '<', '>='])} {lit()})"
        if kind == 8:
            return f"({self.condition(prefix)} or {self.condition(prefix)})"
        if r.random() < 0.5:
            return f"{name} not in ({lit()}, {lit()})"
        return f"{name} is {r.choice(['', 'not '])}distinct from {lit()}"

    def query(self) -> str:
        """FAR stands for the attached table, NEAR for the local copy."""
        r = self.rng
        where = " and ".join(self.condition() for _ in range(r.choice([1, 1, 2, 3])))
        col = r.choice(list(self.cols))
        kind = r.randrange(8)
        if kind < 4:
            return f"select id v from FAR where {where}"
        if kind == 4:
            return f"select count(*) v from FAR where {where}"
        if kind == 5:
            return f"select a.id v from FAR a join NEAR b on a.{col} = b.{col} where b.id < {r.choice([3, 20, 200])}"
        if kind == 6:
            return f"select a.id v from FAR a where {r.choice(['', 'not '])}exists (select 1 from NEAR b where b.{col} = a.{col} and b.id < {r.choice([2, 9])})"
        return f"select b.id v from NEAR b left join FAR a on a.{col} = b.{col} and {self.condition('a.')} where b.id < 30"


def rows_sql(rng: random.Random, cols: dict, count: int, casts: bool) -> str:
    def value(typ: str, values: list[str]) -> str:
        if rng.random() < 0.12:
            return "null"
        v = rng.choice(values)
        return v if not casts else f"{v}::{typ}" if v.startswith("'") else f"({v})::{typ}"
    return ", ".join("(" + ", ".join([str(i)] + [value(*c) for c in cols.values()]) + ")" for i in range(count))


def make(engine: str, rng: random.Random, tmp: Path, drivers: dict):
    """Fills `tt` in a new database. Returns (columns, ATTACH statement, the table's name, environment), None to skip."""
    drv = drivers.get(engine)
    if not drv:
        return None
    path, env = A.sql_escape_str(drv["path"]), {}
    if engine == "sqlite":
        con = sqlite3.connect(tmp / "x.sqlite")
        con.execute("create table tt (id integer, " + ", ".join(f"{c} {DECLARED[c]}" for c in SQLITE) + ")")
        # More rows than the driver puts into a batch, 1,024.
        con.execute("insert into tt values " + rows_sql(rng, SQLITE, 3000, False))
        con.commit()
        con.close()
        return SQLITE, f"attach '{tmp}/x.sqlite' as ex (type adbc, driver {path}); ", "ex.main.tt", env
    cols = {**COMMON, **(DUCKDB if engine == "duckdb" else {})}
    fill = ["create table tt (id integer, " + ", ".join(f"{c} {t}" for c, (t, _) in cols.items()) + ")", "insert into tt values " + rows_sql(rng, cols, 200, True)]
    if engine == "duckdb":
        import duckdb
        con = duckdb.connect(str(tmp / "x.duckdb"))
        for sql in fill:
            con.execute(sql)
        con.close()
        if drv.get("ld_preload"):
            env["LD_PRELOAD"] = drv["ld_preload"]
        return cols, f"attach '{tmp}/x.duckdb' as ex (type adbc, driver {path}, entrypoint {A.sql_escape_str(drv['entrypoint'])}); ", "ex.main.tt", env
    started = A.start_local_postgres(Path(tempfile.mkdtemp(prefix="typed-pg-")))
    if not started:
        return None
    import adbc_driver_postgresql.dbapi as pg
    with pg.connect(started[0]) as con:
        with con.cursor() as cur:
            for sql in ["drop table if exists tt"] + fill:
                cur.execute(sql)
        con.commit()
    return cols, f"attach {A.sql_escape_str(started[0])} as ex (type adbc, driver {path}); ", "ex.public.tt", env


def run(binary: str, folder: Path, env: dict, sql: str):
    p = subprocess.run([binary, "--no-init", "--folder", str(folder), "--mode", "json", sql], capture_output=True, text=True, timeout=120, env={**os.environ, **env})
    return p.returncode, p.stdout, p.stderr


def answers(out: str, count: int) -> list[list[int]]:
    by = collections.defaultdict(list)
    for i, v in re.findall(r"Q(\d+)\|(-?\d+)", out):
        by[int(i)].append(int(v))
    return [sorted(by[i]) for i in range(count)]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("binary")
    ap.add_argument("seed", nargs="?", type=int, default=1)
    ap.add_argument("queries", nargs="?", type=int, default=300)
    ap.add_argument("--engines", default="sqlite,duckdb,postgres")
    a = ap.parse_args()
    drivers, bad = A.discover_drivers(), 0
    for engine in a.engines.split(","):
        rng = random.Random(f"{engine} {a.seed}")
        tmp = Path(tempfile.mkdtemp(prefix="typed-"))
        made = make(engine, rng, tmp, drivers)
        if not made:
            print(f"{engine}: skipped, no driver or server")
            continue
        cols, att, far, env = made
        folder = tmp / "lake"
        folder.mkdir()
        rc, out, err = run(a.binary, folder, env, att + f"create table near as select * from {far}")
        if rc:
            print(f"BAD {engine}: can't copy the table: {(out + err)[-400:]}")
            bad += 1
            continue
        gen, seen = Queries(rng, cols), collections.Counter()

        def both(some: list[str]):
            def script(table: str) -> str:
                return "; ".join(f"select 'Q{i}|' || coalesce(v, -1)::varchar qv from ({q}) x".replace("FAR", table).replace("NEAR", "near") for i, q in enumerate(some))
            return run(a.binary, folder, env, att + script(far)), run(a.binary, folder, env, script("near"))

        for _ in range(max(1, a.queries // PER_RUN)):
            queries = [gen.query() for _ in range(PER_RUN)]
            (rc1, out1, _), (rc2, out2, _) = both(queries)
            alone = queries
            if rc1 == rc2 == 0:
                one, two = answers(out1, PER_RUN), answers(out2, PER_RUN)
                alone = [q for q, x, y in zip(queries, one, two) if x != y]
                seen["same"] += PER_RUN - len(alone)
                seen["rows"] += sum(map(len, two))
            for q in alone:
                (rc1, out1, err1), (rc2, out2, err2) = both([q])
                if rc1 and rc2:
                    seen["refused"] += 1
                elif (rc1 or rc2) and "out of range" in err1 + err2:
                    seen["refused by one"] += 1
                elif rc1 == rc2 and answers(out1, 1) == answers(out2, 1):
                    seen["same"] += 1
                else:
                    bad += 1
                    if bad <= 10:
                        print(f"BAD {engine}: {q}\n  attached: {err1[-300:] if rc1 else str(answers(out1, 1))[:200]}\n  local:    {err2[-300:] if rc2 else str(answers(out2, 1))[:200]}")
        print(f"{engine}, seed {a.seed}: {dict(seen)}")
    A.cleanup_all()
    print(f"{bad} bad")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
