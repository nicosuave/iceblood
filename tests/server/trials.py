"""While a long query has the only place, short ones that wait are answered from the spare one. What isn't short waits on in its old order, runs
once as far as anyone can tell, and can be cancelled or left. The same holds for the tools that models call over MCP. Starts its own servers."""
import http.client, json, os, socket, subprocess, tempfile, threading, time

B = os.environ['ICEBLOOD']
LONG = 'select count(*) from range(3000000) a, range(3000000) b where a.range * b.range % 7 = {}'


def ask(sql, id=None, method='POST', path='/v1/query', timeout=120):
    c = http.client.HTTPConnection('127.0.0.1', 8123, timeout=timeout)
    t = time.perf_counter()
    c.request(method, path, sql, {'Iceblood-Query-Id': id} if id else {})
    r = c.getresponse()
    r.body = r.read()
    return r.status, time.perf_counter() - t, r.body


def tool(name, **given):
    """What a tool answers over MCP, and how long it took."""
    call = {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': name, 'arguments': given, '_meta': {'io.modelcontextprotocol/protocolVersion': '2026-07-28', 'io.modelcontextprotocol/clientCapabilities': {}}}}
    c = http.client.HTTPConnection('127.0.0.1', 8123, timeout=120)
    t = time.perf_counter()
    c.request('POST', '/mcp', json.dumps(call), {'Content-Type': 'application/json', 'Accept': 'application/json, text/event-stream', 'MCP-Protocol-Version': '2026-07-28', 'Mcp-Method': 'tools/call', 'Mcp-Name': name})
    said = c.getresponse().read().decode()
    # One that takes long comes as an event, after others that keep the connection alive.
    if not said.startswith('{'): said = [x[5:] for x in said.splitlines() if x.startswith('data:')][-1]
    return json.loads(said)['result'], time.perf_counter() - t


def begin(sql, id, into):
    def one():
        try: into.append((id, ask(sql, id)[0]))
        except OSError: into.append((id, 0))
    t = threading.Thread(target=one, daemon=True)
    t.start()
    return t


def state(id): return json.loads(ask(None, method='GET', path=f'/v1/query/{id}')[2]).get('state')


def cancel(id): assert ask(None, method='DELETE', path=f'/v1/query/{id}')[0] == 204


def serve(*options):
    p = subprocess.Popen([B, 'serve', '--no-init', '--folder', tempfile.mkdtemp(), '--queries', '1', *options], stderr=subprocess.DEVNULL)
    for _ in range(100):
        try: socket.create_connection(('127.0.0.1', 8123), 1).close(); break
        except OSError: time.sleep(.1)
    return p


p = serve('--allow-writes')
try:
    # Both engines are up from here on.
    ended = []
    first = begin(LONG.format(1), 'first', ended)
    time.sleep(.5)
    assert ask('select 1')[0] == 200
    for i in range(20):
        status, took, _ = ask(f'select {i}')
        assert status == 200 and took < .4, (status, took)
    assert ask(None, method='GET', path='/v1/namespaces')[1] < .4 and ask('select 1', path='/v1/schema')[1] < .4
    assert state('first') == 'running'
    print('short ones pass')

    # A long one is tried, and waits on. The next of its kind isn't tried, so the spare place stays free.
    second = begin(LONG.format(2), 'second', ended)
    time.sleep(1)
    third = begin(LONG.format(3), 'third', ended)
    time.sleep(.05)
    status, took, _ = ask('select 2')
    assert status == 200 and took < .3 and state('second') == state('third') == 'running' and not ended, (status, took, ended)
    cancel('second')
    second.join(2)
    assert ended == [('second', 499)] and state('first') == 'running', ended
    print('long ones wait')

    # One whose trial is under way is cancelled, and one's client leaves. Neither keeps the spare place.
    fourth = begin('select sum(a.range % 5) from range(3000000) a, range(3000000) b', 'fourth', ended)
    time.sleep(.2)
    cancel('fourth')
    fourth.join(2)
    assert ended[1:] == [('fourth', 499)], ended
    left = http.client.HTTPConnection('127.0.0.1', 8123)
    left.request('POST', '/v1/query', 'select max(a.range % 5) from range(3000000) a, range(3000000) b', {'Iceblood-Query-Id': 'left'})
    time.sleep(.2)
    left.close()
    time.sleep(.5)
    assert state('left') == 'cancelled' and ask('select 3')[1] < .4
    print('cancelled and left')

    # What isn't a query has no trial, and what a client sends behind a query that is tried in vain is answered after it.
    change = begin("create table made as select 7 as x", 'change', ended)
    slow = b"select count(*) from range(60000) a, range(60000) b where a.range * b.range % 7 = 3"
    both = socket.create_connection(('127.0.0.1', 8123), 60)
    both.sendall(b'POST /v1/query HTTP/1.1\r\nContent-Length: %d\r\n\r\n%sPOST /v1/query HTTP/1.1\r\nContent-Length: 8\r\n\r\nselect 1' % (len(slow), slow))
    time.sleep(1)
    assert state('change') == 'running'
    cancel('first')
    first.join(5)
    time.sleep(.3)
    assert state('third') == 'running' and state('change') == 'running'  # The third came before it.
    cancel('third')
    heard = b''
    while heard.count(b'HTTP/1.1 200') < 2 or not heard.endswith(b'0\r\n\r\n'):
        more = both.recv(65536)
        assert more, heard
        heard += more
    both.close()
    change.join(10)
    assert ended[-1] == ('change', 200), ended
    status, _, body = ask('select count(*) from made')
    assert status == 200, body
    print('in order')
finally:
    p.kill()
    p.wait()

# Tools stand in the same line, in the order in which they came, and their short questions are tried too.
p = serve('--allow-writes')
try:
    ended = []
    first = begin(LONG.format(1), 'first', ended)
    time.sleep(.5)
    sure = lambda got: got.get('isError') is not True and got.get('structuredContent')
    assert sure(tool('query', sql='select 1 as x')[0]) == {'columns': [{'name': 'x', 'type': 'INTEGER'}], 'rows': [[1]], 'row_count': 1, 'truncated': False}
    for i in range(20):
        got, took = tool('query', sql=f'select {i}')
        assert sure(got)['rows'] == [[i]] and took < .4, (got, took)
    got, took = tool('list_tables')
    assert sure(got) and took < .4, (got, took)
    # Each takes longer than a trial, and all wait for the first.
    order, one = [], 'select count(*) from range({}) a, range(40000) b where a.range * b.range % 7 = 3'
    def query(i): assert ask(one.format(40000 + i))[0] == 200; order.append((time.monotonic(), i))
    def call(i): assert sure(tool('query', sql=one.format(40000 + i))[0]); order.append((time.monotonic(), i))
    def change(i): assert sure(tool('execute', sql='create table told as select 7 as x')[0]); order.append((time.monotonic(), i))
    crew = [threading.Thread(target=f, args=(i,)) for i, f in enumerate([query, call, query, call, change, query])]
    for t in crew:
        t.start()
        time.sleep(.7)
    assert not order and tool('query', sql='select 5')[1] < .4, order
    cancel('first')
    for t in crew: t.join(120)
    # The change takes some milliseconds, so its answer can overtake that of the call before it on the way here.
    ends = {i: at for at, i in order}
    assert len(ends) == 6 and all(ends[i] < ends[i + 1] + .1 for i in range(5)) and sure(tool('query', sql='select x from told')[0])['rows'] == [[7]], order
    print('tools too')
finally:
    p.kill()
    p.wait()

# Many equal long queries wait. Once one of them has outlasted its trial the others aren't tried either, so a new short one doesn't wait for a hundred
# trials, and one that was short before has a turn of its own while another is tried.
p = serve()
try:
    ended = []
    assert ask('select 1')[0] == 200
    first = begin(LONG.format(0), 'first', ended)
    time.sleep(.5)
    crowd = [begin(f'select max(a.range % 3) from range(3000000) a, range(3000000) b where a.range * b.range % 7 = {i}', f'c{i}', ended) for i in range(100)]
    time.sleep(.2)
    for i in range(20):
        status, took, _ = ask(f'select {i}')
        assert status == 200 and took < .4, (status, took)
        time.sleep(.02)
    status, took, _ = ask("select upper('new')")
    assert status == 200 and took < 2 and not ended, (status, took, ended)
    print('a hundred long ones')

    # The long query makes way: its engine gets a lower priority while short ones come.
    if os.path.exists('/proc'):
        nice = {}
        for x in os.listdir('/proc'):
            try: stat, line = open(f'/proc/{x}/stat').read(), open(f'/proc/{x}/cmdline').read()
            except OSError: continue
            if '--as-engine' in line and os.path.realpath(f'/proc/{x}/exe') == os.path.realpath(B): nice[x] = int(stat.rsplit(')', 1)[1].split()[16])
        assert sorted(nice.values())[-1] == 5 and min(nice.values()) == 0, nice
        print('long ones make way')
finally:
    p.kill()
    p.wait()

# A trial counts as waiting.
p = serve('--max-waiting', '0')
try:
    ended = []
    first = begin(LONG.format(1), 'first', ended)
    time.sleep(1)
    assert ask('select 1')[0] == 503
finally:
    p.kill()
    p.wait()
print('ok')
