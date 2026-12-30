"""Row multiset comparisons shared by the SQL oracles."""
import collections

from values import row


class Wrong(Exception): pass


def bag(rows): return collections.Counter(map(row, rows))


def same(name, a, b, qa, qb):
    """`a` and `b` are Counters of rows."""
    if a != b: raise Wrong(f'{name}: {sum(a.values())} and {sum(b.values())} rows; only the first {list((a - b).items())[:3]}, only the second {list((b - a).items())[:3]}\n-- first\n{qa}\n-- second\n{qb}')


def same_types(i, a, b, sql):
    if a != b: raise Wrong(f'Plans, sessions 0 and {i}: types {a} and {b}\n-- first\n{sql}')
