"""Sessions of iceblood through `iceblood pipe`, and what can go wrong in them."""
import os
import re
import subprocess
import sys
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, f'{ROOT}/python/src')
from iceblood import binary, errors  # noqa: E402
from iceblood.connection import Connection  # noqa: E402

LIMIT = float(os.environ.get('LIMIT', 20))


class Refused(Exception):
    """`why` is value (an overflow, a cast that fails), unsupported, rejected (the engine takes the SQL for wrong), or memory."""
    def __init__(self, why, text, sql=''): super().__init__(text); self.why, self.sql = why, sql


class Broken(Exception):
    """A crash, a hang or an internal error: always a finding."""


def shortcuts(binary):
    """The names that --without takes, from the table in docs/performance.md, without those that `binary` is too old for."""
    with open(f'{ROOT}/docs/performance.md') as f: text = f.read()
    names = re.findall(r'^\| `([a-z-]+)` \|', text.split('### Optimizations for `--without`')[1].split('\n## ')[0], re.M)
    while unknown := re.search(r'no shortcut is called ([a-z-]+)', subprocess.run([binary, '--no-init', '--without', ','.join(names), 'select 1'], capture_output=True, text=True).stderr): names.remove(unknown[1])
    return names


class Session:
    """One engine. After a crash or a hang the next query starts another."""
    def __init__(self, name, path, options, setup): self.name, self.path, self.options, self.setup, self.live = name, path, options, setup, None

    def start(self):
        named, os.environ['ICEBLOOD_BINARY'] = os.environ.get('ICEBLOOD_BINARY'), self.path
        try: self.live = Connection(['--no-init', *self.options])
        finally:
            if named is None: del os.environ['ICEBLOOD_BINARY']
            else: os.environ['ICEBLOOD_BINARY'] = named
        for q in self.setup:
            try: self.live.execute(q)
            except errors.Error as e: raise Broken(f'setup failed [{self.name}]: {str(e)[:400]}\n{q[:2000]}') from e

    def rows(self, sql):
        if self.live is None: self.start()
        late = threading.Event()
        def stop():
            late.set()
            live = self.live
            if live and live._engine._process: live._engine._process.kill()
        timer = threading.Timer(LIMIT, stop)
        timer.start()
        try: return self.live.execute(sql).fetchall()
        except errors.Error as e:
            state = e.sqlstate or ''
            if late.is_set() or not self.live._engine.usable:
                self.live = None
                raise Broken(f'{"hung" if late.is_set() else "crashed"} [{self.name}]: {str(e)[:400]}\n{sql}') from e
            # No SQL should reach these.
            if 'in the pipeline' in str(e): raise Broken(f'internal error [{self.name}]: {str(e)[:400]}\n{sql}') from e
            if state[:2] == '22': raise Refused('value', str(e)) from e
            if state[:2] == '0A': raise Refused('unsupported', str(e)) from e
            if state[:2] == '53' or 'out of memory' in str(e): raise Refused('memory', str(e)) from e
            if state[:2] == '42': raise Refused('rejected', str(e), sql) from e
            raise Broken(f'error {state} [{self.name}]: {str(e)[:400]}\n{sql}') from e
        finally: timer.cancel()

    def close(self):
        if self.live: self.live.close()
        self.live = None
