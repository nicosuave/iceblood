"""CREATE TABLE without PRIMARY KEY, UNIQUE, CHECK and REFERENCES. Iceberg tables have none of these, so the statement itself is refused,
but what a test asks of the table afterwards mostly doesn't depend on them."""

import re

TOKEN = re.compile(r"'(?:[^']|'')*'|\"(?:[^\"]|\"\")*\"|--[^\n]*|/\*.*?\*/|\s+|\w+|.", re.S)
HEAD = re.compile(r"\s*create\s+(?:or\s+replace\s+)?(?:(?:temp|temporary|local|global|persistent)\s+)*table\b", re.I)
ACTIONS = re.compile(r"(?:\s*on\s+(?:delete|update)\s+(?:no\s+action|set\s+(?:null|default)|\w+))*", re.I)
OF_TABLE = ("primary", "unique", "check", "foreign")
# What an error has to speak of to be one of a constraint.
SAID = re.compile(r"constraint|duplicate|violat|\bprimary\b|\bunique\b|foreign|\bindex|\bchecks?\b|depend|main key table|transaction is aborted", re.I)
# What lists constraints and indexes.
SHOWN = re.compile(r"\b(?:duckdb_(?:constraints|indexes|tables|columns)|pragma_table_info|table_info|check_constraints|constraint_table_usage|pg_(?:constraint|index)\w*|table_constraints|"
                   r"key_column_usage|constraint_column_usage|referential_constraints|sqlite_master)\b|\b(?:describe|show)\b", re.I)


def loosened(sql):
    """The statement without these constraints, or None if it isn't a CREATE TABLE with any."""
    if not HEAD.match(sql):
        return None
    tokens = TOKEN.findall(sql)
    opens = next((i for i, t in enumerate(tokens) if t == "("), None)
    if opens is None or any(t.lower() == "as" for t in tokens[:opens]):
        return None
    items, depth, closes = [[]], 0, None
    for i in range(opens, len(tokens)):
        t = tokens[i]
        depth += (t == "(") - (t == ")")
        if depth == 0:
            closes = i
            break
        if t == "," and depth == 1:
            items.append([])
        elif i > opens:
            items[-1].append(t)
    if closes is None:
        return None
    kept = [column for item in items if (column := without(item)) is not None]
    out = "".join(tokens[:opens]) + "(" + ",".join(kept) + ")" + "".join(tokens[closes + 1 :])
    return out if kept and out != sql else None


def without(item):
    """A column without its constraints, or None for a constraint of the table."""
    words = [t.lower() for t in item if t.strip() and not t.startswith(("--", "/*"))]
    if words[:1] == ["constraint"]:
        words = words[2:]
    if words[:1] and words[0] in OF_TABLE and words[1:2] in (["("], ["key"]):
        return None
    out, i = [], 0

    def after(i):
        while i < len(item) and (not item[i].strip() or item[i].startswith(("--", "/*"))):
            i += 1
        return i

    def group(i):
        """Behind the parentheses that open at `i`, if there are any."""
        i = after(i)
        if i == len(item) or item[i] != "(":
            return i
        depth = 0
        while True:
            depth += (item[i] == "(") - (item[i] == ")")
            i += 1
            if depth == 0:
                return i

    depth = 0
    while i < len(item):
        word, following = item[i].lower(), after(i + 1)
        then = item[following].lower() if following < len(item) else ""
        depth += (word == "(") - (word == ")")
        if depth or not out:
            out.append(item[i])
        elif word == "constraint":
            i = after(following + 1)
            continue
        elif word == "primary" and then == "key":
            # It says so as well, and Iceberg has that one.
            out.append("" if "not" in words and "null" in words else "NOT NULL")
            i = following + 1
            continue
        elif word == "unique":
            pass
        elif word == "check" and then == "(":
            i = group(following)
            continue
        elif word == "references":
            i = after(following + 1)
            while i < len(item) and item[i] == ".":
                i = after(after(i + 1) + 1)
            i = group(i)
            rest = "".join(item[i:])
            item, i = TOKEN.findall(rest[ACTIONS.match(rest).end() :]), 0
            continue
        else:
            out.append(item[i])
        i += 1
    return "".join(out)
