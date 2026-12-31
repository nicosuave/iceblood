import adbc_drivers_validation.tests.query as upstream

from .iceblood import QUIRKS


def pytest_generate_tests(metafunc) -> None:
    upstream.generate_tests(QUIRKS, metafunc)


class TestQuery(upstream.TestQuery):
    pass
