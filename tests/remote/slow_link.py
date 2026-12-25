"""slow_link.py QUERIES BUCKET NAME=BIN.. [duck]: cold queries of plain Parquet files over a home connection to a distant store: 30 ms of round
trip with slow start (far.py), 45 to 65 ms more until the store answers, 100 MB/s for all connections and 25 for each. Starts up.sh and far.py. QUERIES
is a folder of .sql files, BUCKET has a folder of Parquet files for each table (tpch_files.py). The time of both engines includes the views over
the files, so listing and footers too. Prints the median time, and requests and bytes, of N (3) rounds that take turns. Q=q01,q06 picks queries,
WORKERS (18) sets the threads of both."""
import glob, json, os, random, re, statistics, subprocess, sys, tempfile, time, urllib.request
from place import DATA, EXT, TLS

HERE = os.path.dirname(os.path.abspath(__file__))
NET = os.environ.get('NET', 'latency-us=45000&jitter-us=20000&conn-mbps=25&total-mbps=100')
WORKERS, ROUNDS, PORT = os.environ.get('WORKERS', '18'), int(os.environ.get('N', '3')), 9444
folder, bucket, *names = sys.argv[1:]
only = os.environ.get('Q', '').split(',') if os.environ.get('Q') else None
EMPTY = tempfile.mkdtemp(prefix='iceblood-slow-link-')
tables = sorted(os.listdir(DATA + bucket))
DUCK = f"""
import duckdb, sys, time
c = duckdb.connect(); c.execute("set extension_directory='{EXT}'; load httpfs")
c.execute("set threads={WORKERS}; set ca_cert_file='{TLS}/ca.pem'; set s3_endpoint='localhost:{PORT}'; set s3_use_ssl=true; set s3_url_style='path'; set s3_access_key_id='x'; set s3_secret_access_key='y'; set s3_region='us-east-1'")
t = time.perf_counter()
c.execute(sys.argv[1]); n = len(c.fetchall())
print(time.perf_counter() - t, n)
"""


def sim(path, post=False):
    r = urllib.request.Request('http://127.0.0.1:9110/_sim/' + path, method='POST' if post else 'GET')
    return urllib.request.build_opener(urllib.request.ProxyHandler({})).open(r).read()


def statement(query):
    """The query after views of the tables it reads."""
    return ''.join(f"create temp view {t} as select * from read_parquet('s3://{bucket}/{t}/*.parquet'); " for t in tables if re.search(rf'\b{t}\b', query)) + query


def run(binary, sql, *more):
    """Seconds, requests and megabytes."""
    sim('reset', True)
    if binary == 'duck':
        r = subprocess.run(['taskset', '-c', '0-2', sys.executable, '-c', DUCK, sql], capture_output=True, text=True)
        took = float(r.stdout.split()[-2]) if r.returncode == 0 else 0
    else:
        env = dict(PATH='/usr/bin', AWS_ENDPOINT_URL=f'https://localhost:{PORT}', AWS_CA_BUNDLE=TLS + '/ca.pem', AWS_ACCESS_KEY_ID='x', AWS_SECRET_ACCESS_KEY='y', AWS_REGION='us-east-1')
        t = time.perf_counter()
        r = subprocess.run(['taskset', '-c', '0-2', binary, '--folder', EMPTY, '--workers', WORKERS, *more, sql], env=env, capture_output=True, text=True)
        took = time.perf_counter() - t
    if r.returncode: sys.exit(r.stderr[-2000:])
    s = json.loads(sim('stats'))
    return took, s['gets'], s['bytes'] / 1e6


def start():
    subprocess.run([HERE + '/up.sh'], env=os.environ | {'NET': NET}, check=True, stdout=subprocess.DEVNULL)
    far = subprocess.Popen(['taskset', '-c', '3', sys.executable, HERE + '/far.py', str(PORT), '9443', '30'])
    time.sleep(1)
    return far


def main():
    engines = [n.split('=') if '=' in n else [n, 'duck'] for n in names]; ratios = []
    far = start()
    try:
        for f in sorted(glob.glob(folder + '/*.sql')):
            q = os.path.basename(f)[:-4]
            if only and q not in only: continue
            sql, got = statement(open(f).read()), {n: [] for n, _ in engines}
            for _ in range(ROUNDS):
                for n, b in random.sample(engines, len(engines)): got[n].append(run(b, sql))
            mid = {n: [statistics.median(c) for c in zip(*rs)] for n, rs in got.items()}
            if len(mid) > 1: first, last = list(mid.values())[0], list(mid.values())[-1]; ratios.append(last[0] / first[0])
            print(q, ' | '.join(f'{n} {t:6.2f} s {g:5.0f} req {m:7.1f} MB' for n, (t, g, m) in mid.items()), f'| {ratios[-1]:.2f}x' if ratios else '', flush=True)
        if ratios: print(f'geometric mean {statistics.geometric_mean(ratios):.2f}x, {sum(r < 1 for r in ratios)} of {len(ratios)} slower')
    finally: far.kill()


if __name__ == '__main__': main()
