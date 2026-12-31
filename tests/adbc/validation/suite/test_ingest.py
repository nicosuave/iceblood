import adbc_drivers_validation.tests.ingest as upstream

from .iceblood import QUIRKS


def pytest_generate_tests(metafunc) -> None:
    upstream.generate_tests(QUIRKS, metafunc)


class TestIngest(upstream.TestIngest):
    pass
