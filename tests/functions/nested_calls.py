"""nested_calls.py BINARY [SEED] [N] [--refused]: N random calls of the functions and operators of lists, maps and structs, compared with DuckDB.

The elements have one of 13 types, with NULLs, NaN, infinities, the ends of BIGINT and HUGEINT and nested values among them, and come from the rows of a
table. Doubles are equal to 9 digits. `--refused` also prints what only one of both refuses, such as map_concat of a map and a null of another type, and
doesn't fail for it. Left out: list_skewness of values without any, which is rounding noise, and a month beside 30 days, which are equal."""
import json
import math
import pathlib
import random
import re
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'logic'))
import engines
import texts

TYPES = {'int': 'INTEGER', 'big': 'BIGINT', 'huge': 'HUGEINT', 'tiny': 'UTINYINT', 'real': 'DOUBLE', 'dec': 'DECIMAL(6,2)', 'text': 'VARCHAR', 'bool': 'BOOLEAN',
         'date': 'DATE', 'ts': 'TIMESTAMP', 'iv': 'INTERVAL', 'list': 'INTEGER[]', 'row': 'STRUCT(p INTEGER, q VARCHAR)'}
VALUES = {'int': '-3|-2|-1|0|1|2|3', 'big': '9223372036854775807|-9223372036854775807|0|1|5', 'huge': '170141183460469231731687303715884105727|-5|7',
          'tiny': '0|1|255', 'real': "0.5|1|-2.25|1e10|'nan'|'inf'|'-inf'|0.1", 'dec': '0.5|1.25|-3.10|999.99', 'bool': 'true|false',
          'text': "''|'a'|'b'|'ab'|'A'|'x,y'|'é'|'1'|'NULL'|'[1]'|' a'|'z\"q'", 'date': "'2020-01-31'|'1969-12-31'|'infinity'",
          'ts': "'2020-01-31 10:00:01.5'|'1969-12-31 23:59:59'", 'iv': "'30 days'|'-1 hour'|'36 hours'"}
NUMBERS = ['int', 'big', 'huge', 'tiny', 'real', 'dec']
# `a` and `b` are lists, `x` is an element, `#` a place in a list and `@` the type of the elements.
LISTS = """list_sort(a)|list_sort(a, 'DESC')|list_sort(a, 'ASC', 'NULLS FIRST')|list_reverse_sort(a)|list_reverse_sort(a, 'NULLS LAST')|list_sort(list_distinct(a))
list_unique(a)|list_concat(a, b)|a || b|list_append(a, x)|list_prepend(x, a)|list_contains(a, x)|list_position(a, x)|list_has_any(a, b)|list_has_all(a, b)
list_sort(list_intersect(a, b))|a[#]|a[#:#]|a[#:#:2]|a[#:#:-1]|a[#:#:-2]|a[2:[]]|a[[]:2]|list_slice(a, #, #)|list_resize(a, 4)|list_resize(a, 3, x)|list_reverse(a)
list_grade_up(a)|list_grade_up(a, 'DESC', 'NULLS FIRST')|list_zip(a, b)|list_zip(a, b, true)|list_min(a)|list_max(a)|list_first(a)|list_last(a)|list_any_value(a)
list_count(a)|list_histogram(a)|len(a)|a = b|a < b|a <= b|a IS DISTINCT FROM b|greatest(a, b)|least(a, b)|a::JSON|a::VARCHAR[]|a::VARCHAR::@[]|a::VARIANT::@[]|a::JSON::@[]
list_filter(a, lambda v: v IS NOT NULL)|list_filter(a, lambda v, i: i % 2 = 0)|list_where(a, list_transform(a, lambda v: v IS NOT NULL))|list_select(a, [#, #]::BIGINT[])
array_to_string(a, ',')|list_string_agg(a)|list_transform(b, lambda v: list_contains(a, v))|flatten([a, b])|flatten([a, NULL, b])|{'k': a, 'x': x}
list_reduce(a, lambda p, q: greatest(p, q))|list_reduce(a, lambda p, q: coalesce(p, q), x)|x = ANY(a)|x <> ALL(a)|x IN a|repeat(a, 2)|coalesce(a, b)|nullif(a, b)
hash(a)|hash(a) = hash(b)""".splitlines()
SUMS = """list_sum(a)|list_avg(a)|list_product(a)|list_median(a)|list_stddev_pop(a)|list_var_samp(a)|list_reduce(a, lambda p, q: p - q)|list_transform(a, lambda v, i: v + i)
list_aggregate(a, 'quantile_cont', 0.3)|list_aggregate(a, 'quantile_disc', 0.7)|list_entropy(a)|list_kahan_sum(a)|list_mad(a)|list_sem(a)""".splitlines()
# `m` and `n` are maps with keys of the type `@` and values of the type `$`.
MAPS = """map_concat(m, n)|map_concat(m, n, m)|map_concat(m, NULL)|map_entries(m)|map_from_entries(map_entries(m))|map_from_entries(map_entries(m) || map_entries(n))
map_keys(m)|map_values(m)|m[k]|map_extract(m, k)|map_contains(m, k)|cardinality(m)|m = n|m::JSON|hash(m)|m::MAP(VARCHAR, VARCHAR)|TRY_CAST(m AS MAP(INTEGER, VARCHAR))
TRY_CAST(m AS MAP(DOUBLE, VARCHAR))|TRY_CAST(m::VARCHAR AS MAP(@, $))|array_to_string(map_keys(m), '-')""".splitlines()
LISTS, SUMS, MAPS = ([call for line in lines for call in re.split(r'(?<!\|)\|(?!\|)', line)] for lines in (LISTS, SUMS, MAPS))


class Calls:
    def __init__(self, seed):
        self.r = random.Random(seed)

    def value(self, t, nulls=.2):
        if self.r.random() < nulls:
            v = 'NULL'
        elif t == 'list':
            v = f"[{', '.join(self.value('int') for _ in range(self.r.randint(0, 3)))}]"
        elif t == 'row':
            v = f"{{'p': {self.value('int')}, 'q': {self.value('text')}}}"
        else:
            v = self.r.choice(VALUES[t].split('|'))
        return f'{v}::{TYPES[t]}'

    def list(self, t):
        if self.r.random() < .08:
            return f'NULL::{TYPES[t]}[]'
        return f"[{', '.join(self.value(t) for _ in range(self.r.randint(0, 6)))}]::{TYPES[t]}[]"

    def map(self, k, v):
        if self.r.random() < .1:
            return f'NULL::MAP({TYPES[k]}, {TYPES[v]})'
        if k == 'int' and v == 'int' and self.r.random() < .5:
            # More keys than are compared one by one.
            by, more, n = self.r.choice([1, 3, -2]), self.r.randint(0, 5), self.r.randint(10, 60)
            return f'map([(i * {by})::INTEGER for i in range({n})], [(i + {more})::INTEGER for i in range({n})])'
        keys = list(dict.fromkeys(self.value(k, 0) for _ in range(self.r.randint(0, 4))))
        return f"map([{', '.join(keys)}]::{TYPES[k]}[], [{', '.join(self.value(v) for _ in keys)}]::{TYPES[v]}[])"

    def query(self):
        """One call over up to three rows."""
        kind = self.r.random()
        rows = range(self.r.randint(1, 3))
        if kind < .3:
            k, v = self.r.choice(['int', 'text', 'real', 'dec', 'list', 'row']), self.r.choice(['int', 'text', 'real', 'list', 'row'])
            if self.r.random() < .3:
                k = v = 'int'
            call = self.r.choice(MAPS).replace('@', TYPES[k]).replace('$', TYPES[v])
            names, values = 'i, m, n, k', [f'({i}, {self.map(k, v)}, {self.map(k, v)}, {self.value(k)})' for i in rows]
        else:
            t = self.r.choice(NUMBERS if kind < .45 else list(TYPES))
            call = self.r.choice(SUMS if kind < .45 else LISTS).replace('@', TYPES[t])
            while '#' in call:
                call = call.replace('#', self.r.choice(['0', '1', '2', '3', '7', '-1', '-2', '-9', 'NULL']), 1)
            names, values = 'i, a, b, x', [f'({i}, {self.list(t)}, {self.list(t)}, {self.value(t)})' for i in rows]
        return f"SELECT ({call})::VARCHAR FROM (VALUES {', '.join(values)}) t({names}) ORDER BY i"


def alike(a, b):
    if a == b:
        return True
    try:
        x, y = float(a), float(b)
    except (TypeError, ValueError):
        return False
    return x == y or math.isnan(x) and math.isnan(y) or abs(x - y) <= 1e-9 * max(abs(x), abs(y))


def main():
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    seed, n = int(args[1]) if len(args) > 1 else 1, int(args[2]) if len(args) > 2 else 3000
    folder = pathlib.Path(tempfile.mkdtemp(prefix='nested_calls_'))
    make = {'iceblood': lambda: engines.Iceblood(args[0], folder / 'tables', 2000, 2, 20), 'DuckDB': lambda: engines.DuckDB(folder / 'duckdb', 20)}
    running = {name: start() for name, start in make.items()}
    calls, wrong, refused = Calls(seed), 0, 0
    for _ in range(n):
        q, said = calls.query(), {}
        for name in running:
            try:
                said[name] = (True, running[name].run(q)[1][0])
            except (engines.Failed, texts.Unwritten) as e:
                said[name] = (False, str(e).split('\n')[0])
            except (engines.Crashed, engines.Hung) as e:
                said[name] = (None, type(e).__name__)
                running[name] = make[name]()
        (fine, ours), (known, theirs) = said['iceblood'], said['DuckDB']
        if fine is not None and (fine, known) == (False, False) or fine and known and len(ours) == len(theirs) and all(map(alike, ours, theirs)):
            continue
        if fine is None or fine and known:
            wrong += 1
        else:
            refused += 1
            if '--refused' not in sys.argv:
                continue
        print(f'{q}\n  iceblood {json.dumps(ours, ensure_ascii=False, default=str)[:300]}\n  DuckDB   {json.dumps(theirs, ensure_ascii=False, default=str)[:300]}')
    print(f'{n} calls, {wrong} differ, {refused} refused by only one')
    sys.exit(wrong > 0)


main()
