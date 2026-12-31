import adbc_drivers_validation.tests.statement as upstream

from .iceblood import QUIRKS


def pytest_generate_tests(metafunc) -> None:
    upstream.generate_tests(QUIRKS, metafunc)


class TestStatement(upstream.TestStatement):
    pass
