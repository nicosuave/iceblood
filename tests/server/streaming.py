"""Large results are sent while their query runs: every row arrives once, slow readers don't hold the server up, and whatever cuts a
stream short is told. Starts its own servers."""
import glob, http.client, json, os, signal, socket, subprocess, sys, tempfile, threading, time
import pyarrow as pa, pyarrow.compute as pc, pyarrow.parquet as pq

B, W = os.environ['ICEBLOOD'], os.environ.get('ICEBLOOD_TEST_WAREHOUSE', '/tmp/iceblood-test-warehouse')
ROWS = 6_000_000
PORT = 8123
temp = tempfile.mkdtemp()


class Reader:
    """A stream of a result."""
    def __init__(self, sql=None, path='/v1/query', **headers):
        self.c = http.client.HTTPConnection('127.0.0.1', PORT, timeout=100)
        self.c.request('POST' if sql else 'GET', path, sql, {k.replace('_', '-'): v for k, v in headers.items()})
        self.r = self.c.getresponse()
        self.id, self.rows = self.r.headers['Iceblood-Query-Id'], self.r.headers['Iceblood-Rows']
        self.streams = int(self.r.headers['Iceblood-Streams'] or 0)
        if self.r.status != 200: raise AssertionError((self.r.status, self.r.read()))
        self.batches = pa.ipc.open_stream(self.r)

    def all(self): return self.batches.read_all()


def state(id):
    c = http.client.HTTPConnection('127.0.0.1', PORT, timeout=30)
    c.request('GET', f'/v1/query/{id}')
    return json.loads(c.getresponse().read())


def until(what, holds, seconds=10):
    end = time.time() + seconds
    while not holds():
        assert time.time() < end, what
        time.sleep(.05)


def fetch(sql, streams=1, codec=''):
    """The result, and whether it was sent while its query ran."""
    first = Reader(sql, Iceblood_Max_Streams=str(streams), Accept=f'application/vnd.apache.arrow.stream; codecs="{codec}"')
    parts = [None] * first.streams
    def take(k): parts[k] = Reader(path=f'/v1/query/{first.id}/{k}').all()
    ts = [threading.Thread(target=take, args=(k,)) for k in range(1, first.streams)]
    for t in ts: t.start()
    parts[0] = first.all()
    for t in ts: t.join()
    return pa.concat_tables(parts), first.rows is None


def serve(*options):
    p = subprocess.Popen([B, 'serve', '--folder', W, '--temp', temp, *options], stderr=subprocess.DEVNULL)
    for _ in range(100):
        try: socket.create_connection(('127.0.0.1', PORT), 1).close(); return p
        except OSError: time.sleep(.1)
    raise SystemExit('the server does not start')


def leftovers(): return [f for f in glob.glob(f'{temp}/**', recursive=True) if os.path.isfile(f)]


def broken(r):
    """Reads what is left of a stream that must not end as a whole one does."""
    try: r.all()
    except (http.client.IncompleteRead, pa.ArrowInvalid, OSError): return
    raise AssertionError('a stream that was cut short looks whole')


want = pq.read_table(glob.glob(f'{W}/s/lineitem/data/*.parquet')).sort_by('k')
total = pc.sum(want['price']).as_py()

p = serve('--queries', '1', '--trials', '0', '--memory', '1000')
try:
    for streams, codec in ((1, ''), (4, 'zstd'), (3, 'lz4')):
        t = time.perf_counter()
        got, sent_early = fetch('select * from s.lineitem', streams, codec)
        assert sent_early, 'a large result waited for its query'
        assert got.num_rows == ROWS and got.sort_by('k').cast(want.schema).equals(want), (streams, codec)
        print(f'{streams} streams {codec or "uncompressed"}: {got.nbytes / 1e6:.0f} MB in {time.perf_counter() - t:.1f} s')
    for sql, early in (
        ('select k, count(*) c from s.lineitem group by k', False),
        ('select k, 1::bigint c from s.lineitem where k % 2 = 0 union all select k, 1::bigint from s.lineitem where k % 2 = 1', True),
        ('select a.k, count_if(b.k is not null) c from s.lineitem a left join s.lineitem b on a.k = b.k group by a.k', False),
        ('select a.k, b.k // greatest(b.k, 1) + (b.k = 0)::int c from s.lineitem a join s.lineitem b on a.k = b.k', True),
        # The rest have groups that are only complete at the end, or an order.
        ('select k, 1::bigint c from s.lineitem order by k desc', False),
    ):
        got, sent_early = fetch(sql, 2)
        assert got.num_rows == ROWS and pc.sum(got['k']).as_py() == ROWS * (ROWS - 1) // 2 and pc.sum(got['c']).as_py() == ROWS, sql
        assert sent_early or not early, sql
    got, sent_early = fetch('select k, k::hugeint * 4611686018427387904 x from s.lineitem')
    assert sent_early and got.schema.field('x').type == pa.decimal128(38, 0) and pc.max(got['x']).as_py() == (ROWS - 1) << 62
    few, sent_early = fetch('select k from s.lineitem where k < 1000')
    assert few.num_rows == 1000 and not sent_early

    # A chain of shared queries, each read twice by the next, is looked at once.
    for step in ('select a.x from c{0} a join c{0} b on a.x = b.x', 'select x from c{0} where x > 1 union all select x from c{0} where x > 2'):
        chain = ', '.join(['c0 as (select k as x from s.lineitem where k < 2)'] + [f'c{i + 1} as ({step.format(i)})' for i in range(40)])
        t = time.perf_counter()
        fetch(f'with {chain} select x from c40')
        assert time.perf_counter() - t < 10, (step, time.perf_counter() - t)

    # One query at a time: a reader that stops for a while must not keep the only turn.
    slow = Reader('select * from s.lineitem')
    first = slow.batches.read_next_batch()
    t = time.perf_counter()
    assert fetch('select count(*) from s.lineitem')[0][0][0].as_py() == ROWS
    waited = time.perf_counter() - t
    print(f'beside a reader that stopped: another query waited {waited:.1f} s')
    assert waited < 12, waited
    rest = slow.all()
    assert first.num_rows + rest.num_rows == ROWS and abs(pc.sum(first['price']).as_py() + pc.sum(rest['price']).as_py() - total) < 1
    until('files of a result that was read', lambda: not leftovers())

    # A client that leaves ends its query.
    gone = Reader('select a.k, b.comment from s.lineitem a join s.lineitem b on a.k = b.k')
    gone.batches.read_next_batch()
    gone.r.close(); gone.c.close()
    t = time.perf_counter()
    fetch('select 1')
    left = time.perf_counter() - t
    print(f'after a client left: {left:.2f} s until the next query was done')
    assert left < 3, left

    stopped = Reader('select * from s.lineitem', Iceblood_Query_Id='stopped')
    stopped.batches.read_next_batch()
    c = http.client.HTTPConnection('127.0.0.1', PORT, timeout=30)
    c.request('DELETE', '/v1/query/stopped')
    assert c.getresponse().status == 204
    broken(stopped)
    assert state('stopped')['state'] == 'cancelled'

    wrong = Reader("select k, comment, case when k = 5999990 then cast(comment as date) else d end x from s.lineitem", Iceblood_Query_Id='wrong')
    broken(wrong)
    said = state('wrong')
    assert said['state'] == 'failed' and said['error']['sqlstate'] == '22000', said

    crashed = Reader('select * from s.lineitem', Iceblood_Query_Id='crashed')
    crashed.batches.read_next_batch()
    for e in subprocess.run(['pgrep', '-P', str(p.pid)], capture_output=True, text=True).stdout.split(): os.kill(int(e), signal.SIGKILL)
    broken(crashed)
    until('the crash is told', lambda: state('crashed')['state'] == 'failed')
    assert fetch('select 1')[0].num_rows == 1
    until('files that nobody reads', lambda: not leftovers())
finally:
    p.kill(); p.wait()

# Rows that don't fit in memory come from the disk.
p = serve('--memory', '150', '--cache-memory', '50')
try:
    got, _ = fetch('select k, comment, price from s.lineitem order by comment desc, k', 2)
    assert got.num_rows == ROWS
    # Streams deal out batches in turn, so each of them is in order by itself.
    one, _ = fetch('select k, comment from s.lineitem order by comment desc, k')
    assert one.equals(want.select(['k', 'comment']).sort_by([('comment', 'descending'), ('k', 'ascending')]).cast(one.schema))
    until('files after a sort', lambda: not leftovers())
finally:
    p.kill(); p.wait()
print('ok')
