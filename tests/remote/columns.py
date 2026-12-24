"""Bytes that a query requests from the simulated store, by table and column, for iceblood and for DuckDB on Iceberg tables.

    columns.py ICEBLOOD|duckdb BUCKET QUERY.sql

Needs up.sh, nginx (which logs the requests on port 9444), pyarrow, and for DuckDB its extensions from PyPI (duckdb-core-ext-httpfs, -avro and
-iceberg). Rows of `(footer)` are what no column chunk has. A read that runs into the last column to get the footer counts for it.
"""
import collections, os, re, subprocess, sys, time
import pyarrow.parquet as pq
from place import TESTS

which, bucket, query = sys.argv[1:4]
data, log, conf, pid = (f"{TESTS}/{x}" for x in ("buckets/", "requests.log", "requests.conf", "requests.pid"))
with open(conf, "w") as f:
    f.write(f"""worker_processes 1; pid {pid}; error_log {TESTS}/requests.err; events {{ worker_connections 4096; }}
http {{ log_format r '$request_method $uri $http_range $bytes_sent'; access_log {log} r; keepalive_requests 1000000;
 upstream s {{ server 127.0.0.1:9110; keepalive 256; }}
 server {{ listen 127.0.0.1:9444; location / {{ proxy_pass http://s; proxy_http_version 1.1; proxy_set_header Connection "";
  proxy_set_header Host $http_host; proxy_buffering off; }} }} }}""")
DUCK = """
import glob, os, sys, duckdb
data, bucket, log, query = sys.argv[1:]
c = duckdb.connect()
c.execute(f"set extension_directory='{glob.glob(sys.prefix + '/lib/python3*/site-packages/.duckdb_extensions')[0]}'")
c.execute("load httpfs; load avro; load iceberg")
c.execute("create secret (type s3, key_id 'x', secret 'y', region 'us-east-1', endpoint '127.0.0.1:9444', url_style 'path', use_ssl false)")
for t in sorted(os.listdir(data + bucket)):
    if os.path.isdir(f"{data}{bucket}/{t}"):
        c.execute(f"create view {t} as from iceberg_scan('s3://{bucket}/{t}')")
open(log, "w").close()
c.execute(open(query).read()).fetchall()
"""
subprocess.run(["nginx", "-c", conf], check=True)
try:
    if which == "duckdb":
        plain = {k: v for k, v in os.environ.items() if "proxy" not in k.lower()}
        subprocess.run([sys.executable, "-c", DUCK, data, bucket, log, query], env=plain, check=True, stdout=subprocess.DEVNULL)
    else:
        env = dict(PATH="/usr/bin", AWS_ENDPOINT_URL="http://127.0.0.1:9444", AWS_ACCESS_KEY_ID="x", AWS_SECRET_ACCESS_KEY="y", AWS_REGION="us-east-1")
        open(log, "w").close()
        subprocess.run([which, "--no-init", "--folder", f"s3://{bucket}", "--file", query], env=env, check=True, stdout=subprocess.DEVNULL)
    time.sleep(0.5)
finally:
    os.kill(int(open(pid).read()), 15)

chunks, read, requests = {}, collections.Counter(), collections.Counter()
for line in open(log):
    m = re.match(r"GET /(\S+) bytes=(\d+)-(\d+) ", line)
    if not m or not m[1].endswith(".parquet"):
        read["(metadata)"] += int(m[3]) + 1 - int(m[2]) if m else int(line.split()[-1])
        continue
    path, begin, end = m[1], int(m[2]), int(m[3]) + 1
    table = path.split("/")[1]
    requests[table] += 1
    if path not in chunks:
        meta = pq.ParquetFile(data + path).metadata
        columns = [meta.row_group(g).column(c) for g in range(meta.num_row_groups) for c in range(meta.num_columns)]
        starts = [c.dictionary_page_offset or c.data_page_offset for c in columns]
        chunks[path] = [(s, s + c.total_compressed_size, c.path_in_schema) for s, c in zip(starts, columns)]
    left = end - begin
    for start, stop, column in chunks[path]:
        both = min(end, stop) - max(begin, start)
        if both > 0:
            read[f"{table}.{column}"] += both
            left -= both
    read[f"{table}.(footer)"] += left
print(f"{sum(read.values()) / 1e6:.1f} MB")
for name, n in read.most_common(20):
    print(f"{n / 1e6:8.2f} {name}")
print("requests:", ", ".join(f"{t} {n}" for t, n in requests.most_common()))
