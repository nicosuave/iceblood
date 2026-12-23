#!/usr/bin/env python3
"""Keeps every file under a directory in memory until it is stopped.

Usage: pin.py DIR &      (Linux; needs the right to lock that much memory, which root has)

The simulated store should answer from memory. The engines use most of a small machine's memory, and the
system then drops the lake's files, so that whichever engine runs next waits for the disk.
"""
import ctypes
import os
import signal
import sys

libc = ctypes.CDLL(None, use_errno=True)
libc.mmap.restype = ctypes.c_void_p
libc.mmap.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_long]
libc.mlock.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
total = 0
for folder, _, files in os.walk(sys.argv[1]):
    for name in files:
        path = os.path.join(folder, name)
        size = os.path.getsize(path)
        if size == 0:
            continue
        fd = os.open(path, os.O_RDONLY)
        at = libc.mmap(None, size, 1, 1, fd, 0)  # PROT_READ, MAP_SHARED
        os.close(fd)
        if libc.mlock(at, size):
            sys.exit(f"can't lock {path}: {os.strerror(ctypes.get_errno())}")
        total += size
print("locked", total, "bytes", flush=True)
signal.pause()
