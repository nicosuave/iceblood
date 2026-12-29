"""Reads files that are in no table from each store: by name, by pattern, from directories and packed, and attached tables.

    files.py ICEBLOOD [LIFE=7 SLOW=0.5 FAIL=5 CUT=6]

The settings are those of stores.py. The answers are those of the same query on the same files on disk."""
import gzip
import json
import os
import shutil
import sys

import pyarrow as pa
import pyarrow.parquet as pq

from common import AZURE_ACCOUNT, AZURE_KEY, Server, arguments, make_keys, make_lake, one_line, run, settings_of

a = arguments(__doc__, ("settings", {"nargs": "*"}))
make_lake(a.work)
make_keys(a.work)
S3_KEYS = {"AWS_ACCESS_KEY_ID": "AKSTATICA", "AWS_SECRET_ACCESS_KEY": "secret/A+x", "AWS_REGION": "eu-west-1"}
# The stand-in, where it keeps the files, their address, and the environment.
CASES = {
    "s3": ("aws_stores.py", "s3/new/files", "s3://new/files", S3_KEYS | {"AWS_ENDPOINT_URL_S3": "@/s3"}),
    "google": ("stores.py", "gs/lake/files", "gs://lake/files", {"CLOUDSDK_API_ENDPOINT_OVERRIDES_STORAGE": "@/gs", "GCE_METADATA_HOST": "@"}),
    "onelake": ("stores.py", "az/lake/files", f"abfss://lake@{AZURE_ACCOUNT}.dfs.core.windows.net/files", {"AZURE_STORAGE_ACCOUNT": AZURE_ACCOUNT, "AZURE_STORAGE_KEY": AZURE_KEY, "AZURE_STORAGE_ENDPOINT": "@/az"}),
    "azure": ("stores.py", "az/lake/files", f"abfss://lake@{AZURE_ACCOUNT}.dfs.core.windows.net/files", {"AZURE_STORAGE_ACCOUNT": AZURE_ACCOUNT, "AZURE_STORAGE_KEY": AZURE_KEY, "AZURE_STORAGE_ENDPOINT": "@/az"}),
}
QUERIES = [
    "select count(*), sum(id), max(name), sum(size.w) from '$D/large one.json'",
    "select count(*), sum(id), min(name), sum(year) from '$D/days/**/*.json' where year >= 2025",
    "select year, count(*), sum(id) from read_json('$D/days', hive_partitioning = true) group by 1 order by 1",
    "select count(*), sum(id) from '$D/days/year=2026/*.ndjson.gz'",
    "select count(*), sum(id) from ['$D/large one.json', '$D/days/year=2025/0.json'] (union_by_name = true)",
    "select count(*), min(json->>'name') from read_ndjson_objects('$D/days/year=2025/[0-1].json')",
    "select count(*), sum(id), max(name), sum(w) from '$D/large one.csv'",
    "select year, count(*), sum(id), min(name) from '$D/tables/**/*.csv*' group by 1 order by 1",
    "select count(*), sum(id) from read_csv(['$D/large one.csv', '$D/tables/year=2025/0.csv'], union_by_name = true)",
    "attach '$D/attached' as l (type listing); select sum(id), min(name) from l.\"a & b\".old.\"50%\"",
    "attach '$D/attached' as l (type listing); select min(table_schema), string_agg(table_schema || '.' || table_name, ' ' order by table_schema || '.' || table_name) from information_schema.tables",
    "attach '$D/attached' as l (type listing); use l.many; select sum(id) from t3",
    # Directories by name. One of them is called like a file.
    "select count(*), sum(id), min(name) from read_csv('$D/flat')",
    "select count(*), sum(id), min(name) from read_csv('$D/flat/')",
    "select count(*), sum(id), min(name) from '$D/flat/*'",
    "select count(*), sum(id), min(name) from '$D/flat/**/*.csv'",
    "select count(*), sum(id) from '$D/flat/part.csv'",
    "select year, count(*), sum(id) from read_csv('$D/days_csv', hive_partitioning = true) group by 1 order by 1",
    "attach ':memory:' as m; use m; create table t (id bigint, name varchar, w bigint) with (format = 'csv', location = '$D/flat', header = 'true'); select count(*), sum(id), min(name) from t",
    "attach ':memory:' as m; use m; create table t (id bigint, name varchar, w bigint) with (format = 'csv', location = '$D/hollow'); select count(*), coalesce(sum(id), 0) from t",
    "attach ':memory:' as m; use m; create table t (id bigint, name varchar, w bigint) with (format = 'csv', location = '$D/hollow/empty.csv'); select count(*), coalesce(sum(id), 0) from t",
    "select count(*) from read_csv('$D/hollow/none', allow_empty = false)",
    "select count(*) from '$D/none/*.csv'",
    "select count(*) from '$D/none/*.json'",
]


def rows(ids):
    return "".join(json.dumps({"id": i, "name": f"name é {i}", "size": {"w": i % 7, "h": None}}) + "\n" for i in ids).encode()


def make(to):
    shutil.rmtree(to, ignore_errors=True)
    for year in (2024, 2025, 2026):
        os.makedirs(f"{to}/days/year={year}")
        for i in range(3):
            open(f"{to}/days/year={year}/{i}.json", "wb").write(rows(range(year * 1000 + i * 100, year * 1000 + i * 100 + 50)))
    with gzip.open(f"{to}/days/year=2026/more.ndjson.gz", "wb") as f:
        f.write(rows(range(20000)))
    def table(ids): return ("id,name,w\n" + "".join(f'{i},"name, é {i}",{i % 7}\n' for i in ids)).encode()
    for year in (2025, 2026):
        os.makedirs(f"{to}/tables/year={year}")
        open(f"{to}/tables/year={year}/0.csv", "wb").write(table(range(year, year + 50)))
        with gzip.open(f"{to}/tables/year={year}/more.csv.gz", "wb") as f:
            f.write(table(range(20000)))
    for year in (2025, 2026):
        os.makedirs(f"{to}/days_csv/year={year}")
        open(f"{to}/days_csv/year={year}/0.csv", "wb").write(table(range(year, year + 50)))
    os.makedirs(f"{to}/flat/part.csv")
    open(f"{to}/flat/1.csv", "wb").write(table(range(10)))
    open(f"{to}/flat/part.csv/2.csv", "wb").write(table(range(10, 30)))
    os.makedirs(f"{to}/hollow/none")
    open(f"{to}/hollow/empty.csv", "wb").close()
    for i, name in enumerate(["one", "two", "a & b/x", "a & b/old/50%", "_kept/x", *(f"many/t{n}" for n in range(8))]):
        file = f"{to}/attached/{name}"
        os.makedirs(os.path.dirname(file), exist_ok=True)
        pq.write_table(pa.table({"id": range(i * 100, i * 100 + 10), "name": [f"n{n}" for n in range(10)]}), f"{file}.parquet")
        fields = [{"id": 1, "name": "id", "type": "long"}, {"id": 2, "name": "name", "type": "string"}]
        json.dump({"schema": {"fields": fields}, "files": [{"path": os.path.basename(file) + ".parquet", "size": os.path.getsize(f"{file}.parquet")}]}, open(f"{file}.json", "w"))
    # Large enough to be read in parts.
    open(f"{to}/large one.csv", "wb").write(table(range(400_000)))
    open(f"{to}/large one.json", "wb").write(rows(range(400_000)))


fine = True
for name, (script, kept, there, env) in CASES.items():
    here = f"{a.work}/written/{kept}"
    make(here)
    with Server(script, a.work, WRITE=1, **({"FOLDERS": 1} if name == "onelake" else {}), **settings_of(a.settings)) as s:
        host = f"127.0.0.1:{s.port}"
        env = {k: v.replace("@", host if k == "GCE_METADATA_HOST" else f"http://{host}") for k, v in env.items()}
        for q in QUERIES:
            # The time that a query took differs, and a message names the file.
            want, got = (one_line(run(a.iceblood, env, q.replace("$D", d))).split("time_us")[0].replace(d, "") for d in (here, there))
            good = want == got and ("none" in q) != ("sum" in q or "min" in q)
            fine = fine and good
            print("ok  " if good else "FAIL", name, q, *([] if good else [f"\n   disk  {want}\n   store {got}"]), flush=True)
sys.exit(not fine)
