"""Run with ICEBLOOD_BINARY set for pipe tests as well as the span tests."""
import json
import os
import tempfile
import unittest
from pathlib import Path

from engines import Broken, Refused, Session
from signals import features, read_signals


def span(name, *children, **attrs):
    return dict(name=name, spans=children, attributes={'iceblood.' + k: v for k, v in attrs.items()})


class Signals(unittest.TestCase):
    def test_steps(self):
        scan = span('scan', step='scan /tmp/variable-path')
        read = span('read a table of 132 rows', step='read a table of 132 rows')
        join = span('join', step='inner join with 278 rows on c9 = c32')
        trace = span('run', span('scan t', scan, span('filter', step='filter #53 is null'), read, join),
                     span('run again', span('join', step='build join indexes'), span('custom 19', step='custom 19')))
        self.assertEqual(features(trace), {'step:scan', 'step:filter', 'step:read', 'step:join', 'step:build',
                                           'step:other', 'edge:scan>filter', 'edge:read>join', 'edge:build>other'})

    def test_counters(self):
        trace = span('run', span('one', files_skipped=5, pages_skipped=0),
                     span('two', row_groups_skipped=3, spill_written_bytes=1), delete_bitmap_bytes=4)
        self.assertEqual(features(trace), {'files_skipped', 'row_groups_skipped', 'spill', 'delete_bitmap_bytes'})
        self.assertEqual(features(span('run', spill_read_bytes=42, pages_skipped=1)), {'spill', 'pages_skipped'})

    def test_one_complete_query(self):
        root = span('SELECT')
        root['attributes']['db.response.returned_rows'] = 0
        line = json.dumps(dict(spans=[root], incomplete=False, spans_dropped=0)).encode() + b'\n'
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'profile'
            path.write_bytes(line * 2)
            self.assertEqual(read_signals(path, len(line), 0), frozenset())
            for offset, rows in [(len(line), 1), (0, 0), (2 * len(line), 0)]:
                with self.assertRaises(ValueError): read_signals(path, offset, rows)
            path.write_bytes(line[:-1])
            with self.assertRaises(ValueError): read_signals(path, 0, 0)

    @unittest.skipUnless(os.environ.get('ICEBLOOD_BINARY'), 'set ICEBLOOD_BINARY to run the pipe')
    def test_pipe(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'profile'
            session = Session('test', os.environ['ICEBLOOD_BINARY'], ['--folder', folder],
                              ['create temp table t as select 1 as k'], profile=path)
            try:
                self.assertEqual(session.rows('select k from t'), [(1,)])
                self.assertIn('step:scan', session.signals())
                with self.assertRaises(Refused): session.rows('select missing from t')
                with self.assertRaises(Broken): session.signals()
                self.assertEqual(session.rows('select 1::bigint where false'), [])
                self.assertEqual(session.types, ('BIGINT',))
                length = path.stat().st_size
                self.assertNotIn('step:scan', session.signals())
                self.assertEqual(path.stat().st_size, length)
                session.rows("set timezone = 'UTC'")
                with self.assertRaisesRegex(Broken, 'no new profile'): session.signals()
                session.close()
                session.rows('select 1')
                self.assertIsInstance(session.signals(), frozenset)
                path.unlink()
                with self.assertRaises(Broken): session.signals()
            finally: session.close()


if __name__ == '__main__': unittest.main()
