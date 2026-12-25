"""Finds the engine's program."""

import os
import pathlib
import shutil

from .errors import InterfaceError

NAME = "iceblood.exe" if os.name == "nt" else "iceblood"


def bundled():
    """The program that ICEBLOOD_BINARY names or that came with the package, or None."""
    if named := os.environ.get("ICEBLOOD_BINARY"):
        return named
    path = pathlib.Path(__file__).parent / "bin" / NAME
    return str(path) if path.is_file() else None


def find():
    if path := bundled() or shutil.which(NAME):
        return path
    raise InterfaceError("this build of the package has no engine: put `iceblood` on the PATH, or its path into ICEBLOOD_BINARY")
