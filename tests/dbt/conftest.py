"""What dbt's adapter tests build in: a REST catalog, a folder, or a server in front of the catalog. See README.md."""

import os
import pathlib
import socket
import subprocess
import sys
import time

import pytest
import yaml

pytest_plugins = ["dbt.tests.fixtures.project"]
WRITES = pathlib.Path(__file__).parent.parent / "writes"
os.environ["DBT_SEND_ANONYMOUS_USAGE_STATS"] = "false"


def pytest_addoption(parser):
    parser.addoption("--engine", required=True, help="the iceblood binary")
    parser.addoption("--on", default="catalog", choices=["catalog", "folder", "server"])
    parser.addoption("--target", help="instead of --on: a YAML file with the part of a profile that says where the tables are")


def pytest_configure(config):
    os.environ["ICEBLOOD_BINARY"] = os.path.abspath(config.getoption("--engine"))
    os.environ["DBT_TESTS_ON"] = "" if config.getoption("--target") else config.getoption("--on")


def pytest_collection_modifyitems(config, items):
    if config.getoption("--on") == "server":
        for item in items:
            if "ContractSqlHeader" in item.nodeid:
                item.add_marker(pytest.mark.skip(reason="a server has no SET"))


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def started(command, port, log):
    process = subprocess.Popen(command, stdout=log, stderr=log)
    for _ in range(300):
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", port)) == 0:
                return process
        assert process.poll() is None, f"{command} ended"
        time.sleep(0.1)
    raise AssertionError(f"{command} doesn't listen")


@pytest.fixture(scope="session")
def place(request, tmp_path_factory):
    """The part of a profile that says where the tables are."""
    if target := request.config.getoption("--target"):
        yield yaml.safe_load(pathlib.Path(target).read_text())
        return
    kind = request.config.getoption("--on")
    if kind == "folder":
        yield {"folder": str(tmp_path_factory.mktemp("tables"))}
        return
    home = tmp_path_factory.mktemp("services")
    running = []
    with open(home / "log", "w") as log:
        try:
            port = free_port()
            running.append(started([sys.executable, str(WRITES / "rest_catalog.py"), str(port), str(home), "lake"], port, log))
            options = {"uri": f"http://127.0.0.1:{port}", "authorization_type": "none"}
            # The same catalog under two names, for the tests with two databases.
            attach = [{"path": "lake", "alias": name, "options": options} for name in ("lake", "other")]
            if kind == "catalog":
                yield {"attach": attach}
                return
            init = home / "init.sql"
            init.write_text("".join(f"ATTACH 'lake' AS {a['alias']} (TYPE iceberg, URI '{options['uri']}', AUTHORIZATION_TYPE 'none');\n" for a in attach))
            port = free_port()
            server = [os.environ["ICEBLOOD_BINARY"], "serve", "--listen", f"127.0.0.1:{port}", "--init", str(init), "--allow-writes"]
            running.append(started(server, port, log))
            yield {"url": f"http://127.0.0.1:{port}", "database": "lake"}
        finally:
            for process in reversed(running):
                process.terminate()
                process.wait()


@pytest.fixture(scope="class")
def dbt_profile_target(place):
    return {"type": "iceblood", "threads": 4, **place}
