"""Exercise typed Blood callbacks using SQL values, including nested results as inputs."""

from check import cli


def checks(binary, path):
    run = cli(binary, path)
    run("select label, items[1], len(items) "
        "from blood_items(blood_item_map({'label': 'a', 'items': [7::bigint, null]}))",
        [("a", 7, 2)])
    run("select label, len(items), items[1], items[2], items[3] "
        "from blood_items(map(['a', 'b', 'é'], [[-7::bigint, null, 3], [], null])) order by label",
        [("a", 3, -7, None, 3), ("b", 0, None, None, None), ("é", None, None, None, None)])
    run("select count(*) from blood_items(null::map(varchar, bigint[]))", [(0,)])
    run("select count(*) from blood_items(map([], [])::map(varchar, bigint[]))", [(0,)])
    run("select blood_item_map(null::struct(label varchar, items bigint[])) is null", [(True,)])
    run("select blood_item_map({'label': null::varchar, 'items': [7::bigint]})",
        error="a map label cannot be NULL")
    run("select stats.lists, stats.items from (select blood_list_stats(items) as stats "
        "from blood_items(map(['a', 'b', 'c'], [[7::bigint, null], [], null])))",
        [(2, 2)])
    run("select stats.lists, stats.items from (select blood_list_stats([i]) as stats from range(0) t(i))",
        [(0, 0)])
    run("select k, stats.lists, stats.items from (select i % 3 as k, "
        "blood_list_stats([i, null]) filter (where i % 5 <> 0) as stats "
        "from range(9001) t(i) group by i % 3) order by k",
        [(k, n, 2*n) for k in range(3) for n in [sum(1 for i in range(k, 9001, 3) if i % 5)]])
    run("select i, label, items[1] from range(3) t(i), blood_items(map([i::varchar], [[i]])) order by i",
        [(i, str(i), i) for i in range(3)])
