"""The command line, `iceblood` or `python -m iceblood`."""

import os
import subprocess
import sys

from . import binary


def main():
    # Not from the PATH, where this script itself may be.
    path = binary.bundled()
    if path is None:
        sys.exit("iceblood: this build of the package has no engine: set ICEBLOOD_BINARY to its path")
    if os.name == "nt":
        sys.exit(subprocess.call([path, *sys.argv[1:]]))
    os.execv(path, ["iceblood", *sys.argv[1:]])


if __name__ == "__main__":
    main()
