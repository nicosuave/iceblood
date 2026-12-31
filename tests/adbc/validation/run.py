"""Runs the validation suite of the ADBC Driver Foundry on the driver, and writes the driver's page for their site, iceblood.md, into FOLDER.

    blood build pkg/adbc --emit cdylib -o libadbc_driver_iceblood.so
    pip install -r tests/adbc/validation/requirements.txt
    python tests/adbc/validation/run.py [--driver FILE] [--pages FOLDER] [pytest's arguments]

Takes a few seconds and exits with 1 if a test fails. No page is written then.
"""
import argparse
import os
import pathlib
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--driver", type=pathlib.Path, default="libadbc_driver_iceblood.so")
    p.add_argument("--pages", type=pathlib.Path)
    a, rest = p.parse_known_args()
    os.environ["ICEBLOOD_ADBC"] = str(a.driver.resolve())
    with tempfile.TemporaryDirectory(prefix="iceblood-validation-") as folder:
        report = pathlib.Path(folder) / "report.xml"
        done = subprocess.run([sys.executable, "-m", "pytest", "-p", "no:cacheprovider", f"--junit-xml={report}", "-q", "-rfE", "--tb=short", "suite", *rest], cwd=HERE)
        if done.returncode or not a.pages:
            sys.exit(done.returncode)
        sys.path.insert(0, str(HERE))
        from adbc_drivers_validation import generate_documentation
        from suite.iceblood import get_quirks

        generate_documentation.generate("iceblood", get_quirks, [("iceblood", "iceblood")], [report], HERE / "iceblood.md", a.pages.resolve())


if __name__ == "__main__":
    main()
