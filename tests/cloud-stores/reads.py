"""Reads a table of 3 million rows with every kind of credentials that Google, Azure and a REST catalog know, and
from a web server that redirects.

    reads.py ICEBLOOD [LIFE=7 SLOW=2 FAIL=9 HANG=20 CUT=5]

The settings are those of stores.py. LIFE has to be over 5 seconds, since renewals are at least that far apart."""
import concurrent.futures as cf
import sys

from common import AZURE_ACCOUNT, AZURE_KEY, LOCATIONS, QUERY, WEB_PORT, Server, arguments, make_keys, make_lake, one_line, run, settings_of

a = arguments(__doc__, ("settings", {"nargs": "*"}))
answer, settings = make_lake(a.work)["line"], settings_of(a.settings)
make_keys(a.work)
AZURE = {"AZURE_STORAGE_ACCOUNT": AZURE_ACCOUNT, "AZURE_STORAGE_ENDPOINT": "@/az"}
PRINCIPAL = AZURE | {"AZURE_TENANT_ID": "te n", "AZURE_CLIENT_ID": "cl/1", "AZURE_AUTHORITY_HOST": "@/"}
GOOGLE = {"CLOUDSDK_API_ENDPOINT_OVERRIDES_STORAGE": "@/gs"}
CATALOG = {"ICEBERG_CATALOG_URI": "@/cat"}
# The stand-in's own settings, iceblood's environment, the warehouse and the table.
CASES = {
    "azure key": ({}, AZURE | {"AZURE_STORAGE_KEY": AZURE_KEY}, LOCATIONS["az"][:-4], '"t x"'),
    "azure secret": ({}, PRINCIPAL | {"AZURE_CLIENT_SECRET": "s&c="}, LOCATIONS["az"][:-4], '"t x"'),
    "azure federated": ({}, PRINCIPAL | {"AZURE_FEDERATED_TOKEN_FILE": f"{a.work}/federated"}, LOCATIONS["az"][:-4], '"t x"'),
    "azure managed identity": ({}, AZURE | {"IDENTITY_ENDPOINT": "@/msi", "IDENTITY_HEADER": "hh"}, "az://lake/wh", '"t x"'),
    "google machine": ({}, GOOGLE | {"GCE_METADATA_HOST": "@"}, "gs://lake/wh", '"t x"'),
    "google service account": ({}, GOOGLE | {"GOOGLE_APPLICATION_CREDENTIALS": f"{a.work}/account.json"}, "gs://lake/wh", '"t x"'),
    "web": ({}, {}, LOCATIONS["web"][:-4], '"t x"'),
    "catalog, google": ({}, CATALOG, "", "gs.t"),
    "catalog, google, old": ({"IN_CONFIG": 1}, CATALOG, "", "gs.t"),
    "catalog, azure": ({}, CATALOG, "", "az.t"),
    "catalog, azure, no end": ({"NO_END": 1}, CATALOG, "", "az.t"),
}


def check(name):
    own, env, warehouse, table = CASES[name]
    with Server("stores.py", a.work, WEB_PORT if name == "web" else 0, **settings, **own) as s:
        here = f"http://127.0.0.1:{s.port}"
        env = {k: v.replace("@", here[len("http://"):] if k == "GCE_METADATA_HOST" else here) for k, v in env.items()}
        got = run(a.iceblood, env, *(["--warehouse", warehouse] if warehouse else []), QUERY.format(table))
        counts = s.counts()
    fine = answer in got and "LEAK" not in counts
    return fine, f"{'ok  ' if fine else 'FAIL'} {name:24} {counts}" + ("" if fine else f"\n     {one_line(got)}\n     {s.log}")


with cf.ThreadPoolExecutor(3) as pool:
    results = list(pool.map(check, CASES))
print("\n".join(text for _, text in results))
sys.exit(not all(fine for fine, _ in results))
