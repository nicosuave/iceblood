"""Thrift's compact protocol, for scripts that rewrite the footers of Parquet files."""


class Thrift:
    """The compact protocol, as far as footers need it: a struct is a dict of field numbers to (type, value), a list is (type, values)."""
    def __init__(t, b): t.b, t.i = b, 0
    def varint(t):
        n = s = 0
        while True:
            x = t.b[t.i]; t.i += 1; n |= (x & 127) << s; s += 7
            if x < 128: return n
    def value(t, k):
        if k in (1, 2): return k == 1
        if k == 3: t.i += 1; return t.b[t.i - 1]
        if k in (4, 5, 6): return t.varint()
        if k == 7: t.i += 8; return t.b[t.i - 8:t.i]
        if k == 8: n = t.varint(); t.i += n; return t.b[t.i - n:t.i]
        if k == 9:
            h = t.b[t.i]; t.i += 1; n = h >> 4 if h >> 4 < 15 else t.varint()
            return h & 15, [t.value(3 if h & 15 in (1, 2) else h & 15) for _ in range(n)]
        out, at = {}, 0
        while (h := t.b[t.i]):
            t.i += 1
            if h >> 4: at += h >> 4
            else: z = t.varint(); at = (z >> 1) ^ -(z & 1)
            out[at] = (h & 15, t.value(h & 15))
        t.i += 1
        return out


def varint(n):
    out = b''
    while n > 127: out += bytes([n & 127 | 128]); n >>= 7
    return out + bytes([n])


def written(k, v):
    if k in (1, 2): return b''
    if k == 3: return bytes([v])
    if k in (4, 5, 6): return varint(v)
    if k == 7: return v
    if k == 8: return varint(len(v)) + v
    if k == 9: return (bytes([len(v[1]) << 4 | v[0]]) if len(v[1]) < 15 else bytes([0xf0 | v[0]]) + varint(len(v[1]))) + b''.join(written(3 if v[0] in (1, 2) else v[0], x) for x in v[1])
    out, at = b'', 0
    for f, (t, x) in sorted(v.items()):
        if t in (1, 2): t = 1 if x else 2
        out += (bytes([f - at << 4 | t]) if 0 < f - at < 16 else bytes([t]) + varint(f << 1)) + written(t, x); at = f
    return out + b'\0'
