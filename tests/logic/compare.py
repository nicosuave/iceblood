"""Whether a result is the expected one: test/sqlite/result_helper.cpp of DuckDB, but stricter with doubles."""

import decimal
import hashlib
import re

# A HUGEINT and a DECIMAL(38, s) have more digits than Python keeps by default.
decimal.getcontext().prec = 400

NUMBERS = ("TINYINT", "SMALLINT", "INTEGER", "BIGINT", "HUGEINT", "FLOAT", "DOUBLE", "DECIMAL")
HASHED = re.compile(r"\d+ values hashing to [0-9a-f]{32}$")


def _by_letter(kind, letter, text):
    """What SQLite's own runner writes for a column that a query declares as I or R: printf's %d and %.3f."""
    if kind == "BOOLEAN":
        text = "1" if text == "true" else "0"
    if letter not in "IR":
        return text
    # A text counts for the number that it begins with, and otherwise for 0.
    value = _number(re.match(r"\s*([+-]?(?:\d+\.?\d*(?:e[+-]?\d+)?)?)", text, re.I)[1]) or decimal.Decimal(0)
    return str(int(value)) if letter == "I" else f"{float(value):.3f}"


def shown(types, columns, letters=None):
    """The values row by row, as the files write them. `letters` are the declared types of a file in SQLite's dialect."""
    ready = []
    for c, (kind, texts) in enumerate(zip(types, columns)):
        if letters is not None and c < len(letters):
            texts = [None if t is None else _by_letter(kind, letters[c], t) for t in texts]
        elif kind == "BOOLEAN":
            texts = [None if t is None else "1" if t == "true" else "0" for t in texts]
        ready.append(["NULL" if t is None else t.replace("\0", "\\0") or "(empty)" for t in texts])
    return [list(row) for row in zip(*ready)]


def key(row):
    return [v.encode("utf-8", "surrogateescape") for v in row]


def arranged(rows, sort):
    """As lines of one value."""
    if sort == "rowsort":
        rows = sorted(rows, key=key)
    values = [v for row in rows for v in row]
    return sorted(values, key=lambda v: v.encode("utf-8", "surrogateescape")) if sort == "valuesort" else values


def hashed(values):
    digest = hashlib.md5("".join(v + "\n" for v in values).encode("utf-8", "surrogateescape")).hexdigest()
    return f"{len(values)} values hashing to {digest}"


def _number(text):
    text = {"true": "1", "false": "0"}.get(text.lower(), text)
    try:
        return decimal.Decimal(text.replace("_", ""))
    except decimal.InvalidOperation:
        return None


def same(got, wanted, kind):
    """"yes", "near" for numbers that only DuckDB's runner takes for equal, or None."""
    if got == wanted:
        return "yes"
    if wanted.startswith(("<REGEX>:", "<!REGEX>:")):
        pattern = wanted.partition(":")[2]
        try:
            found = re.fullmatch(pattern, got, re.S) is not None
        except re.error:
            return None
        return "yes" if found == wanted.startswith("<REGEX>:") else None
    if kind == "BOOLEAN":
        return "yes" if {"true": "1", "false": "0"}.get(wanted.lower(), wanted) == got else None
    if not kind.lstrip("U").startswith(NUMBERS) or kind.endswith("]"):
        return None
    a, b = _number(got), _number(wanted)
    if a is None or b is None:
        return None
    if a.is_nan() or b.is_nan() or a.is_infinite() or b.is_infinite():
        return "yes" if a.is_nan() and b.is_nan() or not a.is_nan() and not b.is_nan() and a == b else None
    if a == b:
        return "yes"
    if kind.startswith("DECIMAL"):
        # The expected text is cast to the column's type, which rounds.
        scale = int(re.search(r",\s*(\d+)\)", kind)[1])
        return "yes" if b.quantize(decimal.Decimal(1).scaleb(-scale), decimal.ROUND_HALF_UP) == a else None
    if kind not in ("FLOAT", "DOUBLE"):
        return "yes" if b.quantize(1, decimal.ROUND_HALF_UP) == a else None
    away = abs(a - b)
    if away <= abs(b) * decimal.Decimal("1e-6" if kind == "FLOAT" else "1e-12"):
        return "yes"
    # The file may give fewer digits than a double has.
    if away <= abs(b) * decimal.Decimal("0.01") + decimal.Decimal("1e-8"):
        return "near"
    return None


def expected_rows(lines, width, rows):
    """The lines as rows of `width` values, whichever way they are written, or None if they can't be."""
    if width > 1 and (len(lines) == rows or all("\t" in line for line in lines)):
        split = [[part for part in line.split("\t") if part] for line in lines]
        if all(len(s) == width for s in split):
            return split
    if len(lines) % width:
        return None
    return [lines[i : i + width] for i in range(0, len(lines), width)]


def _alike(rows, wanted, types):
    """How the rows compare, or the first difference."""
    near = False
    for r, (row, want) in enumerate(zip(rows, wanted)):
        for c, (a, b) in enumerate(zip(row, want)):
            how = same(a, b, types[c])
            if how is None:
                return None, f"row {r + 1}, column {c + 1} ({types[c]}): got {a!r}, expected {b!r}"
            near |= how == "near"
    return ("near" if near else "yes"), ""


def check(record, types, rows, sort, threshold, labels, replaced):
    """("yes" | "near" | "order" | "wrong", what differs). "order" is for the right rows in another order."""
    label = record.words[2] if len(record.words) > 2 else None
    lines = [replaced(line) for line in record.expected]
    is_hash = len(lines) == 1 and HASHED.match(lines[0])
    values = arranged(rows, sort)
    if label or is_hash or threshold and len(values) > threshold:
        digest = hashed(values)
        if is_hash and digest != lines[0]:
            return "wrong", f"got {digest}, expected {lines[0]}"
        if label and labels.setdefault(label, digest) != digest:
            return "wrong", f"got {digest}, but {labels[label]} for the label {label} before"
        if label or is_hash:
            return "yes", ""
    width = len(types)
    wanted = expected_rows(lines, width, len(rows))
    asked = len(record.words[0])
    if width != asked:
        return "wrong", f"got {width} columns, expected {asked}"
    if wanted is None or len(wanted) != len(rows):
        return "wrong", f"got {len(rows)} rows, expected {len(lines) if wanted is None else len(wanted)}"
    if sort == "valuesort":
        flat = [[v] for row in wanted for v in row]
        return ("yes", "") if [[v] for v in values] == flat else ("wrong", "other values")
    have = [values[i : i + width] for i in range(0, len(values), width)]
    how, why = _alike(have, wanted, types)
    if how:
        return how, ""
    if _alike(sorted(rows, key=key), sorted(wanted, key=key), types)[0]:
        # The file wasn't sorted by the texts that a rowsort sorts, or the query doesn't say an order.
        return ("yes" if sort == "rowsort" else "order"), why
    return "wrong", why
