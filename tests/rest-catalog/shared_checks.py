"""shared_checks.py BIN [SECONDS]: the engines of a server let each other's checks of table metadata count, and still no query misses a
commit that ended before the query was sent.

24 clients ask two tables for their number of rows, on 4 engines. Meanwhile another process inserts into one of them, row by row, and a
client of the same server into the other. A client notes how many inserts have ended, sends its query, and must get at least as many rows,
and no more than have been started. Runs with a catalog that has ETags, one without, one like S3 Tables, and on a folder without a catalog.
With a catalog it also checks that fewer requests came than one for each table of a query, so that checks were shared at all."""
import os, subprocess, sys, tempfile, threading, time
import unchanged as u
from place import TESTS
from s3_tables import Tables

SECONDS = float(sys.argv[2]) if len(sys.argv) > 2 else 12
CLIENTS = 24
OPTIONS = ['--queries', '4', '--cache-memory', '400', '--total-memory', '2000', '--allow-writes']


class Writer(threading.Thread):
    """Inserts one row after another. `started` and `ended` count them."""
    def __init__(self, insert, until):
        super().__init__()
        self.insert, self.until, self.started, self.ended, self.fault = insert, until, 0, 0, ''

    def run(self):
        try:
            while time.time() < self.until:
                self.started += 1
                self.insert()
                self.ended += 1
        except BaseException as e: self.fault = repr(e)


def watch(name, ask, writers, until):
    """Returns how many queries were answered, and has `unchanged.bad` count the wrong ones."""
    old, early, faults, answered = [], [], [], []

    def client():
        n = 0
        try:
            while time.time() < until:
                floor = [w.ended for w in writers]
                got = divmod(ask('select 1000000 * (select count(*) from t) + (select count(*) from s) as n'), 1000000)
                top = [w.started for w in writers]
                if any(g < f for g, f in zip(got, floor)): old.append((got, floor))
                if any(g > t for g, t in zip(got, top)): early.append((got, top))
                n += 1
        except Exception as e: faults.append(repr(e))
        answered.append(n)

    clients = [threading.Thread(target=client) for _ in range(CLIENTS)]
    for t in writers + clients: t.start()
    for t in writers + clients: t.join()
    u.check(f'{name}: answers that miss a commit', old[:3], [])
    u.check(f'{name}: answers with rows that nobody inserted', early[:3], [])
    u.check(f'{name}: failures', faults + [w.fault for w in writers if w.fault], [])
    if min(w.ended for w in writers) < 5: u.check(f'{name}: commits', [w.ended for w in writers], 'at least 5 each')
    return sum(answered)


def tried(name, w, ask, requests):
    w.run('create table t (a int); create table s (a int)')
    before, until = requests(), time.time() + SECONDS
    writers = [Writer(lambda: w.run('insert into t values (1)'), until), Writer(lambda: ask('insert into s values (1)'), until)]
    n = watch(name, ask, writers, until)
    sent = requests() - before
    print(f'{name}: {n} queries, {writers[0].ended} commits from outside, {writers[1].ended} from inside, {sent} requests about tables', flush=True)
    return n, sent


class Folder(u.World):
    """A server on tables in a folder of the store, without a catalog."""
    def __init__(w, store, binary, options):
        w.binary, w.serve, home = binary, u.port(), tempfile.mkdtemp(dir=TESTS)
        w.env = dict(PATH=os.environ['PATH'], HOME=home, AWS_ENDPOINT_URL=store, AWS_ACCESS_KEY_ID='test', AWS_SECRET_ACCESS_KEY='test', AWS_REGION='us-east-1')
        w.folder = ['--folder', 's3://lake/folder']
        w.procs = [subprocess.Popen([binary, 'serve', '--listen', f'127.0.0.1:{w.serve}', *w.folder, *options], env=w.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)]
        u.up(w.serve)

    def run(w, sql):
        r = subprocess.run([w.binary, *w.folder, sql], env=w.env, capture_output=True, text=True, timeout=60)
        if r.returncode: sys.exit(f'{sql}\n{r.stderr}')
        return r.stdout.split()


def main():
    binary = os.path.abspath(sys.argv[1])
    with u.store() as at:
        for name, world, mode in (('tags', u.World, {}), ('no tags', u.World, {'ETAG': 'none'}), ('S3 Tables', Tables, {'S3TABLES': 'yes', 'ETAG': 'bare'})):
            w = world(at, binary, OPTIONS, **mode)
            try:
                n, sent = tried(name, w, w.ask, lambda: sum(w.counts()))
                if sent >= 2 * n: u.check(f'{name}: requests', sent, f'fewer than {2 * n}')
            finally: w.close()
        w = Folder(at, binary, OPTIONS)
        try: tried('folder', w, w.ask, lambda: 0)
        finally: w.close()
    print('wrong:', u.bad); sys.exit(u.bad > 0)


if __name__ == '__main__': main()
