#!/usr/bin/env python3
"""large_dictionaries.py BIN SEED ROUNDS: random Parquet files with large dictionaries (>= 16 KiB
compressed) over BIGINT, DECIMAL and VARCHAR, tested across 1/2/4/8 workers, filters, aggregates,
GROUP BY, joins, LIMIT cancellation, small --memory, and damaged dictionary pages, against DuckDB.
"""
import os
import random
import shutil
import subprocess
import sys
import tempfile

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq


def make_file(path, rng, rows, distinct, codec, page_rows):
    # Mix random-looking keys so dictionary pages stay > 16 KiB even under ZSTD.
    null_mod = rng.choice([0, 17, 101])
    base_k = rng.choice([0, -500_000_000, 1_000_000_000_000])
    step_k = rng.choice([1, 7, 1009])
    dict_k = [base_k + ((i * 2654435761) % (distinct * 13 + 7)) * step_k for i in range(distinct)]
    dict_d = [((i * 7919) % 1_900_000 - 950_000) / 100.0 for i in range(distinct)]
    pad = rng.choice(["", "_pad01234567", "_long_payload_abcdefghij"])
    dict_s = [f"v{(i * 104729) % (distinct * 17 + 3)}_{i}{pad}" for i in range(distinct)]

    # Build columns via DuckDB + Arrow for speed without huge Python loops.
    con = duckdb.connect()
    con.execute("CREATE TEMP TABLE dk AS SELECT row_number() OVER () - 1 AS id, v::BIGINT AS k, d::DECIMAL(9,2) AS dec, s::VARCHAR AS s FROM (SELECT unnest($1) AS v, unnest($2) AS d, unnest($3) AS s)", [dict_k, dict_d, dict_s])
    null_expr = f"hash(i) % {null_mod} = 0" if null_mod else "false"
    tbl = con.sql(
        f"""
        SELECT
            i::BIGINT AS row_id,
            CASE WHEN {null_expr} THEN NULL ELSE dk.k END AS k,
            CASE WHEN {null_expr} THEN NULL ELSE dk.dec END AS dec,
            CASE WHEN {null_expr} THEN NULL ELSE dk.s END AS s
        FROM range({rows}) r(i)
        JOIN dk ON dk.id = ((hash(i * 31 + {rng.randrange(1000)}) % {distinct} + {distinct}) % {distinct})
        """
    ).to_arrow_table()
    con.close()
    pq.write_table(
        tbl,
        path,
        row_group_size=rows,
        data_page_size=max(4096, page_rows * 4),
        use_dictionary=True,
        dictionary_pagesize_limit=64 * 1024 * 1024,
        compression=codec,
    )
    return dict_k, dict_d, dict_s


def run_iceblood(binp, sql, workers, memory=None, timeout=60):
    cmd = [binp, "--no-init", "--mode", "tabs", "--workers", str(workers)]
    if memory:
        cmd += ["--memory", memory]
    cmd.append(sql)
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if p.returncode != 0:
        return None, p.stderr.strip()[:300]
    lines = [l for l in p.stdout.splitlines() if not l.startswith("time_us=")]
    return sorted(lines[1:]), ""


def run_duck(con, sql):
    rows = con.execute(sql).fetchall()
    return sorted("\t".join("NULL" if v is None else str(v) for v in r) for r in rows)


def main():
    binp = sys.argv[1]
    seed = int(sys.argv[2]) if len(sys.argv) > 2 else 17
    rounds = int(sys.argv[3]) if len(sys.argv) > 3 else 4
    rng = random.Random(seed)
    base_dir = "/dev/shm" if os.path.isdir("/dev/shm") and os.access("/dev/shm", os.W_OK) else None
    tmp = tempfile.mkdtemp(prefix="iceblood-ldict-", dir=base_dir)
    con = duckdb.connect()
    bad = 0
    total_q = 0
    try:
        for rd in range(rounds):
            rows = rng.choice([80_000, 140_000])
            distinct = rng.choice([8_000, 20_000])
            codec = rng.choice(["zstd", "snappy", "none"])
            page_rows = rng.choice([4096, 8192])
            path = os.path.join(tmp, f"r{rd}.parquet")
            dk, dd, ds = make_file(path, rng, rows, distinct, codec, page_rows)

            k_hit = rng.choice(dk)
            k_miss = max(dk) + 99999
            k_lo, k_hi = sorted([rng.choice(dk), rng.choice(dk)])
            s_hit = rng.choice(ds)
            s_miss = "zzz_absent_value_999999"
            d_hit = rng.choice(dd)

            queries = [
                (f"SELECT count(*), sum(k), sum(dec), sum(length(s)) FROM '{path}'", None),
                (f"SELECT count(*), sum(k) FROM '{path}' WHERE k = {k_hit}", None),
                (f"SELECT count(*), sum(k) FROM '{path}' WHERE k = {k_miss}", None),
                (f"SELECT count(*), sum(dec) FROM '{path}' WHERE dec = {d_hit:.2f}::DECIMAL(9,2)", None),
                (f"SELECT count(*), sum(length(s)) FROM '{path}' WHERE s = '{s_hit}'", None),
                (f"SELECT count(*), sum(length(s)) FROM '{path}' WHERE s = '{s_miss}'", None),
                (f"SELECT count(*), sum(k) FROM '{path}' WHERE k BETWEEN {k_lo} AND {k_hi}", None),
                (f"SELECT count(DISTINCT k), count(DISTINCT dec), count(DISTINCT s) FROM '{path}'", None),
                (f"SELECT count(*), sum(c) FROM (SELECT s, count(*) AS c FROM '{path}' GROUP BY s)", None),
                (f"SELECT count(*), sum(a.k) FROM '{path}' a JOIN (SELECT unnest([{k_hit}, {rng.choice(dk)}, {k_miss}])::BIGINT AS k) b ON a.k = b.k", None),
                (f"SELECT k, s FROM '{path}' WHERE k IS NOT NULL ORDER BY row_id LIMIT 25", None),
                (f"SELECT count(*), sum(k), sum(length(s)) FROM '{path}'", "32"),
            ]

            for sql, mem in queries:
                w = rng.choice([1, 2, 4, 8])
                got, err = run_iceblood(binp, sql, w, memory=mem)
                want = run_duck(con, sql)
                total_q += 1
                if got is None or got != want:
                    bad += 1
                    print(f"BAD round={rd} w={w} mem={mem} sql={sql}\n  err={err}\n  got={got[:3] if got else None}\n  want={want[:3]}", flush=True)

            # Corrupt column `k` (index 1) dictionary page and verify clean error without hang across 4 workers.
            pf = pq.ParquetFile(path)
            col_k = pf.metadata.row_group(0).column(1)
            if col_k.dictionary_page_offset is not None and col_k.data_page_offset > col_k.dictionary_page_offset + 64:
                bad_path = os.path.join(tmp, f"r{rd}_bad.parquet")
                raw = bytearray(open(path, "rb").read())
                # Corrupt payload middle for compressed codecs, or the dictionary page header for uncompressed.
                pos = (col_k.dictionary_page_offset + col_k.data_page_offset) // 2 if codec != "none" else col_k.dictionary_page_offset
                for i in range(min(32, len(raw) - pos)):
                    raw[pos + i] ^= 0xFF
                with open(bad_path, "wb") as f:
                    f.write(raw)
                p = subprocess.run([binp, "--no-init", "--workers", "4", f"SELECT sum(k) FROM '{bad_path}'"], capture_output=True, text=True, timeout=30)
                os.remove(bad_path)
                total_q += 1
                if p.returncode == 0:
                    bad += 1
                    print(f"BAD round={rd} codec={codec}: corrupted dictionary page unexpectedly succeeded", flush=True)

            os.remove(path)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"large_dictionaries seed={seed}: {total_q} checks, {bad} bad", flush=True)
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
