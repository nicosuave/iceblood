"""Puts the binary that ICEBLOOD_BINARY names into the wheel, and tags the wheel with the systems that can run it.

Without ICEBLOOD_BINARY the wheel has only Python, and finds `iceblood` on the PATH.
"""

import os
import pathlib
import re
import struct

from hatchling.builders.hooks.plugin.interface import BuildHookInterface

ARCHITECTURES = {0x3E: "x86_64", 0xB7: "aarch64"}  # e_machine
LC_BUILD_VERSION = 0x32


def linux(program):
    """manylinux by the newest glibc symbol version that the program names."""
    machine = ARCHITECTURES[struct.unpack_from("<H", program, 18)[0]]
    major, minor = max((int(a), int(b)) for a, b in re.findall(rb"\0GLIBC_(\d+)\.(\d+)", program))
    if b"\0GLIBC_ABI_DT_RELR\0" in program:  # packed relocations, which older loaders refuse
        major, minor = max((major, minor), (2, 36))
    return f"manylinux_{major}_{minor}_{machine}"


def macos(program):
    """The oldest macOS that the program's load commands allow."""
    count = struct.unpack_from("<I", program, 16)[0]
    at = 32
    for _ in range(count):
        command, size = struct.unpack_from("<II", program, at)
        if command == LC_BUILD_VERSION:
            version = struct.unpack_from("<I", program, at + 12)[0]
            major, minor = version >> 16, version >> 8 & 255
            # From macOS 11 on, installers only know tags with minor version 0.
            return f"macosx_{major}_{0 if major >= 11 else minor}_arm64"
        at += size
    raise ValueError("the binary doesn't say which macOS it needs")


def platform(program):
    if program[:4] == b"\x7fELF":
        return linux(program)
    if program[:4] == b"\xcf\xfa\xed\xfe":
        return macos(program)
    if program[:2] == b"MZ":
        return "win_amd64"
    raise ValueError("ICEBLOOD_BINARY isn't a program for Linux, macOS or Windows")


class BinaryHook(BuildHookInterface):
    def initialize(self, version, build_data):
        name = os.environ.get("ICEBLOOD_BINARY")
        if not name or version == "editable":
            return
        path = pathlib.Path(name).resolve()
        tag = platform(path.read_bytes())
        build_data["pure_python"] = False
        build_data["tag"] = f"py3-none-{tag}"
        build_data["force_include"][str(path)] = "iceblood/bin/iceblood.exe" if tag == "win_amd64" else "iceblood/bin/iceblood"
