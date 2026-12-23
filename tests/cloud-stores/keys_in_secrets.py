"""Reads and writes with the keys in CREATE SECRET, for every store, checks what is refused, and that no key is ever
printed.

    keys_in_secrets.py ICEBLOOD"""
import os
import sys

from aws_setup import ROLE, keys, make_home
from common import AZURE_ACCOUNT, AZURE_KEY, GOOGLE_KEY, GOOGLE_SECRET, LOCATIONS, QUERY, Server, arguments, make_keys, make_lake, one_line, run

a = arguments(__doc__)
answer = make_lake(a.work)["line"]
make_keys(a.work)
HIDDEN = ["secret/A+x", "secret/B+x", "secret/C+x", "secret/D+x", GOOGLE_SECRET, AZURE_KEY, "s&c=", "tok-en/123", "AKSTATICA"]
bad = n = 0


def check(name, want, got, fine=True):
    """`want` is part of what is printed. No key may be."""
    global bad, n
    n += 1
    leaks = [h for h in HIDDEN if h.lower() in got.lower()]
    if want not in got or leaks or not fine:
        bad += 1
        print(f"FAIL {name}\n     want {want}\n     got  {one_line(got, 400)}{' LEAK' if leaks else ''}")


def key(n):
    return f"KEY_ID 'AKSTATIC{n}', SECRET 'secret/{n}+x'"


with Server("aws_stores.py", a.work) as s:
    at, home = f"http://127.0.0.1:{s.port}", f"{a.work}/homes/secrets"
    make_home(home, at, f"[profile c]\n{keys('C')}[profile r]\nrole_arn={ROLE}one\nsource_profile=b\n[profile b]\n{keys('D')}", "")
    # The variables have keys that aren't the ones to use.
    env = {"HOME": home, "AWS_ACCESS_KEY_ID": "AKSTATICE", "AWS_SECRET_ACCESS_KEY": "secret/E+x", "AWS_EC2_METADATA_DISABLED": "true", "AWS_ENDPOINT_URL_STS": f"{at}/sts", "K": "secret/A+x"}
    rest = f"REGION 'eu-west-1', ENDPOINT '127.0.0.1:{s.port}/s3', USE_SSL false"
    table = QUERY.format("'s3://lake/wh/t x'")

    def uses(name, sql, whose, query=table):
        before = s.counts()
        got = run(a.iceblood, env, f"{sql}; {query}")
        used = {k for k, v in s.counts().items() if v != before.get(k) and k.startswith("s3 ")}
        check(name, answer, got + ("" if used == {f"s3 {whose}"} else f" used {used}"), used == {f"s3 {whose}"})

    uses("keys", f"CREATE SECRET (TYPE s3, {key('A')}, {rest})", "staticA")
    uses("getenv", f"CREATE SECRET (TYPE s3, KEY_ID 'AKSTATICA', SECRET getenv('K'), {rest})", "staticA")
    uses("path style", f"CREATE SECRET (TYPE s3, PROVIDER config, {key('A')}, {rest}, URL_STYLE 'path')", "staticA")
    uses("scope", f"CREATE SECRET (TYPE s3, {key('A')}, {rest}); CREATE SECRET b (TYPE s3, {key('B')}, {rest}, SCOPE 's3://lake/wh'); CREATE SECRET c (TYPE s3, {key('C')}, {rest}, SCOPE 's3://lake/other')", "staticB")
    uses("another scope", f"CREATE SECRET (TYPE s3, {key('A')}, {rest}); CREATE SECRET c (TYPE s3, {key('C')}, {rest}, SCOPE 's3://lake/other')", "staticA")
    uses("replaced", f"CREATE SECRET (TYPE s3, {key('A')}, {rest}); CREATE OR REPLACE SECRET (TYPE s3, {key('B')}, {rest})", "staticB")
    uses("dropped", f"CREATE SECRET (TYPE s3, {key('A')}, {rest}); CREATE SECRET b (TYPE s3, {key('B')}, {rest}, SCOPE 's3://lake'); DROP SECRET b", "staticA")
    uses("chain", f"CREATE SECRET (TYPE s3, PROVIDER credential_chain, {rest})", "staticE")
    uses("profile", f"CREATE SECRET (TYPE s3, PROVIDER credential_chain, PROFILE 'c', CHAIN 'config', {rest})", "staticC")
    uses("profile with a role", f"CREATE SECRET (TYPE s3, PROVIDER credential_chain, PROFILE 'r', {rest})", "staticD>one")
    uses("r2", f"CREATE SECRET (TYPE r2, {key('B')}, ACCOUNT_ID 'abc', {rest})", "staticB", QUERY.format("'r2://lake/wh/t x/data/*.parquet'"))
    uses("r2, scope s3://", f"CREATE SECRET (TYPE r2, {key('B')}, ACCOUNT_ID 'abc', {rest}, SCOPE 's3://lake')", "staticB")
    # Keys for one never go to the other.
    before = s.counts()
    check("r2 without a secret", "r2:// needs a secret", run(a.iceblood, env | {"AWS_ENDPOINT_URL_S3": f"{at}/s3"}, f"CREATE SECRET (TYPE s3, {key('A')}, {rest}); " + QUERY.format("'r2://lake/wh/t x'")))
    check("r2 without a secret asks nobody", "", str(s.counts()), s.counts() == before)
    with open(f"{home}/init.sql", "w") as f:
        f.write(f"CREATE SECRET (TYPE s3, KEY_ID 'AKSTATICA', SECRET getenv('K'), {rest});")
    init = ["--init", f"{home}/init.sql"]
    check("init.sql", answer, run(a.iceblood, env, *init, table))
    check("init.sql, folder", answer, run(a.iceblood, env, *init, "--folder", "s3://lake/wh", QUERY.format('"t x"')))
    check("explain", "", run(a.iceblood, env, *init, "--explain", table))
    check("explain analyze", "", run(a.iceblood, env, *init, "--stats", "EXPLAIN ANALYZE " + table))
    check("wrong key", "lake/wh/t x", run(a.iceblood, env, f"CREATE SECRET (TYPE s3, KEY_ID 'AKSTATICA', SECRET 'secret/B+x', {rest}); {table}"))

    # A catalog of AWS, signed with a secret's keys, whose tables are then read with them too.
    glue = f"ATTACH '123' AS g (TYPE iceberg, URI '{at}/glue', AUTHORIZATION_TYPE 'sigv4', DEFAULT_REGION 'eu-west-1'"
    query = QUERY.format('g.n."t x"')
    check("catalog", answer, run(a.iceblood, env, f"CREATE SECRET mine (TYPE s3, {key('A')}, {rest}); {glue}, SECRET mine); {query}"))
    check("catalog's keys", "", str(s.counts()), "glue staticA" in s.counts() and "glue staticE" not in s.counts())
    check("catalog, a profile's role", "PROFILE that has keys", run(a.iceblood, env, f"CREATE SECRET mine (TYPE s3, PROVIDER credential_chain, PROFILE 'r', {rest}); {glue}, SECRET mine); {query}"))
    check("catalog, not of AWS", "needs a secret of TYPE iceberg", run(a.iceblood, env, f"CREATE SECRET mine (TYPE s3, {key('A')}); ATTACH '' AS g (TYPE iceberg, URI 'http://x', SECRET mine)"))
    check("catalog, a token as a secret's name", "there is no secret with the name", run(a.iceblood, env, "ATTACH '' AS g (TYPE iceberg, URI 'http://x', SECRET 'tok-en/123')"))

    # Mistakes, each with a key close by.
    for sql, want in [
        ("CREATE SECRET (TYPE s3, KEY_ID 'AKSTATICA')", "KEY_ID and SECRET go together"),
        ("CREATE SECRET (TYPE s3, SECRET 'secret/A+x')", "KEY_ID and SECRET go together"),
        ("CREATE SECRET (TYPE s3, KEY_ID 'AKSTATICA' SECRET 'secret/A+x')", "should be here"),
        ("CREATE SECRET (TYPE s3, KEY_ID 'AKSTATICA', SECRET 'secret/A+x' 'tok-en/123')", "should be here"),
        ("CREATE SECRET (TYPE s3, KEY_ID, 'AKSTATICA')", "should be here"),
        ('CREATE SECRET (TYPE s3, "secret/A+x")', "isn't known"),
        ("CREATE SECRET (TYPE s3, KEY_ID 'AKSTATICA', SECRET 'secret/A+x", "this quote is never closed"),
        ("CREATE SECRET (TYPE s3, KEY_ID 'AKSTATICA', SECRET 'secret/A+x') 'secret/A+x'", "should be here"),
        ("CREATE SECRET (TYPE 'secret/A+x')", "secrets of that TYPE"),
        ("CREATE SECRET (TYPE s3, KEY_ID getenv('tok-en/123'))", "getenv() names isn't set"),
        ("CREATE SECRET (TYPE s3, KEY_ID getenv('NOT_SET'))", "NOT_SET isn't set"),
        ("CREATE SECRET (TYPE s3, PROVIDER 'secret/A+x')", "is config or credential_chain"),
        ("CREATE SECRET (TYPE s3, URL_STYLE 'secret/A+x')", "URL_STYLE is vhost or path"),
        ("CREATE SECRET (TYPE s3, USE_SSL 'secret/A+x', ENDPOINT 'x')", "USE_SSL is true or false"),
        ("CREATE SECRET (TYPE s3, SCOPE 'secret/A+x')", "the SCOPE of a secret"),
        ("CREATE SECRET (TYPE s3, SCOPE 'gs://x')", "the SCOPE of a secret"),
        ("CREATE SECRET (TYPE s3, KMS_KEY_ID 'secret/A+x')", "can't have KMS_KEY_ID"),
        ("CREATE SECRET (TYPE s3, PROVIDER credential_chain, KEY_ID 'AKSTATICA')", "KEY_ID goes with PROVIDER config"),
        ("CREATE SECRET (TYPE r2, KEY_ID 'AKSTATICA', SECRET 'secret/A+x')", "needs the ACCOUNT_ID"),
        ("CREATE SECRET (TYPE s3, KEY_ID 'AKSTATICA', SECRET 'secret/A+x'); CREATE SECRET (TYPE s3)", "there is a secret called __default_s3 already"),
        ("CREATE SECRET (TYPE azure, CONNECTION_STRING 'secret/A+x')", "names no account"),
        ("CREATE SECRET (TYPE azure, PROVIDER service_principal, CLIENT_SECRET 's&c=')", "needs a TENANT_ID"),
        ("CREATE SECRET (TYPE azure, ACCOUNT_NAME 'x', CLIENT_SECRET 's&c=')", "CLIENT_SECRET doesn't go with PROVIDER config"),
        ("CREATE SECRET (TYPE s3, KEY_ID 'AKSTATICA\n', SECRET 'secret/A+x'); SELECT * FROM 's3://lake/wh/t x'", "hold characters that a request can't"),
        ("ATTACH '' AS g (TYPE iceberg, URI 'http://x', TOKEN 'tok-en/123' 'tok-en/123')", "should be here"),
        ("ATTACH '' AS g (TYPE iceberg, URI 'http://x', \"tok-en/123\")", "isn't supported"),
        ("CREATE SECRET (TYPE s3, KEY_ID 'AKSTATICA', SECRET 'secret/A+x'); SELECT * FROM duckdb_secrets()", ""),
        ("EXPLAIN CREATE SECRET (TYPE s3, KEY_ID 'AKSTATICA', SECRET 'secret/A+x')", ""),
        ("CREATE TABLE SECRET (TYPE s3, KEY_ID 'AKSTATICA', SECRET 'secret/A+x')", ""),
        ("CREATE SECRETS (TYPE s3, KEY_ID 'AKSTATICA', SECRET 'secret/A+x')", ""),
    ]:
        check(sql, want, run(a.iceblood, env, sql))

with Server("stores.py", a.work) as s, Server("stores.py", a.work, WRITE=1) as w:
    at = f"127.0.0.1:{s.port}"
    base = {"AZURE_AUTHORITY_HOST": f"http://{at}/", "GCE_METADATA_HOST": at, "IDENTITY_ENDPOINT": f"http://{at}/msi", "IDENTITY_HEADER": "hh"}
    google, azure = QUERY.format("'gs://lake/wh/t x'"), QUERY.format(f"'{LOCATIONS['az']}'")
    pair = f"KEY_ID '{GOOGLE_KEY}', SECRET '{GOOGLE_SECRET}'"
    there, az = f"ENDPOINT 'http://{at}/gs'", f"ENDPOINT 'http://{at}/az', ACCOUNT_NAME '{AZURE_ACCOUNT}'"
    string = f"DefaultEndpointsProtocol=http;AccountName={AZURE_ACCOUNT};AccountKey={AZURE_KEY};BlobEndpoint=http://{at}/az;"
    account = f"abfss://lake@{AZURE_ACCOUNT}.dfs.core.windows.net/"
    for name, sql, query in [
        ("google, hmac", f"CREATE SECRET (TYPE gcs, {pair}, {there})", google),
        ("google, chain", f"CREATE SECRET (TYPE gcs, PROVIDER credential_chain, {there})", google),
        ("azure, connection string", f"CREATE SECRET (TYPE azure, CONNECTION_STRING '{string}')", azure),
        ("azure, scope az://", f"CREATE SECRET (TYPE azure, CONNECTION_STRING '{string}', SCOPE 'az://lake/')", QUERY.format("'az://lake/wh/t x/data/*.parquet'")),
        ("azure, scope abfss://", f"CREATE SECRET (TYPE azure, CONNECTION_STRING '{string}', SCOPE '{account}')", azure),
        ("azure, an account's scope", f"CREATE SECRET (TYPE azure, CONNECTION_STRING '{string}', SCOPE 'az://{AZURE_ACCOUNT}.blob.core.windows.net/')", azure),
        ("azure, service principal", f"CREATE SECRET (TYPE azure, PROVIDER service_principal, TENANT_ID 'te n', CLIENT_ID 'cl/1', CLIENT_SECRET 's&c=', {az})", azure),
        ("azure, managed identity", f"CREATE SECRET (TYPE azure, PROVIDER managed_identity, {az})", azure),
        ("azure, chain", f"CREATE SECRET (TYPE azure, PROVIDER credential_chain, {az})", azure),
    ]:
        check(name, answer, run(a.iceblood, base, f"{sql}; {query}"))
    check("google, wrong token", "401", run(a.iceblood, {}, f"CREATE SECRET (TYPE gcs, BEARER_TOKEN 'tok-en/123', {there}); {google}"))
    check("azure, wrong token", "403", run(a.iceblood, {}, f"CREATE SECRET (TYPE azure, PROVIDER access_token, ACCESS_TOKEN 'tok-en/123', {az}); {azure}"))
    # Writing signs what makes sure that a file is new.
    there = f"CREATE SECRET (TYPE gcs, {pair}, ENDPOINT 'http://127.0.0.1:{w.port}/gs')"
    check("google, hmac, write", "n\n3", run(a.iceblood, {}, "--folder", f"gs://lake/secrets-{os.getpid()}", f"{there}; CREATE TABLE t AS SELECT 1 AS i UNION ALL SELECT 2; INSERT INTO t VALUES (3); SELECT count(*) AS n FROM t"))
    check("signed by hmac", "", str(w.counts()), w.counts().get("hmac", 0) > 5)

print(n, "checks,", bad, "wrong")
sys.exit(bool(bad))
