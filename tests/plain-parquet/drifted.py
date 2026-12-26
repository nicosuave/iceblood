#!/usr/bin/env python3
"""Checks queries over Parquet files whose columns differ against DuckDB.

    drifted.py BINARY [--seed N] [--sets N]

Each set has files with the same names of columns in another order, in another case, of other types, some of them missing,
with other fields in their structs, in directories with odd keys. Queries read them by name and by position, filter,
group, sort and limit by the columns, by the keys and by `filename` and `file_row_number`. Both engines have to give the
same rows, or both refuse. What only one of them refuses is counted, and printed with --all: without `union_by_name`
DuckDB casts to the type in the first file, and iceblood asks for the option where that could lose something.
"""
import argparse
import csv
import io
import os
import random
import re
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor

TYPES = {
    "int": (["TINYINT", "SMALLINT", "INTEGER", "BIGINT", "HUGEINT", "UTINYINT", "UBIGINT"], lambda r: str(r.choice([0, 1, 2, 3, 100, r.randrange(120)]))),
    "real": (["FLOAT", "DOUBLE", "DECIMAL(9,2)", "DECIMAL(18,3)", "INTEGER"], lambda r: r.choice(["0", "1.5", "2.25", "100", "7"])),
    "day": (["DATE", "TIMESTAMP", "TIMESTAMP_S", "TIMESTAMP_NS"], lambda r: f"'2024-0{r.randrange(1, 5)}-1{r.randrange(9)}'"),
    "text": (["VARCHAR"], lambda r: "'" + r.choice(["", "a", "b", "A", "é", "10", "a long text that does not fit", "x''y"]) + "'"),
    "truth": (["BOOLEAN"], lambda r: r.choice(["true", "false"])),
}


def column(r):
    kind = r.choice(list(TYPES) + ["int", "text", "struct", "list"])
    if kind == "struct":
        return ("struct", {n: r.choice(["int", "text", "real"]) for n in r.sample(["x", "y", "z"], r.randint(1, 3))})
    if kind == "list":
        return ("list", r.choice(["int", "text", "day"]))
    return (kind, None)


def shape(c, r, drift):
    """A type and a maker of values for column `c` in one file."""
    kind, inner = c
    if kind == "struct":
        fields = [f for f in inner if len(inner) == 1 or r.random() > drift / 2]
        fields = fields or list(inner)[:1]
        r.shuffle(fields)
        made = {f: shape((inner[f], None), r, drift) for f in fields}
        typ = "STRUCT(" + ", ".join(f"{f} {made[f][0]}" for f in fields) + ")"
        return typ, lambda r: "{" + ", ".join(f"'{f}': {value(made[f], r)}" for f in fields) + "}"
    if kind == "list":
        one = shape((inner, None), r, drift)
        return one[0] + "[]", lambda r: "[" + ", ".join(value(one, r) for _ in range(r.randrange(4))) + "]"
    types, make = TYPES[kind]
    first = types[2 % len(types)]
    return (r.choice(types) if r.random() < drift else first), make


def value(made, r):
    return "NULL" if r.random() < 0.15 else made[1](r)


def written(r, at):
    """The statements that write one set of files below `at`, its columns, and its partition keys."""
    cols = {n: column(r) for n in r.sample(["a", "b", "c", "d", "E", "f g"], r.randint(2, 5))}
    keys = r.sample(["p", "q", "K"], r.choice([0, 0, 1, 1, 2]))
    drift = r.choice([0, 0.2, 0.5])
    out = []
    for i in range(r.randint(1, 5)):
        names = [n for n in cols if r.random() > drift / 3] or list(cols)[:1]
        if r.random() < drift:
            r.shuffle(names)
        made = {n: shape(cols[n], r, drift) for n in names}
        said = {n: n.swapcase() if r.random() < drift / 3 else n for n in names}
        rows = r.choice([0, 1, 5, 40, 40])
        select = ", ".join(f'CAST(v{j} AS {made[n][0]}) AS "{said[n]}"' for j, n in enumerate(names))
        holes = ", ".join(f"v{j}" for j in range(len(names)))
        # Without rows the types stay, which the constants of one do as well.
        lines = ", ".join("(" + ", ".join(f"CAST({value(made[n], r)} AS {made[n][0]})" for n in names) + ")" for _ in range(max(rows, 1)))
        where = "" if rows else " WHERE false"
        path = at + "".join(f"/{k}={r.choice(['1', '2', '10', 'x y', '2024-01-01', '__HIVE_DEFAULT_PARTITION__', '007'] if r.random() < 0.3 else ['1', '2', '10'])}" for k in keys)
        os.makedirs(path, exist_ok=True)
        size = r.choice([2048, 5])
        out.append(f"COPY (SELECT {select} FROM (VALUES {lines}) t({holes}){where}) TO '{path}/f{i}.parquet' (ROW_GROUP_SIZE {size})")
    return out, cols, keys


def asked(r, at, cols, keys):
    options = []
    by_name = r.random() < 0.75
    if by_name:
        options.append("union_by_name = true")
    if keys and r.random() < 0.8:
        options.append("hive_partitioning = " + r.choice(["true", "true", "false"]))
    if keys and r.random() < 0.15:
        options.append("hive_types_autocast = false")
    numbered = r.random() < 0.3
    if numbered:
        options.append("file_row_number = true")
    told = r.random() < 0.3
    if told:
        options.append("filename = true")
    scan = f"read_parquet('{at}/**/*.parquet'{''.join(', ' + o for o in options)})"
    names = list(cols) + (keys if "hive_partitioning = false" not in options else [])
    q = lambda n: '"' + n + '"'
    leaves = [q(n) for n in names] + [f'{q(n)}.{f}' for n in cols if cols[n][0] == "struct" for f in cols[n][1]]
    file = "parse_filename(filename)"
    leaves += [file] if r.random() < 0.5 else []
    leaves += ["file_row_number"] if numbered else []

    def test():
        c = r.choice(leaves)
        n = c.split(".")[0].strip('"')
        kind = cols.get(n, ("key", None))
        if "." in c and kind[0] == "struct":
            kind = (kind[1][c.split(".")[1]], None)
        if r.random() < 0.2:
            return f"{c} IS {r.choice(['', 'NOT '])}NULL"
        if c == file:
            return f"{file} {r.choice(['=', '<>', '>'])} 'f{r.randrange(4)}.parquet'"
        if kind[0] == "list":
            return f"len({c}) {r.choice(['=', '>'])} {r.randrange(3)}"
        if kind[0] == "struct":
            return f"{c} IS NOT NULL"
        if kind[0] == "key" and c != "file_row_number":
            return f"{c} {r.choice(['=', '<>', '<='])} {r.choice(['1', '2', '10'])}"
        v = "3" if c == "file_row_number" else TYPES[kind[0]][1](r)
        return r.choice([f"{c} {r.choice(['=', '<>', '<', '>='])} {v}", f"{c} IN ({v}, {v if c == 'file_row_number' else TYPES[kind[0]][1](r)})", f"NOT ({c} > {v})"])

    where = " WHERE " + r.choice([" AND ", " OR "]).join(test() for _ in range(r.randint(1, 3))) if r.random() < 0.7 else ""
    form = r.random()
    c = r.choice(leaves)
    if form < 0.4:
        return f"SELECT * {'REPLACE (parse_filename(filename) AS filename) ' if told else ''}FROM {scan}{where}"
    if form < 0.55:
        return f"SELECT count(*), count({c}), min({c}), max({c}) FROM {scan}{where}"
    if form < 0.75:
        return f"SELECT {c} AS k, count(*) FROM {scan}{where} GROUP BY 1"
    if form < 0.85:
        return f"SELECT column_name, column_type FROM (DESCRIBE SELECT * FROM {scan})"
    some = ", ".join(r.sample(leaves, min(len(leaves), 2)))
    if form < 0.93:
        return f"SELECT DISTINCT {some} FROM {scan}{where}"
    return f"SELECT {some} FROM {scan}{where} ORDER BY ALL LIMIT {r.randrange(1, 9)}"


def answer(command, text):
    done = subprocess.run(command + [text], capture_output=True, text=True, timeout=60)
    if done.returncode:
        return "ERR " + done.stderr.strip().replace("\n", " ")[:220]
    return [tuple(x) for x in csv.reader(io.StringIO(done.stdout))][1:]


WIDER = [(r"\b(TINYINT|SMALLINT|INTEGER|BIGINT|HUGEINT|UTINYINT|USMALLINT|UINTEGER|UBIGINT|DECIMAL\(\d+,0\))", "whole"), (r"\b(FLOAT|DOUBLE)\b", "real")]


def plain(rows, describes):
    """Rows as one set, numbers by value, as decimals and doubles are printed with other digits."""
    if isinstance(rows, str):
        return rows
    if describes:
        # docs/parquet.md: whole numbers and reals of several types become the widest here.
        for a, b in WIDER:
            rows = [tuple(re.sub(a, b, x) for x in row) for row in rows]
        return rows
    def cell(x):
        x = re.sub(r"\b(\d+)\.(\d*?)0+\b", lambda m: m[1] + ("." + m[2] if m[2] else ""), x)
        return re.sub(r" 00:00:00\b", "", x)
    return sorted(tuple(cell(x) for x in row) for row in rows)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("binary")
    p.add_argument("--duckdb", default="duckdb")
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--sets", type=int, default=60)
    p.add_argument("--all", action="store_true")
    o = p.parse_args()
    root = tempfile.mkdtemp(prefix="iceblood-drifted-")
    duck = [o.duckdb, "-no-init", "-csv", "-nullvalue", "NULL", "-c"]
    ours = [os.path.abspath(o.binary), "--no-init", "--mode", "csv"]
    count = {"same": 0, "refused by both": 0, "refused by DuckDB": 0, "refused by iceblood": 0, "different": 0}

    def one(i):
        r = random.Random(f"{o.seed}/{i}")
        at = f"{root}/{i}"
        os.makedirs(at)
        writes, cols, keys = written(r, at)
        done = answer(duck, "; ".join(writes))
        if isinstance(done, str):
            return [("different", "writing", done, "")]
        found = []
        for _ in range(12):
            text = asked(r, at, cols, keys)
            a, b = (plain(answer(c, text), "DESCRIBE" in text) for c in (duck, ours))
            kind = "refused by both" if isinstance(a, str) and isinstance(b, str) else "refused by DuckDB" if isinstance(a, str) else "refused by iceblood" if "union_by_name = true" in b else "same" if a == b else "different"
            found.append((kind, text, a, b))
        return found

    try:
        with ThreadPoolExecutor(os.cpu_count() or 2) as pool:
            for found in pool.map(one, range(o.sets)):
                for kind, text, a, b in found:
                    count[kind] += 1
                    if kind == "different" or o.all and kind.startswith("refused by ") and kind != "refused by both":
                        less = lambda x, y: x if isinstance(x, str) or isinstance(y, str) else [v for v in x if v not in y][:4]
                        print(f"{kind}: {text.replace(root, '')}\n   DuckDB   {str(less(a, b))[:300]}\n   iceblood {str(less(b, a))[:300]}")
        print(", ".join(f"{n} {k}" for k, n in count.items()))
    finally:
        shutil.rmtree(root)
    raise SystemExit(count["different"] > 0)


if __name__ == "__main__":
    main()
