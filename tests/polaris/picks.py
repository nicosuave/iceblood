"""Cherry-picks that race with each other, with expiry and with inserts, through a catalog that loses, delays and refuses commits.

    picks.py ICEBLOOD [ROUNDS [SEED]]

Needs what storm.py needs. Each round stages a row by an insert that is rolled back. Then two writers pick that snapshot while a third
expires all it can and a fourth inserts. The staged row must be there once if a pick succeeded, never if both failed for certain, and
at most once if one doesn't know. Every row must still be readable, so no file that a pick took over may have been removed.
"""
import json, os, random, subprocess, sys, tempfile, time, urllib.request, uuid
from concurrent.futures import ThreadPoolExecutor

ice, rounds, seed = os.path.abspath(sys.argv[1]), *[int(sys.argv[i]) if len(sys.argv) > i else d for i, d in ((2, 15), (3, 1))]
LOSSY, STORE = os.environ.get("LOSSY", "http://127.0.0.1:8291/api/catalog"), os.environ.get("STORE", "http://127.0.0.1:9210")
init = tempfile.NamedTemporaryFile("w", suffix=".sql", delete=False)
init.write(f"""create secret (type iceberg, client_id 'root', client_secret 's3cr3t', oauth2_scope 'PRINCIPAL_ROLE:ALL');
attach 'lake' as c (type iceberg, uri '{LOSSY}', access_delegation_mode 'none');"""); init.close()
env = {**os.environ, "AWS_ENDPOINT_URL": STORE, "AWS_ACCESS_KEY_ID": "test", "AWS_SECRET_ACCESS_KEY": "test", "AWS_REGION": "us-east-1"}


def run(sql, wait=0.0):
    time.sleep(wait)
    p = subprocess.run([ice, "--init", init.name, sql], capture_output=True, text=True, env=env)
    return p.returncode, p.stdout.splitlines()[1:], p.stderr.strip()


def must(sql):
    code, rows, err = run(sql)
    if code: sys.exit(f"{sql}\n{err}")
    return rows


def lossy(share):
    urllib.request.urlopen(urllib.request.Request(f"{LOSSY.split('/api')[0]}/_lossy/{share}", method="POST")).read()


rnd, bad, seen = random.Random(seed), [], {"picked": 0, "refused": 0, "unsure": 0}
space = "picks_" + uuid.uuid4().hex[:8]
lossy(0)
must(f"create schema c.{space}")
for version in (2, 3):
    t, name = f"c.{space}.t{version}", f"{space}.t{version}"
    must(f"create table {t} (a int) with ('format-version' = '{version}')")
    must(f"insert into {t} values (0)")
    want = {0: (1, 1)}
    for k in range(1, rounds + 1):
        must(f"insert into {t} values ({k})")
        line = [r.split(",")[0].split("|")[0] for r in must(f"call c.system.ancestors_of('{name}')")]
        must(f"call c.system.rollback_to_snapshot('{name}', {line[1]})")
        # Otherwise the pick only moves the branch.
        must(f"insert into {t} values ({1000 + k})")
        want[1000 + k] = (1, 1)
        lossy(rnd.choice([0, 0.3]))
        pick = f"call c.system.cherrypick_snapshot('{name}', {line[0]})"
        jobs = [pick, pick, f"call c.system.expire_snapshots(table => '{name}', older_than => 99999999999999, retain_last => 1)", f"insert into {t} values ({2000 + k})"]
        with ThreadPoolExecutor(4) as pool: ends = list(pool.map(run, jobs, [rnd.random() * 0.15 for _ in jobs]))
        lossy(0)
        kinds = ["picked" if c == 0 else "unsure" if "may or may not" in e else "refused" for c, _, e in ends]
        for x in kinds[:2]: seen[x] += 1
        want[k] = (1, 1) if "picked" in kinds[:2] else (0, 1) if "unsure" in kinds[:2] else (0, 0)
        want[2000 + k] = {"picked": (1, 1), "unsure": (0, 1), "refused": (0, 0)}[kinds[3]]
        if kinds[:2] == ["picked", "picked"]: bad.append(f"round {k}: both picks succeeded")
        code, rows, err = run(f"select a from {t}")
        if code: bad.append(f"round {k}: {kinds}: {err[:300]}"); break
        have = [int(r) for r in rows]
        for a, (lo, hi) in want.items():
            if not lo <= have.count(a) <= hi: bad.append(f"round {k}: {a} is there {have.count(a)} times, not {lo} to {hi}; {kinds}")
        # What is there now stays.
        want = {a: (have.count(a),) * 2 for a in want}
must(f"drop schema c.{space} cascade")
os.unlink(init.name)
print(json.dumps({"rounds": 2 * rounds, "picks": seen}))
for x in bad[:10]: print(x)
sys.exit(1 if bad else 0)
