"""Test the native extension API."""

import argparse
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile


HERE = Path(__file__).resolve().parent


def build(source, include, out):
    cc = shlex.split(os.environ.get("CC", "cc"))
    subprocess.run([*cc, "-std=c11", "-Wall", "-Wextra", "-Werror", "-fPIC", "-shared",
                    "-I", include, HERE / source, "-o", out], check=True)


def cli(binary, *plugins, lifecycle=(), safe=False, workers=4, memory=None, options=()):
    command = [binary, "--no-init", "--workers", str(workers), "--mode", "json"]
    if memory is not None:
        command.extend(["--memory", str(memory)])
    command.extend(options)
    for plugin in plugins:
        command.extend(["--extension", plugin])

    if safe:
        command.append("--safe-mode")

    def run(sql, expected=None, error=None):
        p = subprocess.run([*command, sql], text=True, capture_output=True, timeout=30)
        detail = f"{p.args!r}\nexit {p.returncode}\n{p.stderr}\n{p.stdout}"
        if error:
            if p.returncode <= 0 or error.lower() not in p.stderr.lower():
                raise AssertionError(f"expected error {error!r}\n{detail}")
        else:
            if p.returncode:
                raise AssertionError(detail)
            result = [tuple(row.values()) for row in json.loads(p.stdout)]
            if result != expected:
                raise AssertionError(f"expected {expected!r}\n{detail}")
        if safe and "native init" in p.stderr:
            raise AssertionError(f"loaded extension in safe mode\n{detail}")
        for name in lifecycle:
            if p.stderr.count(f"{name} close:") != 1 or f"{name} close: 0 live" not in p.stderr:
                raise AssertionError(f"missing release, destroy or close\n{detail}")

        return p

    return run


def common(run, prefix):
    shift, total = prefix + "_shift", prefix + "_total"
    run(f"select {shift}(x) from (values (0, null::bigint), (1, 3), (2, 7)) t(i, x) order by i",
        [(42,), (None,), (9,)])
    run(f"select {total}(i) from range(0) t(i)", [(None,)])
    run(f"select {total}(null::bigint) from range(10)", [(None,)])
    run(f"select i % 3 as k, {total}(i) filter (where i % 3 <> 1) as s "
        "from range(15001) t(i) group by i % 3 order by k",
        [(k, None if k == 1 else sum(range(k, 15001, 3))) for k in range(3)])
    run(f"select {total}({shift}(case when i % 65 = 0 then null else i end)) from range(20003) t(i)",
        [(sum(42 if i % 65 == 0 else i + 2 for i in range(20003) if i != 3),)])
    run(f"select {shift}(-123::bigint)", error="scalar rejected -123")
    run(f"select {total}(i - 5123) from range(9000) t(i)", error="aggregate rejected -123")


def native_checks(binary, path):
    run = cli(binary, path, lifecycle=("native",))
    cli(binary, path, safe=True)("select 1", error="--safe-mode disables --extension")
    common(run, "native")
    run("select native_sub(nullif(i, 1), nullif(3 - i, 1)) from range(4) t(i) order by i",
        [(-3,), (None,), (None,), (3,)])
    run("select count(distinct native_next()) from range(100)", [(100,)])
    run("select case when i > 0 then native_shift(i - 123) else 0 end as guarded, "
        "try(native_shift(i - 123)) as attempted from range(3) t(i) order by i",
        [(0, None), (-120, -120), (-119, -119)])
    run("select try(native_shift(i - 123) = 0 or native_shift(i) = 2) as disjunction, "
        "try(native_shift(i - 123) = 0 and native_shift(i) <> 2) as conjunction from range(1) t(i)",
        [(True, False)])
    run("select coalesce(nullif(i, 1), native_shift(i - 123)) from range(3) t(i) order by i",
        [(0,), (-120,), (2,)])
    run("select sum(native_shift(i - 123)) filter (where i > 0) from range(3) t(i)", [(-239,)])
    run("select count(*) from range(100) where native_next() <> native_next()", [(100,)])
    run("select native_next() between 1 and 1", [(True,)])
    run("select case native_next() when 2 then 9 when 1 then 7 end", [(7,)])
    run("select native_next() in (2, i+1) from range(1) t(i)", [(True,)])
    run("select count(distinct native_next()) from (values (1),(1),(2)) l(i) "
        "join (values (1),(1),(2)) r(j) on l.i=r.j", [(5,)])
    run("select sum(n), sum(j) from (select native_next() as n, r.j from range(2) l(i) "
        "asof join range(2) r(j) on l.i >= r.j)", [(3, 1)])
    run("select sum(s) from (select i::hugeint + 9223372036854775808 as k, "
        "sum(native_next()) as s from range(2) t(i) group by 1)", [(3,)])
    run("select i, sum(native_next()) as s, native_total(i) from range(2) t(i) "
        "group by grouping sets ((i),()) order by i nulls last", [(0, 1, 0), (1, 2, 1), (None, 3, 1)])
    run("create sequence s; select case when native_next()=1 then nextval('s') else -1 end", [(1,)])
    run("create sequence s; select coalesce(nullif(native_next(),1), nextval('s'))", [(1,)])
    run("create sequence s; select native_total(nextval('s')) filter (where i>0), count(*) "
        "from range(2) t(i)", [(1, 2)])
    empty = cli(binary, f"{path}=empty-zero", lifecycle=("native",))
    empty("select i,(select native_total(j + 5) from range(1) t(j) where t.j=o.i) as n "
          "from range(2) o(i) order by i", [(0, 5), (1, 0)])
    run("select native_sub(1)", error="no overload of native_sub")
    run("select native_total(distinct i) from range(2) t(i)", error="takes no DISTINCT")
    run("select native_total(i) over () from range(2) t(i)", error="isn't a window function")
    overloaded = cli(binary, f"{path}=overload", lifecycle=("native",))
    overloaded("select typeof(native_sub(1::integer, 2::integer)) as n, "
               "typeof(native_sub(1::bigint, 2::integer)) as b", [("INTEGER", "BIGINT")])
    overloaded("select native_sub(null, null)", error="ambiguous call to native_sub")
    for kind, error in [
        ("text", "invalid UTF-8"), ("int", "out-of-range INTEGER"),
        ("bool", "invalid BOOLEAN"), ("validity", "invalid extension result validity"),
    ]:
        cli(binary, f"{path}=malformed-{kind}", lifecycle=("native",))("select native_shift(0::bigint)", error=error)
    for config, error in [
        ("abi", "unsupported extension ABI"), ("size", "invalid extension descriptor size"),
        ("scalar", "missing scalar callback"), ("combine", "missing combine callback"),
        ("badtype", "unsupported extension type"), ("collision", "duplicate"),
        ("builtin", "built-in"), ("unknown", "unknown native config"),
    ]:
        compatible = config not in ("abi", "size", "unknown")
        result = cli(binary, f"{path}={config}", lifecycle=("native",) if compatible else ())(
            "select 1", error=error)
        if not compatible and "native close:" in result.stderr:
            raise AssertionError(f"shut down an invalid descriptor for {config}")


def blood_checks(binary, path):
    run = cli(binary, f"{path}=Hello ")
    run("select blood_greet('world')", [("Hello world",)])
    run("select blood_square(3::bigint), blood_square(null::bigint)", [(9, None)])
    run("select blood_sum_squares(i) from range(9000) t(i)", [(sum(i*i for i in range(9000)),)])
    run("select blood_sum_squares(i) from range(0) t(i)", [(None,)])
    run("select blood_square(-1::bigint)", error="expected a nonnegative argument")


def main():
    from native_abi import checks as abi_checks
    from native_sql import native_sql_checks
    from parallel import checks as parallel_checks
    from tables import checks as table_checks, lifecycle
    from nested import checks as nested_checks
    from lateral import checks as lateral_checks
    from review import checks as review_checks
    from metadata import checks as metadata_checks
    from nested_budget import checks as budget_checks
    from rich_types import checks as type_checks

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("iceblood")
    parser.add_argument("--blood", type=Path)
    args = parser.parse_args()
    binary = args.iceblood
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp).resolve()
        native = folder / ("native.dylib" if sys.platform == "darwin" else "native.so")
        build("native.c", HERE.parents[1] / "include", native)
        native_checks(binary, native)
        abi_checks(binary, native)
        native_sql_checks(binary, native)
        print("ok Iceblood C ABI and SQL", flush=True)
        for name, checks in [("types", type_checks), ("tables", table_checks),
                             ("nested", nested_checks), ("parallel", parallel_checks)]:
            library = folder / (name + native.suffix)
            build(name + ".c", HERE.parents[1] / "include", library)
            checks(binary, library)
            if name == "tables":
                both = cli(binary, native, library, lifecycle=("native", "tables"))
                for op in ("in", ">= any"):
                    lifecycle(both(f"select native_next() {op} (select i from native_rows(t.n)) as ok, "
                                   "native_next() as x from (values (3)) t(n)", [(True, 2)]), 1, 2, 1)
                # The aggregate over the right side must leave the scalar under CASE or TRY.
                for expr, first in [("case when n=3 then {} else false end", False), ("try({})", None)]:
                    for op, last in [(">= any", False), ("= all", False), ("<> any", True)]:
                        guarded = expr.format(f"native_shift(n-125) {op}(select i from native_rows(t.n))")
                        lifecycle(both(f"select n, {guarded} as r from (values(2),(3)) t(n) order by n",
                                       [(2, first), (3, last)]), 2, 4, 2)
                lateral_checks(binary, library)
                review_checks(binary, library)
                metadata_checks(binary, library)
            if name == "nested":
                budget_checks(binary, library)
            print(f"ok native {name}", flush=True)
        if args.blood:
            from sdk import sdk_checks
            from table_sdk import checks as blood_tables
            from nested_sdk import checks as blood_nested

            blood = args.blood.resolve()
            blood_checks(binary, blood)
            sdk_checks(binary, blood, cli)
            blood_tables(binary, blood)
            blood_nested(binary, blood)
            both = cli(binary, native, blood, lifecycle=("native",))
            both("select native_total(blood_square(i)) as a, blood_sum_squares(native_sub(i, 1)) as b "
                 "from range(9001) t(i)", [(sum(i*i for i in range(9001)), sum((i-1)**2 for i in range(9001)))])
            print("ok Blood SDK", flush=True)


if __name__ == "__main__":
    main()
