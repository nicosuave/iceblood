#!/usr/bin/env python3
"""large_dictionaries.py BIN [SEED [ROUNDS [S3SIM]]]: random Parquet files with large and mixed
dictionaries over BIGINT, INTEGER, DECIMAL(9,2), DECIMAL(38,2) (> 64-bit), VARCHAR, DOUBLE, DATE,
tested locally and (when S3SIM is given) over s3sim across 1..16 workers, small --memory (40/120),
--cache-memory 0, AND/OR filters, joins, top-N, GROUP BY, and damaged dictionary pages, against DuckDB.
"""
import argparse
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
import pyarrow.parquet as pq


def make_file(path, rng, rows):
    d_k = rng.choice([50, 500, 8_000, 60_000, 300_000, 500_000])
    d_m = rng.choice([50, 2_000, 60_000, 500_000])
    d_dc = rng.choice([50, 5_000, 80_000, 500_000])
    d_s = rng.choice([50, 1_000, 40_000, 200_000])
    d_s2 = rng.choice([50, 5_000, 40_000, 300_000])
    d_big = rng.choice([50, 10_000, 200_000, 500_000])
    d_f = rng.choice([50, 10_000, 200_000])
    d_dt = rng.choice([50, 3_000, 30_000])

    rg_size = rng.choice([122_880, rows // 2 + 1, rows])
    dict_limit = rng.choice([64 << 20, 300 * 1024])
    codec = rng.choice(["zstd", "snappy", "none"])
    page_index = rng.choice([True, False])
    page_ver = rng.choice(["1.0", "2.0"])
    page_size = rng.choice([8_000, 60_000, 1 << 20])
    null_mod = rng.choice([0, 5, 20])
    wide_big = rng.choice([True, False])

    salt = rng.randrange(1, 10_000)
    h = lambda k, D: f"((hash(i * 7 + {salt + k}) >> 1)::BIGINT % {D})"
    big_base = "100000000000000000000::DECIMAL(38,2)" if wide_big else "0::DECIMAL(38,2)"
    n1 = f"i % {null_mod} = 0" if null_mod else "false"
    n2 = f"(i + 1) % {null_mod} = 0" if null_mod else "false"
    n3 = f"(i + 2) % {null_mod} = 0" if null_mod else "false"

    con = duckdb.connect(config={"threads": 4})
    tbl = con.sql(
        f"""
        SELECT
            i::BIGINT AS id,
            ({h(0, d_k)} * 1009 - 7)::BIGINT AS k,
            CASE WHEN {n1} THEN NULL ELSE {h(1, d_m)}::INTEGER END AS m,
            CASE WHEN {n2} THEN NULL ELSE (({h(2, d_dc)} - {d_dc // 2}) / 100.0)::DECIMAL(9,2) END AS dc,
            ('v' || ({h(3, d_s)} * 104729))::VARCHAR AS s,
            CASE WHEN {n3} THEN NULL ELSE ('w' || {h(4, d_s2)} || '_pad')::VARCHAR END AS s2,
            ({big_base} + ({h(5, d_big)})::DECIMAL(38,2)) AS big,
            CASE WHEN {n1} THEN NULL ELSE ({h(6, d_f)} / 8.0)::DOUBLE END AS f,
            CASE WHEN {n2} THEN NULL ELSE (DATE '1990-01-01' + ({h(7, d_dt)} % 30000)::INTEGER) END AS dt
        FROM range({rows}) r(i)
        """
    ).to_arrow_table()
    # Pick concrete present values from row 17 and row 1009 (non-null fallback) for selective queries.
    samples = con.sql(
        """
        SELECT k, m, dc, s, s2, big, dt
        FROM tbl
        WHERE m IS NOT NULL AND dc IS NOT NULL AND s2 IS NOT NULL AND dt IS NOT NULL
        LIMIT 5
        """
    ).fetchall()
    con.close()
    pq.write_table(
        tbl,
        path,
        row_group_size=rg_size,
        dictionary_pagesize_limit=dict_limit,
        compression=codec,
        write_page_index=page_index,
        data_page_version=page_ver,
        data_page_size=page_size,
        use_dictionary=True,
    )
    return {
        "samples": samples,
        "codec": codec,
        "rg_size": rg_size,
        "dict_limit": dict_limit,
        "page_ver": page_ver,
        "page_size": page_size,
        "page_index": page_index,
    }


def is_clean_oom(stderr):
    low = stderr.lower()
    return any(tok in low for tok in ("memory", "out of memory", "oom", "spill", "budget"))


def run_iceblood(binp, sql, workers, memory=None, cache_zero=False, env=None, timeout=60):
    cmd = [binp, "--no-init", "--mode", "tabs", "--workers", str(workers)]
    if memory is not None:
        cmd += ["--memory", str(memory)]
    if cache_zero:
        cmd += ["--cache-memory", "0"]
    cmd.append(sql)
    try:
        p = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return "TIMEOUT", None, "timed out"
    if p.returncode < 0:
        return "CRASH", None, f"killed by signal {-p.returncode}: {p.stderr.strip()[:250]}"
    if p.returncode != 0:
        err = p.stderr.strip()
        if memory is not None and is_clean_oom(err):
            return "OOM", None, err[:200]
        return "ERR", None, f"exit {p.returncode}: {err[:250]}"
    lines = [l for l in p.stdout.splitlines() if not l.startswith("time_us=")]
    return "OK", sorted(lines[1:]), ""


def run_duck(con, sql):
    rows = con.execute(sql).fetchall()
    return sorted("\t".join("NULL" if v is None else str(v) for v in r) for r in rows)


def build_queries(src, samples, rng):
    k0, m0, dc0, s0, s20, big0, dt0 = samples[0]
    k1, m1, dc1, s1, s21, big1, dt1 = samples[min(1, len(samples) - 1)]
    k_lo, k_hi = sorted([k0, k1])
    if k_lo == k_hi:
        k_hi = k_lo + 50_000
    qs = [
        f"SELECT count(*), sum(k), sum(m), sum(dc), sum(big), sum(length(s)), min(dt), max(dt) FROM '{src}'",
        f"SELECT count(*), sum(k), sum(dc) FROM '{src}' WHERE k = {k0}",
        f"SELECT count(*), sum(k) FROM '{src}' WHERE k = -999999999999",
        f"SELECT count(*), sum(k) FROM '{src}' WHERE dc = {dc0}::DECIMAL(9,2)",
        f"SELECT count(*), sum(k) FROM '{src}' WHERE s = '{s0}'",
        f"SELECT count(*), sum(k) FROM '{src}' WHERE s = 'v_missing_999999'",
        f"SELECT count(*), sum(k) FROM '{src}' WHERE s2 = '{s20}' AND m IS NOT NULL",
        f"SELECT count(*), sum(k) FROM '{src}' WHERE (k = {k0} OR s = '{s1}') AND m % 3 = 1",
        f"SELECT count(*), sum(k) FROM '{src}' WHERE k BETWEEN {k_lo} AND {k_hi} AND s <> 'v_never'",
        f"SELECT id, k, m, dc, s, s2, big, dt FROM '{src}' WHERE big IN ('{big0}', '{big1}') AND m % 3 = 1 ORDER BY id LIMIT 3000",
        f"SELECT id, k, s, big FROM '{src}' WHERE s = '{s0}' OR big = '{big1}' ORDER BY id LIMIT 25",
        f"SELECT count(*), sum(c) FROM (SELECT s, count(*) AS c FROM '{src}' GROUP BY s)",
        f"SELECT count(DISTINCT k), count(DISTINCT dc), count(DISTINCT s) FROM '{src}'",
        f"SELECT count(*), sum(a.k) FROM '{src}' a JOIN (SELECT unnest([{k0}, {k1}, -777777777])::BIGINT AS k) b ON a.k = b.k",
        f"SELECT count(*), sum(a.k) FROM '{src}' a JOIN (SELECT unnest(['{s0}', '{s1}', 'v_absent'])::VARCHAR AS s) b ON a.s = b.s",
    ]
    rng.shuffle(qs)
    return qs


def check_damaged_dict(binp, path, tmp, rd, info):
    """Corrupts the Thrift page header of a dictionary-encoded column (guaranteed invalid for every
    codec: zstd, snappy, none) and verifies iceblood fails cleanly without hanging across 4 workers."""
    pf = pq.ParquetFile(path)
    meta = pf.metadata
    target_col = None
    for ci, expr in [(1, "sum(k)"), (4, "sum(length(s))"), (2, "sum(m)")]:
        col = meta.row_group(0).column(ci)
        if col.dictionary_page_offset is not None and col.data_page_offset > col.dictionary_page_offset + 16:
            target_col = (ci, expr, col.dictionary_page_offset)
            break
    if target_col is None:
        return 0, 0
    _, expr, dict_off = target_col
    bad_path = os.path.join(tmp, f"r{rd}_bad.parquet")
    raw = bytearray(open(path, "rb").read())
    # Overwrite the dictionary page Thrift Compact header with invalid bytes so every codec rejects it.
    for i in range(min(16, len(raw) - dict_off)):
        raw[dict_off + i] = 0xFF
    with open(bad_path, "wb") as f:
        f.write(raw)
    try:
        p = subprocess.run(
            [binp, "--no-init", "--workers", "4", f"SELECT {expr} FROM '{bad_path}'"],
            capture_output=True,
            text=True,
            timeout=30,
        )
    except subprocess.TimeoutExpired:
        os.remove(bad_path)
        print(f"BAD round={rd}: corrupted dictionary page timed out (hang)", flush=True)
        return 1, 1
    os.remove(bad_path)
    if p.returncode == 0 or p.returncode < 0:
        print(f"BAD round={rd} codec={info['codec']} rc={p.returncode}: corrupted dictionary header failed check", flush=True)
        return 1, 1
    return 1, 0


def start_s3sim(s3sim, root_dir):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    os.makedirs(os.path.join(root_dir, "b"), exist_ok=True)
    proc = subprocess.Popen([s3sim, "--port", str(port), root_dir], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(100):
        try:
            socket.create_connection(("127.0.0.1", port)).close()
            break
        except OSError:
            time.sleep(0.05)
    env = {
        "PATH": os.environ["PATH"],
        "HOME": root_dir,
        "AWS_ENDPOINT_URL": f"http://127.0.0.1:{port}",
        "AWS_ACCESS_KEY_ID": "x",
        "AWS_SECRET_ACCESS_KEY": "y",
        "AWS_REGION": "us-east-1",
    }
    return proc, port, env


def main():
    ap = argparse.ArgumentParser(description="Random large-dictionary Parquet tests (local + optional s3sim remote)")
    ap.add_argument("bin", help="path to iceblood binary")
    ap.add_argument("seed", nargs="?", type=int, default=17)
    ap.add_argument("rounds", nargs="?", type=int, default=4)
    ap.add_argument("s3sim_pos", nargs="?", default=None, help="optional path to s3sim binary")
    ap.add_argument("--s3sim", dest="s3sim_opt", default=None, help="optional path to s3sim binary")
    ap.add_argument("--queries-per-round", type=int, default=15)
    ap.add_argument("--max-rows", type=int, default=1_500_000)
    args = ap.parse_args()

    s3sim = args.s3sim_opt or args.s3sim_pos
    rng = random.Random(args.seed)
    base_dir = "/dev/shm" if os.path.isdir("/dev/shm") and os.access("/dev/shm", os.W_OK) else None
    tmp = tempfile.mkdtemp(prefix="iceblood-ldict-", dir=base_dir)
    con = duckdb.connect(config={"threads": 4})

    server = None
    port = None
    s3_env = None
    http = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    if s3sim:
        server, port, s3_env = start_s3sim(s3sim, tmp)

    bad = 0
    total_q = 0
    oom_ok = 0
    row_choices = [r for r in [150_000, 400_000, 800_000, 1_500_000] if r <= args.max_rows]
    if not row_choices:
        row_choices = [args.max_rows]

    try:
        for rd in range(args.rounds):
            rows = rng.choice(row_choices)
            fname = f"r{rd}.parquet"
            local_path = os.path.join(tmp, "b", fname) if s3sim else os.path.join(tmp, fname)
            os.makedirs(os.path.dirname(local_path), exist_ok=True)
            info = make_file(local_path, rng, rows)
            samples = info["samples"]
            if not samples:
                os.remove(local_path)
                continue

            # Local queries
            local_qs = build_queries(local_path, samples, rng)[: args.queries_per_round]
            for sql in local_qs:
                w = rng.choice([1, 2, 4, 8, 16])
                mem = rng.choice([None, None, 40, 120])
                cache0 = rng.choice([False, True])
                status, got, err = run_iceblood(args.bin, sql, w, memory=mem, cache_zero=cache0)
                total_q += 1
                if status == "OOM":
                    oom_ok += 1
                    continue
                want = run_duck(con, sql)
                if status != "OK" or got != want:
                    bad += 1
                    print(
                        f"BAD local round={rd} w={w} mem={mem} cache0={cache0} info={info['codec']}/v{info['page_ver']}/rg={info['rg_size']}/dl={info['dict_limit']}\n"
                        f"  sql={sql}\n  status={status} err={err}\n  got={got[:3] if got else None}\n  want={want[:3]}",
                        flush=True,
                    )

            # Damaged dictionary header check (local)
            dq, dbad = check_damaged_dict(args.bin, local_path, tmp, rd, info)
            total_q += dq
            bad += dbad

            # Remote queries via s3sim (when S3SIM is provided)
            if s3sim:
                net = rng.choice([
                    "latency-us=20000&conn-mbps=90&total-mbps=0",
                    "latency-us=5000&conn-mbps=40&total-mbps=60",
                ])
                http.open(urllib.request.Request(f"http://127.0.0.1:{port}/_sim/set?{net}", data=b"", method="POST")).read()
                remote_src = f"s3://b/{fname}"
                remote_qs = build_queries(remote_src, samples, rng)[: args.queries_per_round]
                for sql in remote_qs:
                    w = rng.choice([1, 2, 4, 8, 16])
                    mem = rng.choice([None, 40, 120])
                    cache0 = rng.choice([False, True])
                    status, got, err = run_iceblood(args.bin, sql, w, memory=mem, cache_zero=cache0, env=s3_env, timeout=90)
                    total_q += 1
                    if status == "OOM":
                        oom_ok += 1
                        continue
                    want = run_duck(con, sql.replace(remote_src, local_path))
                    if status != "OK" or got != want:
                        bad += 1
                        print(
                            f"BAD remote round={rd} w={w} mem={mem} cache0={cache0} info={info['codec']}/v{info['page_ver']}/rg={info['rg_size']}/dl={info['dict_limit']}\n"
                            f"  sql={sql}\n  status={status} err={err}\n  got={got[:3] if got else None}\n  want={want[:3]}",
                            flush=True,
                        )

            os.remove(local_path)
    finally:
        if server is not None:
            server.kill()
            server.wait()
        con.close()
        shutil.rmtree(tmp, ignore_errors=True)

    mode = "local+remote" if s3sim else "local"
    print(f"large_dictionaries seed={args.seed} ({mode}): {total_q} checks, {oom_ok} clean OOM, {bad} bad", flush=True)
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
