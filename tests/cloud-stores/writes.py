"""Creates a table in each store, inserts 3 million rows, lets 8 writers insert at once, and reads it back.

    writes.py ICEBLOOD [LIFE=7 SLOW=0.5 FAIL=5 CUT=6]
    writes.py ICEBLOOD --azurite http://127.0.0.1:10000/devstoreaccount1

The settings are those of stores.py. With --azurite it runs on that emulator instead, see the README."""
import concurrent.futures as cf
import shutil
import sys
import uuid

from common import AZURE_ACCOUNT, AZURE_KEY, ROWS, Server, arguments, make_keys, make_lake, one_line, run, settings_of

a = arguments(__doc__, ("settings", {"nargs": "*"}), ("--azurite", {"help": "the account's address on Azurite, which has the container `lake`"}))
answer, settings = make_lake(a.work), settings_of(a.settings)
make_keys(a.work)
AZURE = {"AZURE_STORAGE_ACCOUNT": AZURE_ACCOUNT, "AZURE_STORAGE_ENDPOINT": a.azurite or "@/az"}
GOOGLE = {"CLOUDSDK_API_ENDPOINT_OVERRIDES_STORAGE": "@/gs"}
AZURE_LAKE = f"abfss://lake@{AZURE_ACCOUNT}.dfs.core.windows.net"
CASES = {"azure key": (AZURE_LAKE, AZURE | {"AZURE_STORAGE_KEY": AZURE_KEY})}
if not a.azurite:
    CASES |= {
        "azure managed identity": ("az://lake", AZURE | {"IDENTITY_ENDPOINT": "@/msi", "IDENTITY_HEADER": "hh"}),
        "google service account": ("gs://lake", GOOGLE | {"GOOGLE_APPLICATION_CREDENTIALS": f"{a.work}/account.json"}),
        "google machine": ("gs://lake", GOOGLE | {"GCE_METADATA_HOST": "@"}),
    }


def make_source():
    """The rows to insert, in a table on this machine."""
    source = f"{a.work}/source"
    if "3000000" not in run(a.iceblood, {}, "--warehouse", source, "select count(*) from t"):
        shutil.rmtree(source, ignore_errors=True)
        with Server("aws_stores.py", a.work) as s:
            env = {"AWS_ACCESS_KEY_ID": "AKSTATICA", "AWS_SECRET_ACCESS_KEY": "secret/A+x", "AWS_REGION": "eu-west-1", "AWS_ENDPOINT_URL_S3": f"http://127.0.0.1:{s.port}/s3"}
            print(one_line(run(a.iceblood, env, "--warehouse", source, "create table t (id bigint, s varchar)")))
            print(one_line(run(a.iceblood, env, "--warehouse", source, 'insert into t select id, s from "s3://lake/wh/t x"')))
    return f"{source}/t"


def check(name, env, warehouse, source):
    table = f"w{uuid.uuid4().hex[:12]}"
    sql = lambda text: one_line(run(a.iceblood, env, "--warehouse", warehouse, text.replace("TABLE", table)))
    said = [sql("create table TABLE (id bigint, s varchar)"), sql("create table TABLE (id bigint)"), sql(f'insert into TABLE select id, s from "{source}"')]
    with cf.ThreadPoolExecutor(8) as pool:
        writers = list(pool.map(lambda i: sql(f"insert into TABLE values ({-1 - i}, 'é {i}')"), range(8)))
    # A writer may give up when the store does. What it said has to be true.
    good = [i for i, text in enumerate(writers) if text.startswith("Count 1")]
    want = f"{ROWS + len(good)},{answer['ids'] - sum(i + 1 for i in good)},{answer['texts'] + len(good)}"
    got = sql("select count(*), sum(id), count(distinct s) from TABLE")
    fine = said[0].startswith("Success") and said[1].endswith("exists already") and said[2].startswith(f"Count {ROWS}") and want in got and (len(good) == 8 or "FAIL" in settings)
    text = f"{'ok  ' if fine else 'FAIL'} {name:24} {len(good)} of 8 writers"
    return fine, text + "".join(f"\n     {t}" for t in {w for i, w in enumerate(writers) if i not in good} | (set() if fine else {*said, got, f"want {want}"}))


def on_stand_in(name, source):
    warehouse, env = CASES[name]
    with Server("stores.py", a.work, WRITE=1, **settings) as s:
        here = f"http://127.0.0.1:{s.port}"
        env = {k: v.replace("@", here[len("http://"):] if k == "GCE_METADATA_HOST" else here) for k, v in env.items()}
        fine, text = check(name, env, f"{warehouse}/{name.replace(' ', '-')}", source)
        return fine, f"{text} {s.counts()}"


source = make_source()
shutil.rmtree(f"{a.work}/written", ignore_errors=True)
with cf.ThreadPoolExecutor(4) as pool:
    results = list(pool.map(lambda n: check(n, CASES[n][1], f"{CASES[n][0]}/new", source) if a.azurite else on_stand_in(n, source), CASES))
print("\n".join(text for _, text in results))
sys.exit(not all(fine for fine, _ in results))
