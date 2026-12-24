#!/usr/bin/env python3
"""Runs joins whose fact table is read ahead on the side, many times, and fails if one doesn't finish.

Usage: side_reads.py LAKE BINARY [RUNS]

LAKE is the s3:// folder of a TPC-DS lake (`bench make --suite tpcds`), served as in README.md: the wait needs a round
trip. SF1 is enough, SF10 hits it more often. A worker once took its connections for idle while columns that had
landed on the side weren't in the cache yet, and the units that wanted them waited forever.
"""
import os
import subprocess
import sys

QUERY = ("SELECT count(*) FROM inventory, date_dim WHERE inv_date_sk = d_date_sk "
         "AND d_date BETWEEN DATE '2000-05-25' AND DATE '2000-07-24'")
lake, binary = sys.argv[1:3]
runs = int(sys.argv[3]) if len(sys.argv) > 3 else 20
env = {k: v for k, v in os.environ.items() if k.upper() not in ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY")}
stuck, answers = 0, set()
for k in range(runs):
    try:
        done = subprocess.run([binary, "--no-init", "--folder", lake, "--workers", str(2 + k % 3), QUERY], env=env,
                              capture_output=True, text=True, timeout=20, check=True)
        answers.add(done.stdout)
    except subprocess.TimeoutExpired:
        stuck += 1
print(f"{stuck} of {runs} runs didn't finish, {len(answers)} different answers")
sys.exit(1 if stuck or len(answers) != 1 else 0)
