"""key_deletes.py NAME=BIN..: repeated queries of tables of 10 million rows in 10 files with 50,000 and a million keys deleted by equality,
in 10 files too, which it makes on first use, and of one with nothing deleted. Medians of 6 runs in one process after a first one, which is given too.
NAME=duck is DuckDB. Runs over the simulated store of tests/remote, which its up.sh starts."""
import os
import re
import statistics
import subprocess
import sys
import time

from place import DATA

IB = f"{os.path.dirname(os.path.abspath(__file__))}/../remote/ib.sh"
ROWS = 1_000_000


def make(name, deleted):
    if os.path.exists(f"{DATA}wh/{name}/metadata/version-hint.text"):
        return
    import fx
    import numpy as np
    import pyarrow as pa
    from pyiceberg.schema import Schema
    from pyiceberg.types import LongType, NestedField
    rng = np.random.default_rng(1)
    t = fx.cat.create_table(f"d.{name}", Schema(*[NestedField(i + 1, c, LongType()) for i, c in enumerate("kvw")]), location=f"s3://wh/{name}")
    for j in range(10):
        k = np.arange(j * ROWS, (j + 1) * ROWS)
        t.append(pa.table({"k": k, "v": k % 1000, "w": rng.integers(0, 1 << 60, ROWS)}))
    t = fx.cat.load_table(f"d.{name}")
    if not deleted:
        return fx.pin(t)
    work, files, keys = fx.Work(t), [], rng.permutation(10 * ROWS)[:deleted]
    for j in range(10):
        own = np.sort(keys[j::10])
        path, size = work.put(f"eq{j}.parquet", pa.table([pa.array(own)], schema=fx.ids(["k"], [pa.int64()], [1])))
        files.append(work.dele(fx.DataFileContent.EQUALITY_DELETES, path, size, len(own), fx.Record(), equality_ids=[1]))
    work.commit(files)
    work.finish()


def duck(sql, name):
    import duckdb
    import glob
    from place import TESTS
    found = glob.glob(sys.prefix + "/lib/python3*/site-packages/.duckdb_extensions")
    con = duckdb.connect(config={"threads": 3, **({"extension_directory": found[0]} if found else {})})
    con.execute(f"LOAD httpfs; LOAD avro; LOAD iceberg; SET ca_cert_file = '{TESTS}/tls/ca.pem'; SET unsafe_enable_version_guessing = true")
    con.execute("CREATE SECRET (TYPE s3, KEY_ID 'x', SECRET 'y', ENDPOINT 'localhost:9443', URL_STYLE 'path', REGION 'us-east-1')")
    ms = []
    for _ in range(7):
        start = time.time()
        rows = con.execute(sql.replace(name, f"iceberg_scan('s3://wh/{name}')")).fetchall()
        ms.append((time.time() - start) * 1e3)
    return ms, "sum" + str(rows[0][0])


for name, deleted in (("keys0", 0), ("keys50k", 50_000), ("keys1m", 1_000_000)):
    make(name, deleted)
    for sql in (f"SELECT sum(v) FROM {name}", f"SELECT sum(w) FROM {name} WHERE k BETWEEN 5000000 AND 5001000"):
        line, answers = f"{sql:66}", set()
        for label, binary in (x.split("=") for x in sys.argv[1:]):
            if binary == "duck":
                ms, answer = duck(sql, name)
                answers.add(answer)
                line += f"  {label} {statistics.median(ms[1:]):.0f} ms, first {ms[0]:.0f}"
                continue
            r = subprocess.run([IB, binary, "wh", "--no-init", "--repeat", "7", sql], capture_output=True, text=True, check=True)
            ms = [int(x) / 1e3 for x in re.findall(r"time_us=(\d+)", r.stdout + r.stderr)]
            answers.add("".join(l for l in r.stdout.splitlines() if "time_us" not in l))
            line += f"  {label} {statistics.median(ms[1:]):.0f} ms, first {ms[0]:.0f}"
        print(line + ("" if len(answers) == 1 else "  ANSWERS DIFFER"), flush=True)
