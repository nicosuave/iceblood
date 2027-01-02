"""Exercise native SQL execution with the CLI and the compiled native.c fixture."""

import argparse
from pathlib import Path

from check import cli


def native_sql_checks(binary, path):
    run = cli(binary, path, lifecycle=("native",))
    # Each group spans two full batches and one row. Only that row passes the tail filter.
    run("select i % 3 as k, native_total(i) as s, "
        "native_total(i) filter (where i >= 24576) as tail, "
        "native_total(native_sub(nullif(i % 5, 0), 1)) filter (where i % 7 <> 1) as n, "
        "count(distinct i % 7) as c, sum(i) filter (where i < 9) as small_sum "
        "from range(24579) t(i) group by i % 3 order by k",
        [(k, sum(range(k, 24579, 3)), 24576 + k,
          sum(i % 5 - 1 for i in range(k, 24579, 3) if i % 5 and i % 7 != 1),
          7, sum(range(k, 9, 3))) for k in range(3)])
    # A failure while updating a partial state must release both states.
    run("select i % 2 as k, native_total(i - 16507) from range(16385) t(i) group by i % 2",
        error="aggregate rejected -123")
    # Both NULL and false filters must suppress the scalar and aggregate errors.
    run("select k, native_total(native_shift(x)) filter (where ok) as shifted, "
        "native_total(x) filter (where ok) as raw, sum(x) filter (where not ok) as skipped "
        "from (values (1, -123, null), (1, null, true), (2, -123, false), (2, 3, true)) "
        "t(k, x, ok) group by k order by k", [(1, 42, None, None), (2, None, 3, -123)])
    # The grand total must reuse the same volatile inputs as the detail groups.
    run("select k, grouping(k) as g, native_total(native_next()) filter (where x > 0) as n, "
        "count(*) as c from (values (null, 1), (4, 0), (4, -1)) t(k, x) "
        "group by grouping sets ((k), ()) order by g, k nulls last",
        [(4, 0, None, 2), (None, 0, 1, 1), (None, 1, 1, 3)])
    run("prepare p as select NATIVE_TOTAL(native_shift(i + $1)) filter (where i >= $2) "
        "from range(5) t(i); execute p(1, 2)", [(13,)])
    run("select i, native_total(native_shift(x)) as shifted, native_total(native_sub(x, i)) as diff, "
        "count(x) as c from range(3) l(i) left join (values (0, 3), (0, 7), (1, null)) r(j, x) "
        "on i = j group by i order by i", [(0, 9, 10, 2), (1, 42, None, 0), (2, 42, None, 0)])
    empty = cli(binary, f"{path}=empty-zero", lifecycle=("native",))
    empty("select i, grouping(i) as g, native_total(i) as s, count(*) as n from range(0) t(i) "
          "group by grouping sets ((i), ())", [(None, 1, 0, 0)])
    empty("select k, native_total(x) as s, native_total(x) filter (where false) as z "
          "from (values (1, null), (1, null), (2, 5)) t(k, x) group by k order by k",
          [(1, 0, 0), (2, 5, 0)])
    # The synthetic row for an unmatched correlated key must not reach native_shift.
    empty("select i, (select native_total(native_shift(x)) filter (where x is null) "
          "from (values (0, null::bigint), (1, 2)) r(j, x) where j = i) as s "
          "from (values (0), (0), (1), (2)) l(i) order by i", [(0, 42), (0, 42), (1, 0), (2, 0)])
    run("select native_total(i order by i) from range(2) t(i)", error="takes no DISTINCT, ORDER BY")
    run("select native_shift(i) filter (where true) from range(2) t(i)", error="FILTER needs an aggregate")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("iceblood")
    parser.add_argument("native", type=Path)
    args = parser.parse_args()
    native_sql_checks(args.iceblood, args.native.resolve())
    print("ok native SQL")
