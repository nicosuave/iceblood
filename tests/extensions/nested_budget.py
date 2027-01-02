"""A native callback sees each packed value even when every row shares one dictionary entry."""

import re

from check import cli


def checks(binary, path):
    run = cli(binary, path, lifecycle=("nested",), workers=1, memory=8)

    # One engine batch needs several callback frames once the copies are counted.
    p = run("with q as materialized (select [repeat('x', 65536)] as xs) "
            "select count(nest_echo(xs)) from q cross join range(32)", [(32,)])
    match = re.search(r"nested close: 0 live, (\d+) released", p.stderr)
    if not match or int(match[1]) < 2:
        raise AssertionError(f"expected more than one native batch\n{p.stderr}")

    run("with q as materialized (select range(4096) as xs) "
        "select nest_sum(xs)[1] from q cross join range(64)",
        [(64 * sum(range(4096)),)])

    # The single row itself cannot fit. No scalar or finalize callback should run.
    for sql in ("select length(nest_echo([repeat('x', 1700000)]))",
                "select nest_sum(range(200000))"):
        p = run(sql, error="extension arguments exceed the memory limit for one row")
        if "nested close: 0 live, 0 released" not in p.stderr:
            raise AssertionError(p.stderr)
