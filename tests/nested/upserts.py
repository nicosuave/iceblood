"""upserts.py NAME=BIN..: repeated queries of one day of tables with many equality deletes, which it makes on first use.
Runs over the simulated store of tests/remote, which its up.sh starts. Medians of 6 runs in one process after a first one, which is given too.

up_text, up_int, up_far: 100 commits a day, each a file of 20,000 rows and an equality delete of their keys, a tenth of which an
earlier commit wrote. 100 days, so 10,000 files of each kind, of which only one day's exist. Keys are texts, numbers close together and
numbers far apart.
rare_text, rare_delta: 10 commits a day, each 500,000 rows and an equality delete of 35,000 texts, one of which a row has. The strings of
rare_delta are encoded by their lengths. rare_none is rare_text without the deletes, which shows what they cost.
up_next is up_text with the last commit of the day in a snapshot of its own: timed is the first query after it."""
import datetime
import glob
import json
import os
import re
import statistics
import subprocess
import sys

from place import DATA

IB = f"{os.path.dirname(os.path.abspath(__file__))}/../remote/ib.sh"
DAYS, DAY = 100, 50


def make(name, text, commits, count, deleted=0, far=False, keep=True, grows=False, **how):
    if os.path.exists(f"{DATA}wh/{name}/metadata/version-hint.text"):
        return
    import fx
    import numpy as np
    import pyarrow as pa
    from pyiceberg.conversions import to_bytes
    from pyiceberg.manifest import ManifestWriterV2
    from pyiceberg.schema import Schema
    from pyiceberg.transforms import IdentityTransform
    from pyiceberg.types import DateType, LongType, NestedField, StringType
    rng = np.random.default_rng(1)
    first = datetime.date(2026, 1, 1)
    key = StringType() if text else LongType()
    schema = Schema(NestedField(1, "k", key), NestedField(2, "d", DateType()), NestedField(3, "v", LongType()), NestedField(4, "w", LongType()))
    os.makedirs(f"{DATA}wh", exist_ok=True)
    t = fx.cat.create_table(f"d.{name}", schema, location=f"s3://wh/{name}")
    with t.update_spec() as u:
        u.add_field("d", IdentityTransform(), "d")
    day = first + datetime.timedelta(DAY)
    fresh = rng.permutation(commits * count * 4).astype(np.int64)
    rows, keys, had = [], [], fresh[:0]
    for c in range(commits):
        old = rng.choice(had, count // 10, replace=False) if c else had
        new = fresh[c * count:c * count + count - len(old)]
        ids = np.sort(np.concatenate([old, new]))
        had = np.concatenate([had, new])
        k = pa.array([f"{x * 2654435761 % 2**64:016x}-{x:08x}" for x in ids.tolist()]) if text else pa.array(ids * (1 << 40) if far else ids)
        if deleted:
            # Keys that no row has, but one.
            other = pa.array([f"{x * 2654435761 % 2**64:016x}-{x:08x}" for x in range(10**9 + c * deleted, 10**9 + (c + 1) * deleted - 1)] + [k[7].as_py()])
        rows.append(pa.table({"k": k, "d": pa.array([day] * count), "v": ids % 1000, "w": rng.integers(0, 1 << 60, count)}))
        keys.append(other.sort() if deleted else k)
    t.append(rows[0])
    t = fx.cat.load_table(f"d.{name}")
    work = fx.Work(t)
    kind, both = pa.string() if text else pa.int64(), {False: [], True: []}
    for c in range(commits):
        ends = [{1: to_bytes(key, f(x.to_pylist()))} for x in (rows[c]["k"], keys[c]) for f in (min, max)]
        path, size = work.put(f"d{c}.parquet", rows[c].cast(pa.schema([f.with_metadata({"PARQUET:field_id": str(i + 1)}) for i, f in enumerate(rows[c].schema)])), compression="zstd", **how)
        both[False].append(dict(content=fx.DataFileContent.DATA, p=path, size=size))
        path, size = work.put(f"e{c}.parquet", pa.table([keys[c]], schema=fx.ids(["k"], [kind], [1])), compression="zstd")
        both[True].append(dict(content=fx.DataFileContent.EQUALITY_DELETES, p=path, size=size, equality_ids=[1]))
        for of, (lo, hi), n in zip(both.values(), (ends[:2], ends[2:]), (count, len(keys[c]))):
            of[-1].update(n=n, lo=lo, hi=hi, value_counts={1: n}, null_value_counts={1: 0})
    base, work.parent = (first - datetime.date(1970, 1, 1)).days, None
    for there in (commits - 1, commits) if grows else (commits,):
        work.man, work.sid = [], work.sid + 1
        for deletes, files in both.items():
            if deletes and not keep:
                continue
            # A manifest for ten days.
            for part in range(0, DAYS, 10):
                with (fx.DelW if deletes else ManifestWriterV2)(t.spec(), schema, t.io.new_output(work.path(f"metadata/m{there}-{int(deletes)}-{part}.avro")), work.sid, "gzip") as w:
                    for d in range(part, part + 10):
                        for c, f in enumerate(files[:commits if d < DAY else there]):
                            f = work.dele(part=fx.Record(base + d), **{**f, "p": f["p"] if d == DAY else f["p"].replace("/data/", f"/data/{d}/")})
                            f.spec_id = t.spec().spec_id
                            seq = d * commits + c + 1
                            w.add_entry(fx.ManifestEntry.from_args(status=fx.ManifestEntryStatus.EXISTING, snapshot_id=work.sid, sequence_number=seq, file_sequence_number=seq, data_file=f))
                work.man.append(w.to_manifest_file())
        work.seq = DAYS * commits + there
        work.write_list()
    work.finish()


make("up_text", True, 100, 20_000)
make("up_next", True, 100, 20_000, grows=True)
make("up_int", False, 100, 20_000)
make("up_far", False, 100, 20_000, far=True)
make("rare_text", True, 10, 500_000, 35_000)
make("rare_none", True, 10, 500_000, 35_000, keep=False)
make("rare_delta", True, 10, 500_000, 35_000, use_dictionary=False, column_encoding={"k": "DELTA_LENGTH_BYTE_ARRAY"})
for name in ("up_text", "up_int", "up_far", "rare_none", "rare_text", "rare_delta"):
    for sql in (f"SELECT count(*), sum(v) FROM {name} WHERE d = DATE '2026-02-20'", f"SELECT v, count(*), sum(w) FROM {name} WHERE d = DATE '2026-02-20' GROUP BY v ORDER BY 2 DESC, 1 LIMIT 3"):
        line, answers = f"{name} {'groups' if 'GROUP' in sql else 'sum':6}", set()
        for label, binary in (x.split("=") for x in sys.argv[1:]):
            r = subprocess.run([IB, binary, "wh", "--no-init", "--repeat", "7", sql], capture_output=True, text=True)
            if r.returncode:
                sys.exit(r.stdout + r.stderr)
            ms = [int(x) / 1e3 for x in re.findall(r"time_us=(\d+)", r.stdout + r.stderr)]
            answers.add("".join(l for l in r.stdout.splitlines() if "time_us" not in l))
            line += f"  {label} {statistics.median(ms[1:]):.0f} ms, first {ms[0]:.0f}"
        print(line + ("" if len(answers) == 1 else "  ANSWERS DIFFER"), flush=True)
snapshots = sorted(snapshot["snapshot-id"] for snapshot in json.load(open(max(glob.glob(f"{DATA}wh/up_next/metadata/*.metadata.json"), key=os.path.getmtime)))["snapshots"])[-2:]
sql = [f"SELECT count(*), sum(v) FROM up_next AT (VERSION => {snapshot}) WHERE d = DATE '2026-02-20'" for snapshot in snapshots]
line = "up_next sum   "
for label, binary in (x.split("=") for x in sys.argv[1:]):
    ms = []
    for _ in range(5):
        r = subprocess.run([IB, binary, "wh", "--no-init", ";".join([sql[0]] * 3 + [sql[1]])], capture_output=True, text=True, check=True)
        ms.append(int(re.findall(r"time_us=(\d+)", r.stdout + r.stderr)[-1]) / 1e3)
    line += f"  {label} {statistics.median(ms):.0f} ms"
print(line)
