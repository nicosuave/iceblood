"""Times small single-row INSERTs across many statements beside DuckDB 2.0.1, checking by ratios that per-statement cost does not grow.

    many_statements.py ICEBLOOD [N]

Runs three workloads of `INSERT INTO e VALUES (i, 'x')` into `(a BIGINT, b VARCHAR)`:
  1. Folder table, autocommit (N statements, default 1500, in 6 blocks of N/6).
  2. Folder table, one transaction BEGIN .. COMMIT (N statements, in 6 blocks of N/6).
  3. Local REST catalog (rest_catalog.py), one transaction BEGIN .. COMMIT (min(N, 800) statements, in 4 blocks).

Prints per-block mean ms/statement for Iceblood and DuckDB (plus COMMIT time), compares all rows at the end,
verifies PyIceberg reads the Iceberg tables, and asserts ratio-based growth bounds.
"""

import os
import pathlib
import socket
import statistics
import subprocess
import sys
import tempfile
import time

import duckdb
import duckdb_ext_dir
from pyiceberg.catalog import load_catalog
from pyiceberg.table import StaticTable

ICE = os.path.abspath(sys.argv[1])
N = int(sys.argv[2]) if len(sys.argv) > 2 else 1500
N_FOLDER = max(6, (N // 6) * 6)
N_REST = max(4, (min(N, 800) // 4) * 4)

os.environ["ICEBLOOD_BINARY"] = ICE
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "python" / "src"))
import iceblood  # noqa: E402

HERE = pathlib.Path(__file__).resolve().parent


def block_means(times, blocks):
    size = len(times) // blocks
    return [sum(times[i * size : (i + 1) * size]) / size for i in range(blocks)]


def block_medians(times, blocks):
    size = len(times) // blocks
    return [statistics.median(times[i * size : (i + 1) * size]) for i in range(blocks)]


def fmt(vals):
    return ", ".join(f"{v:.2f}" for v in vals)


def run_ice_folder(folder, n, in_tx):
    conn = iceblood.connect(folder=folder, init=False, workers=2)
    conn.execute("CREATE TABLE e (a BIGINT, b VARCHAR)")
    times = []
    if in_tx:
        conn.execute("BEGIN")
    for i in range(n):
        t0 = time.perf_counter()
        conn.execute(f"INSERT INTO e VALUES ({i}, 'x')")
        times.append((time.perf_counter() - t0) * 1000.0)
    commit_ms = 0.0
    if in_tx:
        t0 = time.perf_counter()
        conn.execute("COMMIT")
        commit_ms = (time.perf_counter() - t0) * 1000.0
    rows = conn.execute("SELECT a, b FROM e ORDER BY a").fetchall()
    conn.close()
    return times, commit_ms, rows


def run_duck_file(path, n, in_tx):
    db = duckdb.connect(path)
    db.execute("CREATE TABLE e (a BIGINT, b VARCHAR)")
    times = []
    if in_tx:
        db.execute("BEGIN")
    for i in range(n):
        t0 = time.perf_counter()
        db.execute(f"INSERT INTO e VALUES ({i}, 'x')")
        times.append((time.perf_counter() - t0) * 1000.0)
    commit_ms = 0.0
    if in_tx:
        t0 = time.perf_counter()
        db.execute("COMMIT")
        commit_ms = (time.perf_counter() - t0) * 1000.0
    rows = db.execute("SELECT a, b FROM e ORDER BY a").fetchall()
    db.close()
    return times, commit_ms, rows


def wait_port(port):
    for _ in range(100):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                return
        except OSError:
            time.sleep(0.05)
    raise RuntimeError(f"rest_catalog did not listen on {port}")


def start_rest(folder):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    proc = subprocess.Popen(
        [sys.executable, str(HERE / "rest_catalog.py"), str(port), folder, "lake"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    wait_port(port)
    return proc, f"http://127.0.0.1:{port}"


def run_ice_rest(uri, n):
    conn = iceblood.connect(folder=None, init=False, workers=2)
    conn.execute(f"ATTACH 'lake' AS c (TYPE ICEBERG, URI '{uri}', AUTHORIZATION_TYPE 'none')")
    conn.execute("CREATE TABLE c.default.e_ice (a BIGINT, b VARCHAR)")
    times = []
    conn.execute("BEGIN")
    for i in range(n):
        t0 = time.perf_counter()
        conn.execute(f"INSERT INTO c.default.e_ice VALUES ({i}, 'x')")
        times.append((time.perf_counter() - t0) * 1000.0)
    t0 = time.perf_counter()
    conn.execute("COMMIT")
    commit_ms = (time.perf_counter() - t0) * 1000.0
    rows = conn.execute("SELECT a, b FROM c.default.e_ice ORDER BY a").fetchall()
    conn.close()
    return times, commit_ms, rows


def run_duck_rest(uri, n):
    db = duckdb_ext_dir.connect()
    db.execute(f"ATTACH 'lake' AS c (TYPE ICEBERG, ENDPOINT '{uri}', AUTHORIZATION_TYPE 'none')")
    db.execute("CREATE TABLE c.default.e_duck (a BIGINT, b VARCHAR)")
    times = []
    db.execute("BEGIN")
    for i in range(n):
        t0 = time.perf_counter()
        db.execute(f"INSERT INTO c.default.e_duck VALUES ({i}, 'x')")
        times.append((time.perf_counter() - t0) * 1000.0)
    t0 = time.perf_counter()
    db.execute("COMMIT")
    commit_ms = (time.perf_counter() - t0) * 1000.0
    rows = db.execute("SELECT a, b FROM c.default.e_duck ORDER BY a").fetchall()
    db.close()
    return times, commit_ms, rows


def check_pyiceberg_folder(folder, want):
    v = int(open(f"{folder}/e/metadata/version-hint.text").read().strip())
    meta = f"{folder}/e/metadata/v{v}.metadata.json"
    tbl = StaticTable.from_metadata(meta).scan().to_arrow()
    got = sorted(zip(tbl["a"].to_pylist(), tbl["b"].to_pylist()))
    assert got == want, f"PyIceberg folder mismatch: {len(got)} vs {len(want)}"


def main():
    print(f"many_statements: N_folder={N_FOLDER} (6 blocks of {N_FOLDER // 6}), N_rest={N_REST} (4 blocks of {N_REST // 4}), duckdb={duckdb.__version__}", flush=True)
    with tempfile.TemporaryDirectory(prefix="many-stmts-") as tmp:
        # 1. Folder autocommit
        f_auto = os.path.join(tmp, "folder_auto")
        os.makedirs(f_auto)
        ice_auto, _, ice_auto_rows = run_ice_folder(f_auto, N_FOLDER, in_tx=False)
        duck_auto, _, duck_auto_rows = run_duck_file(os.path.join(tmp, "duck_auto.db"), N_FOLDER, in_tx=False)
        assert ice_auto_rows == duck_auto_rows, f"autocommit rows differ: {len(ice_auto_rows)} vs {len(duck_auto_rows)}"
        check_pyiceberg_folder(f_auto, duck_auto_rows)
        ia, ia_med = block_means(ice_auto, 6), block_medians(ice_auto, 6)
        da = block_means(duck_auto, 6)
        auto_ratio = ia_med[-1] / ia_med[0]
        print(
            f"folder autocommit | iceblood mean: [{fmt(ia)}] ms  med: [{fmt(ia_med)}] ms (last/first={auto_ratio:.2f}x) | duckdb: [{fmt(da)}] ms",
            flush=True,
        )

        # 2. Folder transaction
        f_tx = os.path.join(tmp, "folder_tx")
        os.makedirs(f_tx)
        ice_tx, ice_tx_commit, ice_tx_rows = run_ice_folder(f_tx, N_FOLDER, in_tx=True)
        duck_tx, duck_tx_commit, duck_tx_rows = run_duck_file(os.path.join(tmp, "duck_tx.db"), N_FOLDER, in_tx=True)
        assert ice_tx_rows == duck_tx_rows, f"folder tx rows differ: {len(ice_tx_rows)} vs {len(duck_tx_rows)}"
        check_pyiceberg_folder(f_tx, duck_tx_rows)
        it, it_med = block_means(ice_tx, 6), block_medians(ice_tx, 6)
        dt = block_means(duck_tx, 6)
        tx_ratio = it_med[-1] / it_med[0]
        print(
            f"folder tx         | iceblood mean: [{fmt(it)}] ms  med: [{fmt(it_med)}] ms (last/first={tx_ratio:.2f}x, commit={ice_tx_commit:.1f} ms) | duckdb: [{fmt(dt)}] ms (commit={duck_tx_commit:.1f} ms)",
            flush=True,
        )

        # 3. REST catalog transaction
        f_rest = os.path.join(tmp, "rest")
        os.makedirs(f_rest)
        proc, uri = start_rest(f_rest)
        try:
            ice_r, ice_r_commit, ice_r_rows = run_ice_rest(uri, N_REST)
            duck_r, duck_r_commit, duck_r_rows = run_duck_rest(uri, N_REST)
            assert ice_r_rows == duck_r_rows, f"rest tx rows differ: {len(ice_r_rows)} vs {len(duck_r_rows)}"
            cat = load_catalog("c", type="rest", uri=uri)
            tbl = cat.load_table("default.e_ice").scan().to_arrow()
            got = sorted(zip(tbl["a"].to_pylist(), tbl["b"].to_pylist()))
            assert got == duck_r_rows, f"PyIceberg rest mismatch: {len(got)} vs {len(duck_r_rows)}"
            ir, ir_med = block_means(ice_r, 4), block_medians(ice_r, 4)
            dr = block_means(duck_r, 4)
            rest_ratio = ir_med[-1] / ir_med[0]
            print(
                f"rest tx           | iceblood mean: [{fmt(ir)}] ms  med: [{fmt(ir_med)}] ms (last/first={rest_ratio:.2f}x, commit={ice_r_commit:.1f} ms) | duckdb: [{fmt(dr)}] ms (commit={duck_r_commit:.1f} ms)",
                flush=True,
            )
        finally:
            proc.terminate()
            proc.wait(timeout=10)

        # Ratio-based checks on block medians resist single-statement OS jitter while catching O(N) growth.
        assert tx_ratio <= 1.5, f"folder tx cost grew: last/first={tx_ratio:.2f}x med={it_med} mean={it}"
        assert rest_ratio <= 1.5, f"rest tx cost grew: last/first={rest_ratio:.2f}x med={ir_med} mean={ir}"
        assert auto_ratio <= 2.0, f"folder autocommit cost grew too fast: last/first={auto_ratio:.2f}x med={ia_med} mean={ia}"
        print("OK: rows match DuckDB and PyIceberg, per-statement ratios within bounds", flush=True)


if __name__ == "__main__":
    main()
