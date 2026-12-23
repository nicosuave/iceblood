"""Copies 3 million rows to each store with little memory, as one file sent in parts and as several, and compares them.

    copies.py ICEBLOOD [LIFE=7 SLOW=0.5 FAIL=5 CUT=6]
    copies.py ICEBLOOD --azurite http://127.0.0.1:10000/devstoreaccount1
    copies.py ICEBLOOD --s3 http://127.0.0.1:5000

The settings are those of stores.py. With --azurite and --s3 it runs on those emulators instead, see the README."""
import glob
import os
import shutil
import sys

import pyarrow.parquet as pq

from common import AZURE_ACCOUNT, AZURE_KEY, ROWS, Server, arguments, make_keys, make_lake, one_line, run, settings_of

a = arguments(__doc__, ("settings", {"nargs": "*"}), ("--azurite", {"help": "the account's address on Azurite, which has the container `lake`"}), ("--s3", {"help": "the address of an S3 emulator, which has the bucket `new`"}))
answer, settings = make_lake(a.work), settings_of(a.settings)
make_keys(a.work)
S3_KEYS = {"AWS_ACCESS_KEY_ID": "AKSTATICA", "AWS_SECRET_ACCESS_KEY": "secret/A+x", "AWS_REGION": "eu-west-1"}
AZURE = {"AZURE_STORAGE_ACCOUNT": AZURE_ACCOUNT, "AZURE_STORAGE_KEY": AZURE_KEY}
AZURE_LAKE = f"abfss://lake@{AZURE_ACCOUNT}.dfs.core.windows.net/copies"
# The stand-in, where it keeps the files, where they go, and the environment.
CASES = {
    "s3": ("aws_stores.py", "s3/new/copies", "s3://new/copies", S3_KEYS | {"AWS_ENDPOINT_URL_S3": "@/s3"}),
    "google": ("stores.py", "gs/lake/copies", "gs://lake/copies", {"CLOUDSDK_API_ENDPOINT_OVERRIDES_STORAGE": "@/gs", "GCE_METADATA_HOST": "@"}),
    "azure": ("stores.py", "az/lake/copies", AZURE_LAKE, AZURE | {"AZURE_STORAGE_ENDPOINT": "@/az"}),
}
SOURCE = f"{a.work}/copies.parquet"
WANT = f"{ROWS},{answer['ids']},{answer['texts']}"
fine = True


def report(good, name, *more):
    global fine
    fine = fine and good
    print("ok  " if good else "FAIL", name, *more, flush=True)


def check(name, there, env, kept=None):
    sql = lambda *args: one_line(run(a.iceblood, env, "--memory", "100", "--temp", a.work, *args))
    for kind, to, options in (("one file", f"{there}/one x.parquet", ""), ("files of 40 MB", f"{there}/many", ", file_size_bytes '40MB'"), ("directories", f"{there}/parts", ", partition_by (p)")):
        said = sql(f"copy (select id, s, k, v, id % 3 as p from '{SOURCE}') to '{to}' (format parquet, compression uncompressed{options})")
        files = to if kind == "one file" else f"{to}/**/*.parquet"
        got = sql(f"select count(*), sum(id), count(distinct s) from '{files}'")
        report(WANT in got, f"{name}, {kind}", *([] if WANT in got else [said, got, f"want {WANT}"]))
        if kept and WANT in got:
            # Another reader's opinion of the files themselves.
            there_now = glob.glob(kept + to[len(there):] + ("" if kind == "one file" else "/**/*.parquet"), recursive=True)
            rows = sum(pq.ParquetFile(f).metadata.num_rows for f in there_now)
            report(rows == ROWS, f"{name}, {kind}, read by pyarrow", len(there_now), "files of", max(os.path.getsize(f) for f in there_now) >> 20, "MB at most")


if not os.path.exists(SOURCE):
    print(one_line(run(a.iceblood, {}, f"copy (select * from read_parquet('{a.work}/lake/gs/lake/wh/t x/data/*.parquet')) to '{SOURCE}' (format parquet)")))
if a.azurite:
    check("azurite", AZURE_LAKE, AZURE | {"AZURE_STORAGE_ENDPOINT": a.azurite})
elif a.s3:
    check("s3 emulator", "s3://new/copies", S3_KEYS | {"AWS_ENDPOINT_URL_S3": a.s3})
else:
    for name, (script, kept, there, env) in CASES.items():
        shutil.rmtree(f"{a.work}/written/{kept}", ignore_errors=True)
        with Server(script, a.work, WRITE=1, **settings) as s:
            here = f"http://127.0.0.1:{s.port}"
            env = {k: v.replace("@", here[len("http://"):] if k == "GCE_METADATA_HOST" else here) for k, v in env.items()}
            check(name, there, env, f"{a.work}/written/{kept}")
            counts = s.counts()
            # A lost answer to a request for a new upload leaves one behind that nobody knows of.
            report("uploads left" not in counts or "CUT" in settings, f"{name}, nothing is left over", counts)
            # A file that can't be finished goes, with the parts that are there.
            if "GCE_METADATA_HOST" in env or name == "s3":
                with Server(script, a.work, WRITE=1, REFUSE_PART=3) as r:
                    env = {k: v.replace(str(s.port), str(r.port)) for k, v in env.items()}
                    said = one_line(run(a.iceblood, env, "--memory", "100", "--temp", a.work, f"copy (from '{SOURCE}') to '{there}/refused.parquet' (format parquet, compression uncompressed)"))
                    good = "403" in said and "uploads left" not in r.counts() and not os.path.exists(f"{a.work}/written/{kept}/refused.parquet")
                    report(good, f"{name}, nothing is left of a refused file", *([] if good else [said, r.counts()]))
sys.exit(not fine)
