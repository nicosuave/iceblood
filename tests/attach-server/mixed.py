#!/usr/bin/env python3
"""Mixed-execution differential tests for `ATTACH ... (TYPE iceblood)` across a local folder and two servers.

Runs:
1. TPC-H (all 22 queries, SF 0.01) split 7 ways vs all-local:
   - facts remote / dims local
   - dims remote / facts local (reverse)
   - fixed random splits across 5 seeds (1..5)
2. TPC-DS (all 99 queries, SF 0.01) split the same 7 ways vs all-local.
3. 200 random multi-table queries from `tests/oracles/queries.py` (`Maker` over `tests/oracles/tables.py`
   schemas, covering joins of every kind, CTEs, subqueries, aggregates, windows, set ops, limits,
   and diverse SQL types) with tables split across local folder + two servers vs all-local.

Usage: python3 tests/attach-server/mixed.py /path/to/iceblood [--dir SCRATCH_DIR]
"""
import argparse
import atexit
import collections
import http.client
import math
import os
import pathlib
import random
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path[:0] = [
    str(ROOT / "python/src"),
    str(ROOT / "tests/oracles"),
    str(ROOT / "tests/rewrites"),
    str(ROOT / "tests/sql-compare"),
    str(ROOT / "tests/logic"),
]

import data as rewrite_data  # noqa: E402
import duckdb  # noqa: E402
import place  # noqa: E402
from iceblood.connection import Connection  # noqa: E402
from queries import Maker  # noqa: E402
from tables import COMMON, THEMES, Table  # noqa: E402
from values import KINDS, literal, of_type, row as norm_row  # noqa: E402

SERVERS = []
FAILED = 0

TPCH_FACTS = {"lineitem", "orders", "partsupp"}
TPCDS_FACTS = {
    "store_sales", "store_returns",
    "catalog_sales", "catalog_returns",
    "web_sales", "web_returns",
    "inventory",
}


def check(label, ok, detail=""):
    global FAILED
    if not ok:
        FAILED += 1
    status = "ok    " if ok else "FAIL  "
    print(f"{status}{label}" + ("" if ok else f": {str(detail)[:600]}"), flush=True)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start_server(bin_path, folder, name):
    port = free_port()
    cmd = [bin_path, "serve", "--no-init", "--listen", f"127.0.0.1:{port}", "--folder", str(folder)]
    log_file = tempfile.TemporaryFile(mode="w+b")
    proc = subprocess.Popen(cmd, stdout=log_file, stderr=subprocess.STDOUT)
    entry = {"proc": proc, "port": port, "log": log_file, "name": name}
    SERVERS.append(entry)
    deadline = time.monotonic() + 15.0
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            log_file.seek(0)
            raise RuntimeError(f"{name} exited early ({proc.returncode}): {log_file.read().decode(errors='replace')}")
        try:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=1.0)
            conn.request("GET", "/v1/server")
            resp = conn.getresponse()
            resp.read()
            conn.close()
            if resp.status == 200:
                return entry
        except Exception:
            pass
        time.sleep(0.05)
    raise RuntimeError(f"{name} did not become ready on port {port}")


def stop_server(entry):
    proc = entry["proc"]
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
    try:
        entry["log"].close()
    except Exception:
        pass


def cleanup_all():
    for entry in SERVERS:
        try:
            stop_server(entry)
        except Exception:
            pass
    SERVERS.clear()


atexit.register(cleanup_all)


def load_tpc_ext(con, suite, scratch):
    try:
        place.extensions(con, suite)
    except (IndexError, duckdb.Error):
        ext_dir = pathlib.Path(scratch) / ".duckdb_ext"
        ext_dir.mkdir(parents=True, exist_ok=True)
        con.execute(f"set extension_directory='{ext_dir}'")
        try:
            con.execute(f"load {suite}")
        except duckdb.Error:
            con.execute(f"install {suite}")
            con.execute(f"load {suite}")


def load_tpc_queries(suite, scratch):
    con = rewrite_data.connect(":memory:")
    try:
        load_tpc_ext(con, suite, scratch)
        rows = con.execute(f"select query_nr, query from {suite}_queries() order by query_nr").fetchall()
    finally:
        con.close()
    out = []
    for nr, sql in rows:
        clean = re.sub(r"^--.*\n", "", sql, flags=re.M).strip().rstrip(";")
        # Match tests/rewrites/data.py: skip multi-statement query bodies if any; take first or keep as-is
        out.append((f"{nr:02d}", clean))
    return out


def make_tpc_warehouse(suite, bin_path, folder, scratch, scale=0.01):
    folder = pathlib.Path(folder)
    stamp = folder / ".stamp"
    if stamp.exists() and stamp.read_text().strip() == f"{suite}:{scale}":
        tables = sorted(p.name for p in folder.iterdir() if p.is_dir() and (p / "metadata").is_dir())
        return tables
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True, exist_ok=True)
    pq_dir = folder / "_pq"
    pq_dir.mkdir(parents=True, exist_ok=True)
    con = rewrite_data.connect(":memory:")
    load_tpc_ext(con, suite, scratch)
    con.execute(f"call {'dbgen' if suite == 'tpch' else 'dsdgen'}(sf = {scale})")
    tables = [r[0] for r in con.execute("select table_name from duckdb_tables() order by 1").fetchall()]
    for name in tables:
        out_pq = pq_dir / f"{name}.parquet"
        con.execute(f"copy (from {name}) to '{out_pq}' (format parquet)")
    con.close()
    conn = open_conn(bin_path, folder)
    try:
        for name in tables:
            out_pq = pq_dir / f"{name}.parquet"
            conn.execute(f"create table {name} as select * from '{out_pq}'")
    finally:
        conn.close()
    shutil.rmtree(pq_dir, ignore_errors=True)
    stamp.write_text(f"{suite}:{scale}\n")
    return tables


def link_tables(src_folder, dst_folder, table_names):
    dst = pathlib.Path(dst_folder)
    if dst.exists():
        shutil.rmtree(dst)
    dst.mkdir(parents=True, exist_ok=True)
    src = pathlib.Path(src_folder)
    for t in table_names:
        os.symlink(str(src / t), str(dst / t))


def _norm_val(v):
    if isinstance(v, float):
        if math.isnan(v):
            return ("nan",)
        if math.isinf(v):
            return ("inf", v > 0)
        if abs(v) < 1e-9:
            return ("flt", 0.0)
        return ("flt", float(f"{v:.7g}"))
    if isinstance(v, (list, tuple)):
        return tuple(_norm_val(x) for x in v)
    if isinstance(v, dict):
        return tuple(sorted((str(k), _norm_val(val)) for k, val in v.items()))
    return v


def normalize_rows(rows):
    """Normalize Arrow-decoded Python rows with tolerant float rounding for multiset comparison."""
    out = collections.Counter()
    for r in rows:
        nr = norm_row(r)
        out[tuple(_norm_val(x) for x in nr)] += 1
    return out


def open_conn(bin_path, folder):
    os.environ["ICEBLOOD_BINARY"] = bin_path
    return Connection(["--no-init", "--folder", str(folder), "--workers", "4"])


def run_query(conn, sql):
    try:
        cur = conn.execute(sql)
        rows = cur.fetchall()
        return ("ok", rows)
    except Exception as e:
        return ("err", str(e))


def build_splits(tables, facts):
    """Return list of (label, assignment_dict) mapping each table -> 'local' | 's1' | 's2'."""
    splits = []
    # 1. Facts remote (split across s1/s2), dims local
    fact_list = sorted(t for t in tables if t in facts)
    a1 = {}
    for idx, t in enumerate(fact_list):
        a1[t] = "s1" if idx % 2 == 0 else "s2"
    for t in tables:
        a1.setdefault(t, "local")
    splits.append(("facts-remote", a1))

    # 2. Reverse: dims remote (split across s1/s2), facts local
    dim_list = sorted(t for t in tables if t not in facts)
    a2 = {}
    for idx, t in enumerate(dim_list):
        a2[t] = "s1" if idx % 2 == 0 else "s2"
    for t in tables:
        a2.setdefault(t, "local")
    splits.append(("dims-remote", a2))

    # 3. Fixed random splits across 5 seeds
    for seed in range(1, 6):
        rng = random.Random(1000 * seed + len(tables))
        a = {}
        for t in tables:
            a[t] = rng.choice(["local", "s1", "s2"])
        # Ensure all 3 locations hold at least one table when >= 3 tables
        if len(tables) >= 3:
            order = list(tables)
            rng.shuffle(order)
            a[order[0]] = "local"
            a[order[1]] = "s1"
            a[order[2]] = "s2"
        splits.append((f"rand-seed-{seed}", a))
    return splits


def run_tpc_suite(suite, bin_path, scratch, scale=0.01):
    print(f"== {suite.upper()} (SF {scale}) across local + 2 servers", flush=True)
    all_wh = scratch / f"{suite}_all"
    tables = make_tpc_warehouse(suite, bin_path, all_wh, scratch, scale)
    queries = load_tpc_queries(suite, scratch)

    # Baseline: all-local
    base_conn = open_conn(bin_path, all_wh)
    baseline = {}
    try:
        for qname, sql in queries:
            status, res = run_query(base_conn, sql)
            if status != "ok":
                check(f"{suite} baseline Q{qname}", False, res)
                return
            baseline[qname] = normalize_rows(res)
    finally:
        base_conn.close()
    print(f"  baseline: {len(queries)} queries cached", flush=True)

    # Start 2 servers sharing the read-only tables (each split creates symlinks in its own local dir
    # ONLY for local tables, and temp views pointing to s1/s2 for remote tables).
    s1 = start_server(bin_path, all_wh, f"{suite}_s1")
    s2 = start_server(bin_path, all_wh, f"{suite}_s2")
    try:
        facts = TPCH_FACTS if suite == "tpch" else TPCDS_FACTS
        splits = build_splits(tables, facts)
        for label, assign in splits:
            local_tables = [t for t, loc in assign.items() if loc == "local"]
            split_local = scratch / f"{suite}_local_{label}"
            link_tables(all_wh, split_local, local_tables)
            conn = open_conn(bin_path, split_local)
            mismatches = []
            saw_remote = False
            try:
                conn.execute(f"ATTACH 'http://127.0.0.1:{s1['port']}' AS s1 (TYPE iceblood)")
                conn.execute(f"ATTACH 'http://127.0.0.1:{s2['port']}' AS s2 (TYPE iceblood)")
                for t, loc in sorted(assign.items()):
                    if loc in ("s1", "s2"):
                        conn.execute(f"CREATE TEMP VIEW {t} AS SELECT * FROM {loc}.{t}")
                # Confirm EXPLAIN uses REMOTE fragments on a query touching a remote table
                for qname, sql in queries[:3]:
                    st_e, res_e = run_query(conn, f"EXPLAIN {sql}")
                    if st_e == "ok":
                        txt = "\n".join(str(c) for r in res_e for c in r)
                        if "REMOTE s1:" in txt or "REMOTE s2:" in txt or "Remote Query" in txt:
                            saw_remote = True
                            break
                for qname, sql in queries:
                    status, res = run_query(conn, sql)
                    if status != "ok":
                        mismatches.append((qname, f"error: {res[:200]}"))
                        continue
                    got = normalize_rows(res)
                    want = baseline[qname]
                    if got != want:
                        only_want = list((want - got).items())[:2]
                        only_got = list((got - want).items())[:2]
                        mismatches.append((qname, f"want {sum(want.values())} rows, got {sum(got.values())}; -want={only_want} +got={only_got}"))
            finally:
                conn.close()
                shutil.rmtree(split_local, ignore_errors=True)
            check(
                f"{suite} [{label}] ({len(queries)} queries, remote_plan={saw_remote})",
                saw_remote and len(mismatches) == 0,
                mismatches[:3],
            )
    finally:
        stop_server(s1)
        stop_server(s2)


def make_random_db(rng, db_idx, scratch):
    """Create 3-4 small Iceberg tables split across local, s1, and s2 using tests/oracles/tables.py types."""
    theme = rng.choice([None, None, None] + THEMES)
    # Exclude interval from server-split tables only? No, include all types that iceblood tables support!
    n_tables = rng.choice([3, 4])
    locs = ["local", "s1", "s2"]
    if n_tables == 4:
        locs.append(rng.choice(["local", "s1", "s2"]))
    rng.shuffle(locs)

    all_dir = scratch / f"rand_db_{db_idx}_all"
    loc_dir = scratch / f"rand_db_{db_idx}_local"
    s1_dir = scratch / f"rand_db_{db_idx}_s1"
    s2_dir = scratch / f"rand_db_{db_idx}_s2"
    for d in (all_dir, loc_dir, s1_dir, s2_dir):
        if d.exists():
            shutil.rmtree(d)
        d.mkdir(parents=True, exist_ok=True)

    setup_all = []
    setup_by = {"local": [], "s1": [], "s2": []}
    tables_all = []
    tables_split = []

    for i in range(n_tables):
        n = rng.choice([0, 1, 2, 5, 12, 30, 80])
        types = COMMON if rng.random() < 0.5 else list(KINDS)
        if theme and rng.random() < 0.8:
            types = theme
        cols = [("id", "integer")] + [(f"c{j}", rng.choice(types)) for j in range(rng.choice([1, 2, 3, 4]))]
        made = [list(range(n))]
        for _, t in cols[1:]:
            nulls = rng.choice([0, 0, 0.1, 0.4, 1.0 if rng.random() < 0.15 else 0.1])
            pool = [of_type(rng, t) for _ in range(rng.choice([1, 2, 4, 12, 50]))]
            made.append([None if rng.random() < nulls else rng.choice(pool) for _ in range(n)])
        rows = [dict(zip([c for c, _ in cols], x)) for x in zip(*made)]
        name = f"t{i}"
        spec = ", ".join(f"{c} {t}" for c, t in cols)
        stmts = [f"create table {name} ({spec})"]
        if rows:
            vals = ", ".join(
                "(" + ", ".join(literal(r[c], None if KINDS[t] in ("int", "str", "bool") else t) for c, t in cols) + ")"
                for r in rows
            )
            stmts.append(f"insert into {name} values {vals}")
        setup_all.extend(stmts)
        loc = locs[i]
        setup_by[loc].extend(stmts)
        tables_all.append(Table(name, name, cols, rows, len(rows), "iceberg"))
        qname = name if loc == "local" else f"{loc}.{name}"
        tables_split.append(Table(name, qname, cols, rows, len(rows), f"iceberg:{loc}"))

    return all_dir, loc_dir, s1_dir, s2_dir, setup_all, setup_by, tables_all, tables_split


def seed_folder(bin_path, folder, stmts):
    if not stmts:
        return
    conn = open_conn(bin_path, folder)
    try:
        for st in stmts:
            conn.execute(st)
    finally:
        conn.close()


def run_random_queries(bin_path, scratch, total=200):
    print(f"== Random queries ({total} from tests/oracles/queries.py) across local + 2 servers", flush=True)
    n_dbs = 10
    per_db = total // n_dbs
    passed = 0
    mismatches = []
    # Seed deterministically so failures are 100% reproducible.
    rng = random.Random(20261230)

    for db_idx in range(n_dbs):
        all_dir, loc_dir, s1_dir, s2_dir, setup_all, setup_by, tables_all, tables_split = make_random_db(rng, db_idx, scratch)
        seed_folder(bin_path, all_dir, setup_all)
        seed_folder(bin_path, loc_dir, setup_by["local"])
        seed_folder(bin_path, s1_dir, setup_by["s1"])
        seed_folder(bin_path, s2_dir, setup_by["s2"])

        s1 = start_server(bin_path, s1_dir, f"rand_s1_{db_idx}")
        s2 = start_server(bin_path, s2_dir, f"rand_s2_{db_idx}")
        c_all = open_conn(bin_path, all_dir)
        c_mix = open_conn(bin_path, loc_dir)
        try:
            c_mix.execute(f"ATTACH 'http://127.0.0.1:{s1['port']}' AS s1 (TYPE iceblood)")
            c_mix.execute(f"ATTACH 'http://127.0.0.1:{s2['port']}' AS s2 (TYPE iceblood)")

            # Map bare table name -> split qualified name (s1.t1 / s2.t2 / t0)
            # Generate queries using Maker on tables_all, then rewrite table references cleanly via tables_split!
            q_seed = 50000 + db_idx * 1000
            for qi in range(per_db):
                qrng_a = random.Random(q_seed + qi)
                qrng_b = random.Random(q_seed + qi)
                depth = qrng_a.choice([0, 1, 2])
                _ = qrng_b.choice([0, 1, 2])
                sql_all = Maker(qrng_a, tables_all).query(depth).sql()
                sql_mix = Maker(qrng_b, tables_split).query(depth).sql()

                st_a, res_a = run_query(c_all, sql_all)
                st_b, res_b = run_query(c_mix, sql_mix)
                if st_a != st_b:
                    mismatches.append((f"db{db_idx}/q{qi}", f"status mismatch all={st_a} ({str(res_a)[:160]}) vs mix={st_b} ({str(res_b)[:160]})", sql_mix[:260]))
                    continue
                if st_a == "ok":
                    ba = normalize_rows(res_a)
                    bb = normalize_rows(res_b)
                    if ba != bb:
                        only_a = list((ba - bb).items())[:2]
                        only_b = list((bb - ba).items())[:2]
                        mismatches.append((f"db{db_idx}/q{qi}", f"rows differ all={sum(ba.values())} vs mix={sum(bb.values())} -all={only_a} +mix={only_b}", sql_mix[:260]))
                        continue
                passed += 1
        finally:
            c_all.close()
            c_mix.close()
            stop_server(s1)
            stop_server(s2)
            for d in (all_dir, loc_dir, s1_dir, s2_dir):
                shutil.rmtree(d, ignore_errors=True)

    check(
        f"200 random queries (tests/oracles/queries.py) match all-local ({passed}/{total})",
        len(mismatches) == 0 and passed == total,
        mismatches[:5],
    )


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("binary", help="Path to iceblood binary")
    ap.add_argument("--dir", help="Scratch directory (defaults to a temporary directory)")
    ap.add_argument("--scale", type=float, default=0.01, help="TPC-H / TPC-DS scale factor (default 0.01)")
    ap.add_argument("--random", type=int, default=200, help="Number of random queries (default 200)")
    args = ap.parse_args()

    bin_path = os.path.abspath(args.binary)
    owned_tmp = args.dir is None
    scratch = pathlib.Path(args.dir) if args.dir else pathlib.Path(tempfile.mkdtemp(prefix="iceblood-mixed-"))
    scratch.mkdir(parents=True, exist_ok=True)
    try:
        run_tpc_suite("tpch", bin_path, scratch, args.scale)
        run_tpc_suite("tpcds", bin_path, scratch, args.scale)
        run_random_queries(bin_path, scratch, args.random)
    finally:
        cleanup_all()
        if owned_tmp:
            shutil.rmtree(scratch, ignore_errors=True)

    if FAILED:
        print(f"FAILED: {FAILED} check(s) failed", flush=True)
        sys.exit(1)
    print("all passed", flush=True)


if __name__ == "__main__":
    main()
