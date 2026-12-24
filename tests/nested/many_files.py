"""many_files.py NAME=BIN..: queries that scan a table of 20,000 files and 290 manifests several times, where each file has bounds for 300 columns and
some have equality deletes. Only the metadata is that large: a day of 100 files exists. It prints medians of 7 repeats and the time of the first run, and makes the
table, which takes some minutes. Needs the store of tests/remote/up.sh."""
import datetime
import os
import re
import statistics
import struct
import subprocess
import sys

from place import DATA

IB = f"{os.path.dirname(os.path.abspath(__file__))}/../remote/ib.sh"
DAYS, FILES, DELETES, ROWS, COLUMNS = 200, 100, 10, 400, 300
REAL = 150
FIRST = datetime.date(2026, 1, 1)


def make(name, days, one_day):
    """With `one_day` all files are of the same day, and only the bounds of `v` say which ones exist."""
    if os.path.exists(f"{DATA}wh/{name}/metadata/version-hint.text"):
        return
    import fx
    import numpy as np
    import pyarrow as pa
    from pyiceberg.manifest import ManifestWriterV2
    from pyiceberg.transforms import IdentityTransform
    first = (FIRST - datetime.date(1970, 1, 1)).days
    rng = np.random.default_rng(5)

    def rows(c):
        d = {"k": pa.array([f"{c:04x}-{x:08x}" for x in range(ROWS)]), "d": pa.array([FIRST + datetime.timedelta(REAL)] * ROWS),
             "g": rng.integers(0, 50, ROWS), "v": rng.integers(0, 1000, ROWS)}
        return pa.table(d | {f"c{i}": pa.array(np.full(ROWS, i)) for i in range(COLUMNS - 4)})

    one = rows(0)
    t = fx.mk(name, one, spec=[("d", IdentityTransform(), "d")])
    t.append(one)
    w = fx.Work(fx.cat.load_table(f"d.{name}"))
    w.man, w.parent, w.sid = [], None, w.sid + 1
    schema = pa.schema([f.with_metadata({"PARQUET:field_id": str(i + 1)}) for i, f in enumerate(one.schema)])
    data, dels = [], []
    for c in range(FILES):
        p, s = w.put(f"d{c}.parquet", rows(c).cast(schema), compression="zstd")
        data.append(dict(content=fx.DataFileContent.DATA, p=p, size=s, n=ROWS))
    for c in range(DELETES):
        keys = pa.table([pa.array([f"{c:04x}-{x:08x}" for x in range(0, ROWS, 7)])], schema=fx.ids(["k"], [pa.string()], [1]))
        p, s = w.put(f"e{c}.parquet", keys, compression="zstd")
        dels.append(dict(content=fx.DataFileContent.EQUALITY_DELETES, p=p, size=s, n=keys.num_rows, equality_ids=[1]))
    counts = {i: ROWS for i in range(1, COLUMNS + 1)}
    none = {i: 0 for i in counts}

    def bounds(day, c, high):
        off = 1000 * abs(day - first - REAL) if one_day else 0
        b = {i: struct.pack("<q", i - 5) for i in range(5, COLUMNS + 1)}
        return b | {1: f"{c:04x}-{ROWS if high else 0:08x}".encode(), 2: struct.pack("<i", first + REAL if one_day else day), 3: struct.pack("<q", 49 if high else 0), 4: struct.pack("<q", off + (999 if high else 0))}

    for deletes, files, some in (False, data, 1), (True, dels, DAYS // 90 + 1):
        # Those of the other days would have to be read for keys of any day.
        covered = [REAL] if deletes and one_day else days
        for start in range(covered[0], covered[-1] + 1, some):
            with (fx.DelW if deletes else ManifestWriterV2)(t.spec(), t.schema(), t.io.new_output(w.path(f"metadata/m{deletes:d}-{start}.avro")), w.sid, "gzip") as mw:
                for day in range(start, min(start + some, covered[-1] + 1)):
                    for c, f in enumerate(files):
                        path = f["p"] if day == REAL else f["p"].replace("/data/", f"/data/{day}/")
                        g = w.dele(part=fx.Record(first + (REAL if one_day else day)), **{**f, "p": path}, value_counts=counts, null_value_counts=none, lo=bounds(first + day, c, False), hi=bounds(first + day, c, True))
                        g.spec_id = t.spec().spec_id
                        seq = 2 if deletes else 1
                        mw.add_entry(fx.ManifestEntry.from_args(status=fx.ManifestEntryStatus.EXISTING, snapshot_id=w.sid, sequence_number=seq, file_sequence_number=seq, data_file=g))
            w.man.append(mw.to_manifest_file())
    w.seq = 300
    w.write_list()
    w.finish()


make("many_files", range(DAYS), False)
make("one_day", range(REAL - 20, REAL + 20), True)
DAY = f"DATE '{FIRST + datetime.timedelta(REAL)}'"
QUERIES = [("one scan", f"SELECT count(*), sum(v) FROM many_files WHERE d = {DAY}"),
           ("four scans", f"""SELECT a.g, count(*), sum(a.v) FROM many_files a JOIN (SELECT g, max(v) AS m FROM many_files WHERE d = {DAY} GROUP BY g) b ON a.g = b.g
               WHERE a.d = {DAY} AND a.v < b.m AND a.k IN (SELECT k FROM many_files WHERE d = {DAY} AND v > 100) AND a.k NOT IN (SELECT k FROM many_files WHERE d = {DAY} AND v < 200) GROUP BY 1 ORDER BY 1"""),
           ("no day given", f"""SELECT count(*), sum(a.v) FROM many_files a WHERE a.d IN (SELECT max(d) FROM many_files WHERE c7 = 7 AND d <= {DAY} AND d > {DAY} - 1)"""),
           ("one day of many", f"""SELECT g, count(*) AS n, count(DISTINCT k), sum(v) FROM one_day WHERE d = {DAY} AND v < 1000 GROUP BY g ORDER BY n DESC, g LIMIT 10""")]
for label_sql, sql in QUERIES:
    line, answers = f"{label_sql}:", set()
    for label, binary in (x.split("=") for x in sys.argv[1:]):
        r = subprocess.run([IB, binary, "wh", "--no-init", "--workers", "4", "--stats", "--repeat", "8", sql], capture_output=True, text=True)
        if r.returncode:
            sys.exit(r.stdout + r.stderr)
        ms = [int(x) / 1e3 for x in re.findall(r"time_us=(\d+)", r.stdout + r.stderr)]
        answers.add("".join(sorted(set(x for x in r.stdout.splitlines() if "time_us" not in x))))
        line += f"  {label} first {ms[0]:.0f} ms, later {statistics.median(ms[1:]):.0f};"
    print(line + ("" if len(answers) == 1 else "  ANSWERS DIFFER"), flush=True)
