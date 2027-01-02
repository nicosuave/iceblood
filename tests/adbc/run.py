"""Runs every check of the ADBC driver. Each part's servers are started and stopped here.

    blood build iceblood.main -o iceblood
    packaging/driver.sh libadbc_driver_iceblood.so
    pip install -r tests/adbc/requirements.txt
    python tests/adbc/run.py [--driver FILE] [--iceblood FILE] [--damaged SECONDS]

Needs openssl on the PATH. Takes about two minutes and exits with 1 if a check fails.
"""
import argparse
import os
import pathlib
import socket
import subprocess
import sys
import tempfile
import time

HERE = pathlib.Path(__file__).resolve().parent
servers, failed = [], []


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start(command, port, **env):
    servers.append(subprocess.Popen(command, env={**os.environ, **env}))
    for _ in range(100):
        if servers[-1].poll() is not None:
            break
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", port)) == 0:
                return port
        time.sleep(0.1)
    sys.exit(f"didn't start: {' '.join(map(str, command))}")


def standin(*files, **env):
    port = free_port()
    return start([sys.executable, HERE / "standin.py", str(port), *files], port, **env)


def run(script, *arguments):
    print(f"\n== {script}", flush=True)
    if subprocess.run([sys.executable, HERE / script, *map(str, arguments)]).returncode:
        failed.append(script)


def certificates(folder):
    """A CA and a certificate for localhost that it signed."""
    def openssl(*arguments):
        subprocess.run(["openssl", *arguments], cwd=folder, check=True, capture_output=True)

    key = ["-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes"]
    (folder / "leaf.ext").write_text("subjectAltName=DNS:localhost,IP:127.0.0.1\nbasicConstraints=CA:FALSE\nextendedKeyUsage=serverAuth\nkeyUsage=digitalSignature\n")
    openssl("req", "-x509", *key, "-keyout", "ca.key", "-out", "ca.pem", "-days", "2", "-subj", "/CN=iceblood checks", "-addext", "keyUsage=critical,keyCertSign")
    openssl("req", *key, "-keyout", "leaf.key", "-out", "leaf.csr", "-subj", "/CN=localhost")
    openssl("x509", "-req", "-in", "leaf.csr", "-CA", "ca.pem", "-CAkey", "ca.key", "-CAcreateserial", "-days", "2", "-extfile", "leaf.ext", "-out", "leaf.pem")
    return folder / "ca.pem", folder / "leaf.pem", folder / "leaf.key"


def main():
    options = argparse.ArgumentParser()
    options.add_argument("--driver", default="libadbc_driver_iceblood.so")
    options.add_argument("--iceblood", default="iceblood")
    options.add_argument("--damaged", default="20", help="seconds of damaged results")
    chosen = options.parse_args()
    os.environ["ICEBLOOD_ADBC"] = os.path.abspath(chosen.driver)
    with tempfile.TemporaryDirectory() as name:
        folder = pathlib.Path(name)
        try:
            ca, certificate, key = certificates(folder)
            url = f"http://127.0.0.1:{standin()}"
            run("check_driver.py", url)
            run("check_binding.py", url)
            run("check_leaks.py", url)
            run("check_damaged.py", url, chosen.damaged)
            run("check_hostile.py")
            run("check_lost_responses.py")
            run("check_cancel.py")
            run("check_old_server.py", f"http://127.0.0.1:{standin(STANDIN_OLD='1')}")
            run("check_tls.py", f"https://localhost:{standin(certificate, key, STANDIN_TOKEN='sesame')}", ca)

            subprocess.run([sys.executable, HERE / "make_tables.py", folder], check=True)
            serve = [os.path.abspath(chosen.iceblood), "serve", "--folder", folder / "warehouse", "--listen"]
            port = free_port()
            url = f"http://127.0.0.1:{start([*serve, f'127.0.0.1:{port}'], port)}"
            run("check_results.py", url)
            run("check_server.py", url, folder)
            run("check_parameters.py", url, folder)
            (folder / "changing").mkdir()
            port = free_port()
            changing = [serve[0], "serve", "--allow-writes", "--folder", folder / "changing", "--listen", f"127.0.0.1:{port}"]
            writable = f"http://127.0.0.1:{start(changing, port)}"
            run("check_transactions.py", writable, url)
            run("check_attached.py", writable, url)
            run("check_ingest.py", writable, url)
            port = free_port()
            start([*serve, f"127.0.0.1:{port}", "--cert", certificate, "--key", key], port, ICEBLOOD_TOKEN="sesame")
            run("check_tls.py", f"https://localhost:{port}", ca, "select * from items")
            run("check_inside.py")
            run("check_local.py", os.path.abspath(chosen.iceblood))
        finally:
            for s in servers:
                s.terminate()
            for s in servers:
                s.wait()
    print(f"\nfailed: {', '.join(failed)}" if failed else "\neverything passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
