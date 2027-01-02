"""Exercise correlated native table functions through SQL and count cursor callbacks."""

from pathlib import Path
from tempfile import TemporaryDirectory

from check import cli
from tables import lifecycle


def checks(binary, path):
    def configured(config):
        return cli(binary, f"{path}={config}", lifecycle=("tables",))

    run = configured("")
    inputs = "from (values (1, 2), (2, 0), (3, null), (4, 2), (5, null)) l(id, n)"
    # A null argument produces one row, zero produces none. Equal arguments still
    # get independent cursors, each with a final empty fetch.
    lifecycle(run(f"select id, i {inputs}, native_rows(n) order by id, i",
                  [(1, 0), (1, 1), (3, 0), (4, 0), (4, 1), (5, 0)]), 5, 9, 5)
    run(f"select id, i {inputs} left join lateral native_rows(l.n) r on true order by id, i",
        [(1, 0), (1, 1), (2, None), (3, 0), (4, 0), (4, 1), (5, 0)])
    run(f"select id, i {inputs} left join native_rows(l.n) r on r.i = l.n - 1 order by id",
        [(1, 1), (2, None), (3, None), (4, 1), (5, None)])
    run(f"select id, i {inputs} join lateral native_rows(n) r on i + 1 = n order by id",
        [(1, 1), (4, 1)])

    # ON may first match in the third batch. A match removed by WHERE must
    # still suppress the LEFT join's null row.
    run("select k, i from (values (-1), (0), (260)) l(k) "
        "left join lateral native_rows(300 + k) r on r.i = l.k "
        "where r.i is null or r.i > 0 order by k", [(-1, None), (260, 260)])
    run("select t.id, t.s.tag, j, txt, d, hex(payload) from "
        "(values (1, [2, 0], {'tag': 'café-'}, date '1969-12-31'), "
        "(2, [1, 3], {'tag': 'x'}, null)) t(id, ns, s, day_col) "
        "cross join lateral native_rows(t.ns[1], t.s.tag, t.day_col) as r(j, txt, d) order by id, j",
        [(1, "café-", 0, "café-a", "1969-12-31", "00FF"),
         (1, "café-", 1, "café-b", "1969-12-31", "00FF"), (2, "x", 0, "xa", None, "00FF")])
    run("select n, a.i as x, b.i as y, b.label from range(1, 3) t(n), "
        "native_rows(n) a, native_rows(n - a.i, a.label, null) b order by n, x, y",
        [(1, 0, 0, "aa"), (2, 0, 0, "aa"), (2, 0, 1, "ab"), (2, 1, 0, "ba")])
    # The argument is the only reference to the table's hidden column.
    with TemporaryDirectory() as folder:
        file = (Path(folder) / "rows.parquet").as_posix().replace("'", "''")
        run(f"copy (select * from range(3)) to '{file}'", [(3,)])
        lifecycle(run(f"select count(*) from '{file}', native_rows(file_row_number)", [(3,)]), 3, 5, 3)
    run("prepare p as select count(*), sum(r.i) from range(3) l(n), native_rows(l.n + $1) r; "
        "execute p(2)", [(9, 10)])
    run(f"select id, (select count(*) from native_rows(l.n)) as c {inputs} order by id",
        [(1, 2), (2, 0), (3, 1), (4, 2), (5, 1)])
    run(f"select id, i {inputs} left join lateral "
        "(select i from native_rows(l.n) order by i desc limit 1) r on true order by id",
        [(1, 1), (2, None), (3, 0), (4, 1), (5, 0)])

    # A quantified comparison needs both matches and null information. All
    # of that information must come from one scan per outer row.
    for op, empty, one, two in [
        ("in", False, True, True),
        ("not in", True, False, False),
        (">= any", False, True, True),
        ("<= all", True, True, False),
    ]:
        lifecycle(run(f"select n, (n - 1) {op} (select i from native_rows(t.n)) as ok "
                      "from (values (0), (1), (1), (2), (null)) t(n) order by n nulls last",
                      [(0, empty), (1, one), (1, one), (2, two), (None, None)]), 5, 9, 5)

    lifecycle(run("select n, (0, null::varchar) <> any (select i, label from native_rows(t.n)) as ok "
                  "from (values (1), (2)) t(n) order by n", [(1, None), (2, True)]), 2, 4, 2)
    lifecycle(run("select (0, 'a', 1, 1) in (select i, label, 1, 1 from native_rows(3))",
                  [(True,)]), 1, 2, 1)

    # LIMIT must stop both the active cursor and the loop over outer rows.
    source = "from (values (300), (400)) t(n), native_rows(n)"
    lifecycle(run("select count(*) from range(0) t(n), native_rows(n)", [(0,)]))
    lifecycle(run(f"select i {source} limit 0", []))
    lifecycle(run(f"select n, i {source} limit 3 offset 299", [(300, 299), (400, 0), (400, 1)]),
              2, 5, 2)
    # A filtered or unvisited input must never evaluate its failing argument.
    cast = "from (values ('3'), ('bad')) t(n), native_rows(cast(n as bigint)) r"
    lifecycle(run(f"select n, i {cast} limit 1", [("3", 0)]), 1, 1, 1)
    lifecycle(run(f"select count(*) {cast} where n <> 'bad'", [(3,)]), 1, 2, 1)

    lifecycle(run("select i from (select '2' n union all select 'bad' n) t, "
                  "native_rows(t.n::bigint) limit 1", [(0,)]), 1, 1, 1)

    second = configured("fail-fetch")
    for limit, rows, opens in [(0, [], 0), (1, [(300, 0), (400, 0)], 2)]:
        lifecycle(second("select n, i from (values (300), (400)) t(n), lateral "
                         f"(select i from native_rows(n) limit {limit}) x order by n, i", rows),
                  opens, opens, opens)
    lifecycle(second("select i from (values (300), (400)) t(n), lateral "
                     "(select i from native_rows(n) where i > 0 limit 1 offset 1) x order by i",
                     [(2,), (2,)]), 2, 2, 2)
    lifecycle(second(f"select i {source} where i > 1 limit 1", [(2,)]), 1, 1, 1)
    lifecycle(second(f"select count(*) {source}", error="second fetch rejected"), 1, 2, 1)
    lifecycle(configured("fail-init")(f"select count(*) {source}", error="open rejected"), 1, 0, 0)
    lifecycle(run("select count(*) from (values ('ok'), (repeat('x', 33))) t(s), native_rows(1, s, null)",
                  error="long prefix"), 2, 2, 1)

    for join in ("right", "full"):
        lifecycle(run(f"select * from range(2) t(n) {join} join lateral native_rows(n) r on true",
                      error="a query that reads the table before it"))
    for args, reason in [
        ("missing", "there is no column missing"),
        ("n > 0", "no overload"),
        ("x := n", "positional arguments only"),
        ("n + (select 1)", "does not take subqueries or volatile arguments"),
        ("n + random()::bigint", "does not take subqueries or volatile arguments"),
    ]:
        lifecycle(run(f"select * from range(2) t(n), native_rows({args})", error=reason))

    spill_checks(binary, path)


def spill_checks(binary, path):
    run = cli(binary, path, lifecycle=("tables",), workers=1, memory=4)
    # A spilled intermediate must not reopen a cursor. Each data fetch returns
    # at most 127 rows, with one empty fetch per cursor that reaches EOF.
    lifecycle(run("select count(*), sum(i), count(label) from (select i, label from "
                  "(values (150000), (10000)) t(n), native_rows(n) r limit 159999) q",
                  [(159999, sum(range(150000)) + sum(range(9999)), 106666)]),
              2, 1182 + 79 + 1, 2)
    lifecycle(run("select count(*), sum(c) from (select i, count(*) c from "
                  "(values (90000), (20000)) t(n), native_rows(n) r group by i) q", [(90000, 110000)]),
              2, 709 + 158 + 2, 2)
