"""json_values.py BIN: `json_transform` and `json_transform_strict` of 40 values into 25 types, as constants and as rows of a table, against DuckDB. What doesn't fit has to be NULL or an error in both ways. KNOWN lists what differs on purpose: strict calls take a few texts that DuckDB refuses."""
import json, os, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
import duckdb

BIN = os.path.abspath(sys.argv[1])
TYPES = """TINYINT SMALLINT INTEGER BIGINT HUGEINT UTINYINT USMALLINT UINTEGER UBIGINT UHUGEINT FLOAT DOUBLE BOOLEAN DATE TIME TIMESTAMP TIMESTAMPTZ UUID INTERVAL VARCHAR JSON BLOB
DECIMAL(4,1) DECIMAL(18,3) DECIMAL(38,0)""".split()
VALUES = ["42", "-42", "0", "300", "70000", "5000000000", "-129", "1e3", "1e40", "42.5", "-0.5", "2.5", "18446744073709551616", "340282366920938463463374607431768211455", '"42"', '"-1"', '"4.5"', '"a"', '""',
    '" 7 "', "true", "false", "null", "[]", "{}", "[1]", '{"a":1}', '"2020-01-02"', '"2020-01-02 03:04:05"', '"03:04:05"', '"true"', '"t"', '"1"', '"infinity"', '"nan"', '"3 days"',
    '"00000000-0000-0000-0000-000000000001"', '"\\\\x41"', "2020", "9" * 38]
KNOWN = {(t, v) for t in ("HUGEINT", "UBIGINT", "UHUGEINT") for v in ('"4.5"',)} | {("FLOAT", '" 7 "'), ("DOUBLE", '" 7 "'), ("BOOLEAN", '"1"')}
# The largest number of 128 bits rounds to more than a FLOAT holds, and text keeps a number as it is written.
KNOWN |= {("FLOAT", "340282366920938463463374607431768211455"), ("BLOB", "1e40")}

duck = duckdb.connect()
duck.execute("SET timezone = 'UTC'")


def theirs(q):
    try: return duck.execute(q).fetchone()[0]
    except Exception: return "error"


def ours(q):
    p = subprocess.run([BIN, "--no-init", "--mode", "jsonlines", q], capture_output=True, text=True, timeout=60)
    return "error" if p.returncode else json.loads(p.stdout.splitlines()[0])["r"]


asked = []
for t in TYPES:
    for v in VALUES:
        if (t, v) in KNOWN: continue
        for f in ("json_transform", "json_transform_strict"):
            asked.append(f"SELECT {f}('{v}'::JSON, '\"{t}\"')::VARCHAR AS r")
            asked.append(f"SELECT {f}(j, '\"{t}\"')::VARCHAR AS r FROM (VALUES ('{v}'::JSON)) t(j)")
want = [theirs(q) for q in asked]
with ThreadPoolExecutor(4) as pool: got = list(pool.map(ours, asked))
bad = [x for x in zip(asked, got, want) if x[1] != x[2]]
for q, g, w in bad[:20]: print(q, "\n    iceblood", g, "\n    duckdb  ", w)
print(f"{len(asked)} queries, {len(bad)} differ")
sys.exit(bool(bad))
