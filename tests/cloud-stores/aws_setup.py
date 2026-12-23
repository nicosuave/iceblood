"""Settings for AWS as people have them, and what boto3 makes of the same ones."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time

ROLE = "arn:aws:iam::123456789012:role/"
START = "https://d-1.awsapps.com/start"


def keys(n):
    return f"aws_access_key_id = AKSTATIC{n}\naws_secret_access_key = secret/{n}+x\n"


def key_vars(n):
    return {"AWS_ACCESS_KEY_ID": f"AKSTATIC{n}", "AWS_SECRET_ACCESS_KEY": f"secret/{n}+x"}


# In all of these @ is the stand-in's address and ~~ the home directory.
MACHINE = {"AWS_EC2_METADATA_SERVICE_ENDPOINT": "@/imds"}
CONTAINER = {"AWS_CONTAINER_CREDENTIALS_FULL_URI": "@/box", "AWS_CONTAINER_AUTHORIZATION_TOKEN": "box-token"}
WEB = {"AWS_WEB_IDENTITY_TOKEN_FILE": "~~/web", "AWS_ROLE_ARN": f"{ROLE}eks"}
PROCESS = "credential_process = curl -s @/process\n"
SSO = "sso_account_id = 123456789012\nsso_role_name = Admin\n"
SSO_PLACE = f"sso_start_url = {START}\nsso_region = eu-west-1\n"
SSO_SESSION = f"[sso-session s]\n{SSO_PLACE}"


def make_home(home, address, config, credentials, sso=""):
    """`sso` says which tokens `aws sso login` left: `fresh` or `old`, and for which kind of profile, `session`
    or `legacy`."""
    shutil.rmtree(home, ignore_errors=True)
    os.makedirs(f"{home}/.aws/sso/cache")
    for name, text in (("config", config), ("credentials", credentials)):
        if text:
            with open(f"{home}/.aws/{name}", "w") as f:
                f.write(text.replace("@/", f"{address}/").replace("~~", home))
    for name, text in (("web", "web.id+tok/en="), ("box", "box-token")):
        with open(f"{home}/{name}", "w") as f:
            f.write(text)
    utc = lambda seconds: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + seconds))
    fresh = "fresh" in sso
    for kind, name in (("session", "s"), ("legacy", START)):
        if kind in sso:
            with open(f"{home}/.aws/sso/cache/{hashlib.sha1(name.encode()).hexdigest()}.json", "w") as f:
                json.dump({
                    "startUrl": START, "region": "eu-west-1", "accessToken": "live-token" if fresh else "gone", "expiresAt": utc(36_000 if fresh else -60),
                    "clientId": "cid", "clientSecret": 'cs"x', "registrationExpiresAt": utc(900_000), "refreshToken": "refresh-1",
                }, f)


def environment(home, address, env):
    """`env` and the stand-in's addresses. EC2's service is only there where `env` says so."""
    out = {
        "PATH": os.environ["PATH"], "HOME": home, "NO_PROXY": "127.0.0.1",
        "AWS_ENDPOINT_URL_S3": f"{address}/s3", "AWS_ENDPOINT_URL_STS": f"{address}/sts",
        "AWS_ENDPOINT_URL_SSO": f"{address}/sso", "AWS_ENDPOINT_URL_SSO_OIDC": f"{address}/oidc",
    } | {k: v.replace("@/", f"{address}/").replace("~~", home) for k, v in env.items()}
    if "AWS_EC2_METADATA_SERVICE_ENDPOINT" in out:
        # The machine says where it is.
        return out
    return {"AWS_REGION": "eu-west-1", "AWS_EC2_METADATA_DISABLED": "true"} | out


BOTO = """
import boto3, sys, urllib.request
try:
    c = boto3.Session(region_name="eu-west-1").get_credentials()
    print("!none" if c is None else urllib.request.urlopen(sys.argv[1] + c.get_frozen_credentials().access_key).read().decode())
except Exception as e:
    print("!" + type(e).__name__, str(e)[:150].replace("\\n", " "))
"""


def boto3_uses(address, env):
    """Whose keys boto3 takes, or `!` and why it takes none."""
    return subprocess.run([sys.executable, "-c", BOTO, f"{address}/who?k="], env=env, capture_output=True, text=True).stdout.strip()
