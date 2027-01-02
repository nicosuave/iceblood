"""Run the Blood SDK table example against the native CLI."""

from check import cli


def checks(binary, path):
    run = cli(binary, f"{path}=é=")
    run("select * from blood_labels(3::bigint) order by i",
        [(0, "é=0", None), (1, "é=1", "é=0"), (2, "é=2", "é=1")])
    run("select count(*) from blood_labels(0::bigint)", [(0,)])
    run("select count(*), count(previous_label), sum(i), "
        "count(*) filter (where label = 'é=' || i::varchar and "
        "previous_label = 'é=' || (i - 1)::varchar) from blood_labels(9001::bigint)",
        [(9001, 9000, sum(range(9001)), 9000)])
    run("select * from blood_labels(null::bigint)", error="expected a non-NULL count")
    run("select * from blood_labels(-1::bigint)", error="expected a nonnegative count")
