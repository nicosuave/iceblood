"""Exercise a built driver against Apache's C ABI and optionally through its Python driver manager."""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from run import free_port, servers, start

HERE = Path(__file__).resolve().parent
# Apache Arrow ADBC 1.13.0, the same release as the Python driver manager in requirements.txt.
COMMIT = "1f9f5540dbcb695c540dfcdafeea421c7d94adb1"
SHA256 = "b6ce3eb8394d4877af1693654d34bc11648a2dfb1f0eacc0c47d062ca69feb71"


def build_probe(folder, header):
    if not header:
        header = folder / "adbc.h"
        url = f"https://raw.githubusercontent.com/apache/arrow-adbc/{COMMIT}/c/include/arrow-adbc/adbc.h"
        subprocess.run(["curl", "-fsSL", "--retry", "4", "-o", header, url], check=True)
    if hashlib.sha256(header.read_bytes()).hexdigest() != SHA256:
        raise ValueError("unexpected Apache ADBC header")
    binary = folder / ("check_abi.exe" if sys.platform == "win32" else "check_abi")
    libs = ["-ldl"] if sys.platform.startswith("linux") else []
    subprocess.run(["clang", "-std=c11", "-I", header.parent, HERE / "check_abi.c", "-o", binary, *libs], check=True)
    return binary


def check_manager(driver, url, iceblood):
    import adbc_driver_manager.dbapi as dbapi

    database = {"uri": url, "adbc.iceblood.max_streams": "1", "adbc.iceblood.compression": "zstd",
                "adbc.telemetry.trace_parent": "00-0af7651916cd43dd8448eb211c80319c-b7ad6b7169203331-01"}
    overrides = {"adbc.iceblood.max_streams": "8", "adbc.iceblood.compression": "auto", "adbc.telemetry.trace_parent": ""}
    with dbapi.connect(driver=str(driver), db_kwargs=database, conn_kwargs=overrides, autocommit=True) as conn:
        for key, value in overrides.items():
            assert conn.adbc_connection.get_option(key) == value, key
        with conn.cursor() as cursor:
            cursor.execute("select ?::bigint + 1 as n, 'ok' as s", [41])
            result = cursor.fetch_arrow_table()
    # The array belongs to the caller after the statement, stream, and connection close.
    result.validate(full=True)
    assert result.to_pylist() == [{"n": 42, "s": "ok"}]

    for own_process in ({}, {"adbc.iceblood.engine": str(iceblood)}):
        with dbapi.connect(driver=str(driver), db_kwargs={"adbc.iceblood.init": "none", **own_process}, autocommit=True) as conn:
            with conn.cursor() as cursor:
                cursor.execute("select 42 as n")
                local = cursor.fetch_arrow_table()
        local.validate(full=True)
        assert local.to_pylist() == [{"n": 42}]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("driver", type=Path)
    parser.add_argument("iceblood", type=Path)
    parser.add_argument("--header", type=Path, help="local copy of the pinned adbc.h")
    parser.add_argument("--manager", action="store_true", help="also query through adbc_driver_manager and PyArrow")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as name:
        folder = Path(name)
        probe = build_probe(folder, args.header)
        port = free_port()
        address = f"127.0.0.1:{port}"
        try:
            start([args.iceblood.resolve(), "serve", "--listen", address], port)
            url = f"http://{address}"
            subprocess.run([probe, args.driver.resolve(), url, args.iceblood.resolve()], check=True, timeout=60)
            if args.manager:
                check_manager(args.driver.resolve(), url, args.iceblood.resolve())
                subprocess.run([sys.executable, HERE / "check_results.py", url], check=True, timeout=60,
                               env={**os.environ, "ICEBLOOD_ADBC": str(args.driver.resolve())})
        finally:
            for server in servers:
                server.terminate()
                server.wait()


if __name__ == "__main__":
    main()
