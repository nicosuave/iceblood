# empty_runs.py BIN SEED N: random queries filtering and ordering text columns with runs of empty strings
# (around lengths 4, 8, 16 and 64, including pages ending inside a run), NULLs, optional columns,
# mixed encodings (plain, dictionary-only, dictionary fallback in the middle of a chunk, Zstd, Snappy,
# uncompressed), page-index pruning, and Iceberg tables with deletes, compared against DuckDB.
import csv, io, os, random, shutil, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice; T = tempfile.mkdtemp(prefix='iceblood-empty-runs-'); db = duckdb.connect()

try:
    tables = []
    # Multi-file Parquet tables with different codecs, dictionary limits (forcing plain and mid-chunk fallback),
    # small page/row-group sizes (for page-index pruning and pages ending mid-run), NULLs, and varying empty rates.
    for k in range(5):
        os.mkdir(f'{T}/t{k}')
        for f in range(C([2, 3, 4])):
            n = C([3000, 12000, 25000])
            rg = C([1024, 4096, 8192])
            codec = C(['UNCOMPRESSED', 'SNAPPY', 'ZSTD'])
            # 0 = pure plain, 1 = mid-chunk dictionary fallback, 2 = dictionary-only
            enc_mode = (k + f) % 3
            dict_opt = ', DICTIONARY_SIZE_LIMIT 1' if enc_mode == 0 else (', DICTIONARY_SIZE_LIMIT 20000' if enc_mode == 1 else '')
            # Build runs of empty strings of lengths 1..3, 4, 5, 7, 8, 9, 15, 16, 17, 32, 64, and trailing runs.
            if k == 0:
                # 0% empty strings (URL-like)
                s_expr = f"'http://' || chr((97 + ((i * 7 + {f}) % 26))::INT) || '/p/' || ((i * 13 + {f}) % 5000)::VARCHAR"
            elif k == 1:
                # Heavy empty runs with NULLs, ending inside a run of empty strings
                s_expr = (
                    f"CASE WHEN i >= {n - 23} THEN '' "
                    f"WHEN i % 41 = 0 THEN NULL "
                    f"WHEN (i % 97) < 80 THEN '' "
                    f"WHEN (i % 97) IN (81, 82, 83, 84, 85, 86, 87, 88) THEN '' "
                    f"WHEN i % 7 = 0 THEN chr((97 + ((i + {f}) % 5))::INT) "
                    f"ELSE chr((33 + ((i * 11 + {f}) % 90))::INT) || '_' || ((i * 17) % 10000)::VARCHAR END"
                )
            elif k == 2:
                # Mixed run lengths around 4, 8, 16, 1-byte strings, UTF-8, and NULLs
                s_expr = (
                    f"CASE WHEN (i % 100) < 4 THEN '' "
                    f"WHEN (i % 100) BETWEEN 5 AND 12 THEN '' "
                    f"WHEN (i % 100) BETWEEN 14 AND 29 THEN '' "
                    f"WHEN (i % 100) BETWEEN 31 AND 47 THEN '' "
                    f"WHEN (i % 100) BETWEEN 50 AND 89 THEN '' "
                    f"WHEN i % 37 = 0 THEN NULL "
                    f"WHEN i % 13 = 0 THEN 'x' "
                    f"ELSE 'é' || lpad(((i * 29 + {f}) % 20000)::VARCHAR, 6, '0') END"
                )
            elif k == 3:
                # Dictionary fallback in the middle of a chunk where early dictionary entries are high ('m'..'z')
                # and late plain-page entries have low strings ('!'..'b') plus long empty runs
                s_expr = (
                    f"CASE WHEN i < {n // 3} THEN CASE WHEN i % 5 = 0 THEN '' ELSE 'm' || ((i * 3 + {f}) % 400)::VARCHAR END "
                    f"WHEN (i % 64) < 55 THEN '' "
                    f"WHEN i % 29 = 0 THEN NULL "
                    f"ELSE chr((33 + ((i * 5 + {f}) % 12))::INT) || '_late_' || (i % 9000)::VARCHAR END"
                )
            else:
                # All-empty pages mixed with sparse non-empty pages for page-index pruning
                s_expr = (
                    f"CASE WHEN (i // 512) % 3 = 0 THEN '' "
                    f"WHEN (i // 512) % 3 = 1 AND i % 17 <> 0 THEN '' "
                    f"WHEN i % 53 = 0 THEN NULL "
                    f"ELSE chr((97 + ((i // 512 + {f}) % 10))::INT) || '_' || (i % 4000)::VARCHAR END"
                )
            db.execute(
                f"COPY (SELECT ({f} * 50000 + i)::BIGINT id, (i // 256)::BIGINT blk, {s_expr} s "
                f"FROM range({n}) t(i)) "
                f"TO '{T}/t{k}/{f}.parquet' (FORMAT PARQUET, COMPRESSION {codec}, ROW_GROUP_SIZE {rg}{dict_opt})"
            )
        tables.append(f"'{T}/t{k}/*.parquet'")

    # Iceberg table with multiple files, empty runs, fallback chunks, NULLs, and deletes.
    lake = f'{T}/lake'
    os.mkdir(lake)
    ice_src = f'{T}/ice_src.parquet'
    db.execute(
        "CREATE TABLE ice_empty AS "
        "SELECT i::BIGINT id, (i // 500)::BIGINT blk, "
        "CASE WHEN i % 31 = 0 THEN NULL "
        "WHEN (i % 50) < 42 THEN '' "
        "WHEN i < 15000 THEN 'z_' || (i % 800)::VARCHAR "
        "ELSE chr((33 + (i % 15))::INT) || '_' || (i % 12000)::VARCHAR END s "
        "FROM range(35000) t(i)"
    )
    db.execute(f"COPY (SELECT * FROM ice_empty) TO '{ice_src}' (ROW_GROUP_SIZE 4096, DICTIONARY_SIZE_LIMIT 15000)")
    db.execute("DELETE FROM ice_empty WHERE id % 7 = 0")
    db.execute("DELETE FROM ice_empty WHERE id BETWEEN 12000 AND 18000")
    script = (
        f"CREATE TABLE ice_empty AS SELECT * FROM read_parquet('{ice_src}') WHERE id < 12000; "
        f"INSERT INTO ice_empty SELECT * FROM read_parquet('{ice_src}') WHERE id >= 12000 AND id < 24000; "
        f"INSERT INTO ice_empty SELECT * FROM read_parquet('{ice_src}') WHERE id >= 24000; "
        "DELETE FROM ice_empty WHERE id % 7 = 0; "
        "DELETE FROM ice_empty WHERE id BETWEEN 12000 AND 18000;"
    )
    subprocess.run([BIN, '--no-init', '--folder', lake, script], capture_output=True, text=True, check=True, timeout=120)
    all_tables = tables + ['ice_empty']

    preds = [
        "s <> ''",
        "s > ''",
        "s >= '!' AND s < 'm'",
        "s >= 'a' AND s < 'd'",
        "s >= 'http://a' AND s < 'http://f'",
        "s < 'c'",
        "s <> '' AND blk >= 2 AND blk <= 20",
        "s <> '' AND id % 3 <> 0",
        "(s >= '!' AND s < 'c') OR (s >= 'm1' AND s < 'm2')",
        "s IS DISTINCT FROM ''",
    ]

    bad = 0
    for _ in range(N):
        t = C(all_tables)
        p = C(preds)
        way = f"{C(['', ' DESC'])} NULLS {C(['FIRST', 'LAST'])}"
        lim = C([1, 5, 10, 50, 200])
        kind = R.randrange(5)
        if kind == 0:
            q = f"SELECT s FROM {t} WHERE {p} ORDER BY s{way} LIMIT {lim}"
        elif kind == 1:
            q = f"SELECT s, id FROM {t} WHERE {p} ORDER BY s{way}, id LIMIT {lim}"
        elif kind == 2:
            q = f"SELECT count(*), min(s), max(s) FROM {t} WHERE {p}"
        elif kind == 3:
            q = f"SELECT s, count(*) c FROM {t} WHERE {p} GROUP BY s ORDER BY c DESC, s{way} LIMIT {lim}"
        else:
            q = f"SELECT DISTINCT s FROM {t} WHERE {p} ORDER BY s{way} LIMIT {lim}"
        workers = C(['1', '2', '4'])
        want = [['NULL' if v is None else str(v) for v in r] for r in db.execute(q).fetchall()]
        res = subprocess.run([BIN, '--no-init', '--folder', lake, '--workers', workers, q], capture_output=True, text=True, timeout=120)
        got = list(csv.reader(io.StringIO(res.stdout)))[1:]
        got = [r or [''] for r in got if not (r and r[0].startswith('time_us='))]
        if res.returncode or got != want:
            bad += 1
            print('BAD', workers, q, res.stderr[:300], got[:3], want[:3], len(got), len(want), flush=True)
    print(f'{seed}: {N} queries, {bad} bad')
    sys.exit(bad > 0)
finally:
    shutil.rmtree(T, ignore_errors=True)
