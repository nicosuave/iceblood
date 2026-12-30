import random
import sqlite3
import unittest
from contextlib import closing

from comparison import Wrong
from queries import Maker
from tables import Table
from targeted import Constants, JoinBag


def table(name, keys):
    rows = [dict(id=i, k=k) for i, k in enumerate(keys)]
    return Table(name, name, [('id', 'integer'), ('k', 'integer')], rows, len(rows), 'iceberg')


class TargetedTests(unittest.TestCase):
    def test_constants(self):
        a, b = table('a', [7, 8, None]), table('b', [7])
        for negative in (False, True):
            case = [a, 'k', b, 'k', 'integer', 1, True, negative, True]
            sql = []
            def run(q):
                sql.append(q)
                return [(0, not negative), (1, None), (2, None)]
            Constants.check(case, run)
            self.assertIn('select k from b', sql[0])
            self.assertIn('in (7, 7, (null::integer))', sql[1])
            with self.assertRaises(Wrong):
                Constants.check(case, lambda q: [(0, not negative), (1, negative), (2, None)])

    def test_empty_rhs(self):
        a = table('a', [7, None])
        for negative in (False, True):
            sql = []
            def run(q):
                sql.append(q)
                return [(0,), (1,)] if negative else []
            Constants.check([a, 'k', a, 'k', 'integer', 0, True, negative, False], run)
            self.assertEqual(sql[1], f'select id from a where {str(negative).lower()}')

    def test_join_multiplicity(self):
        tables = [table(t, [1, 1]) for t in 'abc']
        m = Maker(random.Random(42), tables, budget=8)
        with closing(sqlite3.connect(':memory:')) as db:
            for t in tables:
                db.execute(f'create table {t.sql} as select 0 id union all select 1')
            case = JoinBag.make(m)
            JoinBag.check(case, db.execute)
            with self.assertRaises(Wrong):
                JoinBag.check(case, lambda q: list(db.execute(q))[:-1])
        m.budget = 7
        self.assertIsNone(JoinBag.make(m))

    def test_sparse_join(self):
        tables = [table(t, range(9)) for t in 'abc']
        with closing(sqlite3.connect(':memory:')) as db:
            for t, step in zip(tables, [1, 2, 3]):
                t.data = t.data[::step]
                t.count = len(t.data)
                db.execute(f'create table {t.sql} (id integer)')
                db.executemany(f'insert into {t.sql} values (?)', [(r['id'],) for r in t.data])
            padded = False
            m = Maker(random.Random(17), tables)
            for _ in range(20):
                case = JoinBag.make(m)
                JoinBag.check(case, db.execute)
                padded |= any(None in row for row in case[1])
            self.assertTrue(padded)

    def test_unknown_rows(self):
        t = Table('big', 'big', [('id', 'integer')], None, 100000, 'big')
        m = Maker(random.Random(1), [t])
        self.assertIsNone(Constants.make(m))
        self.assertIsNone(JoinBag.make(m))


if __name__ == '__main__': unittest.main()
