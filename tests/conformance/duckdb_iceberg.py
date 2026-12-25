"""The queries of duckdb-iceberg's own tests over the tables it ships, with the answers written there.

    python3 duckdb_iceberg.py path/to/iceblood [part of a test's name]

Takes every `query` and `statement error` that reads those tables through iceberg_scan('path' ..) and uses nothing else of the
extension. Many tests make their tables first, most of them damaged on purpose, by statements for DuckDB: DuckDB runs those. The answers
were checked by the extension's authors against Spark, PyIceberg and the specification.
"""
import glob, os, re, shutil, sys, tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import duckdb
import corpora
sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'writes'))
import duckdb_ext_dir

BIN = os.path.abspath(sys.argv[1]); PART = ([a for a in sys.argv[2:] if a != '-v'] or [''])[0]
ROOT = corpora.fetch('duckdb/duckdb-iceberg')
SCAN = re.compile(r"iceberg_scan\s*\(\s*'([^']*)'((?:[^()']|'[^']*'|\([^()]*\))*)\)", re.I)
# Tables that were written elsewhere and copied: their metadata names the old place, which the extension maps by allow_moved_paths.
MOVED = {'/tmp/old_location/default/deletion_vectors': 'data/persistent/moved_deletion_vector_path', '/tmp/iceberg-verification/reference-tables': 'data/persistent/iceberg_verification'}


def blocks(path):
    """(kind, sql, expected lines) of a test file, loops written out."""
    lines = open(path).read().split('\n'); out = []
    def walk(i, names):
        while i < len(lines):
            l = lines[i]; w = l.split()
            for k, v in names.items(): l = l.replace('{' + k + '}', v).replace('${' + k + '}', v)
            w = l.split()
            if not w or w[0].startswith('#'): i += 1; continue
            if w[0] in ('foreach', 'loop'):
                vals = w[2:] if w[0] == 'foreach' else [str(n) for n in range(int(w[2]), int(w[3]))]
                for v in vals: end = walk(i + 1, {**names, **dict(zip(w[1].split(','), v.split(',') if ',' in w[1] else [v]))})
                i = end; continue
            if w[0] == 'endloop': return i + 1
            if w[0] in ('query', 'statement'):
                sql = []; want = []; i += 1
                while i < len(lines) and lines[i].strip() and lines[i].strip() != '----': sql.append(lines[i]); i += 1
                if i < len(lines) and lines[i].strip() == '----':
                    i += 1
                    while i < len(lines) and lines[i].strip(): want.append(lines[i]); i += 1
                s = '\n'.join(sql)
                for k, v in names.items(): s = s.replace('{' + k + '}', v).replace('${' + k + '}', v)
                out.append((w, s, want)); continue
            i += 1
        return i
    walk(0, {}); return out


def table(m):
    """The table that iceberg_scan names, in iceblood's syntax, or None if an option has no counterpart."""
    path = m[1].replace('__WORKING_DIRECTORY__/', '').replace('{WORKING_DIRECTORY}/', ''); at = ''
    for o in filter(None, (x.strip() for x in m[2].split(',', 1)[-1].split(','))) if ',' in m[2] else []:
        k, _, v = re.sub(r'\s*(=>|:=|=)\s*', '\0', o, count=1).partition('\0'); k = k.lower()
        if k == 'allow_moved_paths': continue
        elif k == 'version':
            v = v.strip("'"); f = [x for x in (f'{path}/metadata/v{v}.metadata.json', f'{path}/metadata/v{v}.gz.metadata.json') if os.path.exists(os.path.join(ROOT, x))]
            if not f: return None
            path = f[0]
        elif k == 'snapshot_from_id': at = f' version as of {v}'
        elif k == 'snapshot_from_timestamp': at = f' timestamp as of {v}'
        else: return None
    return f'"{path}"{at}'


def cell(a, b):
    b = {'(empty)': '', '1': '1'}.get(b, b)
    if a == b or (a in 'true false'.split() and b == str(int(a == 'true'))): return True
    try: x, y = float(a), float(b); return x == y or abs(x - y) <= 1e-2 * abs(y) * (('.' in b) or ('e' in b))
    except ValueError: return False


def one(name, w, sql, want):
    bad = lambda k: (k, name, sql, '')
    if re.search(r'my_datalake|getvariable|iceberg_(?!scan)|explain|parquet_|copy |create |stats\(|now\(', sql, re.I): return bad('not applicable')
    parts = [table(m) for m in SCAN.finditer(sql)]
    if None in parts or 's3://' in sql: return bad('not applicable')
    if any(not os.path.exists(os.path.join(ROOT, p.split('"')[1])) for p in parts): return bad('not made by DuckDB 2.0.1, or not shipped')
    # A path that ends otherwise is a file of JSON to iceblood.
    for i, p in enumerate(parts):
        f = p.split('"')[1]
        if f.endswith('.json') and not f.endswith('.metadata.json'): shutil.copy(f, f[:-5] + '.metadata.json'); parts[i] = p.replace(f, f[:-5] + '.metadata.json')
    q = SCAN.sub(lambda m: parts.pop(0), sql).rstrip().rstrip(';')
    try: names, got = corpora.ask(BIN, q, cwd=ROOT)
    except corpora.Crash as e: return 'CRASH', name, q, str(e)
    if w[:2] == ['statement', 'error']: return ('refused, as it should be' if names is None else 'ANSWERED, should be refused'), name, q, '; '.join(want)[:200] + (' | ' + got if names is None else '')
    if w[:2] == ['statement', 'ok']: return ('right' if names is not None else 'REFUSED'), name, q, got if names is None else ''
    if names is None: return 'REFUSED', name, q, got
    if any('values hashing to' in x for x in want): return bad('not applicable')
    rows = [[c.replace('\t', ' ') for c in r] for r in got]; exp = [x.split('\t') for x in want]; wide = len(w[1])
    if exp and all(len(x) == 1 for x in exp) and wide > 1: flat = [x[0] for x in exp]; exp = [flat[i:i + wide] for i in range(0, len(flat), wide)]
    order = lambda rs: sorted(rs) if 'rowsort' in w or 'order by' not in q.lower() else rs
    a, b = order(rows), order(exp)
    ok = len(a) == len(b) and all(len(x) == len(y) and all(map(cell, x, y)) for x, y in zip(a, b))
    return ('right' if ok else 'WRONG'), name, q, '' if ok else f'got {len(a)} {[x for x in a if x not in b][:3]}, expected {len(b)} {[x for x in b if x not in a][:3]}'


def test(path):
    """Runs a test from top to bottom: DuckDB makes what it makes, iceblood answers what it asks of iceberg_scan."""
    name = os.path.relpath(path, ROOT + '/test/sql'); out = []
    with tempfile.TemporaryDirectory(prefix='duckdb-iceberg-') as d:
        c = duckdb_ext_dir.connect(); c.execute("set timezone='UTC'"); c.execute(f"set file_search_path='{ROOT}'")
        for w, sql, want in blocks(path):
            sql = re.sub(r"\{TEST_DIR\}|__TEST_DIR__", d, sql)
            if SCAN.search(sql) and not re.match(r'\s*(copy|create|set)\b', sql, re.I): out.append(one(name, w, sql, want)); continue
            if 'my_datalake' in sql or re.match(r'\s*(attach|install|load)\b', sql, re.I): continue
            try: c.execute(sql.replace('__WORKING_DIRECTORY__', ROOT).replace('{WORKING_DIRECTORY}', ROOT)).fetchall()
            except duckdb.Error: pass
        c.close()
    return out


def main():
    for old, new in MOVED.items():
        if not os.path.lexists(old): os.makedirs(os.path.dirname(old), exist_ok=True); os.symlink(os.path.join(ROOT, new), old)
    # The oldest tables name their files from the directory that they were written in.
    for d in ('lineitem_iceberg', 'lineitem_iceberg_gz'):
        if not os.path.lexists(os.path.join(ROOT, d)): os.symlink('data/persistent/iceberg/' + d, os.path.join(ROOT, d))
    tests = [f for f in sorted(glob.glob(ROOT + '/test/sql/**/*.test*', recursive=True)) if PART in f and SCAN.search(open(f).read())]
    n = Counter(); seen = set()
    with ThreadPoolExecutor(4) as x:
        for r in (r for rs in x.map(test, tests) for r in rs):
            n[r[0]] += 1; key = r[0], r[1], re.sub(r'duckdb-iceberg-\w+', '', r[2])
            if (r[0][:2].isupper() or '-v' in sys.argv) and key not in seen: seen.add(key); print(f'{r[0]}  {r[1]}\n    {" ".join(r[2].split())[:500]}\n    {str(r[3])[:500]}', flush=True)
    print(', '.join(f'{v} {k}' for k, v in sorted(n.items())))
    sys.exit(any(k[:2].isupper() for k in n))


main()
