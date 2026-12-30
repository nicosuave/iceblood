"""Replay and accounting for oracle campaigns."""
import random
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import check
from comparison import Wrong, bag, same_types
from feedback import Feedback


class FeedbackTests(unittest.TestCase):
    def test_new_contrast_on_known_steps(self):
        f = Feedback()
        a, b = map(frozenset, [{'step:scan'}, {'step:filter'}])
        self.assertFalse(f.record('plans', [a | b, a | b]))
        self.assertTrue(f.record('plans', [a, b, a | b]))
        self.assertTrue(f.record('plans', [a, b]))
        self.assertEqual(f.hits['plans'], 2)
        self.assertEqual(f.contrasts['step:scan'], 2)
        self.assertEqual(f.observed['step:scan'], 3)
        self.assertFalse(f.record('pqs', [a]))
        self.assertEqual(f.hits['pqs'], 1)

    def test_selection_and_replay(self):
        weights = {'a': 1, 'b': 1}
        guided, replay = Feedback(), Feedback()
        guided.trials.update(a=100, b=100)
        guided.hits.update(b=100)
        changes = 0
        for i in range(100):
            key = f'7/1/{i}'
            control = random.Random(key)
            first = control.choices(list(weights), weights.values())[0]
            chosen, r = guided.choose(key, weights, None, True)
            if chosen != first:
                self.assertEqual((i % 2, chosen), (1, 'b'))
                changes += 1
            again, rng = replay.choose(key, weights, None, True, guided.schedule)
            self.assertEqual(chosen, again)
            value = control.random()
            self.assertEqual(r.random(), value)
            self.assertEqual(rng.random(), value)
        self.assertGreater(changes, 0)
        for i in range(10):
            self.assertEqual(guided.choose(str(i), weights, ['a'], True)[0], 'a')

    def test_type_drift_on_empty_results(self):
        with self.assertRaises(Wrong): same_types(1, ('INTEGER',), ('BIGINT',), 'select 1 where false')
        self.assertNotEqual(bag([(b'\x10',)]), bag([(10,)]))

    def test_empty_result_and_no_sql(self):
        class Oracle:
            @staticmethod
            def make(m): return []
            @staticmethod
            def check(case, run):
                if next(cases): run('select 1 where false')
        cases = iter([False, True])
        db = SimpleNamespace(each=[], setup=[], tables=[], finish=lambda: None)
        with patch.object(check, 'Database', return_value=db), patch.object(check, 'Session') as session, \
                patch.object(check, 'shortcuts', return_value=list('abcdefghijkl')), patch.dict(check.ORACLES, fake=Oracle):
            session.return_value.rows.return_value = []
            session.return_value.signals.return_value = frozenset({'step:one'})
            counts, _, _, events, f = check.campaign(('bin', None, 1, 1, 2, ['fake']), 'guided')
        self.assertEqual(events, [])
        self.assertEqual(f.passed, [1])
        self.assertEqual(counts['no SQL'], 1)
        self.assertEqual(counts['compared'], 1)
        self.assertEqual(counts['fake'], 1)
        self.assertEqual(counts['with rows'], 0)
        self.assertEqual(f.observed['step:one'], 1)


if __name__ == '__main__': unittest.main()
