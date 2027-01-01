"""Transactions over HTTP: what other clients see of them, how they end, and whose they are.

Starts its own servers on tables of its own. Takes about two minutes, one of them waiting for a transaction to be idle for too long."""
import http.client, json, os, re, signal, socket, subprocess, sys, tempfile, threading, time
import pyarrow as pa

B = os.environ['ICEBLOOD']
PORT = 8124
known = set()  # every id of a transaction, which no answer may repeat


def ask(method, path, body=None, turn=None, port=PORT, **headers):
    c = http.client.HTTPConnection('127.0.0.1', port, timeout=100)
    if turn: headers['Iceblood-Transaction'] = turn
    c.request(method, path, body, headers)
    r = c.getresponse()
    data = r.read()
    assert path == '/v1/transaction' or known.isdisjoint(re.findall('[0-9a-f]{32}', data.decode('latin-1') + str(r.headers))), 'an answer has the id of a transaction'
    return r.status, data


def state(answer):
    return answer[0], json.loads(answer[1])['error']['sqlstate']


def begin():
    status, data = ask('POST', '/v1/transaction')
    assert status == 200, (status, data)
    known.add(json.loads(data)['id'])
    return json.loads(data)['id']


def sql(text, turn=None, want=200, **headers):
    status, data = ask('POST', '/v1/query', text.encode(), turn, **headers)
    assert status == want, (text, status, data[:300])
    return [tuple(r.values()) for r in pa.ipc.open_stream(data).read_all().to_pylist()] if status == 200 else state((status, data))


def commit(turn): return ask('POST', '/v1/transaction/commit', b'', turn)
def rollback(turn): return ask('POST', '/v1/transaction/rollback', b'', turn)


def engines(p):
    out = subprocess.run(['pgrep', '-P', str(p.pid)], capture_output=True, text=True).stdout.split()
    return {int(x) for x in out if open(f'/proc/{x}/stat').read().rsplit(')', 1)[1].split()[0] != 'Z'}


def serve(*options, port=PORT, **env):
    p = subprocess.Popen([B, 'serve', '--listen', f'127.0.0.1:{port}', '--folder', folder, *options], env={**os.environ, **env})
    for _ in range(100):
        with socket.socket() as s:
            if s.connect_ex(('127.0.0.1', port)) == 0: return p
        time.sleep(.1)
    sys.exit("the server didn't start")


def files(table): return {f for _, _, fs in os.walk(f'{folder}/{table}/data') for f in fs}


def start_part(turn, body, sent):
    """Sends the head of an upload's first part and the first `sent` bytes of its body."""
    c = socket.create_connection(('127.0.0.1', PORT), timeout=100)
    c.sendall(f'POST /v1/upload/late/0 HTTP/1.1\r\nHost: 127.0.0.1\r\nIceblood-Transaction: {turn}\r\nContent-Length: {len(body)}\r\nConnection: close\r\n\r\n'.encode() + body[:sent])
    return c


def say(what): print('ok', what, flush=True)


tmp = tempfile.TemporaryDirectory()
folder = tmp.name + '/lake'
os.makedirs(folder)
p = serve('--allow-writes', '--transactions', '4')
try:
    assert json.loads(ask('GET', '/v1/server')[1])['transactions'] is True
    sql('create table t (k bigint, v varchar)')
    sql("insert into t values (1, 'a'), (2, 'b')")

    # Others see nothing before the end, and everything after it.
    x = begin()
    sql("insert into t values (3, 'c')", x)
    sql("update t set v = 'z' where k = 1", x)
    assert sql('select k, v from t order by k', x) == [(1, 'z'), (2, 'b'), (3, 'c')]
    assert sql('select k, v from t order by k') == [(1, 'a'), (2, 'b')]
    assert commit(x)[0] == 200
    assert sql('select k, v from t order by k') == [(1, 'z'), (2, 'b'), (3, 'c')]
    assert commit(x)[0] == 200, 'asking again gives the same answer'
    assert state(rollback(x)) == (409, '25P01') and sql('select 1', x, 409) == (409, '25P01')
    assert sql('select count(*) from t') == [(3,)]
    say('commit')

    before = files('t')
    x = begin()
    sql("insert into t select i, 'x' from range(1000) r(i)", x)
    sql('delete from t where k < 3', x)
    assert files('t') > before
    assert rollback(x)[0] == 200 and rollback(x)[0] == 200 and state(commit(x)) == (409, '25P01')
    assert files('t') == before and sql('select count(*) from t') == [(3,)]
    say('rollback, which removes the files')

    x = begin()
    sql("insert into t values (4, 'd')", x)
    sql('select nope from t', x, 400)
    sql('select 1', x, 400)
    first = commit(x)
    assert first[0] == 400 and commit(x) == first and rollback(x)[0] == 200
    assert files('t') == before and sql('select count(*) from t') == [(3,)]
    say('a failed statement')

    x = begin()
    for text in ('begin', 'commit', 'rollback'):
        assert sql(text, None, 501) == sql(text, x, 501) == (501, '0A000')
        assert rollback(x)[0] == 200
        x = begin()
    sql("create table made (a bigint)", x)
    sql('insert into made values (7)', x)
    assert ask('POST', '/v1/schema', b'select * from made', x)[0] == 200 and ask('POST', '/v1/schema', b'select * from made')[0] == 404
    assert commit(x)[0] == 200 and sql('select a from made') == [(7,)]
    say('statements that begin or end one are refused, and a new table')

    x, y = begin(), begin()
    sql("update t set v = 'x' where k = 2", x)
    sql("update t set v = 'y' where k = 2", y)
    assert commit(x)[0] == 200 and state(commit(y)) == (409, '40001') and state(commit(y)) == (409, '40001')
    assert sql('select v from t where k = 2') == [('x',)]
    say('two that change the same rows')

    # Whose it is.
    wrong = ask('POST', '/v1/query', b'select 1', 'f' * 32)
    assert state(wrong) == (404, '25P01') and commit('0' * 32)[1] == wrong[1] == rollback('1')[1]
    assert ask('POST', '/v1/transaction/commit', b'')[0] == 400 and ask('GET', '/v1/transaction')[0] == 405
    assert ask('POST', '/v1/query', b'select 1', 'a b')[0] == 400 and ask('POST', '/v1/transaction', b'', 'f' * 32)[0] == 400
    say('ids that are none')

    # A slow statement: a second one at once, then a client that leaves.
    slow = b'select count(*) from range(3000000) a(i), range(3000000) b(j) where i * 7 % 1000003 < j % 5'
    x = begin()
    sql("insert into t values (5, 'e')", x)
    s = socket.create_connection(('127.0.0.1', PORT))
    s.sendall(b'POST /v1/query HTTP/1.1\r\nHost: localhost\r\nIceblood-Query-Id: slow\r\nIceblood-Transaction: %s\r\nContent-Length: %d\r\n\r\n' % (x.encode(), len(slow)) + slow)
    time.sleep(1)
    assert sql('select 1', x, 409) == state(commit(x)) == (409, '55006')
    s.close()
    for _ in range(200):
        r = commit(x)
        if r[0] == 200 or state(r)[1] != '55006': break
        time.sleep(.05)
    assert r[0] != 200, 'the statement was cancelled, so nothing may be committed'
    assert sql('select count(*) from t') == [(3,)]
    say('one statement at a time, and a client that leaves')

    # A client that leaves while the commit runs learns what came of it.
    x = begin()
    sql("insert into t select i + 100, 'w' from range(1000) r(i)", x)
    s = socket.create_connection(('127.0.0.1', PORT))
    s.sendall(b'POST /v1/transaction/commit HTTP/1.1\r\nHost: localhost\r\nIceblood-Transaction: %s\r\nContent-Length: 0\r\n\r\n' % x.encode())
    s.close()
    assert commit(x)[0] == 200 and commit(x)[0] == 200 and sql('select count(*) from t') == [(1003,)]
    say('a commit whose answer got lost')

    # Results outlive the transaction that they come from.
    x = begin()
    c = http.client.HTTPConnection('127.0.0.1', PORT, timeout=60)
    c.request('POST', '/v1/query', b'select i from range(3000000) r(i)', {'Iceblood-Transaction': x, 'Iceblood-Max-Streams': '4', 'Iceblood-Query-Id': 'many'})
    r = c.getresponse()
    n = int(r.headers['Iceblood-Streams'])
    assert n == 4 and commit(x)[0] == 200
    rows = pa.ipc.open_stream(r.read()).read_all().num_rows
    for k in range(1, n): rows += pa.ipc.open_stream(ask('GET', f'/v1/query/many/{k}')[1]).read_all().num_rows
    assert rows == 3000000
    say('results read after the end')

    # An engine that is gone.
    x = begin()
    sql("insert into t values (6, 'f')", x)
    for e in engines(p): os.kill(e, signal.SIGKILL)
    time.sleep(.2)
    assert sql('select 1', x, 409) == state(commit(x)) == (409, '25P02') and rollback(x)[0] == 200
    assert sql('select count(*) from t') == [(1003,)]
    say('an engine that crashes between statements')
    x = begin()
    sql("insert into t values (6, 'f')", x)
    for e in engines(p): os.kill(e, signal.SIGSTOP)
    got = []
    ts = [threading.Thread(target=lambda: got.append(commit(x))) for _ in range(2)]
    for t in ts: t.start()
    time.sleep(.5)
    for e in engines(p): os.kill(e, signal.SIGKILL)
    for t in ts: t.join()
    assert [state(g) for g in got] == [(502, '08007')] * 2 and state(rollback(x)) == (502, '08007'), got
    say('one that crashes during the commit, of which nobody knows')

    # Repeated commits don't take the workers of others, and rollbacks don't displace the outcome of a commit.
    kept = begin()
    sql("insert into t values (7, 'g')", kept)
    assert commit(kept)[0] == 200
    x = begin()
    sql('select 1', x)
    for e in engines(p): os.kill(e, signal.SIGSTOP)
    got = []
    ts = [threading.Thread(target=lambda: got.append((commit(x), time.time()))) for _ in range(80)]
    start = time.time()
    for t in ts: t.start()
    time.sleep(1)
    assert ask('GET', '/v1/server')[0] == 200 and time.time() - start < 5
    assert len(got) == 77 and all(state(g) == (503, '55006') for g, _ in got), len(got)
    for e in engines(p): os.kill(e, signal.SIGCONT)
    for t in ts: t.join()
    assert sum(g[0] == 200 for g, _ in got) == 3
    for _ in range(4200): assert rollback(begin())[0] == 200
    assert commit(kept)[0] == 200 and sql('select count(*) from t') == [(1004,)]
    sql('delete from t where k = 7')
    say('repeated commits, and more rollbacks than outcomes are kept')

    # Idle ones keep nobody's query waiting, and make way for others after a minute.
    old = [begin() for _ in range(4)]
    idle = time.time()
    # A part of 4 MB may take 90 seconds to arrive. The one whose client hangs up is over.
    table = pa.table({'a': pa.array(range(500_000), pa.int64())})
    stream = pa.BufferOutputStream()
    with pa.ipc.new_stream(stream, table.schema) as w: w.write_table(table)
    part = stream.getvalue().to_pybytes()
    late = start_part(old[1], part, len(part) // 2)
    start_part(old[3], part, len(part) // 2).close()
    time.sleep(.5)
    sql("insert into t values (8, 'h')", old[0])
    got = []
    ts = [threading.Thread(target=lambda: got.append(sql('select count(*) from t'))) for _ in range(12)]
    for t in ts: t.start()
    for t in ts: t.join()
    assert got == [[(1003,)]] * 12
    start = time.time()
    assert state(ask('POST', '/v1/transaction')) == (503, '53300') and 9 < time.time() - start < 13
    say('no more than there is room for')
    time.sleep(max(0, idle + 61 - time.time()))
    sql('select 1', old[2])
    x = begin()
    gone = [k for k in range(4) if ask('POST', '/v1/query', b'select 1', old[k])[0] == 409]
    assert gone == [3], gone
    assert sql('select 1', old[3], 409) == state(commit(old[3])) == (409, '25P03') and rollback(old[3])[0] == 200
    late.sendall(part[len(part) // 2:])
    assert late.makefile('rb').readline().split()[1] == b'200'
    late.close()
    assert sql("select count(*) from iceblood_upload('late')", old[1]) == [(500_000,)]
    for k in (0, 1, 2): assert rollback(old[k])[0] == 200
    assert rollback(x)[0] == 200
    say('the one that was idle longest makes way, and not the one whose upload was arriving')

    # Many at once. Each adds three rows or none.
    sql('create table u (c bigint, i bigint)')
    done, odd, broke = [], [], []

    def client(c):
        for i in range(6):
            status, data = ask('POST', '/v1/transaction')
            if status == 503: continue
            x = json.loads(data)['id']
            known.add(x)
            for _ in range(3): sql(f'insert into u values ({c}, {i})', x)
            if sql(f'select count(*) from u where c = {c} and i = {i}', x) != [(3,)]: odd.append((c, i))
            if i % 3 == 2: rollback(x)
            elif commit(x)[0] == 200: done.append((c, i))

    def watched(c):
        try: client(c)
        except BaseException as e: broke.append(repr(e)[:300])
    ts = [threading.Thread(target=watched, args=(c,)) for c in range(10)]
    for t in ts: t.start()
    for t in ts: t.join()
    assert not odd and not broke and len(done) > 20, (odd, broke[:3], len(done))
    assert sorted(sql('select c, i, count(*) from u group by all')) == sorted((c, i, 3) for c, i in done)
    say(f'{len(done)} commits of ten clients')
finally:
    p.kill()
    p.wait()

q = serve(port=PORT + 1)
r = serve('--allow-writes', port=PORT + 2, ICEBLOOD_TOKEN='sesame')
short = serve('--allow-writes', '--transaction-timeout', '3', port=PORT + 3)
one = serve('--allow-writes', '--transactions', '1', '--transaction-timeout', '1', port=PORT + 4)
try:
    assert json.loads(ask('GET', '/v1/server', port=PORT + 1)[1])['transactions'] is False
    assert state(ask('POST', '/v1/transaction', port=PORT + 1)) == (403, '25006')
    for path in ('/v1/transaction', '/v1/transaction/commit', '/v1/transaction/rollback'):
        assert ask('POST', path, b'', port=PORT + 1, Origin='http://example.com')[0] == ask('POST', path, b'', port=PORT + 1, Host='example.com')[0] == 403
        assert ask('POST', path, b'', port=PORT + 2)[0] == 401
    status, data = ask('POST', '/v1/transaction', b'', port=PORT + 2, Authorization='Bearer sesame')
    assert status == 200
    x = json.loads(data)['id']
    assert ask('POST', '/v1/transaction/commit', b'', x, port=PORT + 2)[0] == 401
    assert ask('POST', '/v1/transaction/commit', b'', x, port=PORT + 2, Authorization='Bearer sesame')[0] == 200
    say('servers that only read, and those with a token')

    ids = [json.loads(ask('POST', '/v1/transaction', port=PORT + 3)[1])['id'] for _ in range(2)]
    start, ran = time.time(), 0
    while (last := ask('POST', '/v1/query', b"insert into t values (9, 'i')", ids[0], port=PORT + 3))[0] == 200: ran += 1
    assert ran and 2 < time.time() - start < 6 and state(last) == (409, '25P04')
    time.sleep(3)
    for x in ids: assert state(ask('POST', '/v1/transaction/commit', b'', x, port=PORT + 3)) == (409, '25P04')
    assert ask('POST', '/v1/transaction/rollback', b'', ids[0], port=PORT + 3)[0] == 200
    assert ask('POST', '/v1/query', b'select 1 from t where k = 9 limit 1', port=PORT + 3)[0] == 200
    say('one that lasts too long, although it is busy')

    # Nobody asks about the first any more, so the server has to end it by itself.
    for _ in range(2):
        assert ask('POST', '/v1/transaction', port=PORT + 4)[0] == 200
        time.sleep(4)
    say('one that is over makes room')
finally:
    for s in (q, r, short, one): s.kill()
    for s in (q, r, short, one): s.wait()
print('all passed')
