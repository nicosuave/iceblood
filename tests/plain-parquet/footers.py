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


def ask_session(stmts, workers):
    """Run several statements in one process so kept footers are reused between them."""
    script = ';\n'.join(stmts) + ';\n'
    p = subprocess.run([binary, '--no-init', '--workers', str(workers)], input=script, capture_output=True, text=True, timeout=60)
    return p.returncode, p.stdout, p.stderr


def duck_rows(sql):
    want = db.execute(sql).fetchall()
    return sorted([','.join('NULL' if x is None else str(x) for x in w) for w in want] + [''])


def check_query(label, sql, workers, duck_sql=None):
    global asked, bad
    asked += 1
    code, got, err = ask(sql, workers)
    want = duck_rows(duck_sql or sql)
    if code or got != want:
        bad += 1
        print(f'WRONG {label}: code={code} err={err[:200]} got={got[:3]} want={want[:3]}')


def write_shaped(path, i, rgs, cols=None):
    per = 12
    n = per * rgs
    base = {
        'k': pa.array([i * 100 + j for j in range(n)], pa.int32()),
        'v': pa.array([i * 1000 + j * 3 for j in range(n)], pa.int64()),
        'w': pa.array([(i + j) % 17 for j in range(n)], pa.int32()),
        's': pa.array([f'tok_{(i + j) % 9}' for j in range(n)], pa.string()),
    }
    if cols is not None:
        base = cols(i, n)
    pq.write_table(pa.table(base), path, row_group_size=per, use_dictionary=True)


def check_sets():
    global asked, bad
    # 1. Equal-schema sets of 2 and 100 files, with 1 and 3 row groups, single and multi-statement sessions.
    for nfiles, rgs in ((2, 1), (2, 3), (100, 1), (100, 3)):
        d = f'{root}/eq_{nfiles}_{rgs}'
        os.mkdir(d)
        for i in range(nfiles):
            write_shaped(f'{d}/{i:03}.parquet', i, rgs)
        glob = f"{d}/*.parquet"
        w = rng.choice([1, 4])
        for sql in (
            f"SELECT count(*) FROM read_parquet('{glob}')",
            f"SELECT min(k), max(k), min(v), max(v) FROM read_parquet('{glob}')",
            f"SELECT k, v, w, s FROM read_parquet('{glob}') WHERE w = 5 ORDER BY k LIMIT 15",
            f"SELECT * FROM read_parquet('{glob}') WHERE k < 15 ORDER BY k",
            f"SELECT COLUMNS('k|v') FROM read_parquet('{glob}') WHERE k < 10 ORDER BY k",
            f"SELECT filename, file_row_number, k FROM read_parquet('{glob}', filename=true, file_row_number=true) WHERE k IN (0, 105) ORDER BY filename, file_row_number",
            f"SELECT count(*), sum(num_values) FROM parquet_metadata('{glob}')",
            f"SELECT count(*) FROM parquet_schema('{glob}')",
            f"SELECT column_name, column_type FROM (DESCRIBE SELECT * FROM read_parquet('{glob}'))",
        ):
            check_query(f'eq {nfiles}x{rgs} {sql[:40]}', sql, w)

        # Kept-footer re-decode: three queries in one session naming disjoint columns (none -> v -> s, w).
        stmts = [
            f"SELECT count(*) AS c FROM read_parquet('{glob}')",
            f"SELECT min(v) AS lo, max(v) AS hi FROM read_parquet('{glob}')",
            f"SELECT count(*) AS c, min(s) AS lo, max(s) AS hi FROM read_parquet('{glob}') WHERE w = 7",
        ]
        asked += 1
        code, out, err = ask_session(stmts, w)
        want_lines = []
        for s in stmts:
            res = db.execute(s).fetchall()
            cols = [desc[0] for desc in db.description]
            want_lines.append(','.join(cols))
            for row in res:
                want_lines.append(','.join('' if x is None else str(x) for x in row))
        got_lines = [ln for ln in out.splitlines() if ln != '']
        if code or got_lines != want_lines:
            bad += 1
            print(f'WRONG session {nfiles}x{rgs}: code={code} err={err[:200]} got={got_lines} want={want_lines}')

    # 2. Differing schemas across files: order, extra/missing columns, wider types, case, nested, all-null, dictionary.
    for rgs in (1, 3):
        d = f'{root}/diff_{rgs}'
        os.mkdir(d)
        per = 10
        n = per * rgs
        # File 0: base order, int32 k, dict string s, nested struct, all-null opt
        pq.write_table(pa.table({
            'k': pa.array(range(n), pa.int32()),
            'v': pa.array([j * 2 for j in range(n)], pa.int64()),
            's': pa.array([f'a{j % 3}' for j in range(n)], pa.string()),
            'st': pa.array([{'x': j, 'y': f's{j}'} for j in range(n)], pa.struct([('x', pa.int32()), ('y', pa.string())])),
            'opt': pa.array([None] * n, pa.null()),
        }), f'{d}/00.parquet', row_group_size=per, use_dictionary=True)
        # File 1: reversed column order, int64 k, extra column `extra`, populated `opt`
        pq.write_table(pa.table({
            's': pa.array([f'b{j % 3}' for j in range(n)], pa.string()),
            'extra': pa.array([100 + j for j in range(n)], pa.int32()),
            'k': pa.array([100 + j for j in range(n)], pa.int64()),
            'v': pa.array([200 + j * 2 for j in range(n)], pa.int64()),
            'st': pa.array([{'x': 100 + j, 'y': f't{j}'} for j in range(n)], pa.struct([('x', pa.int32()), ('y', pa.string())])),
            'opt': pa.array([j * 10 for j in range(n)], pa.int64()),
        }), f'{d}/01.parquet', row_group_size=per, use_dictionary=True)
        # File 2: fewer columns (no `v`, no `opt`), mixed case `K` / `S` (tested via union_by_name)
        pq.write_table(pa.table({
            'k': pa.array([200 + j for j in range(n)], pa.int32()),
            's': pa.array([f'c{j % 3}' for j in range(n)], pa.string()),
            'st': pa.array([{'x': 200 + j, 'y': f'u{j}'} for j in range(n)], pa.struct([('x', pa.int32()), ('y', pa.string())])),
        }), f'{d}/02.parquet', row_group_size=per, use_dictionary=True)
        glob = f"{d}/*.parquet"
        for sql in (
            f"SELECT count(*) FROM read_parquet('{glob}', union_by_name=true)",
            f"SELECT min(k), max(k), sum(extra), sum(opt) FROM read_parquet('{glob}', union_by_name=true)",
            f"SELECT k, v, s, st.x, extra, opt FROM read_parquet('{glob}', union_by_name=true) ORDER BY k",
            f"SELECT count(*), min(s), max(s) FROM read_parquet('{glob}', union_by_name=true) WHERE opt IS NOT NULL",
        ):
            check_query(f'diff_{rgs} {sql[:40]}', sql, 2)

        # Equal names in different case across two files (same schema shape, different casing)
        dc = f'{root}/case_{rgs}'
        os.mkdir(dc)
        pq.write_table(pa.table({'k': pa.array(range(n), pa.int32()), 'val': pa.array(range(n), pa.int64())}), f'{dc}/00.parquet', row_group_size=per)
        pq.write_table(pa.table({'K': pa.array([50 + j for j in range(n)], pa.int32()), 'VAL': pa.array([50 + j for j in range(n)], pa.int64())}), f'{dc}/01.parquet', row_group_size=per)
        check_query(f'case_{rgs}', f"SELECT count(*), min(k), max(k), sum(val) FROM read_parquet('{dc}/*.parquet')", 2,
                    f"SELECT count(*), min(k), max(k), sum(val) FROM (SELECT k, val FROM read_parquet('{dc}/00.parquet') UNION ALL SELECT K AS k, VAL AS val FROM read_parquet('{dc}/01.parquet'))")

        # Hive partitioning across 6 files (2 partitions x 3 files)
        dh = f'{root}/hive_{rgs}'
        for pval in (1, 2):
            os.makedirs(f'{dh}/part={pval}')
            for i in range(3):
                write_shaped(f'{dh}/part={pval}/{i:02}.parquet', pval * 10 + i, rgs)
        for sql in (
            f"SELECT part, count(*), min(k), max(v) FROM read_parquet('{dh}/*/*.parquet', hive_partitioning=true) GROUP BY part ORDER BY part",
            f"SELECT count(*), sum(v) FROM read_parquet('{dh}/*/*.parquet', hive_partitioning=true) WHERE part = 2 AND w = 3",
        ):
            check_query(f'hive_{rgs} {sql[:40]}', sql, 4)

    # 3. Mix of short and very long (> 2 MiB LARGE_FOOTER) footers with more workers than files,
    #    plus edge cases: wrong start, damaged end, < 12 bytes, and missing file.
    dl = f'{root}/large_mix'
    os.mkdir(dl)
    write(f'{dl}/00_short.parquet', 0, 0)
    write(f'{dl}/01_large.parquet', 1, 2_300_000)
    write(f'{dl}/02_short.parquet', 2, 1000)
    write(f'{dl}/03_large.parquet', 3, 2_200_000)
    write(f'{dl}/04_short.parquet', 4, 90_000)
    glob_l = f"{dl}/*.parquet"
    for sql in (
        f"SELECT count(*), min(k), max(k), sum(v) FROM read_parquet('{glob_l}')",
        f"SELECT k, count(*), min(s) FROM read_parquet('{glob_l}') WHERE k IN (1, 3) GROUP BY k ORDER BY k",
        f"SELECT count(*) FROM parquet_metadata('{glob_l}')",
    ):
        check_query(f'large_mix w=16 {sql[:35]}', sql, 16)
    # Single > 2 MiB footer file with more workers than files.
    check_query('single_large w=8', f"SELECT count(*), sum(v), min(s) FROM read_parquet('{dl}/01_large.parquet')", 8)

    # Wrong start (PARX at offset 0) on both short and > 2 MiB footer files with workers > files.
    dhead = f'{root}/wrong_start'
    os.mkdir(dhead)
    for name in ('00_short.parquet', '01_large.parquet'):
        raw = open(f'{dl}/{name}', 'rb').read()
        open(f'{dhead}/{name}', 'wb').write(b'PARX' + raw[4:])
    check_query(
        'wrong_start w=12',
        f"SELECT count(*), min(k), max(k), sum(v) FROM read_parquet('{dhead}/*.parquet')",
        12,
        f"SELECT count(*), min(k), max(k), sum(v) FROM read_parquet(['{dl}/00_short.parquet', '{dl}/01_large.parquet'])",
    )

    # Damaged end, < 12 bytes, and damaged > 2 MiB footer body with workers > files must fail naming the file.
    for tag, src, mut in (
        ('bad_tail', f'{dl}/00_short.parquet', lambda b: b[:-4] + b'PARX'),
        ('short_7b', f'{dl}/00_short.parquet', lambda b: b'PAR1PAR'[:7]),
        ('bad_large_body', f'{dl}/01_large.parquet', lambda b: b[:-8 - struct.unpack('<I', b[-8:-4])[0]] + bytes(64) + b[-8 - struct.unpack('<I', b[-8:-4])[0] + 64:]),
    ):
        dbad = f'{root}/edge_{tag}'
        os.mkdir(dbad)
        shutil.copyfile(f'{dl}/02_short.parquet', f'{dbad}/00_ok.parquet')
        shutil.copyfile(f'{dl}/03_large.parquet', f'{dbad}/01_large_ok.parquet')
        open(f'{dbad}/02_{tag}.parquet', 'wb').write(mut(open(src, 'rb').read()))
        asked += 1
        code, got, err = ask(f"SELECT count(*) FROM read_parquet('{dbad}/*.parquet')", 12)
        if code != 1 or f'02_{tag}.parquet' not in err:
            bad += 1
            print(f'WRONG edge {tag}: code={code} err={err[:200]} got={got[:3]}')


try:
    check_sets()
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
