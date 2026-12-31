"""Fetches other projects' test material at pinned commits, and runs iceblood. For the other scripts here."""
import csv, io, os, subprocess, sys, tempfile

COMMITS = {
    'apache/parquet-testing': 'dd09f3582a7aa86ad6cc6d8445972c845b7b9698',
    'apache/iceberg': '810f7d3acf6937e98ef406ea2845193fc19ca0c6',
    'apache/iceberg-python': '97f0e6ffeb846e83ac446ccb4c88a413d50c3708',
    'apache/iceberg-rust': '8fde49e2e22c20866c4104605422f9fc555d306e',
    'apache/iceberg-go': 'c24e7e32c426a57c4c562121c9629f7c86b35760',
    'duckdb/duckdb-iceberg': 'dee7c42adb940a3f83dc5d3f2758b6995361f9a1',
    'apache/iceberg-verification': '96df2c684720a3080fed60d0c3502d2194b7da28',
}
csv.field_size_limit(1 << 30)


def place():
    d = os.path.join(os.environ.get('ICEBLOOD_TESTS', os.path.join(tempfile.gettempdir(), 'iceblood-tests')), 'conformance')
    os.makedirs(d, exist_ok=True)
    return d


def fetch(repo):
    """A checkout of the pinned commit, made once."""
    want = COMMITS[repo]
    d = os.path.join(place(), repo.split('/')[1])
    git = lambda *a: subprocess.run(['git', '-C', d, *a], check=True, stdout=subprocess.PIPE, text=True).stdout.strip()
    if not os.path.isdir(d + '/.git'):
        os.makedirs(d, exist_ok=True)
        git('init', '-q')
    try:
        if git('rev-parse', 'HEAD') == want: return d
    except subprocess.CalledProcessError: pass
    git('fetch', '-q', '--depth', '1', f'https://github.com/{repo}', want)
    git('checkout', '-q', '-f', 'FETCH_HEAD')
    return d


class Crash(Exception): pass


def ask(binary, sql, *options, cwd=None, seconds=60):
    """(names, rows), or (None, message). A signal, a panic or a timeout is neither an answer nor an error, and raises Crash."""
    try:
        p = subprocess.run([binary, '--no-init', '--memory', '3000', *options, sql], capture_output=True, text=True, errors='replace', cwd=cwd, timeout=seconds)
    except subprocess.TimeoutExpired:
        raise Crash('no answer in time') from None
    if p.returncode not in (0, 1) or 'panic' in p.stderr:
        raise Crash(f'exit code {p.returncode}: {p.stderr.strip()[:300]}')
    if p.returncode: return None, p.stderr.strip()[:400]
    r = list(csv.reader(io.StringIO(p.stdout)))
    return (r[0], r[1:]) if r else ([], [])
