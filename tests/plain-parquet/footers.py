"""footers.py ICEBLOOD [SEED [ROUNDS]]: first queries of many local Parquet files whose footers are short, long or damaged.

Footers are read into a buffer of 64 KiB, longer ones with a second read, and those over 1 MiB through a mapping. Each query runs in a new
process, so that no footer is kept yet, over 5 or 90 files. Answers are compared with DuckDB's. A damaged file must fail the query with an
error that names it, or, where the query doesn't need that file, give DuckDB's answer for the others. One with only its first four bytes
damaged has a sound footer and sound rows, so those may be in the answer."""
import os, random, shutil, struct, subprocess, sys, tempfile

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

binary, seed = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 1
rng = random.Random(seed)
root = tempfile.mkdtemp(prefix='iceblood-footers-')
db = duckdb.connect()
bad = asked = 0
# By the bytes of text beside the schema: footers within the first read, about as long as it, in a second read, and mapped.
NOTES = [0, 0, 0, 0, 1000, 48_000, 64_000, 90_000, 700_000, 1_100_000]


def write(path, i, note):
    n = rng.choice([1, 50, 3000])
    t = pa.table({'k': pa.array([i] * n, pa.int32()), 'v': pa.array(range(n), pa.int64()), 's': [f'text {j % 7}' for j in range(n)]})
    pq.write_table(t.replace_schema_metadata({'note': 'x' * note}) if note else t, path, row_group_size=rng.choice([20, 5000]))


def damage(path):
    b = open(path, 'rb').read()
    n = struct.unpack('<I', b[-8:-4])[0]
    how = rng.choice(['empty', 'short', 'cut', 'head', 'tail', 'length', 'zeros'])
    b = {'empty': b'', 'short': b'PAR1PAR1'[:rng.randrange(1, 9)], 'cut': b[:len(b) // 2], 'head': b'PARX' + b[4:], 'tail': b[:-4] + b'PARX',
         'length': b[:-8] + struct.pack('<I', rng.choice([len(b), 1 << 31, 0xffffffff])) + b[-4:], 'zeros': b[:-8 - n] + bytes(n) + b[-8:]}[how]
    open(path, 'wb').write(b)
    return how


def ask(sql, workers):
    p = subprocess.run([binary, '--no-init', '--workers', str(workers), sql], capture_output=True, text=True, timeout=60)
    return p.returncode, sorted(p.stdout.split('\n')[1:]), p.stderr


try:
    for r in range(int(sys.argv[3]) if len(sys.argv) > 3 else 6):
        d = f'{root}/{r}'
        os.mkdir(d)
        files = rng.choice([5, 90, 90])
        for i in range(files): write(f'{d}/{i:03}.parquet', i, rng.choice(NOTES))
        for broken in (None, f'{rng.randrange(1, files):03}.parquet'):
            if broken: shutil.copyfile(f'{d}/{broken}', root + '/sound')
            how = damage(f'{d}/{broken}') if broken else ''
            for what in ('count(*)', 'min(k), max(k)', 'max(v), min(s)', 's, count(*), sum(v)'):
                for where in ('', f' WHERE k = {rng.randrange(files)}', ' WHERE v < 3', " WHERE s = 'text 3' AND v > 10"):
                    asked += 1
                    end = f'{where}{" GROUP BY s" if what[0] == "s" else ""}'
                    code, got, err = ask(f"SELECT {what} FROM read_parquet('{d}/*.parquet'){end}", rng.choice([1, 2, 6]))
                    if broken and code and broken in err and code == 1: continue
                    left = [f'{d}/{x}' for x in sorted(os.listdir(d)) if x != broken] + ([root + '/sound'] if how == 'head' else [])
                    want = db.execute(f"SELECT {what} FROM read_parquet({left}){end}").fetchall()
                    want = sorted([','.join('' if x is None else str(x) for x in w) for w in want] + [''])
                    if code or got != want: bad += 1; print(f'WRONG {what}{end}, {files} files, {how or "whole"} {broken}: {code} {err[:200]} {got[:3]} not {want[:3]}')
finally:
    shutil.rmtree(root)
print(f'{asked} queries, {bad} wrong')
sys.exit(bad > 0)
