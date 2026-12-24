"""Sizes of the files that COPY writes from joins and window functions, against DuckDB's: rows that repeat long texts
have to stay together.

    python3 file_size.py path/to/iceblood [--rows 8000000] [--memory MB] [--workers N] [--columns]

Fails if a file has other rows than DuckDB's, is more than a tenth larger, or isn't in the order asked for.
"""

import argparse
import os
import re
import subprocess
import sys
import tempfile

import duckdb

QUERIES = [  # what it is, the query, what the rows are ordered by
    ("join", "select u.*, e.* exclude usr from {e} e join {u} u using (usr)", None),
    ("window over a join", """select *, row_number() over (partition by usr order by tm) rn
        from (select u.*, e.* exclude usr from {e} e join {u} u using (usr))""", None),
    ("two windows, users first", """select *, row_number() over (partition by usr order by tm) rn, max(ev) over (partition by partner) s
        from (select u.*, e.* exclude usr from {e} e join {u} u using (usr))""", None),
    ("two windows, users last", """select *, max(ev) over (partition by partner) s, row_number() over (partition by usr order by tm) rn
        from (select u.*, e.* exclude usr from {e} e join {u} u using (usr))""", None),
    ("joins over a window", """select u.*, w.* exclude usr from (select *, row_number() over (partition by usr order by tm) rn from {e}) w
        left join {u} u using (usr) left join (select ev, partner p2 from {e} where ev % 2 = 0) g using (ev)""", None),
    ("window in WITH", """with w as (select *, lag(tm) over (partition by usr order by tm) before from {e})
        select u.*, w.* exclude usr from w join {u} u using (usr) where before is not null""", None),
    ("window that scatters", "select *, count(*) over (partition by ev % 1000) n from (select u.*, e.* exclude usr from {s} e join {u} u using (usr))", None),
    ("window, then ORDER BY", "select *, row_number() over (partition by usr order by tm) rn from {e} order by ev", "ev"),
]


def main():
    a = argparse.ArgumentParser()
    a.add_argument("binary")
    a.add_argument("--rows", type=int, default=1_000_000)
    a.add_argument("--memory", default="8000", help="iceblood's limit in MB")
    a.add_argument("--workers", default="4")
    a.add_argument("--columns", action="store_true")
    a = a.parse_args()
    wrong = 0
    with tempfile.TemporaryDirectory() as d:
        c = duckdb.connect()
        c.execute(f"set memory_limit = '8GB'; set temp_directory = '{d}/spill'")
        users = max(a.rows // 13, 1)
        # Users with long texts, their events by time, and the same events by user.
        c.execute(f"""copy (select r usr, md5(r::varchar) h, md5((r + 1)::varchar)::uuid uid, 'https://example.com/u/' || md5((r * 3)::varchar) url,
            timestamp '2025-01-01' + to_microseconds((hash(r) % 20000000000000)::bigint) born, case when r % 3 = 0 then 'n' || r end nick
            from range({users}) t(r)) to '{d}/u.parquet'""")
        c.execute(f"""copy (select r ev, (hash(r) % {users})::bigint usr, timestamp '2026-01-01' + to_seconds(r) tm, 'k' || (hash(r) % 20) kind,
            (hash(r * 7) % 300)::bigint partner from range({a.rows}) t(r)) to '{d}/e.parquet'""")
        c.execute(f"copy (from '{d}/e.parquet' order by usr, tm) to '{d}/s.parquet'")
        names = {k: f"'{d}/{k}.parquet'" for k in "ues"}
        ours, theirs = f"{d}/ours.parquet", f"{d}/duckdb.parquet"
        for what, q, order in QUERIES:
            q = re.sub(r"\s+", " ", q.format(**names))
            said = subprocess.run([os.path.abspath(a.binary), "--no-init", "--workers", a.workers, "--memory", a.memory, "--stats", f"copy ({q}) to '{ours}'"], capture_output=True, text=True)
            if said.returncode:
                print("FAILED", what, said.stderr[-500:])
                wrong += 1
                continue
            c.execute(f"copy ({q}) to '{theirs}'")
            same = "select count(*), bit_xor(hash(x::varchar)) from '{}' x"
            ok = c.execute(same.format(ours)).fetchone() == c.execute(same.format(theirs)).fetchone()
            if order:
                ok = ok and c.execute(f"""select count(*) from (select {order} k, lag({order}) over (order by file_row_number) l
                    from read_parquet('{ours}', file_row_number = true)) where k < l""").fetchone() == (0,)
            sizes = os.path.getsize(ours), os.path.getsize(theirs)
            large = sizes[0] > sizes[1] * 1.1
            wrong += not ok or large
            took = re.search(r"time_us=(\d+)", said.stdout + said.stderr)
            print(f"{'WRONG ROWS' if not ok else 'TOO LARGE' if large else 'ok':10} {what:26} {sizes[0] / 1e6:8.1f} MB, DuckDB {sizes[1] / 1e6:8.1f} MB, {int(took[1]) / 1e3 if took else 0:8.0f} ms")
            if a.columns:
                each = [dict(c.execute(f"select path_in_schema, sum(total_compressed_size) / 1e6 from parquet_metadata('{f}') group by all").fetchall()) for f in (ours, theirs)]
                print("  ", ", ".join(f"{k} {each[0][k]:.1f}/{each[1][k]:.1f}" for k in sorted(each[1])))
    sys.exit(wrong > 0)


main()
