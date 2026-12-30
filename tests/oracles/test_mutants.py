"""Mutation accounting without building an engine."""
from collections import Counter
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

if __package__: from . import mutants
else: import mutants


def finding(kind='WRONG', oracle='plans', timeout=False):
    return dict(kind=kind, oracle=oracle, database=0, query=None if oracle == 'setup' else 0, timeout=timeout)


class Mutants(unittest.TestCase):
    def setUp(self):
        self.builds, self.runs, self.events = [], [], {}
        self.enterContext(patch.dict(os.environ, {'ROUNDS': '2', 'BLOOD_DB': '/different/checkout'}, clear=True))
        self.enterContext(patch.object(subprocess, 'run', side_effect=self.fake))
        self.enterContext(patch.object(mutants, 'MUTANTS', {m: (m, 'rewrite', 'original', m) for m in ('a', 'b', 'bad')}))
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))

    def fake(self, args, **options):
        def done(code=0): return subprocess.CompletedProcess(args, code, '#0/1 plans\n', '')
        if args[0] == 'git':
            if args[2] == 'add':
                self.tree = Path(args[-2])
                self.tree.mkdir()
                (self.tree / 'rewrite').write_text('original')
            else:
                self.assertEqual((self.tree / 'rewrite').read_text(), 'original')
            return done()
        if args[0] == 'blood':
            self.assertEqual(Path(options['env']['BLOOD_DB']), self.tree.parent / 'store')
            self.assertEqual('--dev' in args, '--dev' in sys.argv)
            self.builds.append((self.tree / 'rewrite').read_text())
            return done(int(self.builds[-1] == 'bad'))
        self.assertEqual(Path(args[1]).name, 'check.py')
        env = options['env']
        key = self.builds[-1], env.get('CAMPAIGN', 'default'), int(args[3])
        self.runs.append((key, env.get('CPU_SECONDS')))
        findings = self.events.get(key, [])
        if findings is None: return done(1)
        counts = Counter(f['kind'] for f in findings)
        counts.update(compared=7, attempted=13, unsupported=6)
        cpu = 1.25 if key[0] == 'original' else 2.25
        report = dict(findings=findings, counts=counts, cpu_seconds=cpu, seed=key[2], mode=env.get('CAMPAIGN'))
        report.update(getattr(self, 'override', {}))
        Path(env['ORACLE_REPORT']).write_text(json.dumps(report))
        return done(int(bool(findings)))

    def exercise(self, *args, status=1):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'out.json'
            with patch.object(sys, 'argv', ['mutants.py', '--report', str(path), *args]), self.assertRaises(SystemExit) as err:
                mutants.main()
            self.assertEqual(err.exception.code, status)
            return json.loads(path.read_text())

    def test_paired(self):
        self.events['a', 'random', 9001] = [finding('BROKEN'), finding('WRONG', 'setup')]
        self.events['a', 'guided', 9001] = [finding()]
        self.events['b', 'random', 9002] = [finding()]
        self.events['b', 'guided', 9002] = [finding('BROKEN', timeout=True)]
        report = self.exercise('--paired', '--dev', '--cpu-seconds', '3.5')
        self.assertEqual(self.builds, ['original', 'a', 'b', 'bad'])
        self.assertEqual(Counter(self.runs), Counter(((m, c, s), '3.5') for m in ('original', 'a', 'b')
                                                     for c in ('random', 'guided') for s in (9001, 9002)))
        self.assertEqual(report['results']['a']['random']['events'], {'broken': 1, 'setup': 1})
        self.assertEqual(report['results']['b']['guided']['status'], 'timeout')
        self.assertEqual(report['totals']['build_errors'], ['bad'])
        self.assertEqual(report['totals']['paired'], {'both': [], 'random only': ['b'], 'guided only': ['a'], 'neither': []})
        for campaign in ('random', 'guided'):
            self.assertEqual(report['controls'][campaign]['cpu_seconds'], 2.5)
            self.assertEqual(report['totals'][campaign]['cpu_seconds'], 9)
            self.assertEqual(report['totals'][campaign]['counts']['compared'], 28)

    def test_default(self):
        self.events['a', 'default', 9001] = [finding()]
        report = self.exercise('a', status=0)
        self.assertEqual(report['totals']['default']['mutants'], {'wrong': 1})
        self.assertEqual(len(self.runs), 3)

    def test_broken_then_wrong(self):
        self.events['a', 'default', 9001] = [finding('BROKEN')]
        self.events['a', 'default', 9002] = [finding()]
        report = self.exercise('a', 'b')
        self.assertEqual(report['results']['a']['default']['events'], {'wrong': 1, 'broken': 1})
        self.assertEqual(report['results']['b']['default']['status'], 'missed')

    def test_control(self):
        self.events['original', 'guided', 9002] = [finding('BROKEN', 'setup')]
        with patch.object(sys, 'argv', ['mutants.py', '--paired']), self.assertRaisesRegex(SystemExit, 'unchanged engine fails in guided'):
            mutants.main()
        self.assertEqual(self.builds, ['original'])

    def test_failed_runner(self):
        self.events['a', 'default', 9001] = None
        with patch.object(sys, 'argv', ['mutants.py']), self.assertRaisesRegex(SystemExit, 'check.py failed'):
            mutants.main()

    def test_empty_control(self):
        self.override = {'counts': {'budget reached': 1}}
        with patch.object(sys, 'argv', ['mutants.py']), self.assertRaisesRegex(SystemExit, 'no comparisons'):
            mutants.main()
        self.assertEqual(self.builds, ['original'])

    def test_inconsistent_report(self):
        for bad in [{'counts': {'WRONG': 4}}, {'findings': [finding()]}, {'mode': 'guided'}, {'cpu_seconds': -1}]:
            with self.subTest(bad=bad), patch.object(sys, 'argv', ['mutants.py']), self.assertRaisesRegex(SystemExit, 'check.py failed'):
                self.override = bad
                mutants.main()


if __name__ == '__main__': unittest.main()
