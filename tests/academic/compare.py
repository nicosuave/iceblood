"""Time SQL files over two or more setups, compare the answers, and count the bytes read.

    python compare.py QUERIES ROUNDS REPEAT BINARY=WAREHOUSE BINARY=WAREHOUSE...

QUERIES is a directory of .sql files or a glob. Each setup is an iceblood binary and a warehouse, so
the same tool compares two builds over one warehouse and one build over two warehouses. Setups take
turns ROUNDS times, with REPEAT runs in a process; the best time counts. COLD=1 in the environment
makes every run start with nothing cached. A first column named `bytes` needs an s3:// warehouse.
"""
import glob
import os
import re
import subprocess
import sys


def main():
    where, rounds, repeat, *setups = sys.argv[1:]
    files = sorted(glob.glob(where + "/*.sql") if os.path.isdir(where) else glob.glob(where))
    setups = [s.split("=", 1) for s in setups]
    cold = ["--cold"] if os.environ.get("COLD") else []
    times, sizes = [0.0] * len(setups), [0] * len(setups)
    print("query".ljust(20), *["ms".rjust(8) + "MB".rjust(8) for _ in setups])
    for f in files:
        best, answers, read = [9e9] * len(setups), [set() for _ in setups], [0] * len(setups)
        for _ in range(int(rounds)):
            for i, (binary, lake) in enumerate(setups):
                p = subprocess.run([binary, *cold, "--workers", "4", "--stats", "--repeat", repeat, "--folder", lake, "--file", f], capture_output=True, text=True)
                took = [int(x) / 1000 for x in re.findall(r"^time_us=(\d+)", p.stderr, re.M)]
                if p.returncode or not took:
                    sys.exit(f"{f} {binary} {lake}: {p.stderr[-400:]}")
                best[i] = min(best[i], *took)
                answers[i].add(p.stdout)
                read[i] = sum(map(int, re.findall(r"^TransportStats \{.*? bytes: (\d+)", p.stderr, re.M)))
        note = "" if len(set().union(*answers)) == 1 else "ANSWERS DIFFER"
        if any(len(a) > 1 for a in answers):
            note += " (one setup differs from run to run)"
        for i in range(len(setups)):
            times[i] += best[i]
            sizes[i] += read[i]
        print(os.path.basename(f)[:-4].ljust(20), *["%8.0f%8.0f" % (t, b / 1e6) for t, b in zip(best, read)], note, flush=True)
    print("total".ljust(20), *["%8.0f%8.0f" % (t, b / 1e6) for t, b in zip(times, sizes)])


if __name__ == "__main__":
    main()
