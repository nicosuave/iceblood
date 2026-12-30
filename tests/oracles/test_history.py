"""Reread Iceberg snapshots after deleting the only null and compacting."""
from collections import Counter
from itertools import combinations
import os
import tempfile
import unittest

from comparison import bag
from engines import Session
from tables import Table
from targeted import Constants


def model(source, rows):
    return Table(source.split()[0], source, [('id', 'integer'), ('k', 'integer')],
                 [dict(id=i, k=k) for i, k in rows], len(rows), 'iceberg')


@unittest.skipUnless(os.environ.get('ICEBLOOD_BINARY'), 'set ICEBLOOD_BINARY to run Iceberg histories')
class History(unittest.TestCase):
    def test_snapshots(self):
        for version in (2, 3):
            with self.subTest(version=version), tempfile.TemporaryDirectory() as folder:
                session = Session('history', os.environ['ICEBLOOD_BINARY'], ['--folder', folder], [])
                try: self.exercise(session.rows, version)
                finally: session.close()

    def exercise(self, run, version):
        run(f"create table d (id integer, k integer) with ('format-version' = '{version}', 'write.delete.mode' = 'merge-on-read')")
        probes = model('f', [(0, 7), (1, 8), (2, None)])
        run('create temp table f as select * from (values (0,7),(1,8),(2,null)) t(id,k)')
        states = []
        rows = [(1, 7), (2, 7), (3, None)]
        more = rows + [(4, 7)]
        live = [x for x in more if x[0] != 3]
        for stmt, expected in [
            ('insert into d values (1,7),(2,7),(3,null)', rows),
            ('insert into d values (4,7)', more),
            ('delete from d where id=3', live),
            ("call system.rewrite_data_files(table => 'd', options => map('rewrite-all','true'))", live),
            ('delete from d where id=2', [(1, 7), (4, 7)]),
        ]:
            run(stmt)
            sid, = run("select snapshot_id from d.refs where name='main'")[0]
            states.append((sid, expected))
        self.assertEqual(len({sid for sid, _ in states}), len(states))
        for sid, expected in states:
            source = f'd version as of {sid}'
            self.assertEqual(bag(run(f'select id, k from {source}')), bag(expected))
            for project in (True, False):
                Constants.check([probes, 'k', model(source, expected), 'k', 'integer', 10, False, True, project], run)
        for (start, before), (end, after) in combinations(states, 2):
            with self.subTest(start=start, end=end):
                query = f'select a.k from d version as of {start} a join d version as of {end} b on a.k=b.k'
                self.assertEqual(bag(run(query)), bag((x,) for _, x in before for _, y in after if x is not None and x == y))
                changes = [(*row, op) for diff, op in [(Counter(after) - Counter(before), 'INSERT'), (Counter(before) - Counter(after), 'DELETE')]
                           for row in diff.elements()]
                sql = f"select id, k, _change_type from table_changes('d', start_snapshot_id => {start}, end_snapshot_id => {end}, net_changes => true)"
                self.assertEqual(bag(run(sql)), bag(changes))


if __name__ == '__main__': unittest.main()
