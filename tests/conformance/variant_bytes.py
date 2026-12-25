"""Variant values from their binary form (Parquet's VariantEncoding.md), written for these checks alone: no code of iceblood's."""
import struct
from decimal import Decimal

FIXED = {3: ('b', 1), 4: ('<h', 2), 5: ('<i', 4), 6: ('<q', 8), 7: ('<d', 8), 11: ('<i', 4), 12: ('<q', 8), 13: ('<q', 8), 14: ('<f', 4), 17: ('<q', 8), 18: ('<q', 8), 19: ('<q', 8)}
NAMES = {0: 'null', 1: 'bool', 2: 'bool', 3: 'int8', 4: 'int16', 5: 'int32', 6: 'int64', 7: 'double', 8: 'decimal4', 9: 'decimal8', 10: 'decimal16', 11: 'date', 12: 'timestamptz', 13: 'timestamp',
         14: 'float', 15: 'binary', 16: 'string', 17: 'time', 18: 'timestamptz_ns', 19: 'timestamp_ns', 20: 'uuid'}


def number(b, at, n): return int.from_bytes(b[at:at + n], 'little')


def keys(b):
    """The dictionary, and where the metadata ends."""
    assert b[0] & 15 == 1
    w = (b[0] >> 6) + 1; n = number(b, 1, w); start = 1 + w * (n + 2); ends = [number(b, 1 + w * (1 + i), w) for i in range(n + 1)]
    return [b[start + i:start + j].decode() for i, j in zip(ends, ends[1:])], start + ends[-1]


def value(b, names, at=0):
    """(type, value) at `at`: objects as dicts and arrays as lists of the same."""
    kind, head = b[at] & 3, b[at] >> 2; at += 1
    if kind == 1: return 'string', b[at:at + head].decode()
    if kind == 0:
        t = NAMES[head]
        if head < 3: return t, {0: None, 1: True, 2: False}[head]
        if head in FIXED: f, n = FIXED[head]; return t, struct.unpack(f, b[at:at + n])[0]
        if head in (8, 9, 10): n = {8: 4, 9: 8, 10: 16}[head]; return t, Decimal(int.from_bytes(b[at + 1:at + 1 + n], 'little', signed=True)).scaleb(-b[at])
        if head == 20: return t, b[at:at + 16].hex()
        n = number(b, at, 4); v = b[at + 4:at + 4 + n]; return t, v.decode() if head == 16 else v.hex()
    off = (head & 3) + 1; big = head >> (4 if kind == 2 else 2) & 1; ids = (head >> 2 & 3) + 1 if kind == 2 else 0; c = 4 if big else 1
    n = number(b, at, c); at += c; fields = [number(b, at + i * ids, ids) for i in range(n)]; at += n * ids
    offs = [number(b, at + i * off, off) for i in range(n)]; at += (n + 1) * off
    parts = [value(b, names, at + o) for o in offs]
    return ('object', {names[k]: p for k, p in zip(fields, parts)}) if kind == 2 else ('array', parts)
