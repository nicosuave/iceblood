"""What a statement says when a catalog calls its commit a conflict: the catalog's own reason if the table shows no change of another
writer. refused.py ICEBLOOD ; needs pyiceberg and boto3."""
import os, socket, subprocess, sys, tempfile, time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ICEBLOOD = os.path.abspath(sys.argv[1])
MADE = "CREATE TABLE cat.default.t (id BIGINT, v BIGINT); INSERT INTO cat.default.t VALUES (1, 10), (2, 20), (3, 30)"
REPLACE = "CREATE OR REPLACE TABLE cat.default.t AS SELECT 7::BIGINT AS id, 70::BIGINT AS v UNION ALL SELECT 8, 80"
# What the catalog refuses, a statement, and whether it fails.
CASES = [
    ("", REPLACE, False),
    # The new snapshot takes the place of the old one, so `main` needn't go first.
    ("remove-snapshot-ref", REPLACE, False),
    ("assert-last-assigned-field-id", REPLACE, True),
    ("add-schema", "ALTER TABLE cat.default.t ADD COLUMN w BIGINT", True),
]


def main():
    bad = 0
    for refuse, statement, fails in CASES:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]
        with tempfile.TemporaryDirectory() as d:
            server = subprocess.Popen([sys.executable, f"{HERE}/rest_catalog.py", str(port), d, "lake"], env=os.environ | {"REFUSE": refuse}, stdout=subprocess.DEVNULL)
            try:
                for _ in range(200):
                    try: urllib.request.urlopen(f"http://127.0.0.1:{port}/v1/config"); break
                    except OSError: time.sleep(0.05)

                def run(sql):
                    attach = f"ATTACH '' AS cat (TYPE iceberg, URI 'http://127.0.0.1:{port}', AUTHORIZATION_TYPE 'none', STAGE_CREATE_TABLES false)"
                    r = subprocess.run([ICEBLOOD, "--no-init", f"{attach}; {sql}"], capture_output=True, text=True)
                    return r.returncode, r.stdout + r.stderr

                code, said = run(MADE)
                assert code == 0, said
                code, said = run(statement)
                rows = run("SELECT id, v FROM cat.default.t ORDER BY id")[1]
            finally:
                server.kill(); server.wait()
        told = f"{refuse} is refused" in said and "another writer changed" not in said
        ok = (code != 0 and told and "3,30" in rows) if fails else (code == 0 and "7,70" in rows and "3,30" not in rows)
        bad += not ok
        print("ok  " if ok else "FAIL", refuse or "nothing refused", "" if ok else f"{said}\n{rows}")
    sys.exit(bad > 0)


main()
