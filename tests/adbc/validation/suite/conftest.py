"""Where the suite runs: the engine in this process over an empty folder of its own, or the server at ICEBLOOD_URL."""

import os
import tempfile
from pathlib import Path

import adbc_driver_manager.dbapi
import pytest
from adbc_drivers_validation.tests.conftest import (  # noqa: F401
    conn,
    db_kwargs,
    manual_test,
    noci,
    pytest_addoption,
    pytest_collection_modifyitems,
)
from adbc_drivers_validation.tests.conftest import conn_factory as plain_factory  # noqa: F401

from .iceblood import OPTIONS, QUIRKS

FOLDER = tempfile.TemporaryDirectory(prefix="iceblood-validation-")


def pytest_configure(config):
    """Makes the second schema that some tests use beside the current one."""
    options = {k: FOLDER.name if k == "adbc.iceblood.folder" else v for k, v in OPTIONS.items()}
    os.environ["ICEBLOOD_FOLDER"] = FOLDER.name
    with adbc_driver_manager.dbapi.connect(driver=os.environ["ICEBLOOD_ADBC"], db_kwargs=options, autocommit=True) as c, c.cursor() as cursor:
        cursor.execute("CREATE SCHEMA second")


def pytest_unconfigure(config):
    FOLDER.cleanup()


@pytest.fixture(scope="session")
def driver(request):
    assert request.param.startswith("iceblood")
    return QUIRKS[0]


@pytest.fixture(scope="session")
def driver_path(driver) -> str:
    return os.environ["ICEBLOOD_ADBC"]


@pytest.fixture(scope="session")
def conn_factory(plain_factory):  # noqa: F811
    """Connections with a second catalog. What is attached belongs to the session, so each connection attaches it."""

    def make():
        made = plain_factory()
        with made.cursor() as cursor:
            cursor.execute("ATTACH ':memory:' AS other")
        return made

    return make
