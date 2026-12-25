"""Reads sqllogictest files, in DuckDB's dialect and SQLite's, into a tree of records. test/sqlite/sqllogic_parser.cpp and
sqllogic_test_runner.cpp of DuckDB define the former."""

import dataclasses
import re

SORTS = {"nosort": "nosort", "none": "nosort", "rowsort": "rowsort", "sort": "rowsort", "valuesort": "valuesort"}
COMPARISONS = ("<>", ">=", ">", "<=", "<", "=")


@dataclasses.dataclass
class Record:
    kind: str
    line: int
    words: list = dataclasses.field(default_factory=list)
    # skipif and onlyif in front of it: (skip, name, comparison, value), the last two None for the name of a system.
    conditions: list = dataclasses.field(default_factory=list)
    sql: str = ""
    expected: list = dataclasses.field(default_factory=list)
    # Of a loop.
    body: list = dataclasses.field(default_factory=list)


class Malformed(Exception):
    pass


def _condition(words, skip):
    text = "".join(words).lower()
    if not any(c in text for c in "<>="):
        return [(skip, words[0].lower(), None, None)]
    found = []
    for part in text.split("&&"):
        mark = next(c for c in COMPARISONS if c in part)
        name, value = part.split(mark, 1)
        found.append((skip, name.strip(), mark, value.strip()))
    return found


def _divide_whole(records):
    """Writes `//` where SQLite divides integers. The files give such a query twice, and MySQL's has DIV there."""
    for one, other in zip(records, records[1:]):
        if [c[:2] for c in one.conditions] != [(False, "mysql")] or (True, "mysql") not in [c[:2] for c in other.conditions]:
            continue
        signs = re.findall(r"\bDIV\b|/", one.sql)
        parts = other.sql.split("/")
        if "DIV" in signs and len(parts) == len(signs) + 1:
            other.sql = parts[0] + "".join(("//" if sign == "DIV" else "/") + part for sign, part in zip(signs, parts[1:]))


KEYS = re.compile(r"\s+(?:PRIMARY\s+KEY|UNIQUE)\b(?!\s*\()", re.I)


def _plain_tables(records):
    """SQLite's FLOAT and REAL have 8 bytes, and Iceberg tables have no keys."""
    for r in records:
        r.sql = re.sub(r"\b(?:FLOAT|REAL)\b", "DOUBLE", r.sql)
        if re.match(r"\s*CREATE\s+TABLE\b", r.sql, re.I):
            r.sql = KEYS.sub("", r.sql)


def parse(path, sqlite=False):
    """The records of the file, with those of a loop inside it."""
    with open(path, encoding="utf-8", errors="surrogateescape", newline="") as f:
        lines = [line.replace("\r", "") for line in f.read().split("\n")]
    top = []
    open_loops = [top]
    at = 0
    conditions = []

    def blank(i):
        return not lines[i] or lines[i].startswith("#")

    while at < len(lines):
        if blank(at) or not lines[at].strip():
            at += 1
            continue
        start = at + 1
        words = lines[at].split()
        kind, words = words[0], words[1:]
        at += 1
        if kind in ("skipif", "onlyif"):
            conditions += _condition(words[:1] if sqlite else [w for w in words if not w.startswith("#")], kind == "skipif")
            continue
        record = Record(kind, start, words, conditions)
        conditions = []
        if kind in ("statement", "query"):
            sql = []
            while at < len(lines) and not blank(at) and lines[at] != "----":
                sql.append(lines[at])
                at += 1
            record.sql = "\n".join(sql)
            if at < len(lines) and lines[at] == "----":
                at += 1
                while at < len(lines) and lines[at]:
                    record.expected.append(lines[at])
                    at += 1
        elif kind in ("loop", "foreach", "concurrentloop", "concurrentforeach"):
            open_loops[-1].append(record)
            open_loops.append(record.body)
            continue
        elif kind == "endloop":
            if len(open_loops) == 1:
                raise Malformed(f"line {start}: endloop without a loop")
            open_loops.pop()
            continue
        elif kind == "include":
            open_loops[-1] += parse(words[0], sqlite)
            continue
        open_loops[-1].append(record)
    if len(open_loops) > 1:
        raise Malformed("a loop without endloop")
    if sqlite:
        _divide_whole(top)
        _plain_tables(top)
    return top


SIGNED = ["tinyint", "smallint", "integer", "bigint", "hugeint"]
UNSIGNED = ["utinyint", "usmallint", "uinteger", "ubigint", "uhugeint"]
REALS = ["float", "double"]
COLLECTIONS = {
    "<signed>": SIGNED,
    "<unsigned>": UNSIGNED,
    "<integral>": SIGNED + UNSIGNED,
    "<numeric>": SIGNED + UNSIGNED + REALS,
    "<alltypes>": SIGNED + UNSIGNED + REALS + ["bool", "interval", "varchar"],
    "<compression>": ["none", "uncompressed", "rle", "bitpacking", "dictionary", "fsst", "dict_fsst", "alp", "alprd"],
    # The columns of test_all_types().
    "<all_types_columns>": """bool tinyint smallint int bigint hugeint uhugeint utinyint usmallint uint ubigint date time timestamp
        timestamp_s timestamp_ms timestamp_ns time_tz timestamp_tz float double dec_4_1 dec_9_4 dec_18_6 dec38_10 uuid interval varchar
        blob bit small_enum medium_enum large_enum int_array double_array date_array timestamp_array timestamptz_array varchar_array
        nested_int_array struct struct_of_arrays array_of_structs map union fixed_int_array fixed_varchar_array fixed_nested_int_array
        fixed_nested_varchar_array fixed_struct_array struct_of_fixed_array fixed_array_of_int_list list_of_fixed_int_array""".split(),
}


def values_of(record):
    """What a loop's name stands for in each round."""
    if record.kind.endswith("loop"):
        return [str(i) for i in range(int(record.words[1]), int(record.words[2]))]
    found = []
    for word in record.words[1:]:
        if word.lower() in COLLECTIONS:
            found += COLLECTIONS[word.lower()]
        elif word.startswith("!") and word[1:] in found:
            found.remove(word[1:])
        else:
            found.append(word)
    return found
