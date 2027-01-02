"""Run the Blood SDK example against the native CLI."""

import argparse
from pathlib import Path


def decimal_checks(run):
    # The first two negatives require a borrow and no borrow across the word boundary.
    limit = "9" * 36 + ".99"
    run("select blood_absolute(x::decimal(38,2))::varchar from (values "
        f"(0, '-{limit}'), (1, '-184467440737095516.16'), (2, null), (3, '0.00'), "
        f"(4, '{limit}'), (5, '-0.01')) t(k, x) order by k",
        [(limit,), ("184467440737095516.16",), (None,), ("0.00",), (limit,), ("0.01",)])
    run("select typeof(blood_absolute(-1.23::decimal(4,2)))", [("DECIMAL(38,2)",)])


def sdk_checks(binary, path, cli):
    run = cli(binary, path)
    decimal_checks(run)
    run("select blood_greet(s) from (values (0, ''), (1, null), (2, 'a' || chr(0) || 'b'), "
        "(3, repeat('é', 4097)), (4, 'end')) t(i, s) order by i",
        [("",), (None,), ("a\0b",), ("é" * 4097,), ("end",)])
    configured = cli(binary, f"{path}=pré=")
    configured("select count(blood_greet(nullif(i % 65, 0)::varchar)), "
               "count(*) filter (where blood_greet(i::varchar) = 'pré=' || i::varchar) "
               "from range(9001) t(i)", [(9001 - len(range(0, 9001, 65)), 9001)])
    run("select try(blood_square(i)) from (values (0, -1::bigint), (1, 3037000499), "
        "(2, 3037000500), (3, null), (4, 2)) t(k, i) order by k",
        [(None,), (3037000499**2,), (None,), (None,), (4,)])
    run("select blood_square(3037000500::bigint)", error="square overflows BIGINT")
    run("select i % 3 as k, blood_sum_squares(nullif(i % 7, 0) - 3) filter (where i % 3 <> 1) "
        "from range(12003) t(i) group by i % 3 order by k",
        [(k, None if k == 1 else sum((i % 7 - 3)**2 for i in range(k, 12003, 3) if i % 7))
         for k in range(3)])
    run("select blood_sum_squares(null::bigint) from range(11)", [(None,)])
    run("select blood_sum_squares(-3037000500::bigint)", error="square overflows BIGINT")
    run("select blood_sum_squares(2147483648::bigint) from range(2)",
        error="sum of squares overflows BIGINT")


if __name__ == "__main__":
    from check import blood_checks, cli

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("iceblood")
    parser.add_argument("blood", type=Path)
    args = parser.parse_args()
    blood_checks(args.iceblood, args.blood.resolve())
    sdk_checks(args.iceblood, args.blood.resolve(), cli)
    print("ok Blood SDK")
