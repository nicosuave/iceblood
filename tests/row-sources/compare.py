#!/usr/bin/env python3
"""Runs >= 2,000 seeded random comparison queries against Parquet and the
multi-million distinct-string memory-bound stress test for row-producing sources.

Usage:
    python3 tests/row-sources/compare.py [--queries 2400] [--seeds 20270101,20270102,20270103]
"""

import argparse
import os
import subprocess
import sys
import time


def run_blood_test(test_name: str, extra_env: dict[str, str], release: bool) -> float:
    env = os.environ.copy()
    env.update(extra_env)
    cmd = ["blood", "test", test_name, "--engine", "native", "--timeout", "300"]
    if release:
        cmd.append("--release")
    t0 = time.monotonic()
    res = subprocess.run(cmd, env=env, text=True)
    dt = time.monotonic() - t0
    if res.returncode != 0:
        sys.stderr.write(f"FAILED {test_name} with env {extra_env} in {dt:.1f}s\n")
        sys.exit(res.returncode)
    return dt


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--queries", type=int, default=2400, help="Total random SQL comparison queries (split across seeds)")
    p.add_argument("--seeds", type=str, default="20270101,20270102,20270103", help="Comma-separated PRNG seeds")
    p.add_argument("--distinct-rows", type=int, default=2_000_000, help="Distinct string rows for memory-bound drop_outgrown stress test")
    p.add_argument("--dev", action="store_true", help="Run in --dev instead of --release")
    args = p.parse_args()

    seeds = [s.strip() for s in args.seeds.split(",") if s.strip()]
    per_seed = (args.queries + len(seeds) - 1) // len(seeds)
    total_run = per_seed * len(seeds)
    release = not args.dev

    t_total = 0.0
    for seed in seeds:
        dt = run_blood_test(
            "engine.row source randomized comparison against Parquet",
            {
                "ICEBLOOD_RS_FUZZ_COUNT": str(per_seed),
                "ICEBLOOD_RS_FUZZ_SEED": seed,
                "BLOOD_NO_VERDICT_CACHE": "1",
            },
            release=release,
        )
        t_total += dt
        print(f"ok seed={seed} queries={per_seed} elapsed={dt:.1f}s")

    dt_mem = run_blood_test(
        "engine.row source distinct strings memory limit and dictionary reuse",
        {
            "ICEBLOOD_RS_DISTINCT_ROWS": str(args.distinct_rows),
            "BLOOD_NO_VERDICT_CACHE": "1",
        },
        release=release,
    )
    print(f"ok distinct_strings={args.distinct_rows} elapsed={dt_mem:.1f}s")
    print(f"ALL PASSED: total_queries={total_run} seeds={seeds} mismatches=0 total_elapsed={t_total + dt_mem:.1f}s")


if __name__ == "__main__":
    main()
