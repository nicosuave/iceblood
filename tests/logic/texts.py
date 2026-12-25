"""The text of every value of an Arrow result, as DuckDB's CAST(.. AS VARCHAR) writes it. The engine under test has no part in it."""

import re
import uuid
import zoneinfo
import datetime

import numpy as np
import pyarrow as pa

QUOTED = re.compile(r"""["'(),:=\[\]\\{}]|^\s|\s$""")
END = (1 << 63) - 1


class Unwritten(Exception):
    """A type whose text this module doesn't know."""


# ---- The names of types ----


def _split(text):
    """The parts between the commas that are in no brackets or quotes."""
    parts, depth, quote, start = [], 0, "", 0
    for i, c in enumerate(text):
        if quote:
            quote = "" if c == quote else quote
        elif c in "\"'":
            quote = c
        elif c in "([":
            depth += 1
        elif c in ")]":
            depth -= 1
        elif c == "," and depth == 0:
            parts.append(text[start:i].strip())
            start = i + 1
    return [*parts, text[start:].strip()] if text.strip() else []


def _field(text):
    """The name and type of a struct's field; an unnamed one has only a type."""
    if text.startswith('"'):
        end = re.match(r'"((?:[^"]|"")*)"\s*', text)
        return end[1].replace('""', '"'), text[end.end() :]
    name, space, kind = text.partition(" ")
    if not space or name in ("TIMESTAMP", "TIME") and kind.startswith("WITH ") or re.match(r"[A-Z]+\(.*\)$", text):
        return None, text
    return name, kind


def kind_of(text):
    """(name, children), where the children of a struct are (name, kind)."""
    text = text.strip()
    if m := re.search(r"\[(\d*)\]$", text):
        return "LIST", [kind_of(text[: m.start()])]
    name, _, inside = text.partition("(")
    name, inside = name.strip().upper(), inside.rpartition(")")[0]
    if name == "MAP":
        return name, [kind_of(t) for t in _split(inside)]
    if name == "TUPLE":
        return "STRUCT", [(None, kind_of(t)) for t in _split(inside)]
    if name in ("STRUCT", "UNION", "ROW"):
        return ("UNION" if name == "UNION" else "STRUCT"), [(n, kind_of(t)) for n, t in map(_field, _split(inside))]
    return name, []


# ---- Scalars ----


def _date(days):
    """Proleptic, and past the years that datetime has."""
    if days == (1 << 31) - 1:
        return "infinity"
    if days == -((1 << 31) - 1):
        return "-infinity"
    z = days + 719468
    era = z // 146097
    doe = z - era * 146097
    yoe = (doe - doe // 1460 + doe // 36524 - doe // 146096) // 365
    doy = doe - (365 * yoe + yoe // 4 - yoe // 100)
    mp = (5 * doy + 2) // 153
    month = mp + 3 if mp < 10 else mp - 9
    year = yoe + era * 400 + (month <= 2)
    day = doy - (153 * mp + 2) // 5 + 1
    return f"{year:04}-{month:02}-{day:02}" if year > 0 else f"{1 - year:04}-{month:02}-{day:02} (BC)"


def _fraction(part, digits):
    return "." + str(part).zfill(digits).rstrip("0") if part else ""


def _time(ticks, digits=6):
    seconds, part = divmod(ticks, 10**digits)
    return f"{seconds // 3600:02}:{seconds // 60 % 60:02}:{seconds % 60:02}{_fraction(part, digits)}"


def _timestamp(ticks, digits):
    if abs(ticks) == END:
        return "infinity" if ticks > 0 else "-infinity"
    days, rest = divmod(ticks, 86400 * 10**digits)
    return f"{_date(days)} {_time(rest, digits)}"


def _zoned(ticks, digits, zone):
    if abs(ticks) == END:
        return "infinity" if ticks > 0 else "-infinity"
    seconds = ticks // 10**digits
    # Python has no years past 9999 or before 1: the rules of the calendar repeat every 400 years.
    near = seconds
    while near > 250_000_000_000:
        near -= 146097 * 86400
    while near < -62_000_000_000:
        near += 146097 * 86400
    away = int(datetime.datetime.fromtimestamp(near, zone).utcoffset().total_seconds())
    sign, size = "-" if away < 0 else "+", abs(away)
    offset = f"{sign}{size // 3600:02}" + (f":{size // 60 % 60:02}" if size % 3600 else "") + (f":{size % 60:02}" if size % 60 else "")
    return _timestamp(ticks + away * 10**digits, digits) + offset


def interval(months, days, micros):
    def some(n, word):
        return [f"{n} {word}{'' if abs(n) == 1 else 's'}"] if n else []

    years = int(months / 12)
    parts = some(years, "year") + some(months - years * 12, "month") + some(days, "day")
    if micros:
        parts.append(("-" if micros < 0 else "") + _time(abs(micros)))
    return " ".join(parts) or "00:00:00"


def real(x, narrow):
    if x != x:
        return "nan"
    if x in (float("inf"), float("-inf")):
        return "inf" if x > 0 else "-inf"
    return str(np.float32(x)) if narrow else repr(float(x))


def blob(b):
    return "".join(chr(c) if 32 <= c < 127 and c not in b"\\\"'" else f"\\x{c:02X}" for c in b)


def _bits(b):
    """DuckDB's BIT: how many bits of the first byte are padding, then the bits."""
    return "".join(f"{c:08b}" for c in b[1:])[b[0] :]


def _opaque(kind, b):
    """Types that DuckDB hands to Arrow as bytes."""
    if kind in ("HUGEINT", "UHUGEINT"):
        return str(int.from_bytes(b, "little", signed=kind == "HUGEINT"))
    if kind == "UUID":
        return str(uuid.UUID(bytes=b))
    if kind == "BIT":
        return _bits(b)
    if kind == "TIME WITH TIME ZONE":
        packed = int.from_bytes(b, "little")
        away = 57599 - (packed & 0xFFFFFF)
        sign, away = "-" if away < 0 else "+", abs(away)
        return _time(packed >> 24) + f"{sign}{away // 3600:02}" + (f":{away // 60 % 60:02}" if away % 3600 else "") + (f":{away % 60:02}" if away % 60 else "")
    return None


# ---- Columns ----


def quoted(text, always=False):
    if always or not text or text.lower() == "null" or QUOTED.search(text):
        return "'" + text.replace("\\", "\\\\").replace("'", "\\'") + "'"
    return text


def _inner(array, kind, zone, in_list=False):
    """The texts of the children of a nested value. JSON goes without quotes in a list, but not elsewhere."""
    texts = column(array, kind, zone)
    if kind[0] in ("LIST", "STRUCT", "MAP") or kind[0] == "JSON" and in_list:
        return ["NULL" if t is None else t for t in texts]
    return ["NULL" if t is None else quoted(t) for t in texts]


def _spans(array):
    if pa.types.is_fixed_size_list(array.type):
        size = array.type.list_size
        return array.values, [((array.offset + i) * size, (array.offset + i + 1) * size) for i in range(len(array))]
    offsets = array.offsets.to_pylist()
    return (None if pa.types.is_map(array.type) else array.values), list(zip(offsets, offsets[1:]))


def column(array, kind, zone):
    """A list of texts, None for NULL. `kind` is kind_of the SQL type, `zone` the session's time zone."""
    if isinstance(array, pa.ChunkedArray):
        return [t for chunk in array.chunks for t in column(chunk, kind, zone)]
    if isinstance(array, pa.ExtensionArray):
        array = array.storage
    if isinstance(array, pa.DictionaryArray):
        array = array.dictionary_decode()
    t = array.type
    name, children = kind
    valid = array.is_valid().to_pylist()
    if pa.types.is_null(t):
        return [None] * len(array)
    if name in ("VARIANT", "BIGNUM", "AGGREGATE_STATE") or name.startswith("GEO"):
        raise Unwritten(name)
    if name == "LIST":
        values, spans = _spans(array)
        inner = _inner(values, children[0], zone, not pa.types.is_fixed_size_list(array.type))
        return [f"[{', '.join(inner[a:b])}]" if ok else None for ok, (a, b) in zip(valid, spans)]
    if name == "MAP":
        _, spans = _spans(array)
        keys, items = _inner(array.keys, children[0], zone), _inner(array.items, children[1], zone)
        return [f"{{{', '.join(f'{k}={v}' for k, v in zip(keys[a:b], items[a:b]))}}}" if ok else None for ok, (a, b) in zip(valid, spans)]
    if name == "UNION":
        if pa.types.is_union(t):
            tags = array.type_codes.to_pylist()
            members = [column(array.field(i), k, zone) for i, (_, k) in enumerate(children)]
            at = array.offsets.to_pylist() if t.mode == "dense" else range(len(array))
            return [members[tag][i] for tag, i in zip(tags, at)]
        tags = array.field(0).to_pylist()
        members = [column(array.field(i + 1), k, zone) for i, (_, k) in enumerate(children)]
        return [members[tag][i] if ok and tag is not None else None for i, (ok, tag) in enumerate(zip(valid, tags))]
    if name == "STRUCT":
        fields = [_inner(array.field(i), k, zone) for i, (_, k) in enumerate(children)]
        if children and children[0][0] is None:
            end = ",)" if len(fields) == 1 else ")"
            return [f"({', '.join(f[i] for f in fields)}{end}" if ok else None for i, ok in enumerate(valid)]
        heads = [quoted(n, always=True) + ": " for n, _ in children]
        return [f"{{{', '.join(h + f[i] for h, f in zip(heads, fields))}}}" if ok else None for i, ok in enumerate(valid)]
    if pa.types.is_boolean(t) or name == "BOOLEAN":
        return [None if v is None else "true" if v else "false" for v in array.to_pylist()]
    if pa.types.is_floating(t):
        return [None if v is None else real(v, name == "FLOAT" or pa.types.is_float32(t)) for v in array.to_pylist()]
    if pa.types.is_decimal(t):
        return [None if v is None else str(int(v)) if name == "HUGEINT" else f"{v:f}" for v in array.to_pylist()]
    if pa.types.is_date32(t):
        return [None if v is None else _date(v) for v in array.view(pa.int32()).to_pylist()]
    if pa.types.is_time(t):
        digits = {"s": 0, "ms": 3, "us": 6, "ns": 9}[t.unit]
        whole = array.view(pa.int32() if pa.types.is_time32(t) else pa.int64())
        return [None if v is None else _time(v, digits) for v in whole.to_pylist()]
    if pa.types.is_timestamp(t):
        digits = {"s": 0, "ms": 3, "us": 6, "ns": 9}[t.unit]
        whole = array.view(pa.int64()).to_pylist()
        if t.tz:
            return [None if v is None else _zoned(v, digits, zone) for v in whole]
        return [None if v is None else _timestamp(v, digits) for v in whole]
    if pa.types.is_interval(t):
        # The nanoseconds may be negative: whole microseconds in DuckDB.
        return [None if v is None else interval(v.months, v.days, int(v.nanoseconds / 1000)) for v in array.to_pylist()]
    if pa.types.is_binary(t) or pa.types.is_fixed_size_binary(t) or pa.types.is_large_binary(t):
        return [None if v is None else (_opaque(name, v) or blob(v)) for v in array.to_pylist()]
    if pa.types.is_integer(t) or pa.types.is_string(t) or pa.types.is_large_string(t) or pa.types.is_string_view(t):
        return [None if v is None else str(v) for v in array.to_pylist()]
    raise Unwritten(f"{name} as {t}")


def zoned(types):
    """Whether the texts of these types depend on the session's time zone."""
    return any("TIME ZONE" in t or "TIMESTAMPTZ" in t for t in types)


def zone_named(name):
    try:
        return zoneinfo.ZoneInfo(name)
    except (zoneinfo.ZoneInfoNotFoundError, ValueError):
        return zoneinfo.ZoneInfo("UTC")
