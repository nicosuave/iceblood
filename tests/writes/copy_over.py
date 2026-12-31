#!/usr/bin/env python3
"""copy_over.py ICEBLOOD [SEED [ROUNDS]]: streaming COPY over existing files, locally and on s3sim.

Checks:
- random COPY statements (PER_THREAD_OUTPUT, PARTITION_BY, FILE_SIZE_BYTES; Parquet, CSV, JSON;
  OVERWRITE, OVERWRITE_OR_IGNORE, APPEND) run three times into one directory: file names and rows
  match expectations on every run and match DuckDB 2.0.1;
- self-reading overwrites (PER_THREAD_OUTPUT, PARTITION_BY, and via a VIEW) with changed values;
- late query errors (error() on a late row) and killed processes (SIGTERM, SIGINT, SIGKILL): old
  files stay byte-for-byte identical and no temporary/new files remain (kill -9 may leave temp names);
- thousands of held-back local partitions under RLIMIT_NOFILE=256;
- s3sim: self-overwrite, late failure leaving old objects unchanged and zero unfinished uploads,
  and 2,500 partitions overwritten under --memory 200 (forcing one-part multipart staging) for both
  success and late failure.
"""
import collections
import hashlib
import os
import random
import resource
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

import duckdb

ICE = os.path.abspath(sys.argv[1])
SEED = int(sys.argv[2]) if len(sys.argv) > 2 else 1
ROUNDS = int(sys.argv[3]) if len(sys.argv) > 3 else 10
R = random.Random(SEED)
TMP = tempfile.TemporaryDirectory(prefix=f"copy-over-{SEED}-")
W = TMP.name
DB = duckdb.connect()
BAD = 0
CHECKS = 0


def fail(msg):
    global BAD
    BAD += 1
    print(f"BAD: {msg}", flush=True)


def run_ice(sql, *extra, env=None, preexec_fn=None, timeout=120):
    return subprocess.run(
        [ICE, "--no-init", "--temp", f"{W}/temp", *extra, sql],
        capture_output=True,
        text=True,
        env=env,
        preexec_fn=preexec_fn,
        timeout=timeout,
    )


def must_ice(sql, *extra, env=None, preexec_fn=None, timeout=120):
    p = run_ice(sql, *extra, env=env, preexec_fn=preexec_fn, timeout=timeout)
    if p.returncode != 0:
        raise RuntimeError(f"iceblood failed ({p.returncode}): {sql}\n{p.stderr[-800:]}")
    return p.stdout


def tree_files(root):
    """Returns (visible_relpaths, hidden_relpaths) under root."""
    vis, hid = [], []
    if not os.path.isdir(root):
        return vis, hid
    for d, _, fs in os.walk(root):
        for f in fs:
            rel = os.path.relpath(os.path.join(d, f), root).replace("\\", "/")
            if f.startswith("."):
                hid.append(rel)
            else:
                vis.append(rel)
    return sorted(vis), sorted(hid)


def snapshot_bytes(root):
    vis, _ = tree_files(root)
    out = {}
    for rel in vis:
        with open(os.path.join(root, rel), "rb") as fh:
            out[rel] = hashlib.sha256(fh.read()).hexdigest()
    return out


def read_dir_rows(root, fmt, partitioned, keep_parts):
    """Reads all visible files in root with DuckDB and returns a Counter of stringified tuples."""
    vis, hid = tree_files(root)
    if hid:
        fail(f"hidden temp files left in {root}: {hid[:5]}")
    if not vis:
        return collections.Counter()
    paths = [os.path.join(root, r) for r in vis]
    quoted = "[" + ", ".join(repr(p) for p in paths) + "]"
    hive = "true" if (partitioned and not keep_parts) else "false"
    if fmt == "parquet":
        q = f"SELECT id::BIGINT, k::INT, s::VARCHAR, v::BIGINT FROM read_parquet({quoted}, hive_partitioning = {hive})"
    elif fmt == "csv":
        if partitioned and not keep_parts:
            cols = "{id: 'BIGINT', s: 'VARCHAR', v: 'BIGINT'}"
            q = f"SELECT id::BIGINT, k::INT, s::VARCHAR, v::BIGINT FROM read_csv({quoted}, header = true, hive_partitioning = true, columns = {cols})"
        else:
            cols = "{id: 'BIGINT', k: 'INT', s: 'VARCHAR', v: 'BIGINT'}"
            q = f"SELECT id::BIGINT, k::INT, s::VARCHAR, v::BIGINT FROM read_csv({quoted}, header = true, hive_partitioning = false, columns = {cols})"
    else:
        if partitioned and not keep_parts:
            cols = "{id: 'BIGINT', s: 'VARCHAR', v: 'BIGINT'}"
            q = f"SELECT id::BIGINT, k::INT, s::VARCHAR, v::BIGINT FROM read_json({quoted}, hive_partitioning = true, columns = {cols})"
        else:
            cols = "{id: 'BIGINT', k: 'INT', s: 'VARCHAR', v: 'BIGINT'}"
            q = f"SELECT id::BIGINT, k::INT, s::VARCHAR, v::BIGINT FROM read_json({quoted}, hive_partitioning = false, columns = {cols})"
    return collections.Counter(DB.execute(q).fetchall())


def make_source():
    src = f"{W}/src.parquet"
    # 135,000 rows (> 122,880) so COPY takes the streaming path in addition to filtered small queries.
    DB.execute(
        f"""COPY (
            SELECT i::BIGINT AS id,
                   (i % 7)::INT AS k,
                   's_' || (i % 97) || '_' || repeat('a', (i % 19)::INT) AS s,
                   (i * 31 - 100)::BIGINT AS v
            FROM range(135000) r(i)
        ) TO '{src}' (ROW_GROUP_SIZE 16384)"""
    )
    return src


def test_random_three_runs(src):
    global CHECKS
    want_cache = {}
    for rnd in range(ROUNDS):
        fmt = R.choice(["parquet", "parquet", "csv", "json"])
        mode = R.choice(["spread", "part", "size", "part_size"])
        conflict = R.choice(["overwrite", "overwrite_or_ignore", "append"])
        workers = R.choice([1, 2, 4])
        keep_parts = R.choice([False, True]) if "part" in mode else False
        filt = R.choice(["", " WHERE id % 2 = 0", " WHERE k < 4", " WHERE id < 5000"])
        query = f"SELECT id, k, s, v FROM read_parquet('{src}'){filt}"
        if query not in want_cache:
            want_cache[query] = collections.Counter(DB.execute(query).fetchall())
        want = want_cache[query]

        opts = [f"FORMAT {fmt}", conflict.upper()]
        if mode == "spread":
            opts += ["PER_THREAD_OUTPUT", "ROW_GROUP_SIZE 4096"]
        elif mode == "part":
            opts += ["PARTITION_BY (k)", "ROW_GROUP_SIZE 4096"]
            if keep_parts:
                opts.append("WRITE_PARTITION_COLUMNS true")
        elif mode == "size":
            opts += [f"FILE_SIZE_BYTES {R.choice([80000, 200000])}", "ROW_GROUP_SIZE 4096"]
        elif mode == "part_size":
            opts += ["PARTITION_BY (k)", "FILE_SIZE_BYTES 80000", "ROW_GROUP_SIZE 4096"]
            if keep_parts:
                opts.append("WRITE_PARTITION_COLUMNS true")

        if fmt == "parquet" and R.random() < 0.3:
            opts.append(R.choice(["RETURN_FILES", "RETURN_STATS"]))
        elif R.random() < 0.2:
            opts.append("RETURN_FILES")

        out = f"{W}/rnd_{rnd}"
        first_files = None
        # The order in which rows of a partition arrive cuts its files, which only matters where files of an earlier run stay.
        varies = "part" in mode and conflict != "overwrite_or_ignore" and any(o.startswith(("FILE_SIZE_BYTES", "ROW_GROUPS_PER_FILE")) for o in opts)
        for rep in range(1, 4):
            sql = f"COPY ({query}) TO '{out}' ({', '.join(opts)})"
            must_ice(sql, "--workers", str(workers))
            vis, hid = tree_files(out)
            CHECKS += 1
            if hid:
                fail(f"round {rnd} rep {rep}: temp files left {hid[:5]} for {sql}")
            got = read_dir_rows(out, fmt, "part" in mode, keep_parts)
            if conflict == "append":
                if first_files is None:
                    first_files = len(vis)
                elif not varies and len(vis) != first_files * rep:
                    fail(f"round {rnd} rep {rep}: append file count {len(vis)} != {first_files * rep} for {sql}")
                expected = collections.Counter({row: cnt * rep for row, cnt in want.items()})
                if got != expected:
                    fail(f"round {rnd} rep {rep}: append rows mismatch ({sum(got.values())} vs {sum(expected.values())}) for {sql}")
            else:
                if first_files is None:
                    first_files = vis
                elif not varies and vis != first_files:
                    fail(f"round {rnd} rep {rep}: file names changed {vis} != {first_files} for {sql}")
                if got != want:
                    fail(f"round {rnd} rep {rep}: rows mismatch ({sum(got.values())} vs {sum(want.values())}) for {sql}")
        shutil.rmtree(out, ignore_errors=True)


def test_self_overwrite(src):
    global CHECKS
    # 1) PER_THREAD_OUTPUT self-read with OVERWRITE_OR_IGNORE
    d1 = f"{W}/self_spread"
    must_ice(f"COPY (FROM '{src}') TO '{d1}' (FORMAT parquet, ROW_GROUP_SIZE 4096, PER_THREAD_OUTPUT, OVERWRITE_OR_IGNORE)", "--workers", "4")
    f0, h0 = tree_files(d1)
    assert not h0 and len(f0) == 4, (f0, h0)
    must_ice(f"COPY (SELECT id, k, s, v + 10 AS v FROM '{d1}/*.parquet') TO '{d1}' (FORMAT parquet, ROW_GROUP_SIZE 4096, PER_THREAD_OUTPUT, OVERWRITE_OR_IGNORE)", "--workers", "4")
    f1, h1 = tree_files(d1)
    CHECKS += 1
    if h1 or f1 != f0:
        fail(f"self spread files mismatch: {f1} != {f0}, hid={h1}")
    got = read_dir_rows(d1, "parquet", False, False)
    want = collections.Counter(DB.execute(f"SELECT id, k, s, v + 10 FROM '{src}'").fetchall())
    if got != want:
        fail(f"self spread rows mismatch: {sum(got.values())} vs {sum(want.values())}")

    # Also through a VIEW over the directory
    must_ice(
        f"CREATE VIEW v_spread AS SELECT * FROM '{d1}/*.parquet'; "
        f"COPY (SELECT id, k, s, v + 5 AS v FROM v_spread) TO '{d1}' (FORMAT parquet, ROW_GROUP_SIZE 4096, PER_THREAD_OUTPUT, OVERWRITE)",
        "--folder", f"{W}/cat", "--workers", "4",
    )
    CHECKS += 1
    got_v = read_dir_rows(d1, "parquet", False, False)
    want_v = collections.Counter(DB.execute(f"SELECT id, k, s, v + 15 FROM '{src}'").fetchall())
    if got_v != want_v:
        fail(f"self spread via view rows mismatch: {sum(got_v.values())} vs {sum(want_v.values())}")

    # 2) PARTITION_BY self-read with OVERWRITE_OR_IGNORE
    d2 = f"{W}/self_part"
    must_ice(f"COPY (FROM '{src}') TO '{d2}' (FORMAT parquet, ROW_GROUP_SIZE 4096, PARTITION_BY (k), OVERWRITE_OR_IGNORE)", "--workers", "4")
    p0, ph0 = tree_files(d2)
    assert not ph0 and len(p0) == 7, (p0, ph0)
    must_ice(f"COPY (SELECT id, k, s, v + 7 AS v FROM '{d2}/**/*.parquet') TO '{d2}' (FORMAT parquet, ROW_GROUP_SIZE 4096, PARTITION_BY (k), OVERWRITE_OR_IGNORE)", "--workers", "4")
    p1, ph1 = tree_files(d2)
    CHECKS += 1
    if ph1 or p1 != p0:
        fail(f"self part files mismatch: {p1} != {p0}, hid={ph1}")
    got2 = read_dir_rows(d2, "parquet", True, False)
    want2 = collections.Counter(DB.execute(f"SELECT id, k, s, v + 7 FROM '{src}'").fetchall())
    if got2 != want2:
        fail(f"self part rows mismatch: {sum(got2.values())} vs {sum(want2.values())}")
    shutil.rmtree(d1, ignore_errors=True)
    shutil.rmtree(d2, ignore_errors=True)

    # 3) Skewed row-group sizes with FILE_SIZE_BYTES + OVERWRITE_OR_IGNORE and 4 workers: identical file list on every run
    skew = f"{W}/skew.parquet"
    DB.execute(
        f"""COPY (
            SELECT i::BIGINT AS id, (i % 7)::INT AS k,
                   CASE WHEN i % 16384 < 8192 THEN repeat(md5(i::VARCHAR), 12) ELSE 'x' END AS s,
                   i::BIGINT AS v
            FROM range(81920) r(i)
        ) TO '{skew}' (ROW_GROUP_SIZE 8192, COMPRESSION uncompressed)"""
    )
    d3 = f"{W}/skew_fsb"
    want_skew = collections.Counter(DB.execute(f"SELECT id, k, s, v FROM '{skew}'").fetchall())
    first_skew = None
    for rep in range(1, 5):
        must_ice(
            f"COPY (FROM '{skew}') TO '{d3}' (FORMAT parquet, COMPRESSION uncompressed, ROW_GROUP_SIZE 8192, FILE_SIZE_BYTES 1200000, OVERWRITE_OR_IGNORE)",
            "--workers", "4",
        )
        vis, hid = tree_files(d3)
        CHECKS += 1
        if hid:
            fail(f"skewed FILE_SIZE_BYTES rep {rep}: temp files left {hid[:5]}")
        if first_skew is None:
            first_skew = vis
        elif vis != first_skew:
            fail(f"skewed FILE_SIZE_BYTES rep {rep}: files changed {vis} != {first_skew}")
        if read_dir_rows(d3, "parquet", False, False) != want_skew:
            fail(f"skewed FILE_SIZE_BYTES rep {rep}: rows mismatch")
    shutil.rmtree(d3, ignore_errors=True)
    os.remove(skew)


def test_late_error_and_signals(src):
    global CHECKS
    # Late error on PER_THREAD_OUTPUT and PARTITION_BY (including a new-named partition).
    for kind, opts in [
        ("spread", "FORMAT parquet, ROW_GROUP_SIZE 4096, PER_THREAD_OUTPUT, OVERWRITE_OR_IGNORE"),
        ("part", "FORMAT parquet, ROW_GROUP_SIZE 4096, PARTITION_BY (k), OVERWRITE_OR_IGNORE"),
        ("part_ow", "FORMAT parquet, ROW_GROUP_SIZE 4096, PARTITION_BY (k), OVERWRITE"),
    ]:
        d = f"{W}/err_{kind}"
        must_ice(f"COPY (FROM '{src}') TO '{d}' ({opts})", "--workers", "4")
        before = snapshot_bytes(d)
        bad_q = (
            f"SELECT id, CASE WHEN id = 10 THEN 999 ELSE k END AS k, s, "
            f"CASE WHEN id = 134500 THEN error('late boom') ELSE v + 1 END AS v FROM '{src}'"
        )
        p = run_ice(f"COPY ({bad_q}) TO '{d}' ({opts})", "--workers", "4")
        CHECKS += 1
        if p.returncode == 0:
            fail(f"late error {kind} unexpectedly succeeded")
        vis, hid = tree_files(d)
        after = snapshot_bytes(d)
        if hid:
            fail(f"late error {kind} left temp files: {hid[:5]}")
        if after != before:
            fail(f"late error {kind} modified or added files: before={sorted(before)} after={sorted(after)}")
        shutil.rmtree(d, ignore_errors=True)

    # Killed process tests: SIGTERM, SIGINT, SIGKILL on a streaming query reading/writing over existing files.
    big = f"{W}/big.parquet"
    DB.execute(
        f"""COPY (
            SELECT i::BIGINT AS id, (i % 13)::INT AS k, md5(i::VARCHAR) AS s, i::BIGINT AS v
            FROM range(600000) r(i)
        ) TO '{big}' (ROW_GROUP_SIZE 32768)"""
    )
    for sig, allow_temp in [(signal.SIGTERM, False), (signal.SIGINT, False), (signal.SIGKILL, True)]:
        d = f"{W}/sig_{sig.name}"
        must_ice(f"COPY (FROM '{big}') TO '{d}' (FORMAT parquet, ROW_GROUP_SIZE 32768, PER_THREAD_OUTPUT, OVERWRITE_OR_IGNORE)", "--workers", "4")
        before = snapshot_bytes(d)
        # Slow expression (chained md5) so the signal always hits mid-query before finish_all.
        sql = (
            f"COPY (SELECT id, k, md5(md5(md5(md5(s || id::VARCHAR) || s) || s) || s) AS s, v + 1 AS v FROM '{big}') "
            f"TO '{d}' (FORMAT parquet, ROW_GROUP_SIZE 32768, PER_THREAD_OUTPUT, OVERWRITE_OR_IGNORE)"
        )
        proc = subprocess.Popen(
            [ICE, "--no-init", "--temp", f"{W}/temp", "--workers", "4", sql],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        time.sleep(0.08)
        if proc.poll() is None:
            proc.send_signal(sig)
        _, err = proc.communicate(timeout=60)
        CHECKS += 1
        vis, hid = tree_files(d)
        after = snapshot_bytes(d)
        if proc.returncode == 0 or "time_us=" in err:
            if hid:
                fail(f"{sig.name} completed but left temp files: {hid[:5]}")
        else:
            if not allow_temp and hid:
                fail(f"{sig.name} left temp files: {hid[:5]}")
            if after != before:
                fail(f"{sig.name} changed existing files: before={before} after={after}")
        shutil.rmtree(d, ignore_errors=True)
    os.remove(big)


def test_low_nofile_many_partitions():
    global CHECKS
    d = f"{W}/many_parts_fd"
    q1 = "SELECT i::BIGINT AS id, (i % 1500)::INT AS k, 'p' || i AS s, i::BIGINT AS v FROM range(6000) r(i)"
    must_ice(f"COPY ({q1}) TO '{d}' (FORMAT parquet, PARTITION_BY (k), OVERWRITE_OR_IGNORE)", "--workers", "2")
    before_vis, before_hid = tree_files(d)
    assert len(before_vis) == 1500 and not before_hid, (len(before_vis), before_hid[:5])

    def limit_fds():
        soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        resource.setrlimit(resource.RLIMIT_NOFILE, (min(256, hard), hard))

    q2 = "SELECT i::BIGINT AS id, (i % 1500)::INT AS k, 'q' || i AS s, (i + 1)::BIGINT AS v FROM range(6000) r(i)"
    must_ice(
        f"COPY ({q2}) TO '{d}' (FORMAT parquet, PARTITION_BY (k), OVERWRITE_OR_IGNORE)",
        "--workers", "2", "--memory", "200",
        preexec_fn=limit_fds,
    )
    CHECKS += 1
    after_vis, after_hid = tree_files(d)
    if after_hid or after_vis != before_vis:
        fail(f"low-nofile overwrite mismatch: {len(after_vis)} files, hid={after_hid[:5]}")
    got = DB.execute(f"SELECT count(*), sum(v) FROM read_parquet('{d}/**/*.parquet', hive_partitioning = true)").fetchone()
    want = DB.execute(f"SELECT count(*), sum(v) FROM ({q2})").fetchone()
    if got != want:
        fail(f"low-nofile overwrite rows mismatch: {got} vs {want}")
    shutil.rmtree(d, ignore_errors=True)


def find_s3sim():
    for cand in [
        os.environ.get("S3SIM"),
        os.path.join(os.path.dirname(ICE), "s3sim"),
        shutil.which("s3sim"),
    ]:
        if cand and os.path.isfile(cand) and os.access(cand, os.X_OK):
            return cand
    if shutil.which("blood"):
        out = f"{W}/s3sim"
        repo = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
        p = subprocess.run(["blood", "build", "-o", out, "apps/s3sim"], cwd=repo, capture_output=True, text=True, timeout=180)
        if p.returncode == 0 and os.path.isfile(out):
            return out
    return None


def s3sim_unfinished(sim_root):
    return [f for f in os.listdir(sim_root) if f.startswith(".") or "up-" in f]


def test_s3sim(src):
    global CHECKS
    sim_bin = find_s3sim()
    if not sim_bin:
        fail("s3sim binary not found")
        return
    sim_root = f"{W}/s3root"
    os.makedirs(f"{sim_root}/b", exist_ok=True)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    srv = subprocess.Popen([sim_bin, "--port", str(port), sim_root], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("AWS_", "ICEBLOOD_"))} | {
        "AWS_ACCESS_KEY_ID": "test",
        "AWS_SECRET_ACCESS_KEY": "test",
        "AWS_REGION": "us-east-1",
        "AWS_ENDPOINT_URL": f"http://127.0.0.1:{port}",
        "NO_PROXY": "127.0.0.1",
        "no_proxy": "127.0.0.1",
    }
    try:
        for _ in range(100):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/_sim/stats", timeout=1).read()
                break
            except Exception:
                time.sleep(0.05)

        # 1) Self-overwrite with PER_THREAD_OUTPUT on s3sim + late failure
        url = "s3://b/spread"
        must_ice(f"COPY (FROM '{src}') TO '{url}' (FORMAT parquet, ROW_GROUP_SIZE 4096, PER_THREAD_OUTPUT, OVERWRITE_OR_IGNORE)", "--workers", "4", env=env)
        f0, _ = tree_files(f"{sim_root}/b/spread")
        assert len(f0) == 4, f0
        must_ice(f"COPY (SELECT id, k, s, v + 3 AS v FROM '{url}/*.parquet') TO '{url}' (FORMAT parquet, ROW_GROUP_SIZE 4096, PER_THREAD_OUTPUT, OVERWRITE_OR_IGNORE)", "--workers", "4", env=env)
        f1, _ = tree_files(f"{sim_root}/b/spread")
        CHECKS += 1
        if f1 != f0:
            fail(f"s3sim spread files mismatch: {f1} != {f0}")
        if s3sim_unfinished(sim_root):
            fail(f"s3sim left unfinished uploads after success: {s3sim_unfinished(sim_root)[:5]}")
        got = read_dir_rows(f"{sim_root}/b/spread", "parquet", False, False)
        want = collections.Counter(DB.execute(f"SELECT id, k, s, v + 3 FROM '{src}'").fetchall())
        if got != want:
            fail(f"s3sim spread rows mismatch: {sum(got.values())} vs {sum(want.values())}")

        before = snapshot_bytes(f"{sim_root}/b/spread")
        bad_q = f"SELECT id, k, s, CASE WHEN id = 134500 THEN error('s3 boom') ELSE v + 1 END AS v FROM '{url}/*.parquet'"
        p = run_ice(f"COPY ({bad_q}) TO '{url}' (FORMAT parquet, ROW_GROUP_SIZE 4096, PER_THREAD_OUTPUT, OVERWRITE_OR_IGNORE)", "--workers", "4", env=env)
        CHECKS += 1
        if p.returncode == 0:
            fail("s3sim late error unexpectedly succeeded")
        if snapshot_bytes(f"{sim_root}/b/spread") != before:
            fail("s3sim late error changed old objects")
        if s3sim_unfinished(sim_root):
            fail(f"s3sim left unfinished uploads after late error: {s3sim_unfinished(sim_root)[:5]}")

        # 2) 2,500 partitions over s3sim with --memory 200 (150k rows, ~150 MB uncompressed -> streaming + 1-part multipart staging)
        mp_url = "s3://b/many"
        mp_src = f"{W}/mp_src.parquet"
        DB.execute(
            f"""COPY (
                SELECT i::BIGINT AS id, (i % 2500)::INT AS p,
                       repeat(md5(i::VARCHAR), 30) AS pad
                FROM range(150000) r(i)
            ) TO '{mp_src}' (COMPRESSION snappy, ROW_GROUP_SIZE 10000)"""
        )

        def parse_sim_log(prefix):
            # s3sim /_sim/log lines: "<us> <METHOD> <PATH> <first_byte> <bytes>"
            lines = urllib.request.urlopen(f"http://127.0.0.1:{port}/_sim/log").read().decode().splitlines()
            begins = joins = aborts = 0
            for line in lines:
                parts = line.split()
                if len(parts) < 5 or not parts[2].startswith(prefix):
                    continue
                method, nbytes = parts[1], int(parts[4])
                if method == "POST" and nbytes == 0:
                    begins += 1
                elif method == "POST" and nbytes > 0:
                    joins += 1
                elif method == "DELETE":
                    aborts += 1
            return begins, joins, aborts

        # Large multipart PER_THREAD_OUTPUT (> 32 MB PART_BYTES) late failure aborts multipart upload.
        mp_sp_url = "s3://b/sp_mp"
        must_ice(f"COPY (FROM '{mp_src}') TO '{mp_sp_url}' (FORMAT parquet, COMPRESSION uncompressed, ROW_GROUP_SIZE 10000, PER_THREAD_OUTPUT, OVERWRITE_OR_IGNORE)", "--workers", "1", "--memory", "200", env=env)
        before_sp_mp = snapshot_bytes(f"{sim_root}/b/sp_mp")
        urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}/_sim/reset", method="POST", data=b"")).read()
        p_sp_fail = run_ice(
            f"COPY (SELECT CASE WHEN id = 149999 THEN error('late sp') ELSE id + 1 END AS id, p, pad FROM '{mp_src}') "
            f"TO '{mp_sp_url}' (FORMAT parquet, COMPRESSION uncompressed, ROW_GROUP_SIZE 10000, PER_THREAD_OUTPUT, OVERWRITE_OR_IGNORE)",
            "--workers", "1", "--memory", "200", env=env,
        )
        CHECKS += 1
        if p_sp_fail.returncode == 0:
            fail("s3sim multipart spread late error unexpectedly succeeded")
        if snapshot_bytes(f"{sim_root}/b/sp_mp") != before_sp_mp:
            fail("s3sim multipart spread late error changed old objects")
        if s3sim_unfinished(sim_root):
            fail(f"s3sim multipart spread left unfinished uploads: {s3sim_unfinished(sim_root)[:5]}")
        sp_b, sp_j, sp_a = parse_sim_log("/b/sp_mp/")
        if sp_b == 0 or sp_j != 0 or sp_a != sp_b:
            fail(f"s3sim multipart spread abort mismatch: begins={sp_b} joins={sp_j} aborts={sp_a}")

        # 2,500 partitions initial write + mid-query staged 1-part multipart late failure + successful overwrite under --memory 200.
        must_ice(f"COPY (FROM '{mp_src}') TO '{mp_url}' (FORMAT parquet, COMPRESSION uncompressed, ROW_GROUP_SIZE 16, PARTITION_BY (p), OVERWRITE)", "--workers", "4", "--memory", "200", env=env)
        m0, _ = tree_files(f"{sim_root}/b/many")
        assert len(m0) >= 2500, len(m0)
        before_mp = snapshot_bytes(f"{sim_root}/b/many")

        urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}/_sim/reset", method="POST", data=b"")).read()
        p_fail = run_ice(
            f"COPY (SELECT CASE WHEN id = 149999 THEN error('late mp') ELSE id + 1 END AS id, p, pad FROM '{mp_src}') "
            f"TO '{mp_url}' (FORMAT parquet, COMPRESSION uncompressed, ROW_GROUP_SIZE 16, PARTITION_BY (p), OVERWRITE)",
            "--workers", "1", "--memory", "200", env=env,
        )
        CHECKS += 1
        if p_fail.returncode == 0:
            fail("s3sim 2500-part late error unexpectedly succeeded")
        if snapshot_bytes(f"{sim_root}/b/many") != before_mp:
            fail("s3sim 2500-part late error changed old objects")
        if s3sim_unfinished(sim_root):
            fail(f"s3sim 2500-part late error left unfinished uploads: {s3sim_unfinished(sim_root)[:5]}")
        fail_begins, fail_joins, fail_aborts = parse_sim_log("/b/many/")
        if fail_begins == 0 or fail_joins != 0 or fail_aborts != fail_begins:
            fail(f"s3sim 2500-part late error multipart mismatch: begins={fail_begins} joins={fail_joins} aborts={fail_aborts}")

        urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}/_sim/reset", method="POST", data=b"")).read()
        must_ice(
            f"COPY (SELECT id + 10 AS id, p, pad FROM '{mp_src}') "
            f"TO '{mp_url}' (FORMAT parquet, COMPRESSION uncompressed, ROW_GROUP_SIZE 16, PARTITION_BY (p), OVERWRITE)",
            "--workers", "1", "--memory", "200", env=env,
        )
        CHECKS += 1
        m1, _ = tree_files(f"{sim_root}/b/many")
        if len(m1) < 2500:
            fail(f"s3sim 2500-part overwrite file count too small: {len(m1)}")
        if s3sim_unfinished(sim_root):
            fail(f"s3sim 2500-part overwrite left unfinished uploads: {s3sim_unfinished(sim_root)[:5]}")
        ok_begins, ok_joins, _ = parse_sim_log("/b/many/")
        if ok_begins == 0 or ok_joins != ok_begins:
            fail(f"s3sim 2500-part overwrite multipart mismatch: begins={ok_begins} joins={ok_joins}")
        got_mp = DB.execute(f"SELECT count(*), sum(id), count(distinct p) FROM read_parquet('{sim_root}/b/many/*/*.parquet', hive_partitioning = true)").fetchone()
        want_mp = DB.execute(f"SELECT count(*), sum(id + 10), count(distinct p) FROM '{mp_src}'").fetchone()
        if got_mp != want_mp:
            fail(f"s3sim 2500-part overwrite rows mismatch: {got_mp} vs {want_mp}")
    finally:
        srv.kill()
        srv.wait()


t0 = time.time()
src = make_source()
test_random_three_runs(src)
test_self_overwrite(src)
test_late_error_and_signals(src)
test_low_nofile_many_partitions()
test_s3sim(src)
dt = time.time() - t0
print(f"copy_over seed={SEED} rounds={ROUNDS}: {CHECKS} checks, {BAD} bad ({dt:.1f}s)")
sys.exit(1 if BAD else 0)
