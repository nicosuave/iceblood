"""Python values of Arrow arrays, where pyarrow's aren't those of DuckDB's client.

Structs without names are tuples. Of dates and times that Python's classes can't hold, `infinity` is the last value of the class,
`-infinity` its first, and the others are text."""

import datetime

import pyarrow as pa
import pyarrow.compute as pc

PER_SECOND = {"s": 1, "ms": 1_000, "us": 1_000_000, "ns": 1_000_000_000}
DAY = 86_400


def _date_text(days):
    """Day `days` from 1970-01-01 in the calendar of ISO 8601, with its year before the suffix `(BC)`."""
    era, day = divmod(days + 719_468, 146_097)
    of_era = (day - day // 1_460 + day // 36_524 - day // 146_096) // 365
    day -= 365 * of_era + of_era // 4 - of_era // 100
    month = (5 * day + 2) // 153
    day -= (153 * month + 2) // 5 - 1
    month += 3 if month < 10 else -9
    year = of_era + era * 400 + (month <= 2)
    return f"{year:04}-{month:02}-{day:02}" if year > 0 else f"{1 - year:04}-{month:02}-{day:02} (BC)"


def _time_text(ticks, unit):
    seconds, rest = divmod(ticks, PER_SECOND[unit])
    digits = str(rest).rjust(len(str(PER_SECOND[unit])) - 1, "0").rstrip("0") if rest else ""
    return f"{seconds // 3600:02}:{seconds // 60 % 60:02}:{seconds % 60:02}" + (f".{digits}" if digits else "")


def _date(scalar):
    days = scalar.value
    if abs(days) == (1 << 31) - 1:
        return datetime.date.max if days > 0 else datetime.date.min
    return _date_text(days)


def _timestamp(scalar):
    ticks, unit, zone = scalar.value, scalar.type.unit, scalar.type.tz
    if abs(ticks) == (1 << 63) - 1:
        return datetime.datetime.max if ticks > 0 else datetime.datetime.min
    day, rest = divmod(ticks, DAY * PER_SECOND[unit])
    return f"{_date_text(day)} {_time_text(rest, unit)}" + ("+00" if zone else "")


def _is_tuple(kind):
    """Whether a struct has fields without names, as `ROW(1, 'a')` makes them."""
    return pa.types.is_struct(kind) and kind.num_fields > 0 and all(kind.field(i).name == "" for i in range(kind.num_fields))


def _has_tuples(kind):
    return _is_tuple(kind) or any(_has_tuples(kind.field(i).type) for i in range(kind.num_fields))


def _value(scalar):
    """The Python value of one Arrow scalar."""
    if not scalar.is_valid:
        return None
    kind = scalar.type
    if _is_tuple(kind):
        return tuple(_value(scalar[i]) for i in range(kind.num_fields))
    if pa.types.is_struct(kind):
        return {kind.field(i).name: _value(scalar[i]) for i in range(kind.num_fields)}
    if pa.types.is_map(kind):
        entries = scalar.values
        return [(_value(k), _value(v)) for k, v in zip(entries.field(0), entries.field(1))]
    if pa.types.is_list(kind) or pa.types.is_large_list(kind) or pa.types.is_fixed_size_list(kind):
        return [_value(v) for v in scalar.values]
    if pa.types.is_time64(kind) and scalar.value >= DAY * PER_SECOND[kind.unit]:
        return _time_text(scalar.value, kind.unit)
    try:
        return scalar.as_py()
    except (OverflowError, ValueError):
        if pa.types.is_date32(kind):
            return _date(scalar)
        if pa.types.is_timestamp(kind):
            return _timestamp(scalar)
        raise


def values_of(array):
    """The Python values of an Arrow array."""
    # pyarrow makes a dict of a struct without names, with its last value alone, and midnight of 24:00:00.
    if _has_tuples(array.type) or pa.types.is_time64(array.type) and (pc.max(array.cast(pa.int64())).as_py() or 0) >= DAY * PER_SECOND[array.type.unit]:
        return [_value(v) for v in array]
    try:
        return array.to_pylist()
    except (OverflowError, ValueError):
        return [_value(v) for v in array]
