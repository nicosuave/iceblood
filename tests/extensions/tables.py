"""Exercise native table callbacks through SQL, including short batches and early termination."""

import subprocess

from check import cli


def lifecycle(p, opens=0, fetches=0, destroys=0):
    counts = f"tables close: 0 live, {opens} open, {fetches} fetch, {destroys} destroy"
    if p.stderr.count(counts) != 1:
        raise AssertionError(f"{p.args!r}\nexpected {counts!r}\n{p.stderr}")


def checks(binary, path):
    def configured(config):
        return cli(binary, f"{path}={config}", lifecycle=("tables",))

    run = configured("")
    run("select i, label, stamp, cost::varchar, hex(payload) "
        "from NATIVE_ROWS(1 + 2, 'café-', date '1969-12-31') order by i",
        [(i, label, "1969-12-31", f"184467440737095516.{16 + i}", "00FF")
         for i, label in enumerate(("café-a", "café-b", None))])
    run("select n, s, d from native_rows(null, null, null) as t(n, s, d)", [(0, "a", None)])
    run("select distinct label from native_rows() order by label nulls last", [("a",), ("b",), (None,)])
    run("prepare p as select count(*), sum(i) from native_rows($1); execute p(4)", [(4, 6)])
    run("select l.i, l.label as a, r.label as b from native_rows(4) l "
        "left join native_rows(2, 'r', null) r on l.i = r.i order by l.i",
        [(0, "a", "ra"), (1, "b", "rb"), (2, None, None), (3, "a", None)])

    # Each key recurs across dozens of separately owned short batches.
    run("select label, count(*), sum(i) from native_rows(8193) where i >= 12 "
        "group by label order by label nulls last",
        [(label, 2727, sum(range(12 + k, 8193, 3))) for k, label in enumerate(("a", "b", None))])
    # An extension error matching the quantile fallback must not restart the source.
    rejected = configured("quantile-error")
    for agg in ("quantile_disc(i, 0.5)", "max(i, 2)"):
        lifecycle(rejected(f"select i % 2, {agg} from native_rows(4) group by 1",
                           error="the values of a quantile need too much memory"), 1, 1, 1)
    run("select i, label from native_rows(400) where i >= 125 limit 4 offset 1",
        [(126, "a"), (127, "b"), (128, None), (129, "a")])
    run("select i as x, i as y, label from native_rows(9100) limit 2 offset 9000",
        [(9000, 9000, "a"), (9001, 9001, "b")])
    run("select i as x, i as y, label from native_rows(9100) where i % 2 = 1 limit 2 offset 4300",
        [(8601, 8601, "a"), (8603, 8603, None)])
    # The later rows would fail the projected cast but are past LIMIT.
    run("select cast(case when i = 0 then '1' else 'bad' end as int) "
        "from native_rows(5) where i >= 0 limit 1", [(1,)])
    run("select i from native_rows(9010) order by i desc limit 2 offset 4097", [(4912,), (4911,)])
    lifecycle(run("select count(*) from native_rows(0)", [(0,)]), 1, 1, 1)
    lifecycle(run("select * from native_rows(1) limit 0", []))
    second = configured("fail-fetch")
    lifecycle(second("select label from native_rows(1000) limit 1", [("a",)]), 1, 1, 1)
    lifecycle(second("select count(*) from native_rows(1000)", error="second fetch rejected"), 1, 2, 1)

    # Expanding 127 references to one 3 MiB string would exceed the query budget.
    limited = cli(binary, f"{path}=oversize", lifecycle=("tables",), memory=64)
    lifecycle(limited("select count(*) from native_rows(1000)",
                      error="extension table batch exceeds memory limit"), 1, 1, 1)

    # EXPLAIN prints a plain-text plan even in JSON mode.
    p = subprocess.run([binary, "--no-init", "--extension", path, "explain select * from native_rows(1)"],
                       capture_output=True, text=True, timeout=30, check=True)
    if "table function native_rows" not in p.stdout.lower():
        raise AssertionError(p.stdout)
    lifecycle(p)
    for query, error in [
        ("explain select * from t at (version => (select i from native_rows(1)))",
         "a snapshot selector cannot scan a native table function"),
        ("explain pivot native_rows(4) on label using sum(i)", "needs explicit IN values"),
        ("select native_rows(3)", "no function native_rows"),
        ("select * from native_rows(1, 2)", "no overload"),
        ("select * from native_rows(false)", "no overload"),
        ("select * from native_rows(x := 1)", "positional arguments only"),
        ("select * from native_rows(random()::bigint)", "does not take subqueries or volatile arguments"),
        ("select * from native_rows(1) t(a,b,c,d,e,f)", "names more columns than it has"),
    ]:
        lifecycle(run(query, error=error))

    query = "select * from native_rows(2)"
    lifecycle(configured("fail-init")(query, error="open rejected"), 1, 0, 0)
    for config, error in [
        ("excess", "more rows than capacity"), ("vector", "replaced its output vector"),
        ("validity", "invalid extension result validity"), ("text", "invalid UTF-8"),
    ]:
        lifecycle(configured(config)(query, error=error), 1, 1, 1)
    for config, error in [
        ("schema", "invalid table schema"), ("columns", "invalid table schema"),
        ("empty", "invalid table column count"), ("many", "invalid table column count"),
        ("name", "invalid table column name"), ("duplicate", "duplicate table column"),
        ("type", "unsupported extension type"), ("state", "invalid table state size"),
        ("init", "missing init callback"), ("fetch", "missing update callback"),
        ("destroy", "missing destroy callback"), ("flags", "unsupported extension flags"),
        ("combine", "invalid table callbacks"), ("builtin", "built-in"),
    ]:
        lifecycle(configured(config)("select 1", error=error))
