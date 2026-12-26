#!/usr/bin/env python3
"""Compares iceblood with DuckDB on read_json with given types, nested ones too, over values of any kind.

    json_given_types.py BINARY SEED N

Each of N files has two columns of random types and values that often don't fit: other numbers, texts, lists, objects, keys in
another case. It is read with and without ignore_errors, cast to VARCHAR and written to a file of JSON. A query that both refuse
counts as equal.
"""
import json, os, random, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
import duckdb

B, SEED, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
PLAIN = ['TINYINT', 'INTEGER', 'BIGINT', 'UBIGINT', 'HUGEINT', 'DOUBLE', 'FLOAT', 'VARCHAR', 'BOOLEAN', 'DATE', 'TIMESTAMP', 'TIME', 'DECIMAL(4,1)', 'UUID', 'JSON']
VALUES = [None, True, False, 1, 0, -1, 127, 128, 300, -129, 2**31, 2**53 + 1, 2**63, 2**64, -2**63, 1.5, 2.5, 0.1, 99.95, 1e30, 1e300, '', 'a', '12', '1.5', 'true',
          '2024-01-02', '2024-01-02 03:04:05', '03:04:05', '2024-13-01', '6ba7b810-9dad-11d1-80b4-00c04fd430c8', 'NULL', 'null', '1e2']


def type_name(r, depth=0):
    k = r.random()
    if depth < 2 and k < .2: return type_name(r, depth + 1) + '[]'
    if depth < 2 and k < .35: return f'STRUCT(x {type_name(r, depth + 1)}, y {type_name(r, depth + 1)})'
    if depth < 2 and k < .42: return f'MAP(VARCHAR, {type_name(r, depth + 1)})'
    return r.choice(PLAIN)


def anything(r, depth=0):
    k = r.random()
    if depth < 3 and k < .13: return [anything(r, depth + 1) for _ in range(r.randrange(4))]
    if depth < 3 and k < .3: return {key: anything(r, depth + 1) for key in r.sample(['x', 'y', 'z', 'X'], r.randrange(4))}
    return r.choice(VALUES)


def value(r, t):
    """A value that mostly has the form of type `t`."""
    if t.endswith('[]'): return [value(r, t[:-2]) for _ in range(r.randrange(3))]
    if r.random() < .25: return anything(r)
    if t.startswith('STRUCT'): return {key: anything(r, 2) for key in 'xy'}
    if t.startswith('MAP'): return {key: anything(r, 2) for key in 'kl'[:r.randrange(3)]}
    if t == 'TINYINT': return r.randrange(-130, 130)
    if t == 'INTEGER': return r.randrange(-3 * 10**9, 3 * 10**9)
    if t == 'DATE': return f'2024-0{r.randrange(1, 10)}-1{r.randrange(10)}'
    if t == 'BOOLEAN': return r.random() < .5
    if t == 'VARCHAR': return r.choice(['p', 'q "z"', 'ü', 5, 1.0])
    return anything(r)


def case(i, folder):
    r = random.Random(SEED * 100_003 + i)
    a, b = type_name(r), type_name(r)
    path = os.path.join(folder, f'{i}.json')
    rows = [json.dumps({'a': value(r, a), 'b': value(r, b)}) for _ in range(r.choice([1, 3, 6]))]
    with open(path, 'w') as f: f.write('\n'.join(rows) + '\n')
    sql = f"SELECT a::VARCHAR AS a, b::VARCHAR AS b FROM read_json('{path}', columns = {{'a': '{a}', 'b': '{b}'}}, ignore_errors = {r.random() < .75})"
    try: want = [list(row) for row in duckdb.connect().execute(sql).fetchall()]
    except duckdb.Error as e: want = 'refused: ' + str(e)[:150]
    done = subprocess.run([B, '--no-init', f"COPY ({sql}) TO '{path}.out' (FORMAT json, ARRAY true)"], capture_output=True, text=True, timeout=60)
    if done.returncode: got = 'refused: ' + (done.stderr or done.stdout)[:150]
    else:
        with open(path + '.out') as f: got = [[row['a'], row['b']] for row in json.load(f)]
    if want == got or isinstance(want, str) and isinstance(got, str): return isinstance(want, str), None
    if isinstance(want, str) or isinstance(got, str): return False, f'{sql}\n  {rows[0][:300]}\n  duckdb:   {want}\n  iceblood: {got}'
    k = next((k for k in range(min(len(want), len(got))) if want[k] != got[k]), 0)
    return False, f'{sql}\n  {rows[k][:300]}\n  duckdb:   {want[k:k + 1]}\n  iceblood: {got[k:k + 1]}'


with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(4) as pool:
    told = list(pool.map(lambda i: case(i, folder), range(N)))
wrong = [w for _, w in told if w]
for w in wrong[:10]: print(w)
print(f'{N} files, {sum(r for r, _ in told)} refused by both, {len(wrong)} different')
sys.exit(1 if wrong else 0)
