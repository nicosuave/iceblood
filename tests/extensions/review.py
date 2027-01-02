"""A native table must survive plans that normally retry a scan, including spills."""

import json
from pathlib import Path
import tempfile

from check import cli
from tables import lifecycle


def checks(binary, path):
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp).resolve()
        mixed(binary, path, str(folder / "keys.parquet").replace("'", "''"))
        limited(binary, path, folder)


def mixed(binary, path, file):
    # Large enough for late joins and text IDs. The bounds hide 40,000 long
    # strings, more than the 32,768 exceptions the numeric representation holds.
    cli(binary, workers=1)(
        "copy (select k, k % 3 bucket, case when k < 128 then 0 else k end r, "
        "'n' || lpad(k::text, 6, '0') name, "
        "'s-' || case when k % 3 = 0 then '1' || repeat('y', 15) else '' end || k txt "
        "from (select range * 7919 % 120000 k from range(120000))) "
        f"to '{file}' (format parquet)", [(120000,)])
    run = cli(binary, path, lifecycle=("tables",))
    data = f"read_parquet('{file}')"
    rows = f"{data} a join native_rows(3) x on a.bucket = x.i"

    # A dimension that looks unique repeats the first key. Choosing the
    # winners before joining it would give too many rows and force a retry.
    lifecycle(run("select count(*), sum(k), count(distinct name) from (select a.k, b.name "
                  f"from {rows} join {data} b on b.r = a.k order by a.k limit 5)",
                  [(5, 0, 5)]), 1, 2, 1)
    # All 128 rows tie on the leading key. Late materialization of the
    # secondary key would need a second pass to break the tie.
    lifecycle(run(f"select a.r, a.name from {rows} order by a.r, a.name limit 5 offset 1",
                  [(0, f"n{k:06}") for k in range(1, 6)]), 1, 2, 1)

    # Grouping on a text key and on a joined text key have separate retries.
    for source, value in [(rows, "a.k"), (f"{rows} join {data} b on a.txt = b.txt", "b.k")]:
        lifecycle(run(f"select count(*), sum(n), sum(v) from (select a.txt, count(*) n, max({value}) v "
                      f"from {source} group by a.txt)", [(120000, 120000, sum(range(120000)))]), 1, 2, 1)

    # The left side has 128 keys and only three have matches. A large
    # repeatable right side would probe those keys and emit misses separately.
    lifecycle(run(f"select count(*), count(x.i), sum(x.i), count(x.label) from {data} a "
                  "left join native_rows(4096) x on a.k = x.i % 3 where a.r = 0",
                  [(4096 + 125, 4096, sum(range(4096)), 4096 - 4096 // 3)]), 1, 34, 1)


def limited(binary, path, folder):
    spill = folder / "spill"
    spill.mkdir()
    profile = folder / "profile.json"
    run = cli(binary, path, lifecycle=("tables",), workers=1, memory=1,
              options=("--temp", spill, "--profile-output", profile))

    def check(sql, expected, rows, *, eof=False, error=None):
        if profile.exists():
            profile.unlink()
        p = run(sql, expected, error)
        # Each tables.c batch has at most 127 rows. Only a completed scan needs an EOF fetch.
        lifecycle(p, 1, (rows + 126) // 127 + int(eof), 1)
        if list(spill.iterdir()):
            raise AssertionError(f"temporary files left by {sql}")
        spans = json.loads(profile.read_text())["spans"]
        while spans:
            span = spans.pop()
            if span["name"] == "run":
                return span["attributes"]
            spans.extend(span["spans"])
        raise AssertionError(f"missing profile for {sql}")

    def spilled(stats, read=True):
        if not stats.get("iceblood.spill_written_bytes") or (read and not stats.get("iceblood.spill_read_bytes")):
            raise AssertionError(f"missing spill counters in {stats}")

    # A cursor's estimate is one batch. A grouped quantile over many more
    # rows must get its answer through spilled lists without reopening it.
    n = 65541
    stats = check("select i % 3 k, quantile_disc(i * 12345678901, 0.5), count(*) "
                  f"from native_rows({n}) group by 1 order by 1",
                  [(k, (n // 3 // 2 * 3 + k) * 12345678901, n // 3) for k in range(3)],
                  n, eof=True)
    spilled(stats)

    # Unordered LIMIT keeps only its output, and must retain both counters
    # across collector flushes. Make enough distinct text to require a spill.
    kept = range(8195, 73733, 2)
    stats = check("select count(*), min(i), max(i), sum(i), sum(length(t)) from "
                  "(select i, md5(i::text) t from native_rows(80000) where i % 2 = 1 limit 32769 offset 4097)",
                  [(len(kept), kept[0], kept[-1], sum(kept), 32 * len(kept))], kept[-1] + 1)
    spilled(stats)

    # More than 1 MB of text precedes the two requested rows. It should
    # neither remain in the collector nor go to a spill file.
    stats = check("select i, length(t) from (select i, md5(i::text) t from native_rows(40000) "
                  "limit 2 offset 32769)", [(32769, 32), (32770, 32)], 32771)
    if stats["iceblood.operator_peak_bytes"] >= 1_000_000 or stats.get("iceblood.spill_written_bytes", 0) >= 1_000_000:
        raise AssertionError(f"kept the skipped prefix: {stats}")

    # A late failure discards stretches the same collector already wrote.
    stats = check("select sum(length(t)) from (select case when i = 32768 then error('bad tail') "
                  "else md5(i::text) end t from native_rows(40000) limit 32769)",
                  None, 32769, error="bad tail")
    spilled(stats, read=False)

    # The slice crosses a batch boundary. A projection error past it is
    # invisible, one in its final row must propagate and still close the cursor.
    sql = ("select case when i = {} then error('bad row') else i end "
           "from native_rows(300) where i >= 126 limit 2 offset 2")
    check(sql.format(130), [(128,), (129,)], 130)
    check(sql.format(129), None, 130, error="bad row")
    check("select i from native_rows(257) limit 3 offset 9223372036854775807", [], 257, eof=True)
