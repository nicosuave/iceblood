# screen_bytes.py BUCKET_DIR BIN..: a correlated aggregate over text keys cast to BIGINT, on 6M rows with 20,000-row pages that it
# writes to the bucket `lake` under BUCKET_DIR, the folder that s3sim serves. Prints time, row groups read early and late, and bytes
# per build, over two links. Wants the environment of README.md and s3sim on port 9100. Needs duckdb and pyarrow.
import os, re, statistics, subprocess, sys, tempfile, urllib.request
import duckdb
import pyarrow.parquet as pq

root, bins = sys.argv[1], sys.argv[2:]
sim = lambda path, body=None: urllib.request.build_opener(urllib.request.ProxyHandler({})).open(urllib.request.Request('http://127.0.0.1:9100/_sim/' + path, data=body)).read().decode()
at = f'{root}/lake/screen_bytes/a.parquet'
if not os.path.exists(at):
    os.makedirs(os.path.dirname(at), exist_ok=True)
    t = duckdb.sql("""select i id, (hash(i) % 1500000)::varchar user_ref, md5(i::varchar) pad, timestamptz '2026-01-01' + i * interval 1 second created_at,
        (hash(i * 5) % 10000) * 1.5 amount from range(6000000) r(i)""").to_arrow_table()
    pq.write_table(t, at, row_group_size=440000, compression='zstd', write_page_index=True)
p = "from 's3://lake/screen_bytes/*.parquet' p where p.user_ref::bigint = o.k"
empty = tempfile.mkdtemp()
for link in 'latency-us=20000&jitter-us=0&conn-mbps=100&total-mbps=600', 'latency-us=100000&jitter-us=0&conn-mbps=85&total-mbps=85':
    sim('set?' + link, b'')
    for name, k in ('no matches', '-5 - k'), ('matches', 'k * 400001 % 1000000'):
        q = f'select o.k, (select max(p.created_at) {p}), (select sum(amount) {p} and p.id % 3 = 0) from (select {k} k from (select unnest([1, 2, 3]) k)) o order by 1'
        answers = set()
        for b in bins:
            times, sizes, units = [], [], []
            for _ in range(5):
                sim('reset', b'')
                r = subprocess.run([b, '--folder', empty, '--stats', q], capture_output=True, text=True, check=True)
                said = r.stdout + r.stderr
                times.append(int(re.search(r'time_us=(\d+)', said)[1]) / 1000)
                units = re.findall(r'early: (\d+), late: (\d+)', said)
                sizes.append(int(re.search(r'"bytes":(\d+)', sim('stats'))[1]) / 1e6)
                answers.add(tuple(re.findall(r'^-?\d+,.*$', r.stdout, re.M)))
            print(f'{link.split("&")[0]} {name}: {os.path.basename(b)} {statistics.median(times):.0f} ms, {statistics.median(sizes):.1f} MB, (early, late) {units}', flush=True)
        if len(answers) != 1: sys.exit('answers differ')
