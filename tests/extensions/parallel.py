"""Observe simultaneous native callbacks, including partial aggregate updates."""

import re

from check import cli


def runner(binary, path):
    def run(sql, peaks, expected=None, *, error=None, workers=2, config="", partials=False):
        spec = f"{path}={config}" if config else path
        result = cli(binary, spec, lifecycle=("parallel",), workers=workers)(sql, expected, error)
        stats = re.search(r"0 live owners, 0 states, 0 active, peaks (\d+) (\d+) (\d+), (\d+) combines",
                          result.stderr)
        if (not stats or (peaks and tuple(map(int, stats.groups()[:3])) != peaks)
                or (partials and not int(stats[4]))):
            raise AssertionError(f"{sql}\nexpected peaks {peaks}, partials={partials}\n{result.stderr}")

    return run


def checks(binary, path):
    execution_checks(binary, path)
    extra_checks(binary, path)


def execution_checks(binary, path):
    run = runner(binary, path)
    # Serial and opt-in descriptors use identical callback code in the same library.
    rows = range(8193)
    run("select serial_total(serial_map(i)) from range(8193) t(i)",
        (1, 0, 0), [(len(rows)**2,)], partials=True)
    query = "select parallel_total(parallel_map(i) * i) from range(8193) t(i)"
    # Weight by the original position to catch swapped scalar result slices.
    expected = [(sum((2*i + 1)*i for i in rows),)]
    run(query, (0, 1, 1), expected, workers=1, config="single", partials=True)
    run(query, (0, 2, 2), expected, partials=True)
    run("select i % 2 as k, parallel_total(serial_map(i)) filter (where i % 5 <> 0) as a, "
        "serial_total(parallel_map(nullif(i, 4096))) as b from range(8193) t(i) group by 1 order by 1",
        (1, 2, 2), [(k, sum(2*i + 1 for i in rows if i % 2 == k and i % 5),
                     sum(2*i + 1 for i in rows if i % 2 == k and i != 4096)) for k in range(2)])

    # One input batch. The combine must be between parallel partials, and all
    # states and callback owners must be gone when the extension closes.
    run("select sum(parallel_map(i - 3999)) from range(4096) t(i)",
        (0, 2, 0), error="scalar rejected input")
    run("select parallel_total(i - 3999) from range(4096) t(i)",
        (0, 0, 2), error="update rejected input")
    run("select parallel_total(i) from range(4096) t(i)",
        (0, 0, 2), error="combine rejected partial", config="fail-combine", partials=True)


def extra_checks(binary, path):
    run = runner(binary, path)
    run("select count(*) from range(4096) t(i) where parallel_text('variable-length café ' || i::varchar) "
        "= ('variable-length café ' || i::varchar)", (0, 2, 0), [(4096,)])
    # The second init fails. Other workers can finish or skip updates, but any
    # states already initialized must be destroyed before shutdown.
    run("select parallel_total(i) from range(4096) t(i)",
        None, error="init rejected partial", config="fail-init", workers=4)
