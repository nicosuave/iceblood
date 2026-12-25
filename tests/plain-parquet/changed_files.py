"""changed_files.py ICEBLOOD S3SIM [SEED [ROUNDS]]: queries of Parquet files that change between and during them.

An engine starts a query on the listing and the footers of an earlier one while the store tells whether they still hold. Here files behind
patterns are added, replaced by others of the same length, and deleted. A server with one engine then has to give the sum of the rows that
were there at some moment of the query. Ends with an error if an answer is older or wrong."""
import os, random, re, socket, subprocess, sys, tempfile, threading, time, urllib.error, urllib.request

import pyarrow as pa
import pyarrow.parquet as pq

binary, s3sim = sys.argv[1:3]
rng = random.Random(int(sys.argv[3]) if len(sys.argv) > 3 else 1)
ROUNDS = int(sys.argv[4]) if len(sys.argv) > 4 else 150
root = tempfile.mkdtemp(prefix='iceblood-changed-files-')
bad = 0


def port():
    with socket.socket() as s: s.bind(('127.0.0.1', 0)); return s.getsockname()[1]


def up(p):
    for _ in range(100):
        try: return socket.create_connection(('127.0.0.1', p)).close()
        except OSError: time.sleep(.05)
    sys.exit(f'nothing on port {p}')


SIM, SERVE = port(), port()
ENV = dict(PATH='/usr/bin', HOME=root, AWS_ENDPOINT_URL=f'http://127.0.0.1:{SIM}', AWS_ACCESS_KEY_ID='x', AWS_SECRET_ACCESS_KEY='y', AWS_REGION='us-east-1', NO_PROXY='127.0.0.1')


class Files:
    """The files of one pattern, and the sums that they had since when."""
    def __init__(f, name):
        f.name, f.has, f.n = name, {}, 0
        os.makedirs(f'{root}/b/{name}')
        f.past = []
        for _ in range(3): f.change('add')

    def write(f, file):
        # Plain and without statistics, so that every version has the same length.
        rows = [rng.randrange(1 << 40) for _ in range(2000)]
        temp = f'{root}/part'
        pq.write_table(pa.table({'x': pa.array(rows, pa.int64())}), temp, compression='none', use_dictionary=False, write_statistics=False)
        os.rename(temp, f'{root}/b/{f.name}/{file}')
        f.has[file] = sum(rows)

    def change(f, how=None):
        how = how or rng.choice(['add', 'replace', 'replace', 'delete'])
        if how == 'add' or len(f.has) < 2: f.n += 1; f.write(f'{f.n}.parquet')
        elif how == 'replace': f.write(rng.choice(list(f.has)))
        else:
            file = rng.choice(list(f.has)); os.remove(f'{root}/b/{f.name}/{file}'); del f.has[file]
        f.past.append((time.monotonic(), sum(f.has.values())))

    def sums(f, start, end):
        """What was true at some time from `start` to `end`. A change counts a little before it is noted."""
        return {s for i, (t, s) in enumerate(f.past) if t <= end + .05 and (i + 1 == len(f.past) or f.past[i + 1][0] >= start - .001)}


def ask(sql):
    r = urllib.request.urlopen(urllib.request.Request(f'http://127.0.0.1:{SERVE}/v1/query', sql.encode()), timeout=60)
    return [c.to_pylist()[0] for c in pa.ipc.open_stream(r.read()).read_all().columns]


def check(files, may_fail):
    global bad
    sql = 'select ' + ', '.join(f"(select sum(x)::bigint from read_parquet('s3://b/{f.name}/*.parquet'))" for f in files)
    start = time.monotonic()
    try: got = ask(sql)
    except urllib.error.HTTPError as e:
        # A file that goes away between the listing and its read is an error that says so.
        why = e.read().decode()
        if not may_fail: bad += 1; print('FAIL', why)
        return 0
    for f, x in zip(files, got):
        if x not in f.sums(start, time.monotonic()): bad += 1; print(f'FAIL {f.name}: {x}, not one of {f.sums(start, time.monotonic())}')
    return 1


def script(sql):
    r = subprocess.run([binary, '--folder', root + '/none', sql], env=ENV, capture_output=True, text=True, timeout=60)
    if r.returncode: sys.exit(r.stderr)
    return [int(x) for x in re.findall(r'^\d+|(?<=,)\d+$', r.stdout, re.M)]


os.makedirs(root + '/none')
quiet = dict(stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
procs = [subprocess.Popen([s3sim, '--port', str(SIM), root], **quiet)]
try:
    up(SIM)
    urllib.request.build_opener(urllib.request.ProxyHandler({})).open(urllib.request.Request(f'http://127.0.0.1:{SIM}/_sim/set?latency-us=4000&jitter-us=3000', method='POST')).read()
    procs.append(subprocess.Popen([binary, 'serve', '--listen', f'127.0.0.1:{SERVE}', '--queries', '1', '--allow-paths', '--no-init', '--folder', root + '/none'], env=ENV, **quiet))
    up(SERVE)
    a, b = Files('a'), Files('b')
    # Between queries, of which some come twice so that the second one can start early.
    for _ in range(ROUNDS):
        for _ in range(rng.randrange(3)): rng.choice([a, b]).change()
        check(rng.choice([[a], [b], [a, b]]), False)
    # During them.
    stop = threading.Event()
    def churn():
        while not stop.is_set(): rng.choice([a, b]).change(); time.sleep(rng.random() * .05)
    t = threading.Thread(target=churn); t.start()
    answered = sum(check(rng.choice([[a], [b], [a, b]]), True) for _ in range(ROUNDS))
    stop.set(); t.join()
    if answered < ROUNDS / 4: bad += 1; print(f'FAIL only {answered} of {ROUNDS} queries got an answer')
    # Views made together, and what the script itself writes afterwards.
    view = "create temp view {0} as select * from read_parquet('s3://b/{0}/*.parquet')"
    total = '; select (select sum(x)::bigint from a), (select count(*) from b)'
    got = script(f"{view.format('a')}; {view.format('b')}{total}; copy (select 7::bigint as x) to 's3://b/a/own.parquet'{total}; {view.format('c').replace('b/c', 'b/a')}; select sum(x)::bigint from c")
    s, n = sum(a.has.values()), 2000 * len(b.has)
    if [x for x in got if x > 1] != [s, n, s + 7, n, s + 7]: bad += 1; print(f'FAIL views: {got}, not {[s, n, s + 7, n, s + 7]}')
finally:
    for p in procs: p.terminate()
print(f'{2 * ROUNDS + 1} checks, {answered} of {ROUNDS} answered during changes, {bad} wrong')
sys.exit(bad > 0)
