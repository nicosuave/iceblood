"""Runs the packages' tests in parallel processes, because `blood test` runs one test at a time.

    python3 tests/ci/run.py [--jobs N] [--slices N] [--release PACKAGE]...

The packages in SLICED are listed and split by test name; those in OWN have a process each, and the rest share one. All
processes use the workspace's store, so they share compiled code and cached verdicts. Fails if a process fails, or if
one runs another number of tests than it was given.
"""
import argparse, os, re, subprocess, sys, threading, time
from concurrent.futures import ThreadPoolExecutor

SLICED = ["exec", "engine"]
OWN = ["scan", "objstore", "sql", "parquet", "server"]

# The usual limit of 30 seconds a case is for a test that has a core to itself.
os.environ.setdefault("BLOOD_TEST_TIMEOUT_MS", "120000")


def blood(args):
    return subprocess.run(["blood", "test", *args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                          encoding="utf-8", errors="replace")


class Run:
    def __init__(self, opts):
        self.opts, self.lock, self.tests, self.failed = opts, threading.Lock(), 0, []

    def report(self, label, ok, began, tests, output):
        with self.lock:
            self.tests += tests
            if not ok:
                self.failed.append(label)
            print(f"{'::group::ok' if ok else 'FAILED'}: {label}, {time.monotonic() - began:.0f} s, {tests} tests")
            print(output.rstrip())
            print("::endgroup::", flush=True)

    def flags(self, package):
        return ["--release"] if package in self.opts.release else []

    def test(self, label, args, want=None):
        """Runs `blood test` with `args`, which must pick `want` tests, or any number but none."""
        began = time.monotonic()
        out = blood(["--slowest", "10", *args])
        picked = sum(int(n) for n in re.findall(r"\bpicked=(\d+)", out.stdout))
        right = picked == want if want is not None else picked > 0
        note = "" if right else f"\n::error::{label} ran {picked} tests, not {want or 'any'}"
        self.report(label, out.returncode == 0 and right, began, picked, out.stdout.rstrip() + note)

    def slices(self, package):
        """The arguments that run each slice of a package's tests. None if they can't be listed."""
        began = time.monotonic()
        out = blood(["--list", *self.flags(package), f"pkg/{package}"])
        names = re.findall(r"^(\S.*) \(depth \d+, .*$", out.stdout, re.M)
        if out.returncode or not names or len(set(names)) != len(names):
            self.report(f"listing {package}", False, began, 0, out.stdout)
            return []
        some = [names[i::self.opts.slices] for i in range(self.opts.slices)]
        return [(f"{package} {i + 1}/{len(some)}",
                 ["--exact", *(a for n in s for a in ("-k", n)), *self.flags(package), f"pkg/{package}"], len(s))
                for i, s in enumerate(some)]


def main():
    ask = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ask.add_argument("--jobs", type=int, default=os.cpu_count(), help="processes at once (default: the CPU count)")
    ask.add_argument("--slices", type=int, default=3, help="processes for each package in SLICED")
    ask.add_argument("--release", action="append", default=[], help="package to compile with --release")
    opts = ask.parse_args()

    start = time.monotonic()
    packages = sorted(d for d in os.listdir("pkg") if os.path.isfile(f"pkg/{d}/package.blood"))
    for p in [*SLICED, *OWN, *opts.release]:
        if p not in packages:
            sys.exit(f"there is no pkg/{p}")

    run = Run(opts)
    rest = [f"pkg/{p}" for p in packages if p not in SLICED and p not in OWN]
    with ThreadPoolExecutor(opts.jobs) as pool:
        lists = [pool.submit(run.slices, p) for p in SLICED]
        for p in OWN:
            pool.submit(run.test, p, [*run.flags(p), f"pkg/{p}"])
        # The slices are the longest, so they go before what hasn't started yet when their list is there.
        done = [pool.submit(run.test, *s) for l in lists for s in l.result()]
        done.append(pool.submit(run.test, "the other packages", rest))
        for d in done:
            d.result()
    print(f"{run.tests} tests in {time.monotonic() - start:.0f} s")
    if run.failed:
        sys.exit("failed: " + ", ".join(run.failed))


main()
