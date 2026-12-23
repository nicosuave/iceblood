"""Creates and fills a table on S3 with keys that are given, assumed, or a machine's, and what is said without any.

    aws_writes.py ICEBLOOD [LIFE=7]"""
import shutil
import sys

from aws_setup import MACHINE, ROLE, environment, key_vars, keys, make_home
from common import ROWS, Server, arguments, make_lake, one_line, run, settings_of

a = arguments(__doc__, ("settings", {"nargs": "*"}))
answer = make_lake(a.work)
shutil.rmtree(f"{a.work}/written/s3", ignore_errors=True)
ROLE_PROFILE = {"AWS_PROFILE": "r"}
CASES = {
    "keys": (key_vars("A"), "", "", "staticA"),
    "role": (ROLE_PROFILE, f"[profile r]\nrole_arn={ROLE}one\nsource_profile=b\n", f"[b]\n{keys('D')}", "staticD>one"),
    "machine": (MACHINE, "", "", "machine"),
    "denied": (ROLE_PROFILE, f"[profile r]\nrole_arn={ROLE}denied\nsource_profile=b\n", f"[b]\n{keys('D')}", "!AccessDenied"),
    "none": ({}, "", "", "!no AWS credentials were found"),
}
fine = True
for name, (env, config, credentials, want) in CASES.items():
    with Server("aws_stores.py", a.work, **settings_of(a.settings)) as s:
        address = f"http://127.0.0.1:{s.port}"
        home = f"{a.work}/homes/writes-{name}"
        make_home(home, address, config, credentials)
        e = environment(home, address, env)
        said = [one_line(run(a.iceblood, e, "--warehouse", "s3://new/wh", text.replace("TABLE", name)), 400) for text in (
            "create table TABLE (id bigint, s varchar)",
            "create table if not exists TABLE (id bigint, s varchar)",
            'insert into TABLE select id, s from "s3://lake/wh/t x"',
            "insert into TABLE values (-1, null)",
            "select count(*), sum(id), count(s) from TABLE",
        )]
        counts = s.counts()
    if want[0] == "!":
        good = all(want[1:] in t for t in said)
    else:
        good = f"{ROWS + 1},{answer['ids'] - 1},{ROWS}" in said[-1] and f"s3 PUT {want}" in counts
    fine = fine and good
    print("ok  " if good else "FAIL", name, counts, *([] if good else said), sep="\n     " if not good else " ")
sys.exit(not fine)
