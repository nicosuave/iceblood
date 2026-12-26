"""Run the CI reporter with Blood's success, failure and diagnostic output shapes."""
import json
import os
import pathlib
import subprocess
import sys
import unittest


def run(data):
    receipt = pathlib.Path(__file__).with_name("receipt.py")
    env = os.environ.copy()
    env.pop("GITHUB_STEP_SUMMARY", None)
    return subprocess.run([sys.executable, receipt], input=data, text=True, capture_output=True, env=env)


class Receipt(unittest.TestCase):
    def test_mixed_tiers(self):
        rows = [{"tier": tier, "process": False, "fibers": fibers, "cached": cached,
                 "observation": {"stop": "Complete", "detail": "successful case"}}
                for tier, fibers, cached in (("Pure", False, True), ("Pure", False, False), ("Sandboxed", True, False))]
        done = run(json.dumps(dict(release=False, exit_code=0, picked=3, executed=2, cached=1, passed=3, failed=0,
                                   refused=0, skipped=0, choices=rows, slowest=[dict(name="slowest test", elapsed_ms=42)])))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("| Pure | 2 | 1 |", done.stdout)
        self.assertIn("| Sandboxed + fibers | 1 | 0 |", done.stdout)
        self.assertIn("42 ms  slowest test", done.stdout)
        self.assertNotIn("successful case", done.stdout)

    def test_replay_and_failure_visible(self):
        row = dict(name="broken", tier="HostEffectful", process=True, fibers=False, cached=False,
                   observation=dict(stop="Failed", detail="wrong result", rerun="blood test --replay bt1_token"))
        done = run(json.dumps(dict(release=True, exit_code=1, picked=1, executed=1, cached=0, passed=0, failed=1,
                                   refused=0, skipped=0, choices=[row])))
        self.assertEqual(done.returncode, 1)
        self.assertIn("release", done.stdout)
        self.assertIn("wrong result", done.stdout)
        self.assertIn("blood test --replay bt1_token", done.stdout)

    def test_compiler_diagnostic(self):
        done = run('{"error":"type mismatch"}')
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("type mismatch", done.stderr)
