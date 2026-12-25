"""repeats.py ICEBLOOD [REPEATS]: each of queries/*.sql repeated in one session, on the tables of make.py behind s3sim without TLS.

Prints the first run, the median of the later ones, and how long scans and groupings ran in those, in ms. The rest is the catalog, planning and
what comes after the grouping. STORE is the address of s3sim, by default http://127.0.0.1:9100."""
import glob
import json
import os
import statistics
import subprocess
import sys
import tempfile
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
binary, repeats = os.path.abspath(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else 9
store = os.environ.get("STORE", "http://127.0.0.1:9100")
home = tempfile.mkdtemp(prefix="iceblood-repeats-")
env = {"PATH": "/usr/bin:/bin", "HOME": home, "TZ": "UTC", "AWS_ENDPOINT_URL": store, "AWS_ACCESS_KEY_ID": "k", "AWS_SECRET_ACCESS_KEY": "s", "AWS_REGION": "us-east-1"}
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
opener.open(urllib.request.Request(f"{store}/_sim/set?latency-us=1000&jitter-us=0&conn-mbps=0&total-mbps=1250", data=b"")).read()
with open(f"{home}/init.sql", "w") as f:
    f.write(f"ATTACH '' AS big (TYPE iceberg, URI '{store}/shapes/cat', AUTHORIZATION_TYPE 'none');\n")


def covered(spans):
    """How long at least one of the spans ran."""
    total, end = 0, 0
    for a, b in sorted(spans):
        total, end = total + max(0, b - max(a, end)), max(end, b)
    return total / 1e6


def collect(span, found):
    for c in span["spans"]:
        found.setdefault(c["name"].split()[0], []).append((c["start_ns"], c["start_ns"] + c["elapsed_ns"]))
        collect(c, found)
    return found


print("| Query | First | Repeat | Scans | Groupings |\n|---|---:|---:|---:|---:|")
for path in sorted(glob.glob(f"{HERE}/queries/*.sql")):
    with open(path) as f, open(f"{home}/all.sql", "w") as out:
        out.write((f.read().strip().rstrip(";") + ";\n") * repeats)
    profile = f"{home}/profile.json"
    open(profile, "w").close()
    p = subprocess.run([binary, "--init", f"{home}/init.sql", "--workers", "3", "--profile-output", profile, "--file", f"{home}/all.sql"], env=env, capture_output=True, text=True)
    if p.returncode:
        sys.exit(p.stderr[-1000:])
    runs = [json.loads(line)["spans"][0] for line in open(profile)][-repeats:]
    # The pages of a column are kept decompressed only after a few.
    late = [(r["elapsed_ns"] / 1e6, collect(r, {})) for r in runs[repeats // 3:]]
    middle = [statistics.median(x) for x in ([t for t, _ in late], [covered(s.get("scan", [])) for _, s in late], [covered(s.get("aggregate", [])) for _, s in late])]
    print(f"| {os.path.basename(path)[:-4]} | {runs[0]['elapsed_ns'] / 1e6:.0f} | " + " | ".join(f"{x:.1f}" for x in middle) + " |", flush=True)
