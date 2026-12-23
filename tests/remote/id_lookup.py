"""id_lookup.py ICEBLOOD..: one row by its id, a random text, out of 10 million, in a table with Bloom filters on that column and in one
without. The first ICEBLOOD writes both on first use. Medians of 7 runs with nothing kept, DuckDB on the same tables, and the bytes read."""
from place import DATA, HERE, TLS
import hashlib
import os
import re
import statistics
import subprocess
import sys
import time

import duckdb

sys.path.insert(0, f"{HERE}/../writes")
import duckdb_ext_dir


def ib(binary, *args):
    r = subprocess.run([f"{HERE}/ib.sh", binary, "ids", "--no-init", *args], capture_output=True, text=True, check=True)
    return r.stdout + r.stderr


os.makedirs(f"{DATA}ids", exist_ok=True)
for name in ("plain", "bloom"):
    if not os.path.exists(f"{DATA}ids/{name}"):
        ib(sys.argv[1], f"CREATE TABLE {name} WITH ('write.parquet.bloom-filter-enabled.column.id'='{str(name == 'bloom').lower()}') AS "
                        "SELECT md5(i::VARCHAR) id, i n, (hash(i) % 100000)::INT v FROM range(10000000) t(i)")
    size = sum(os.path.getsize(f"{d}/{f}") for d, _, fs in os.walk(f"{DATA}ids/{name}/data") for f in fs)
    where = f"id = '{hashlib.md5(b'5555555').hexdigest()}'"
    print(f"{name}, {size / 1e6:.0f} MB")
    for binary in sys.argv[1:]:
        out = ib(binary, "--cold", "--repeat", "7", "--stats", f"SELECT n, v FROM {name} WHERE {where}")
        ms = [int(x) / 1e3 for x in re.findall(r"time_us=(\d+)", out)]
        read = re.findall(r"TransportStats \{ requests: (\d+).*?bytes: (\d+)", out)[-1]
        print(f"  {binary}: {statistics.median(ms):.0f} ms, {read[0]} requests, {int(read[1]) / 1e6:.2f} MB")
    ms = []
    for _ in range(7):
        con = duckdb_ext_dir.connect()
        con.execute(f"SET ca_cert_file = '{TLS}/ca.pem'; SET threads = 3; SET unsafe_enable_version_guessing = true")
        con.execute("CREATE SECRET (TYPE s3, KEY_ID 'x', SECRET 'y', ENDPOINT 'localhost:9443', URL_STYLE 'path', REGION 'us-east-1')")
        con.execute("SELECT 1 FROM range(1)")
        t = time.perf_counter()
        con.execute(f"SELECT n, v FROM iceberg_scan('s3://ids/{name}') WHERE {where}").fetchall()
        ms.append((time.perf_counter() - t) * 1e3)
    print(f"  DuckDB {duckdb.__version__}: {statistics.median(ms):.0f} ms")
