"""type_pairs.py BIN [N] [--duckdb]: 17 operators and functions of two arguments between values of all 39 types, and single-argument
functions of each.

Each runs over a row of a table and over the same values as constants of a subquery, which the binder works out: both have to give
one answer. N runs only every N-th of them. `--duckdb` also prints where DuckDB's answer is another, which includes the differences
that docs/functions.md lists, and doesn't fail for these."""
import pathlib
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'logic'))
import compare
import engines
import texts

VALUES = """(-5)::TINYINT|300::SMALLINT|70000|5000000000|123456789012345678901::HUGEINT|255::UTINYINT|4294967295::UINTEGER
18446744073709551615::UBIGINT|7::UHUGEINT|99999999999999999999::UHUGEINT|1.25::FLOAT|-2.5::DOUBLE|12.345::DECIMAL(5,3)|-0.5::DECIMAL(2,1)
99999999999999999999.55::DECIMAL(38,2)|true|'12'|'a'|'2024-02-29'|'\\xAA'::BLOB|'0101'::BIT|'8d3a1f3c-1111-2222-3333-444455556666'::UUID
INTERVAL '1 month 2 days'|DATE '2024-02-29'|TIMESTAMP '2024-02-29 01:02:03.4'|TIMESTAMPTZ '2024-02-29 01:02:03+00'
'2024-02-29 01:02:03.123456789'::TIMESTAMP_NS|'2024-02-29'::TIMESTAMP_S|TIME '01:02:03.4'|TIMETZ '01:02:03+01'|'5'::JSON|[1,2]|['1']|{'a':1}
{'a':'1'}|map([1],[2])|1::VARIANT|'x'::ENUM('x','y')|NULL""".replace('\n', '|').split('|')
PAIRS = """x = y|x < y|x + y|x - y|x * y|x / y|x // y|x % y|x IS DISTINCT FROM y|coalesce(x, y)|[x, y]|greatest(x, y)|x IN (y)|nullif(x, y)|x & y|x ** y
CASE WHEN true THEN x ELSE y END""".replace('\n', '|').split('|')
SINGLE = """x::JSON|to_json(x)|x::VARCHAR|{'a': x}|hash(x)|typeof(x)|abs(x)|-x|bin(x)|hex(x)|sign(x)|round(x, -1)|trunc(x)|gcd(x, 6)|lcm(x, 2)|x::DOUBLE
x::HUGEINT|x::DECIMAL(38,2)|x::VARIANT::VARCHAR|TRY_CAST(x AS TINYINT)|bit_count(x)|~x""".replace('\n', '|').split('|')


class Session:
    def __init__(self, make):
        self.make = make
        self.engine = make()

    def answer(self, sql):
        """The first row and its types, or the kind of failure and its text."""
        try:
            types, columns = self.engine.run(sql)
        except (engines.Failed, texts.Unwritten) as e:
            return None, str(e).split('\n')[0]
        except (engines.Crashed, engines.Hung) as e:
            self.engine = self.make()
            return type(e).__name__, sql
        return compare.shown(types, columns)[0], ', '.join(map(str, types))


def main():
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    step = int(args[1]) if len(args) > 1 else 1
    folder = pathlib.Path(tempfile.mkdtemp(prefix='type_pairs_'))
    ours = Session(lambda: engines.Iceblood(args[0], folder / 'tables', 2000, 2, 20))
    duck = Session(lambda: engines.DuckDB(folder / 'duckdb', 20)) if '--duckdb' in sys.argv else None
    cases = [(e, f'{x}, {y}', 'x, y', 'NULL, NULL') for x in VALUES for y in VALUES for e in PAIRS] + [(e, x, 'x', 'NULL') for x in VALUES for e in SINGLE]
    cases = cases[::step]
    wrong = answered = other = 0
    for expression, values, names, nulls in cases:
        row = f'SELECT {expression} FROM (VALUES ({values}), ({nulls})) t({names})'
        a = ours.answer(row)
        b = ours.answer(f'SELECT {expression} FROM (SELECT {values}) t({names})')
        answered += a[0] is not None
        if a[0] in ('Crashed', 'Hung') or b[0] in ('Crashed', 'Hung') or a != b and not (a[0] is None and b[0] is None):
            wrong += 1
            print(f'{expression} of {values}\n  a row:     {a}\n  constants: {b}')
        if duck:
            d = duck.answer(row)
            if d != a and not (d[0] is None and a[0] is None):
                other += 1
                print(f'{expression} of {values}\n  iceblood: {a}\n  DuckDB:   {d}')
    print(f'{len(cases)} expressions, {answered} with an answer, {wrong} that differ between rows and constants' + (f', {other} from DuckDB' if duck else ''))
    sys.exit(1 if wrong else 0)


main()
