"""Sessions of iceblood through `iceblood pipe`, and what can go wrong in them."""
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

from signals import read_signals

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, f'{ROOT}/python/src')
from iceblood import binary, errors  # noqa: E402
from iceblood.connection import Connection  # noqa: E402

LIMIT = float(os.environ.get('LIMIT', 20))


class Refused(Exception):
    """`why` is value (an overflow, a cast that fails), unsupported, rejected (the engine takes the SQL for wrong), memory, or slow."""
    def __init__(self, why, text, sql=''): super().__init__(text); self.why, self.sql = why, sql


class Broken(Exception):
    """A crash, a hang or an internal error: always a finding."""


INTERNAL_LEAK = re.compile(r'\x00|\\0(?:function|past|at|external)\b|\\u0000')
# In rows a zero byte may be the table's own (id_keys.py makes such keys), so there only the names that the engine makes count.
INTERNAL_NAME = re.compile(r'\x00(?:function|past|at|external|made\w*|changed_rows|name|file|given|place|which|rows|into|show|with|out|over|item|variable|#\d+)(?![a-z_])')


def _internal_leak(value, leak=INTERNAL_LEAK):
    """A short snippet if an internal NUL-prefixed token leaked into `value`, else None. Skips bytes (BLOBs)."""
    if isinstance(value, str):
        if m := leak.search(value):
            return value[max(0, m.start() - 20):m.end() + 40]
        return None
    if isinstance(value, (list, tuple)):
        for item in value:
            if hit := _internal_leak(item, leak): return hit
        return None
    if isinstance(value, dict):
        for k, v in value.items():
            if hit := _internal_leak(k, leak): return hit
            if hit := _internal_leak(v, leak): return hit
    return None


def shortcuts(binary):
    """The names that --without takes, from the table in docs/performance.md, without those that `binary` is too old for."""
    with open(f'{ROOT}/docs/performance.md') as f: text = f.read()
    names = re.findall(r'^\| `([a-z-]+)` \|', text.split('### Optimizations for `--without`')[1].split('\n## ')[0], re.M)
    while unknown := re.search(r'no shortcut is called ([a-z-]+)', subprocess.run([binary, '--no-init', '--without', ','.join(names), 'select 1'], capture_output=True, text=True).stderr): names.remove(unknown[1])
    return names


def is_idle(pid):
    """Whether a process does nothing for half a second, as one that waits for itself. False where /proc is missing."""
    def used():
        with open(f'/proc/{pid}/stat') as f: return sum(map(int, f.read().rsplit(')', 1)[1].split()[11:13]))
    try:
        before = used()
        time.sleep(.5)
        return used() - before < 5
    except OSError: return False


class Session:
    """One engine. After a crash or a hang the next query starts another."""
    def __init__(self, name, path, options, setup, profile=None):
        self.name, self.path, self.options, self.setup, self.live = name, path, options, setup, None
        self.profile = Path(profile) if profile is not None else None
        self.types = ()
        self._last = None

    def start(self):
        options = ['--no-init', *self.options]
        if self.profile is not None:
            # A new pipe starts its JSON lines over. Each session owns one file.
            try: self.profile.write_bytes(b'')
            except OSError as e: raise Broken(f'cannot start profile [{self.name}]: {e}') from e
            options.extend(['--profile-output', str(self.profile)])
        named, os.environ['ICEBLOOD_BINARY'] = os.environ.get('ICEBLOOD_BINARY'), self.path
        try: self.live = Connection(options)
        finally:
            if named is None: del os.environ['ICEBLOOD_BINARY']
            else: os.environ['ICEBLOOD_BINARY'] = named
        for q in self.setup:
            try:
                result = self.live.execute(q)
                if hit := _internal_leak(result.columns): raise Broken(f'internal token leak in setup column [{self.name}]: {hit!r}\n{q[:2000]}')
            except errors.Error as e: raise Broken(f'setup failed [{self.name}]: {str(e)[:400]}\n{q[:2000]}') from e

    def signals(self):
        """Execution features of the last query, without running it again."""
        if self.profile is None: return frozenset()
        if self._last is None: raise Broken(f'no successful query to profile [{self.name}]')
        try: return read_signals(self.profile, *self._last)
        except (OSError, KeyError, TypeError, ValueError) as e:
            raise Broken(f'invalid execution profile [{self.name}]: {e}') from e

    def rows(self, sql):
        self._last = None
        if self.live is None: self.start()
        if self.profile is not None:
            # SET may write nothing, setup and refused statements can write lines.
            try: offset = self.profile.stat().st_size
            except OSError as e: raise Broken(f'cannot read profile [{self.name}]: {e}') from e
        late = threading.Event()
        idle = []
        def stop():
            live = self.live
            if live and live._engine._process: idle.append(is_idle(live._engine._process.pid))
            late.set()
            if live and live._engine._process: live._engine._process.kill()
        timer = threading.Timer(LIMIT, stop)
        timer.start()
        try:
            result = self.live.execute(sql)
            rows = result.fetchall()
            if hit := _internal_leak(result.columns): raise Broken(f'internal token leak in column name [{self.name}]: {hit!r}\n{sql}')
            if hit := _internal_leak(result.types): raise Broken(f'internal token leak in type [{self.name}]: {hit!r}\n{sql}')
            if hit := _internal_leak(rows, INTERNAL_NAME): raise Broken(f'internal token leak in output [{self.name}]: {hit!r}\n{sql}')
            self.types = tuple(result.types)
            if self.profile is not None: self._last = (offset, len(rows))
            return rows
        except errors.Error as e:
            state = e.sqlstate or ''
            if late.is_set() or not self.live._engine.usable:
                self.live = None
                if late.is_set() and idle == [False] and self.slow_for_memory(sql): raise Refused('slow', str(e)) from e
                raise Broken(f'{"hung" if late.is_set() else "crashed"} [{self.name}]: {str(e)[:400]}\n{sql}') from e
            if hit := _internal_leak(str(e)): raise Broken(f'internal token leak in error [{self.name}]: {hit!r} in {str(e)[:400]!r}\n{sql}') from e
            # No SQL should reach these.
            if 'in the pipeline' in str(e): raise Broken(f'internal error [{self.name}]: {str(e)[:400]}\n{sql}') from e
            if state[:2] == '22': raise Refused('value', str(e)) from e
            if state[:2] == '0A': raise Refused('unsupported', str(e)) from e
            if state[:2] == '53' or 'out of memory' in str(e): raise Refused('memory', str(e)) from e
            if state[:2] == '42': raise Refused('rejected', str(e), sql) from e
            raise Broken(f'error {state} [{self.name}]: {str(e)[:400]}\n{sql}') from e
        finally: timer.cancel()

    def slow_for_memory(self, sql):
        """Whether `sql`, which was still at work, ends in time with more memory: pairs of a join by `<` that spill take minutes."""
        if '--memory' not in self.options: return False
        at = self.options.index('--memory') + 1
        more = Session(self.name + ' with more memory', self.path, [*self.options[:at], '64', *self.options[at + 1:]], self.setup)
        try: more.rows(sql)
        except (Broken, Refused): return False
        finally: more.close()
        return True

    def close(self):
        if self.live: self.live.close()
        self.live = None
