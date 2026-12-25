"""Reads an Arrow IPC stream of one record batch, as the notebook's engine sends rows. Only the types that it uses."""
import datetime, struct


class Flat:
    """A table of a flatbuffer."""

    def __init__(self, b, at):
        self.b, self.at = b, at
        self.vt = at - struct.unpack_from("<i", b, at)[0]
        self.n = (struct.unpack_from("<H", b, self.vt)[0] - 4) // 2

    def place(self, i):
        o = struct.unpack_from("<H", self.b, self.vt + 4 + 2 * i)[0] if i < self.n else 0
        return self.at + o if o else None

    def num(self, i, form="<i", other=0):
        p = self.place(i)
        return other if p is None else struct.unpack_from(form, self.b, p)[0]

    def follow(self, i):
        p = self.place(i)
        return None if p is None else p + struct.unpack_from("<I", self.b, p)[0]

    def table(self, i):
        p = self.follow(i)
        return None if p is None else Flat(self.b, p)

    def tables(self, i):
        p = self.follow(i)
        if p is None: return []
        at = [p + 4 + 4 * k for k in range(struct.unpack_from("<I", self.b, p)[0])]
        return [Flat(self.b, a + struct.unpack_from("<I", self.b, a)[0]) for a in at]

    def structs(self, i, form):
        p = self.follow(i)
        if p is None: return []
        return [struct.unpack_from(form, self.b, p + 4 + struct.calcsize(form) * k) for k in range(struct.unpack_from("<I", self.b, p)[0])]


def messages(b):
    at = 0
    while at + 8 <= len(b):
        mark, size = struct.unpack_from("<Ii", b, at)
        assert mark == 0xFFFFFFFF, "a message starts with ffffffff"
        if size == 0: return
        head = b[at + 8:at + 8 + size]
        m = Flat(head, struct.unpack_from("<I", head, 0)[0])
        length = m.num(3, "<q")
        at += 8 + size
        yield m.num(1, "<B"), m.table(2), b[at:at + length]
        at += length


def columns(b):
    """The columns of the stream `b`, each a list of what SQL prints, with None for null."""
    fields, out = None, []
    for kind, head, body in messages(b):
        if kind == 1: fields = head.tables(1); continue
        assert kind == 3 and not out, "one record batch"
        nodes, buffers = head.structs(1, "<qq"), head.structs(2, "<qq")
        used = 0
        for f, (n, _) in zip(fields, nodes):
            t, how = f.num(2, "<B"), f.table(3)
            have = 3 if t in (4, 5) else 2
            parts = [body[a:a + size] for a, size in buffers[used:used + have]]
            used += have
            valid = parts[0]
            out.append([None if valid and not valid[i // 8] >> i % 8 & 1 else value(t, how, parts, i) for i in range(n)])
    return out


def value(t, how, parts, i):
    data = parts[1]
    if t in (4, 5):
        a, b = struct.unpack_from("<ii", data, 4 * i)
        return parts[2][a:b].decode()
    if t == 2:
        bits, signed = how.num(0), how.num(1, "<B")
        return str(int.from_bytes(data[bits // 8 * i:bits // 8 * (i + 1)], "little", signed=bool(signed)))
    if t == 3:
        v = struct.unpack_from("<d" if how.num(0, "<h") == 2 else "<f", data, (8 if how.num(0, "<h") == 2 else 4) * i)[0]
        return repr(v)
    if t == 6: return "true" if data[i // 8] >> i % 8 & 1 else "false"
    if t == 7:
        scale, v = how.num(1), int.from_bytes(data[16 * i:16 * (i + 1)], "little", signed=True)
        s = str(abs(v)).rjust(scale + 1, "0")
        return ("-" if v < 0 else "") + (s[:-scale] + "." + s[-scale:] if scale else s)
    if t == 8: return str(datetime.date(1970, 1, 1) + datetime.timedelta(struct.unpack_from("<i", data, 4 * i)[0]))
    if t == 10: return str(datetime.datetime(1970, 1, 1) + datetime.timedelta(microseconds=struct.unpack_from("<q", data, 8 * i)[0]))
    raise AssertionError(f"type {t}")
