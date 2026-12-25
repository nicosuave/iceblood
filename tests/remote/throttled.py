"""throttled.py S3SIM ROOT BUCKET QUERIES NAME=BIN..: cold queries of plain Parquet files in a store that refuses reads with 503. Starts S3SIM on ROOT with
20 ms to the first byte, 100 MB/s a connection and 600 in all, on core 3; the engines run on cores 0 to 2. QUERIES is a folder of .sql files, BUCKET has a
folder of Parquet files for each table (tpch_files.py). HOW=max-rps=200 allows 200 reads a second, HOW=fail-every=300 refuses each 300th. Prints the median
time, the reads answered, their bytes and the refusals of N (3) rounds that take turns. Q=q01,q06 picks queries, WORKERS (3) sets the threads. Fails if
answers differ."""
import glob, json, os, random, re, statistics, subprocess, sys, tempfile, time, urllib.request

PORT, HOW = 9120, os.environ.get('HOW', 'max-rps=200')
ROUNDS, WORKERS = int(os.environ.get('N', '3')), os.environ.get('WORKERS', '3')
sim, root, bucket, folder, *names = sys.argv[1:]
engines = dict(n.split('=', 1) for n in names)
only = [q for q in os.environ.get('Q', '').split(',') if q]
tables = sorted(os.listdir(f'{root}/{bucket}'))
direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))
ENV = dict(PATH='/usr/bin', AWS_ENDPOINT_URL=f'http://localhost:{PORT}', AWS_ACCESS_KEY_ID='x', AWS_SECRET_ACCESS_KEY='y', AWS_REGION='us-east-1')
EMPTY = tempfile.mkdtemp(prefix='iceblood-throttled-')


def ask(path, post=False):
    return direct.open(urllib.request.Request(f'http://127.0.0.1:{PORT}/_sim/{path}', method='POST' if post else 'GET')).read()


def run(binary, sql):
    # The store's allowance fills up again between queries.
    time.sleep(0.3)
    ask('reset', True)
    t = time.perf_counter()
    r = subprocess.run(['taskset', '-c', '0-2', binary, '--no-init', '--folder', EMPTY, '--workers', WORKERS, sql], env=ENV, capture_output=True, text=True)
    took = time.perf_counter() - t
    if r.returncode: sys.exit(r.stderr[-2000:])
    s = json.loads(ask('stats'))
    return (took * 1e3, s['gets'], s['bytes'] / 1e6, s['refused']), r.stdout


store = subprocess.Popen(['taskset', '-c', '3', sim, '--port', str(PORT), root], stdout=subprocess.DEVNULL)
try:
    time.sleep(1)
    ask('set?latency-us=20000&conn-mbps=100&total-mbps=600&' + HOW, True)
    ratios = {n: [] for n in engines}
    for f in sorted(glob.glob(folder + '/*.sql')):
        q = os.path.basename(f)[:-4]
        if only and q not in only: continue
        text = open(f).read()
        sql = ''.join(f"create temp view {t} as select * from read_parquet('s3://{bucket}/{t}/*.parquet'); " for t in tables if re.search(rf'\b{t}\b', text)) + text
        got, answers = {n: [] for n in engines}, set()
        for _ in range(ROUNDS):
            for n in random.sample(list(engines), len(engines)):
                numbers, answer = run(engines[n], sql)
                got[n].append(numbers)
                answers.add(answer)
        if len(answers) > 1: sys.exit(f'{q}: the answers differ')
        mid = {n: [statistics.median(c) for c in zip(*rows)] for n, rows in got.items()}
        first = next(iter(mid.values()))
        for n in mid: ratios[n].append(first[0] / mid[n][0])
        print(q, ' | '.join(f'{n} {t:6.0f} ms {g:5.0f} reads {m:5.0f} MB {r:5.0f} refused' for n, (t, g, m, r) in mid.items()), flush=True)
    print(HOW, ', '.join(f'{n} {statistics.geometric_mean(r):.2f}x' for n, r in ratios.items() if r))
finally:
    store.terminate()
