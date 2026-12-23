"""Whose keys iceblood uses for some forty ways to give it credentials for AWS, compared with boto3, what it says
when there are none, and the same through a signed catalog.

    aws_chain.py ICEBLOOD [LIFE=7 SLOW=2 SLOW_KEYS=0.3 FAIL=3 GLUE_STATUS=400] [--only NAME]...

The settings are those of aws_stores.py, and leave boto3 out. LIFE has to be over 5 seconds."""
import concurrent.futures as cf
import sys

from aws_setup import CONTAINER, MACHINE, PROCESS, ROLE, SSO, SSO_PLACE, SSO_SESSION, WEB, boto3_uses, environment, key_vars, keys, make_home
from common import QUERY, Server, arguments, make_lake, one_line, run, settings_of

R = {"AWS_PROFILE": "r"}
# The environment, ~/.aws/config, ~/.aws/credentials, whose keys to expect or `!` and a part of the error, and the SSO
# tokens that are there.
CASES = {
    "environment": (key_vars("A"), "", f"[default]\n{keys('B')}", "staticA"),
    "environment over profile": (key_vars("A") | {"AWS_PROFILE": "x"}, f"[profile x]\n{keys('B')}", "", "staticA"),
    "credentials file": ({}, "", f"[default]\n{keys('B')}", "staticB"),
    "config file": ({}, f"[default]\n{keys('C')}", "", "staticC"),
    "both files": ({}, f"[default]\n{keys('C')}", f"[default]\n{keys('B')}", "staticB"),
    "profile": ({"AWS_PROFILE": "x y"}, f'[profile "x y"]\n{keys("C")}', f"[default]\n{keys('B')}", "staticC"),
    "role": (R, f"[profile r]\nrole_arn = {ROLE}one\nsource_profile = base\nduration_seconds = 900\n", f"[base]\n{keys('D')}", "staticD(900)>one"),
    "roles in a row": (R, f"[profile r]\nrole_arn = {ROLE}two\nsource_profile = m\n[profile m]\nrole_arn={ROLE}ext\nexternal_id=ex&t=1\nsource_profile=base\nrole_session_name=me@x\n", f"[base]\n{keys('D')}", "staticD>ext>two"),
    "role on itself": ({}, f"[default]\nrole_arn = {ROLE}one\nsource_profile = default\n", f"[default]\n{keys('D')}", "staticD>one"),
    "role on environment": (key_vars("E") | R, f"[profile r]\nrole_arn={ROLE}one\ncredential_source=Environment\n", "", "staticE"),
    "role on machine": (MACHINE | R, f"[profile r]\nrole_arn={ROLE}one\ncredential_source=Ec2InstanceMetadata\nregion=eu-west-1\n", "", "machine>one"),
    "role on container": (CONTAINER | R, f"[profile r]\nrole_arn={ROLE}one\ncredential_source=EcsContainer\n", "", "container>one"),
    "role on process": (R, f"[profile r]\nrole_arn={ROLE}one\nsource_profile=p\n[profile p]\n{PROCESS}", "", "process>one"),
    "role on sso": (R, f"[profile r]\nrole_arn={ROLE}one\nsource_profile=p\n[profile p]\n{SSO}sso_session=s\n{SSO_SESSION}", "", "sso 123456789012 Admin>one", "fresh session"),
    "role on web identity": (R, f"[profile r]\nrole_arn={ROLE}one\nsource_profile=w\n[profile w]\nrole_arn={ROLE}w\nweb_identity_token_file=~~/web\n", "", "web>w>one"),
    "web identity": (WEB, "", "", "web>eks"),
    "web identity over keys": (WEB, "", f"[default]\n{keys('B')}", "web>eks"),
    "web identity in profile": ({}, f"[default]\nrole_arn={ROLE}w\nweb_identity_token_file=~~/web\n", "", "web>w"),
    "sso": ({}, f"[default]\n{SSO}sso_session=s\n{SSO_SESSION}", "", "sso 123456789012 Admin", "fresh session"),
    "sso, refreshed": ({}, f"[default]\n{SSO}sso_session=s\n{SSO_SESSION}", "", "sso 123456789012 Admin", "old session"),
    "sso, legacy": ({}, f"[default]\n{SSO}{SSO_PLACE}", "", "sso 123456789012 Admin", "fresh legacy"),
    "process": ({}, f"[default]\n{PROCESS}", "", "process"),
    "process and keys": ({}, f"[default]\n{PROCESS}", f"[default]\n{keys('B')}", "staticB"),
    "process and config keys": ({}, f"[default]\n{PROCESS}{keys('B')}", "", "process"),
    "container": (CONTAINER, "", "", "container"),
    "container, token in a file": ({"AWS_CONTAINER_CREDENTIALS_FULL_URI": "@/box", "AWS_CONTAINER_AUTHORIZATION_TOKEN_FILE": "~~/box"}, "", "", "container"),
    "container after profile": (CONTAINER, "", f"[default]\n{keys('B')}", "staticB"),
    "machine": (MACHINE, "", "", "machine"),
    "machine after container": (MACHINE | CONTAINER | {"AWS_REGION": "eu-west-1"}, "", "", "container"),
    "no such profile": ({"AWS_PROFILE": "nix"}, "", "", '!profile "nix"'),
    "role denied": (R, f"[profile r]\nrole_arn={ROLE}denied\nsource_profile=b\n", f"[b]\n{keys('A')}", "!AccessDenied User isn't authorized"),
    "half a key": ({"AWS_ACCESS_KEY_ID": "AKSTATICA"}, "", f"[default]\n{keys('B')}", "!AWS_SECRET_ACCESS_KEY"),
    "sso, never logged in": ({}, f"[default]\n{SSO}sso_session=s\n{SSO_SESSION}", "", "!Run aws sso login"),
    "sso, too old": ({}, f"[default]\n{SSO}{SSO_PLACE}", "", "!Run aws sso login", "old legacy"),
    "container refuses": (CONTAINER | {"AWS_CONTAINER_AUTHORIZATION_TOKEN": "no"}, "", "", "!bad token"),
    "process fails": ({}, '[default]\ncredential_process=sh -c "echo nope >&2; exit 4"\n', "", "!nope"),
    "roles in a circle": ({"AWS_PROFILE": "a"}, f"[profile a]\nrole_arn={ROLE}a\nsource_profile=b\n[profile b]\nrole_arn={ROLE}b\nsource_profile=a\n", "", "!based on each other"),
    "nothing": ({}, "[default]\noutput=json\n", "", "!no AWS credentials were found"),
}
CATALOG = ["environment", "roles in a row", "container", "machine", "process", "sso, refreshed", "web identity", "role denied", "nothing"]


def check(job):
    name, catalog = job
    env, config, credentials, want, sso = (*CASES[name], "")[:5]
    title = f"catalog: {name}" if catalog else name
    home = f"{a.work}/homes/{title.replace(' ', '-')}"

    def start():
        s = Server("aws_stores.py", a.work, **settings)
        address = f"http://127.0.0.1:{s.port}"
        make_home(home, address, config, credentials, sso)
        return s, address, environment(home, address, env)

    theirs = None
    if not settings and not catalog:
        s, address, e = start()
        with s:
            theirs = boto3_uses(address, e)
    s, address, e = start()
    with s:
        if catalog:
            got = run(a.iceblood, e | {"ICEBERG_CATALOG_URI": f"{address}/glue", "ICEBERG_CATALOG_AWS_SERVICE": "glue"}, QUERY.format('n."t x"'))
        else:
            got = run(a.iceblood, e, "--warehouse", "s3://lake/wh", QUERY.format('"t x"'))
        counts = s.counts()
    if want[0] == "!":
        fine = want[1:] in got and answer not in got and (theirs is None or theirs[0] == "!")
    else:
        fine = answer in got and f"s3 {want}" in counts and (not catalog or f"glue {want}" in counts) and theirs in (None, want)
    text = f"{'ok  ' if fine else 'FAIL'} {title:28} boto3: {theirs} {counts}"
    return fine, text + ("" if fine and want[0] != "!" else f"\n     {one_line(got, 400)}")


a = arguments(__doc__, ("settings", {"nargs": "*"}), ("--only", {"action": "append", "help": "a case by its name"}))
settings, answer = settings_of(a.settings), make_lake(a.work)["line"]
jobs = [(n, False) for n in CASES] + [(n, True) for n in CATALOG]
if a.only:
    jobs = [j for j in jobs if j[0] in a.only]
with cf.ThreadPoolExecutor(4) as pool:
    results = list(pool.map(check, jobs))
print("\n".join(text for _, text in results))
sys.exit(not all(fine for fine, _ in results))
