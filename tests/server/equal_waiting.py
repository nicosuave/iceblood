"""Equal queries that wait for a turn, over tables in an object store: one that joins after a commit sees it, although another query has looked at the
tables since the first of them asked. `equal_waiting.py ICEBLOOD S3SIM [TURNS]`, with the program of apps/s3sim. Starts its own servers."""
import http.client, os, socket, subprocess, sys, tempfile, threading, time
import pyarrow as pa

ICEBLOOD, S3SIM, TURNS = sys.argv[1], sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 6


def free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def connect(port):
    for _ in range(300):
        try: return socket.create_connection(('127.0.0.1', port), 1).close()
        except OSError: time.sleep(.1)
    raise RuntimeError(f'nothing listens on {port}')


PORT, STORE = free_port(), free_port()
folder = tempfile.mkdtemp(prefix='iceblood-equal-waiting-')
os.makedirs(f'{folder}/disk/lake')
env = {**os.environ, 'AWS_ENDPOINT_URL': f'http://127.0.0.1:{STORE}', 'AWS_ACCESS_KEY_ID': 'k', 'AWS_SECRET_ACCESS_KEY': 's', 'AWS_REGION': 'us-east-1'}


def ask(sql):
    c = http.client.HTTPConnection('127.0.0.1', PORT, timeout=300)
    c.request('POST', '/v1/query', sql)
    r = c.getresponse(); got = r.read(); c.close()
    if r.status != 200: raise RuntimeError(f'{r.status} {got[:300]}')
    return pa.ipc.open_stream(got).read_all().to_pylist() if got else []


class Asked(threading.Thread):
    def __init__(self, sql):
        super().__init__(daemon=True)
        self.sql, self.rows = sql, None
        self.start()

    def run(self): self.rows = ask(self.sql)


def commit_outside(sql): subprocess.run([ICEBLOOD, '--folder', 's3://lake/w', sql], env=env, check=True, capture_output=True)


SHARED = 'select (select count(*) from t) k, (select sum(hash(x.c + y.b) % 7) from big x, (select range b from range(10)) y) s'
LONG = 'select (select count(*) from big) k, (select sum(hash(x.c + y.b + 1) % 9) from big x, (select range b from range(20)) y) s'
SHORT = 'select count(*) k from t'
store = subprocess.Popen([S3SIM, '--port', str(STORE), '--latency-us', '3000', f'{folder}/disk'], stderr=subprocess.DEVNULL)
server = subprocess.Popen([ICEBLOOD, 'serve', '--no-init', '--folder', 's3://lake/w', '--allow-writes', '--listen', f'127.0.0.1:{PORT}', '--queries', '1', '--workers', '2'], stderr=subprocess.DEVNULL, env=env)
old = []
try:
    connect(STORE); connect(PORT)
    ask('create table t as select 0 x')
    ask('create table big as select range a, hash(range) c from range(1000000)')
    # The server learns which of them are long, and every engine reads t.
    for sql in (SHARED, LONG, SHARED, LONG, SHORT, SHORT, SHORT): ask(sql)
    for turn in range(TURNS):
        before = ask(SHORT)[0]['k']
        long = Asked(LONG); time.sleep(.2)
        first = Asked(SHARED); time.sleep(.2)
        ask(SHORT); ask(SHORT)
        commit_outside('insert into t values (1)')
        second = Asked(SHARED)
        for x in (long, first, second): x.join()
        if second.rows is None or second.rows[0]['k'] != before + 1: old.append((turn, before, second.rows))
finally:
    for p in (server, store): p.kill(); p.wait()
    subprocess.run(['rm', '-r', folder])
print(f'{TURNS} turns, {len(old)} answers older than their question', *old)
sys.exit(bool(old))
