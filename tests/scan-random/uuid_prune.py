"""UUID predicates against VARCHAR literals: results against a VARCHAR cast of the column, and rows read, which must show page pruning.

usage: uuid_prune.py ICEBLOOD"""
import re, shutil, subprocess, sys, tempfile

BIN, D = sys.argv[1], tempfile.mkdtemp().replace('\\', '/')

def run(q):
    p = subprocess.run([BIN, '--folder', D, q], capture_output=True, text=True, encoding='utf-8')
    if p.returncode: sys.exit(f'{q}\n{p.stderr}')
    return p.stdout.strip().split('\n')[1:], p.stdout + p.stderr

run('create table t(u uuid, i bigint)')
run("insert into t select md5(i::varchar)::uuid as u, i from range(400000) r(i) order by u")
# Values above every md5 prefix below 'ffffffff', in a file of their own.
run("insert into t select ('ffffffff' || right((i + 1000000000000)::varchar, 8) || '0000000000000000')::uuid, i from range(100000) r(i)")
K, L = run('select u from t where i = 5 order by u')[0]
LOW = '00010000-0000-0000-0000-000000000000'
bad = 0
# Each predicate over `{u}`, and the most rows that may be read of 500,000: pages hold up to 16,384.
CASES = [(f"{{u}} = '{K}'", 16384), (f"'{K}' = {{u}}", 16384), (f"{{u}} = '{L}'", 16384), (f"{{u}} in ('{K}', '{L}')", 32768), (f"{{u}} < '{LOW}'", 16384), (f"'{LOW}' > {{u}}", 16384),
         (f"{{u}} <= '{L}'", 500000), (f"{{u}} > '{L}'", 100000), (f"{{u}} between '{L}' and '{L}'", 16384), (f"{{u}} between '{K}' and '{K}' or {{u}} < '{LOW}'", 32768),
         (f"{{u}} <> '{K}'", 500000), (f"{{u}} is distinct from '{L}'", 500000), (f"{{u}} >= 'ffffffff-0009-9999-0000-000000000000'", 16384)]
for p, most in CASES:
    q = 'select count(*), min(i), max(i) from t where '
    got, want = run(q + p.format(u='u'))[0], run(q + p.format(u='u::varchar'))[0]
    read = int(re.search(r'read ([\d,]+) rows', run('explain analyze ' + q + p.format(u='u'))[1])[1].replace(',', ''))
    if got != want or read > most: bad += 1; print('DIFFERENT', p, got, want, f'read {read} rows, at most {most} expected')
shutil.rmtree(D)
print(f'uuid_prune {len(CASES)} bad {bad}')
sys.exit(bad > 0)
