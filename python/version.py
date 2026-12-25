"""The package's version is the engine's, from pkg/version."""

import pathlib
import re

__version__ = re.search(r'NUMBER: str = "([^"]+)"', (pathlib.Path(__file__).resolve().parent.parent / "pkg/version/version.blood").read_text())[1]
