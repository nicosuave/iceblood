"""Random mixtures of settings for AWS: iceblood has to use the same identity as boto3, or refuse where it does.

    aws_random.py ICEBLOOD [--cases 1000] [--seed 1]

One difference is on purpose: complete keys in the environment count even if AWS_PROFILE names a profile that isn't
there."""
import collections
import concurrent.futures as cf
import random
import shutil
import sys

from aws_setup import CONTAINER, MACHINE, PROCESS, ROLE, SSO, SSO_PLACE, SSO_SESSION, WEB, boto3_uses, environment, key_vars, keys, make_home
from common import ROWS, Server, arguments, make_lake, one_line, run

a = arguments(__doc__, ("--cases", {"type": int, "default": 1000}), ("--seed", {"type": int, "default": 1}))
make_lake(a.work)
PROFILES = ["default", "a", "b"]


def mixture(r):
    """An environment and the two files."""
    chance = lambda p: r.random() < p
    env = {"AWS_REGION": "eu-west-1"}
    for p, some in ((0.12, key_vars("A")), (0.2, WEB), (0.25, CONTAINER), (0.4, MACHINE), (0.6, {"AWS_PROFILE": r.choice(PROFILES)})):
        if chance(p):
            env |= some
    config = credentials = ""
    for name in PROFILES:
        if chance(0.15):
            continue
        text = keys(r.choice("BC")) if chance(0.2) else ""
        if chance(0.5):
            text += f"role_arn = {ROLE}{name}\n"
            kind = r.random()
            if kind < 0.6:
                text += f"source_profile = {r.choice(PROFILES)}\n"
            elif kind < 0.8:
                text += f"credential_source = {r.choice(['Environment', 'Ec2InstanceMetadata', 'EcsContainer'])}\n"
            if kind > 0.75 or kind < 0.08:
                text += "web_identity_token_file = ~~/web\n"
        if chance(0.2):
            text += SSO + r.choice([SSO_PLACE, "sso_session = s\n"])
        if chance(0.2):
            text += PROCESS
        if text or chance(0.5):
            config += f"[{'' if name == 'default' else 'profile '}{name}]\noutput = json\n{text}"
        if chance(0.3):
            credentials += f"[{name}]\n{keys(r.choice('DE'))}"
    return env, config + SSO_SESSION, credentials


def check(i):
    env, config, credentials = mixture(random.Random(a.seed * 1_000_003 + i))
    home = f"{a.work}/homes/random-{a.seed}-{i}"
    said = []
    for ours in (False, True):
        with Server("aws_stores.py", a.work) as s:
            address = f"http://127.0.0.1:{s.port}"
            make_home(home, address, config, credentials, "fresh session legacy")
            e = environment(home, address, env)
            if not ours:
                said.append(boto3_uses(address, e))
                continue
            got = run(a.iceblood, e, "--warehouse", "s3://lake/wh", 'select count(*) from "t x"')
            whose = [k[len("s3 "):] for k in s.counts() if k.startswith("s3 ")]
            said.append(whose[0] if str(ROWS) in got and len(whose) == 1 else f"!{one_line(got)}")
    shutil.rmtree(home)
    theirs, mine = said
    fine = theirs == mine or (theirs[0] == mine[0] == "!") or (theirs.startswith("!ProfileNotFound") and mine == "staticA")
    return fine, theirs.split()[0] if theirs[0] == "!" else theirs, f"--- case {i}\nboto3:    {theirs}\niceblood: {mine}\n{env}\n{config}\n{credentials}"


with cf.ThreadPoolExecutor(4) as pool:
    results = list(pool.map(check, range(a.cases)))
different = [text for fine, _, text in results if not fine]
print("\n".join(different[:5]))
print(dict(collections.Counter(kind for _, kind, _ in results)))
print(f"{len(results)} cases, {len(different)} different")
sys.exit(bool(different))
