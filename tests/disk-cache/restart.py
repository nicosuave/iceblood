"""Runs each query three times, each time in a new process: without a disk cache, while filling an empty one,
and again from the full one. Compares the answers and prints the times.

    restart.py ICEBLOOD WAREHOUSE DIRECTORY_OF_SQL_FILES [--size MB] [--damage] [NAME ...]

--size MB   a small limit makes entries come and go, and the size on disk is checked after each query
--drop      writes the cache out and has Linux forget it before the last run, which then reads from the disk
            itself. Without it that run mostly reads the system's file cache, which is memory
--damage    changes a byte in every other file before the last run, which must not change the answer
"""
import math
import os
import random
import re
import subprocess
import sys
import tempfile
import time


def run(cmd):
    t = time.time()
    p = subprocess.run(cmd, capture_output=True, text=True)
    err = p.stderr
    if p.returncode != 0:
        sys.exit(f"{' '.join(cmd)}\n{err[-2000:]}")
    m = re.search(r"disk cache: read (\d+) bytes, wrote (\d+)", err)
    return p.stdout, (time.time() - t) * 1000, [int(x) for x in m.groups()] if m else [0, 0]


def same(a, b):
    """Whether two answers agree. The last digits of a sum of doubles depend on which thread added what."""
    if a == b:
        return True
    a, b = (re.split(r"[,\n]", x) for x in (a, b))
    return len(a) == len(b) and all(x == y or close(x, y) for x, y in zip(a, b))


def close(x, y):
    try:
        return "." in x and "." in y and math.isclose(float(x), float(y), rel_tol=1e-12)
    except ValueError:
        return False


def files(top):
    return [os.path.join(d, f) for d, _, fs in os.walk(top) for f in fs]


def drop(top):
    for path in files(top):
        fd = os.open(path, os.O_RDONLY)
        os.fsync(fd)
        os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
        os.close(fd)


def damage(top):
    for path in random.Random(1).sample(sorted(files(top)), len(files(top)) // 2):
        with open(path, "r+b") as f:
            at = random.Random(path).randrange(os.path.getsize(path))
            f.seek(at)
            b = f.read(1)
            f.seek(at)
            f.write(bytes([b[0] ^ 1]))


def main():
    args = sys.argv[1:]
    size = None
    if "--size" in args:
        i = args.index("--size")
        size = int(args[i + 1])
        del args[i:i + 2]
    hurt, cold = "--damage" in args, "--drop" in args
    args = [a for a in args if a not in ("--damage", "--drop")]
    binary, warehouse, queries, *names = args
    sums, wrong = [0, 0, 0], 0
    with tempfile.TemporaryDirectory() as top:
        for name in sorted(os.listdir(queries)):
            if not name.endswith(".sql") or (names and name[:-4] not in names):
                continue
            # With a limit, one directory for all queries, so that it overflows.
            where = os.path.join(top, "all" if size else name)
            base = [binary, "--warehouse", warehouse, "--stats", "--file", os.path.join(queries, name)]
            disk = base + ["--disk-cache", where] + (["--disk-cache-size", str(size)] if size else [])
            plain, t0, _ = run(base)
            first, t1, io1 = run(disk)
            if hurt:
                damage(where)
            if cold:
                drop(where)
            again, t2, io2 = run(disk)
            held = sum(os.path.getsize(f) for f in files(where)) if os.path.isdir(where) else 0
            ok = same(plain, first) and same(plain, again) and (size is None or held <= size * 1_000_000)
            wrong += not ok
            for i, t in enumerate((t0, t1, t2)):
                sums[i] += t
            print(f"{name[:-4]:8} without {t0:6.0f} ms, filling {t1:6.0f}, from disk {t2:6.0f}; wrote {io1[1] / 1e6:.1f} MB, read {io2[0] / 1e6:.1f}, wrote again {io2[1] / 1e6:.1f}, held {held / 1e6:.1f}{'' if ok else '  WRONG'}", flush=True)
    print(f"sum      without {sums[0]:6.0f} ms, filling {sums[1]:6.0f}, from disk {sums[2]:6.0f}; {wrong} wrong")
    sys.exit(wrong > 0)


if __name__ == "__main__":
    main()
