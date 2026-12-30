"""Types, the values that columns and constants take, their SQL, and one form of each value to compare results by."""
import datetime as dt
import decimal
import math
import uuid
import zoneinfo

D = decimal.Decimal
decimal.getcontext().prec = 100
INTS = {'tinyint': 7, 'smallint': 15, 'integer': 31, 'bigint': 63, 'hugeint': 127, 'utinyint': 8, 'usmallint': 16, 'uinteger': 32, 'ubigint': 64}
# The kind of a type is what the expressions go by.
KINDS = {**{t: 'int' for t in INTS}, 'double': 'dbl', 'real': 'dbl', 'decimal(4,1)': 'dec', 'decimal(9,2)': 'dec', 'decimal(18,3)': 'dec', 'decimal(38,10)': 'dec', 'boolean': 'bool',
         'varchar': 'str', 'date': 'date', 'timestamp': 'ts', 'time': 'time', 'uuid': 'uuid', 'blob': 'blob', 'integer[]': 'ilist', 'varchar[]': 'slist', 'struct(a integer, b varchar)': 'struct',
         'timestamptz': 'tz', 'integer[][]': 'lists', 'struct(a integer, b varchar)[]': 'structs', 'map(varchar, integer)': 'map', 'double[]': 'dlist', 'interval': 'span'}
NESTED = ('ilist', 'slist', 'dlist', 'struct', 'lists', 'structs', 'map')
UTC = zoneinfo.ZoneInfo('UTC')
# Sessions run in one of these.
ZONES = ['UTC', 'Europe/Berlin', 'America/New_York', 'Asia/Kolkata', 'Australia/Lord_Howe', 'Pacific/Apia']

STRINGS = ['', 'a', 'A', 'b', 'B', 'ab', 'aB', 'AB', 'abc', 'abd', ' a', 'a ', 'zz', '%', '_', 'a%', '1', '10', '9', '-1', "it's", 'ä', 'Ä', 'é', '日本', 'a\nb', 'x' * 15, 'x' * 16, 'x' * 40 + 'y', 'x' * 40 + 'z', '\U0010ffff', 'null', 'NaN']
DOUBLES = [0.0, -0.0, 0.5, 1.0, 1.5, -2.25, 3.0, -1.0, 100.0, 1024.125, math.nan, math.inf, -math.inf]
DATES = [dt.date(1969, 12, 31), dt.date(1970, 1, 1), dt.date(1999, 12, 31), dt.date(2000, 2, 29), dt.date(2023, 12, 31), dt.date(2024, 1, 1), dt.date(2024, 1, 31), dt.date(2024, 2, 29), dt.date(2024, 3, 1)]
TIMES = [dt.time(0), dt.time(12, 30), dt.time(23, 59, 59, 999999), dt.time(0, 0, 0, 1)]


class Span:
    """An interval. Two are equal if they are as long, with 30 days to a month, whatever their parts."""
    def __init__(self, months, days, micros): self.months, self.days, self.micros = months, days, micros

    def length(self): return ((self.months * 30 + self.days) * 86_400_000_000) + self.micros

    def __repr__(self): return f'Span({self.months}, {self.days}, {self.micros})'


def of_type(r, t):
    """A value of type `t`, never NULL. Small numbers and short texts are more common, so that rows meet."""
    k = KINDS[t]
    if t in ('hugeint', 'decimal(38,10)') and r.random() < .3:
        # Past 64 bits, and some that differ only above them.
        v = r.choice([-1, 1, 1, 2]) * 2**64 + r.randrange(-1, 3)
        return v if k == 'int' else D(v).scaleb(-10)
    if k == 'int':
        bits, low = INTS[t], 0 if t[0] == 'u' else -2 ** INTS[t]
        x = r.random()
        if x < .75: v = r.randrange(-3, 12)
        elif x < .92: v = r.choice([42, 99, 100, 101, 126, 127, 128, 255, 256, -128, 1000, 32767, 65535, 65536, 2**31 - 1, 2**31, -2**31, 2**32, 2**53 + 1])
        # A HUGEINT column is a DECIMAL(38, 0) in a table.
        elif t == 'hugeint': v = r.choice([10**38 - 1, 1 - 10**38, 2**64])
        else: v = r.choice([2**bits - 1, low, low + 1])
        return v if low <= v < 2**bits else abs(v) % 100
    if k == 'dbl': return r.choice(DOUBLES) if r.random() < .6 else r.randrange(-40, 40) / 4
    if k == 'dec':
        p, s = map(int, t[8:-1].split(','))
        unit = D(1).scaleb(-s)
        if r.random() < .08: return r.choice([1, -1]) * (10**p - 1) * unit
        return (D(r.randrange(-60, 60)) / 10).quantize(unit)
    if k == 'bool': return r.random() < .5
    if k == 'str': return r.choice(STRINGS) if r.random() < .75 else r.choice('abcxyz') * r.randrange(1, 4) + str(r.randrange(30))
    if k == 'date': return r.choice(DATES) if r.random() < .5 else dt.date(2024, 1, 1) + dt.timedelta(r.randrange(90))
    if k == 'ts': return dt.datetime.combine(of_type(r, 'date'), r.choice(TIMES))
    if k == 'time': return r.choice(TIMES)
    if k == 'tz':
        # Around midnight and around the days on which clocks change.
        if r.random() < .3: return dt.datetime(2024, *r.choice([(3, 10), (3, 31), (4, 6), (10, 5), (10, 27), (11, 3)]), tzinfo=UTC) + dt.timedelta(minutes=30 * r.randrange(48))
        return of_type(r, 'timestamp').replace(tzinfo=UTC)
    if k == 'uuid': return uuid.UUID(int=r.choice([0, 1, 2, 3, 2**127, 2**128 - 1, 2**127 - 1, 0x1234 << 64]))
    if k == 'blob': return r.choice([b'', b'a', b'ab', b'\x00', b'\x00\xff', b'\xff', b'a\x00b'])
    if k == 'ilist': return [maybe(r, 'integer', .15) for _ in range(r.choice([0, 1, 1, 2, 3]))]
    if k == 'dlist': return [maybe(r, 'double', .15) for _ in range(r.choice([0, 1, 1, 2, 3]))]
    if k == 'span': return Span(*r.choice([(0, 0, 0), (0, 1, 0), (0, 0, 86_400_000_000), (1, 0, 0), (0, 30, 0), (0, -1, 0), (1, -30, 1), (0, 0, 3_600_000_000 * r.randrange(-30, 60)), (0, r.randrange(-3, 40), 500_000)]))
    if k == 'slist': return [maybe(r, 'varchar', .15) for _ in range(r.choice([0, 1, 1, 2, 3]))]
    if k == 'lists': return [maybe(r, 'integer[]', .15) for _ in range(r.choice([0, 1, 1, 2]))]
    if k == 'structs': return [maybe(r, 'struct(a integer, b varchar)', .15) for _ in range(r.choice([0, 1, 1, 2]))]
    if k == 'map': return [(x, maybe(r, 'integer', .2)) for x in r.sample(['a', 'b', 'ab', ''], r.choice([0, 1, 1, 2]))]
    return {'a': maybe(r, 'integer', .2), 'b': maybe(r, 'varchar', .2)}


def maybe(r, t, nulls): return None if r.random() < nulls else of_type(r, t)


def literal(v, t=None):
    """SQL for `v`. With `t` it has exactly that type."""
    if v is None: return f'(null::{t})' if t else 'null'
    if isinstance(v, bool): s = str(v).lower()
    elif isinstance(v, int): return f"{v if v >= 0 else f'({v})'}::{t}" if t and t not in ('integer',) else str(v) if v >= 0 else f'({v})'
    elif isinstance(v, float): return f"'{'nan' if v != v else 'inf' if v == math.inf else '-inf' if v == -math.inf else repr(v)}'::{t or 'double'}"
    elif isinstance(v, D): return f"'{v:f}'::{t}" if t else f'({v:f})' if v < 0 else f'{v:f}'
    elif isinstance(v, str): s = "'" + v.replace("'", "''") + "'"
    elif isinstance(v, dt.datetime) and v.tzinfo: s = f"timestamptz '{v.astimezone(UTC).isoformat(' ')}'"
    elif isinstance(v, dt.datetime): s = f"timestamp '{v.isoformat(' ')}'"
    elif isinstance(v, dt.date): s = f"date '{v.isoformat()}'"
    elif isinstance(v, dt.time): s = f"time '{v.isoformat()}'"
    elif isinstance(v, Span): s = f"interval '{v.months} months {v.days} days {v.micros} microseconds'"
    elif isinstance(v, uuid.UUID): s = f"'{v}'::uuid"
    elif isinstance(v, bytes): s = "'" + ''.join(f'\\x{b:02X}' for b in v) + "'::blob"
    elif t and KINDS[t] == 'map': s = 'map {' + ', '.join(f'{literal(k)}: {literal(x)}' for k, x in v) + '}'
    elif isinstance(v, list): s = '[' + ', '.join(literal(x) for x in v) + ']'
    else: s = '{' + ', '.join(f"'{k}': {literal(x)}" for k, x in v.items()) + '}'
    # In parentheses, since a type takes what stands in brackets after it for its own.
    return f'({s}::{t})' if t and isinstance(v, (list, dict)) else s


def norm(v):
    """What a value is compared by. Zeros are equal, so are NaNs, and a double has 11 digits, since sums may add in any order."""
    if v is None or isinstance(v, bool): return str(v)
    if isinstance(v, int): return str(v)
    if isinstance(v, float): return 'nan' if v != v else f'{v + 0.0:.11g}'
    if isinstance(v, D): return f'{v.normalize():f}' if v else '0'
    if isinstance(v, Span): return f'span {v.length()}'
    if hasattr(v, 'nanoseconds'): return f'span {Span(v.months, v.days, v.nanoseconds // 1000).length()}'
    if isinstance(v, (bytes, bytearray)): return 'blob ' + bytes(v).hex()
    if isinstance(v, dict): return '{' + ','.join(f'{k}:{norm(x)}' for k, x in v.items()) + '}'
    if isinstance(v, (list, tuple)): return '[' + ','.join(norm(x) for x in v) + ']'
    if isinstance(v, dt.datetime) and v.tzinfo: return repr(v.astimezone(UTC).replace(tzinfo=None))
    return repr(v)


def row(values): return tuple(norm(v) for v in values)
