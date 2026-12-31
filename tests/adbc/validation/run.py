"""Runs the validation suite of the ADBC Driver Foundry on the driver, and writes the driver's page for their site, iceblood.md, into FOLDER.

    blood build pkg/adbc --emit cdylib -o libadbc_driver_iceblood.so
    blood build iceblood.main -o iceblood
    pip install -r tests/adbc/validation/requirements.txt
    python tests/adbc/validation/run.py [--driver FILE] [--iceblood FILE] [--pages FOLDER] [pytest's arguments]

With --iceblood, the suite runs a second time against a server of that program, through `uri`. The page is about the first run.
Takes a few seconds and exits with 1 if a test fails. No page is written then.
"""
import argparse
import contextlib
import os
import pathlib
import socket
import subprocess
import sys
import tempfile
import time

HERE = pathlib.Path(__file__).resolve().parent


def run_suite(report, rest, **env):
    print("over uri" if env else "in process", flush=True)
    return subprocess.run([sys.executable, "-m", "pytest", "-p", "no:cacheprovider", f"--junit-xml={report}", "-q", "-rfE", "--tb=short", "suite", *rest], cwd=HERE, env={**os.environ, **env}).returncode


@contextlib.contextmanager
def served(program, folder):
    """The address of a server that takes writes, over an empty folder."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    (folder / "served").mkdir()
    server = subprocess.Popen([program, "serve", "--allow-writes", "--no-init", "--folder", folder / "served", "--listen", f"127.0.0.1:{port}"])
    try:
        for _ in range(100):
            with socket.socket() as s:
                if server.poll() is not None or s.connect_ex(("127.0.0.1", port)) == 0:
                    break
            time.sleep(0.1)
        yield f"http://127.0.0.1:{port}"
    finally:
        server.terminate()
        server.wait()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--driver", type=pathlib.Path, default="libadbc_driver_iceblood.so")
    p.add_argument("--pages", type=pathlib.Path)
    p.add_argument("--iceblood", type=pathlib.Path, help="run it over uri too, against a server of this program")
    a, rest = p.parse_known_args()
    os.environ["ICEBLOOD_ADBC"] = str(a.driver.resolve())
    with tempfile.TemporaryDirectory(prefix="iceblood-validation-") as folder:
        report = pathlib.Path(folder) / "report.xml"
        failed = run_suite(report, rest)
        if a.iceblood:
            with served(a.iceblood.resolve(), pathlib.Path(folder)) as url:
                failed |= run_suite(pathlib.Path(folder) / "uri.xml", rest, ICEBLOOD_URL=url)
        if failed or not a.pages:
            sys.exit(failed)
        sys.path.insert(0, str(HERE))
        from adbc_drivers_validation import generate_documentation
        from suite.iceblood import get_quirks

        generate_documentation.generate("iceblood", get_quirks, [("iceblood", "iceblood")], [report], HERE / "iceblood.md", a.pages.resolve())


if __name__ == "__main__":
    main()
