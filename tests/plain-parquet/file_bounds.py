"""file_bounds.py ICEBLOOD [SEED [QUERIES]]: local file pruning and top-N ordering from bounds beside kept footers.

Writes >64 small Parquet files (past EAGER_FILES) with overlapping and disjoint bounds across all types
(integers, unsigned including >= 2^31, floats/doubles with NaN/-0.0/infs, narrow and wide decimals,
dates, timestamps, booleans, short and truncated long strings, NULLs, and files without statistics).
Runs random filters, top-N queries, aggregates, and virtual columns (filename, file_row_number) in both
a single persistent session and an HTTP server, replacing, overwriting in place (same size and inode),
appending, adding, and deleting files between statements, and compares every answer with DuckDB."""
import datetime
import decimal
import math
import os
import random
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

binary = os.path.abspath(sys.argv[1])
seed = int(sys.argv[2]) if len(sys.argv) > 2 else 1
TOTAL = int(sys.argv[3]) if len(sys.argv) > 3 else 2000

os.environ['ICEBLOOD_BINARY'] = binary
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '../../python/src'))
import iceblood

rng = random.Random(seed)
root = tempfile.mkdtemp(prefix='iceblood-file-bounds-')
data_dir = os.path.join(root, 't')
os.makedirs(data_dir)
db = duckdb.connect()
db.execute("SET threads = 2; SET timezone = 'UTC'")

D = decimal.Decimal
DAY0 = datetime.date(2020, 1, 1)
TS0 = datetime.datetime(2020, 1, 1, 0, 0, 0)
LONG_PREFIX = 'p' * 72

SCHEMA = pa.schema([
    ('i32', pa.int32()),
    ('i64', pa.int64()),
    ('u32', pa.uint32()),
    ('u64', pa.uint64()),
    ('f32', pa.float32()),
    ('f64', pa.float64()),
    ('d9', pa.decimal128(9, 2)),
    ('d18', pa.decimal128(18, 3)),
    ('d30', pa.decimal128(30, 4)),
    ('dt', pa.date32()),
    ('ts', pa.timestamp('us')),
    ('b', pa.bool_()),
    ('s', pa.string()),
    ('n', pa.int64()),
])

file_seq = 0


def make_table(idx, rows, mode):
    """Builds a small Arrow table with disjoint or overlapping bounds, special floats, long strings, and NULLs."""
    # Disjoint band for even files, overlapping band for odd files.
    base = (idx % 36) * 100 if mode == 'disjoint' else (idx % 12) * 50
    i32s, i64s, u32s, u64s = [], [], [], []
    f32s, f64s = [], []
    d9s, d18s, d30s = [], [], []
    dts, tss, bs, ss, ns = [], [], [], [], []
    all_null_n = (idx % 7 == 0)
    no_null_n = (idx % 7 == 1)
    has_nan = (idx % 9 == 0)
    has_neg0 = (idx % 9 == 1)
    has_high_u32 = (idx % 8 == 0)
    for r in range(rows):
        v = base + (r % 25)
        i32s.append(None if r % 19 == 0 else v - 500)
        i64s.append(v * 10_000 + r)
        u32s.append((2_500_000_000 + v) if has_high_u32 and r % 3 == 0 else (v + 10))
        u64s.append(((1 << 63) + v) if has_high_u32 and r % 4 == 0 else (v + 100))
        if has_nan and r == 0:
            fv = float('nan')
        elif has_neg0 and r == 0:
            fv = -0.0
        elif idx % 13 == 0 and r == 1:
            fv = float('-inf') if idx % 2 == 0 else float('inf')
        elif r % 17 == 0:
            fv = None
        else:
            fv = float(v - 200) / 4.0
        f32s.append(fv)
        f64s.append(fv)
        d9s.append(None if r % 23 == 0 else D(v * 100 + r).scaleb(-2))
        d18s.append(D(v * 1000 + r).scaleb(-3))
        d30s.append(D(v * 10_000 + r + ((10 ** 22) if idx % 11 == 0 and r == 0 else 0)).scaleb(-4))
        dts.append(DAY0 + datetime.timedelta(days=v))
        tss.append(TS0 + datetime.timedelta(seconds=v * 60 + r))
        bs.append(True if idx % 5 == 0 else (False if idx % 5 == 1 else (r % 2 == 0)))
        if idx % 6 == 0:
            ss.append(f'{LONG_PREFIX}{v:05d}_{r}')
        elif idx % 6 == 1 and r == 0:
            ss.append('')
        elif r % 13 == 0:
            ss.append(None)
        else:
            ss.append(f'k{v:05d}')
        if all_null_n:
            ns.append(None)
        elif no_null_n:
            ns.append(v)
        else:
            ns.append(None if r % 2 == 0 else v)
    return pa.table({
        'i32': pa.array(i32s, pa.int32()),
        'i64': pa.array(i64s, pa.int64()),
        'u32': pa.array(u32s, pa.uint32()),
        'u64': pa.array(u64s, pa.uint64()),
        'f32': pa.array(f32s, pa.float32()),
        'f64': pa.array(f64s, pa.float64()),
        'd9': pa.array(d9s, pa.decimal128(9, 2)),
        'd18': pa.array(d18s, pa.decimal128(18, 3)),
        'd30': pa.array(d30s, pa.decimal128(30, 4)),
        'dt': pa.array(dts, pa.date32()),
        'ts': pa.array(tss, pa.timestamp('us')),
        'b': pa.array(bs, pa.bool_()),
        's': pa.array(ss, pa.string()),
        'n': pa.array(ns, pa.int64()),
    }, schema=SCHEMA)


def write_file(name, in_place=False, settle=False, same_size_fixed=False):
    global file_seq
    file_seq += 1
    path = os.path.join(data_dir, name)
    tmp = os.path.join(root, 'part.parquet')
    if same_size_fixed:
        # Uncompressed, no dictionary, no statistics so rewrites produce identical byte lengths.
        tbl = make_table(file_seq, 40, 'disjoint')
        pq.write_table(tbl, tmp, compression='none', use_dictionary=False, write_statistics=False, row_group_size=40)
    else:
        rows = rng.choice([20, 40, 60])
        rg = rng.choice([15, 25, rows])
        mode = 'disjoint' if file_seq % 2 == 0 else 'overlap'
        tbl = make_table(file_seq, rows, mode)
        stats = (file_seq % 10 != 0)
        codec = rng.choice(['zstd', 'snappy', 'none'])
        pq.write_table(tbl, tmp, compression=codec, row_group_size=rg, write_statistics=stats,
                       use_dictionary=rng.choice([True, False]))
    if in_place and os.path.exists(path):
        with open(tmp, 'rb') as src, open(path, 'r+b') as dst:
            raw = src.read()
            dst.seek(0)
            dst.write(raw)
            dst.truncate(len(raw))
        os.remove(tmp)
    else:
        os.replace(tmp, path)
    if settle:
        old = time.time() - 5.0
        os.utime(path, (old, old))


def norm_val(v):
    if v is None:
        return None
    if isinstance(v, float):
        if math.isnan(v):
            return 'NaN'
        if v == 0.0:
            return '0.0'
        return f'{v:.6g}'
    if isinstance(v, decimal.Decimal):
        return str(v)
    return str(v)


def norm_rows(rows):
    return [tuple(norm_val(v) for v in row) for row in rows]


def rand_pred():
    kind = rng.choice([
        'i32_eq', 'i32_rng', 'i32_ne', 'i64_rng', 'i64_in',
        'u32_hi', 'u32_lo', 'u64_hi',
        'f32_zero', 'f32_gt', 'f64_gt', 'f64_ne', 'f64_nan',
        'd9_eq', 'd18_rng', 'd30_gt',
        'dt_rng', 'ts_rng', 'b_eq',
        's_eq', 's_long', 's_like', 's_ne',
        'n_null', 'n_notnull', 'n_eq', 'or_pred',
    ])
    v = rng.randrange(0, 3600, 10)
    if kind == 'i32_eq':
        return f'i32 = {v - 500}'
    if kind == 'i32_rng':
        return f'i32 BETWEEN {v - 500} AND {v - 420}'
    if kind == 'i32_ne':
        return f'i32 <> {v - 500}'
    if kind == 'i64_rng':
        return f'i64 >= {v * 10_000} AND i64 <= {(v + 80) * 10_000}'
    if kind == 'i64_in':
        return f'i64 IN ({v * 10_000}, {(v + 100) * 10_000}, {(v + 300) * 10_000})'
    if kind == 'u32_hi':
        return f'u32 > {rng.choice([2_000_000_000, 2_500_000_500])}'
    if kind == 'u32_lo':
        return f'u32 < {v + 20}'
    if kind == 'u64_hi':
        return 'u64 > 9000000000000000000'
    if kind == 'f32_zero':
        return 'f32 = 0.0'
    if kind == 'f32_gt':
        return f'f32 > {(v - 200) / 4.0:.2f}'
    if kind == 'f64_gt':
        return f'f64 > {(v - 200) / 4.0:.2f}'
    if kind == 'f64_ne':
        return f'f64 <> {(v - 200) / 4.0:.2f}'
    if kind == 'f64_nan':
        return 'isnan(f64)'
    if kind == 'd9_eq':
        return f'd9 = {D(v * 100).scaleb(-2)}'
    if kind == 'd18_rng':
        return f'd18 BETWEEN {D(v * 1000).scaleb(-3)} AND {D((v + 60) * 1000).scaleb(-3)}'
    if kind == 'd30_gt':
        return 'd30 > 100000000000000000.0000'
    if kind == 'dt_rng':
        d1 = DAY0 + datetime.timedelta(days=v)
        d2 = DAY0 + datetime.timedelta(days=v + 80)
        return f"dt BETWEEN DATE '{d1}' AND DATE '{d2}'"
    if kind == 'ts_rng':
        t1 = TS0 + datetime.timedelta(seconds=v * 60)
        t2 = TS0 + datetime.timedelta(seconds=(v + 60) * 60)
        return f"ts >= TIMESTAMP '{t1}' AND ts <= TIMESTAMP '{t2}'"
    if kind == 'b_eq':
        return f"b = {rng.choice(['true', 'false'])}"
    if kind == 's_eq':
        return f"s = 'k{v:05d}'"
    if kind == 's_long':
        return f"s = '{LONG_PREFIX}{v:05d}_0'"
    if kind == 's_like':
        return rng.choice([f"s LIKE 'k{v // 100:03d}%'", f"s LIKE '{LONG_PREFIX}0%'"])
    if kind == 's_ne':
        return "s <> ''"
    if kind == 'n_null':
        return 'n IS NULL'
    if kind == 'n_notnull':
        return 'n IS NOT NULL'
    if kind == 'n_eq':
        return f'n = {v}'
    return f'(i32 = {v - 500} OR i32 = {v - 300} OR n IS NULL)'


def make_query():
    glob_path = f"{data_dir}/*.parquet"
    shape = rng.choice(['agg', 'agg', 'topn', 'topn', 'virt'])
    preds = [rand_pred() for _ in range(rng.choice([1, 1, 2]))]
    where = ' AND '.join(preds)
    if shape == 'agg':
        what = rng.choice([
            'count(*), min(i32), max(i32), sum(i64)::BIGINT',
            'count(*), count(n), min(dt), max(ts)',
            'count(*), min(d9), max(d18), count(f64)',
            'count(*), min(s), max(s)',
            'count(*), sum(i64)::BIGINT',
        ])
        return f"SELECT {what} FROM read_parquet('{glob_path}', can_have_nan=true) WHERE {where}"
    if shape == 'topn':
        col = rng.choice(['i32', 'i64', 'f64', 'dt', 'ts', 's', 'd9', 'n'])
        direction = rng.choice(['ASC', 'DESC'])
        nulls = rng.choice(['NULLS FIRST', 'NULLS LAST'])
        lim = rng.choice([1, 5, 10])
        return f"SELECT {col}, i64, s FROM read_parquet('{glob_path}', can_have_nan=true) WHERE {where} ORDER BY {col} {direction} {nulls}, i64 ASC, s ASC LIMIT {lim}"
    return (
        f"SELECT count(*), min(file_row_number), max(file_row_number), count(DISTINCT filename) "
        f"FROM read_parquet('{glob_path}', filename=true, file_row_number=true, can_have_nan=true) WHERE {where}"
    )


def mutate_files():
    names = sorted(os.listdir(data_dir))
    how = rng.choice(['replace_rename', 'overwrite_inplace', 'overwrite_same_size', 'add', 'delete'])
    if how == 'delete' and len(names) > 68:
        os.remove(os.path.join(data_dir, rng.choice(names)))
    elif how == 'add':
        write_file(f'extra_{file_seq}.parquet', in_place=False, settle=rng.random() < 0.5)
    elif how == 'overwrite_same_size':
        target = rng.choice(names)
        write_file(target, in_place=True, settle=False, same_size_fixed=True)
    elif how == 'overwrite_inplace':
        target = rng.choice(names)
        write_file(target, in_place=True, settle=False)
    else:
        target = rng.choice(names)
        write_file(target, in_place=False, settle=False)


# Populate 72 initial settled files (> EAGER_FILES = 64).
for i in range(72):
    write_file(f'f{i:03d}.parquet', in_place=False, settle=True)

asked = 0
bad = 0
session_n = TOTAL // 2
server_n = TOTAL - session_n

try:
    # Part 1: single persistent session via iceblood.connect (pipe).
    with iceblood.connect(root) as conn:
        while asked < session_n:
            sql = make_query()
            for _ in range(rng.choice([1, 2])):
                if asked >= session_n:
                    break
                asked += 1
                got = norm_rows(conn.sql(sql).fetchall())
                want = norm_rows(db.execute(sql).fetchall())
                if got != want:
                    bad += 1
                    print(f'FAIL [session #{asked}] {sql}\n  got:  {got[:3]}\n  want: {want[:3]}')
                    if bad >= 10:
                        raise RuntimeError('too many mismatches')
            if asked % 25 == 0:
                mutate_files()

    # Part 2: HTTP server (`iceblood serve`).
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        port = s.getsockname()[1]
    server = subprocess.Popen(
        [binary, 'serve', '--listen', f'127.0.0.1:{port}', '--queries', '1', '--workers', '4',
         '--allow-paths', '--no-init', '--cache-memory', '64', '--folder', root],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        for _ in range(200):
            try:
                socket.create_connection(('127.0.0.1', port)).close()
                break
            except OSError:
                time.sleep(0.05)
        while asked < TOTAL:
            sql = make_query()
            for _ in range(rng.choice([1, 2])):
                if asked >= TOTAL:
                    break
                asked += 1
                body = opener.open(urllib.request.Request(f'http://127.0.0.1:{port}/v1/query', sql.encode()), timeout=60).read()
                tbl = pa.ipc.open_stream(body).read_all()
                got = norm_rows(zip(*(c.to_pylist() for c in tbl.columns)))
                want = norm_rows(db.execute(sql).fetchall())
                if got != want:
                    bad += 1
                    print(f'FAIL [server #{asked}] {sql}\n  got:  {got[:3]}\n  want: {want[:3]}')
                    if bad >= 10:
                        raise RuntimeError('too many mismatches')
            if asked % 25 == 0:
                mutate_files()
    finally:
        server.terminate()
        server.wait()
finally:
    shutil.rmtree(root, ignore_errors=True)

print(f'{asked} queries (session={session_n}, server={asked - session_n}), {bad} wrong')
sys.exit(bad > 0)
