"""Random clients of /mcp at the same time: right and broken messages, huge ones, tasks that are cancelled, forgotten and asked for
again, clients that leave at any moment. Every answer has to be JSON-RPC with the request's id, right requests get right answers, others
are never kept waiting, a written row is there if the server said so, and nothing stays behind. With `kill`, engines are killed at random.
hostile.py ICEBLOOD SEED SECONDS [CLIENTS] [kill]. Linux only, as it reads /proc."""
import collections, http.client, json, os, random, re, socket, subprocess, sys, tempfile, threading, time

BIN, SEED, SECONDS, CLIENTS = os.path.abspath(sys.argv[1]), int(sys.argv[2]), float(sys.argv[3]), int(sys.argv[4]) if len(sys.argv) > 4 and sys.argv[4] != 'kill' else 12
META, NOW = 'io.modelcontextprotocol/', '2026-07-28'
TASKS = META + 'tasks'
LONG = "SELECT count(*) FROM range(20000000000) t(a) WHERE (a * 7 + 3) % 11 = 4"
lock, seen, wrong = threading.Lock(), collections.Counter(), []
KILL = 'kill' in sys.argv
writes = {}                                                 # what became of each row
known = []                                                  # ids of tasks


def bad(what, got=''):
    with lock:
        wrong.append(what)
        if len(wrong) < 40: print('WRONG', what, str(got)[:500], flush=True)


def note(what):
    with lock: seen[what] += 1


def free_port():
    with socket.socket() as s: s.bind(('127.0.0.1', 0)); return s.getsockname()[1]


folder, temp = tempfile.mkdtemp(), tempfile.mkdtemp()
PORT = free_port()
books = os.path.join(folder, 'books'); os.mkdir(books); os.mkdir(os.path.join(folder, 'tables'))
subprocess.run([BIN, '--folder', os.path.join(folder, 'tables'), "CREATE TABLE t AS SELECT range AS a, 'v' || range AS s FROM range(100000)"], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
subprocess.run([BIN, '--folder', os.path.join(folder, 'tables'), 'CREATE TABLE w (a BIGINT)'], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
log = open(os.path.join(temp, 'log'), 'w+')
server = subprocess.Popen([BIN, 'serve', '--folder', os.path.join(folder, 'tables'), '--notebooks', books, '--temp', temp, '--listen', f'127.0.0.1:{PORT}', '--no-init', '--allow-writes', '--queries', '6', '--memory', '300'], stderr=log, stdout=log)
for _ in range(200):
    try: socket.create_connection(('127.0.0.1', PORT), 1).close(); break
    except OSError: time.sleep(.05)


def children(p):
    out = [p]
    try:
        for t in os.listdir(f'/proc/{p}/task'):
            for c in open(f'/proc/{p}/task/{t}/children').read().split(): out += children(int(c))
    except OSError: pass
    return out


def measure():
    """Of the front process and of all engines: private memory in MB, open files and threads. Then how many engines there are."""
    front, engines, count = [0, 0, 0], [0, 0, 0], 0
    for p in children(server.pid):
        try:
            a = front if p == server.pid else engines
            a[0] += sum(int(x.split()[1]) for x in open(f'/proc/{p}/smaps_rollup') if x.startswith('Private_')) // 1024
            a[1] += len(os.listdir(f'/proc/{p}/fd')); a[2] += len(os.listdir(f'/proc/{p}/task')); count += p != server.pid
        except OSError: pass
    return front, engines, count


def message(r, method, params, tasks=False, id=None, old=False, **meta):
    p = dict(params)
    if not old: p['_meta'] = {META + 'protocolVersion': NOW, META + 'clientCapabilities': {'extensions': {TASKS: {}}} if tasks else {}, **meta}
    elif meta: p['_meta'] = meta
    return {'jsonrpc': '2.0', 'id': r.randrange(10 ** 9) if id is None else id, 'method': method, 'params': p}


def tool(r, name, tasks=False, old=False, **a): return message(r, 'tools/call', {'name': name, 'arguments': a}, tasks, old=old)


def headers(m, r=None, events=None):
    h = {'Content-Type': 'application/json', 'Accept': 'application/json, text/event-stream' if events else 'application/json'}
    if '_meta' in m['params'] and META + 'protocolVersion' in m['params']['_meta']:
        h['MCP-Protocol-Version'], h['Mcp-Method'] = NOW, m['method']
        if m['method'] in ('tools/call',): h['Mcp-Name'] = m['params'].get('name', '')
        if m['method'] == 'resources/read': h['Mcp-Name'] = m['params']['uri']
        if m['method'].startswith('tasks/') and isinstance(m['params'].get('taskId'), str): h['Mcp-Name'] = re.sub('[^!-~]', '', m['params']['taskId'])[:3000]
    return h


def connect(timeout=60): return http.client.HTTPConnection('127.0.0.1', PORT, timeout=timeout)


def strict(text):
    def twice(ps):
        if len({k for k, _ in ps}) < len(ps): raise ValueError('a key twice')
        return dict(ps)
    return json.loads(text.decode('utf-8'), object_pairs_hook=twice)


def answers(res, body):
    """The messages of an answer, checked for form."""
    if (res.getheader('Content-Type') or '').startswith('text/event-stream'):
        out = []
        for event in body.decode('utf-8').split('\n\n'):
            if not event or event.startswith(':'): continue
            if not event.startswith('data: ') or '\n' in event: raise ValueError(f'an event {event[:200]!r}')
            out.append(strict(event[6:].encode()))
        return out
    return [strict(body)] if body else []


def ask(m, c=None, raw=None, events=False, extra=None):
    """The last answer to `m`, checked, with its status."""
    c = c or connect()
    c.request('POST', '/mcp', raw if raw is not None else json.dumps(m), {**headers(m, events=events), **(extra or {})})
    res = c.getresponse(); body = res.read()
    try: got = answers(res, body)
    except ValueError as e: bad(f'not an answer in JSON: {e}', (res.status, body[:300])); return res.status, {}
    if got and got[-1].get('jsonrpc') != '2.0' and 'error' not in got[-1]: bad('no JSON-RPC', got[-1])
    return res.status, got[-1] if got else {}


def rows(a): return (a.get('result', {}).get('structuredContent') or {}).get('rows')
def crowded(status, a): return status == 503 or 'too many' in json.dumps(a) or KILL and any(x in json.dumps(a) for x in ('08007', 'XX000', 'crashed', 'hung up'))


def right(r, c=None):
    """A request that has a right answer."""
    n = r.randrange(10 ** 6); k = r.randrange(9)
    if k == 0: m, want = tool(r, 'query', sql=f'SELECT {n}, \'é\n"\\😀{n}\''), [[n, f'é\n"\\😀{n}']]
    elif k == 1: m, want = tool(r, 'query', sql=f'SELECT count(*) FROM t WHERE a < {n % 100000}'), [[n % 100000]]
    elif k == 2: m, want = tool(r, 'query', sql=f'SELECT a, s FROM t WHERE a >= {n % 90000} ORDER BY a', max_rows=n % 700 + 1), [[n % 90000 + i, f'v{n % 90000 + i}'] for i in range(n % 700 + 1)]
    elif k == 3: m, want = tool(r, 'describe_table', table='t'), None
    elif k == 4: m, want = message(r, 'tools/list', {}), None
    elif k == 5: m, want = message(r, 'resources/read', {'uri': 'iceblood://table/t'}), None
    elif k == 6: m, want = tool(r, 'list_tables'), None
    elif k == 7: m, want = tool(r, 'query', sql=f'SELECT {n} AS x', old=True), [[n]]
    else: m, want = tool(r, 'query', sql=f'SELECT {n} FROM missing'), 'error'
    if r.random() < .3: m['id'] = r.choice([0, -1, 2 ** 53, '', 'ab"\\\n', 'é😀', 'x' * 1000, '\x00'])
    status, a = ask(m, c, events=r.random() < .4)
    note('right requests')
    if crowded(status, a): note('refused as crowded'); return
    if a.get('id') != m['id']: bad('another id', (m['id'], a)); return
    if want == 'error':
        if not a.get('result', {}).get('isError'): bad('no error', a)
    elif 'result' not in a or a['result'].get('isError'): bad('refused', (m, a))
    elif want is not None and rows(a) != want: bad('other rows', (m, str(want)[:200], str(rows(a))[:200]))


def broken_text(r):
    m = tool(r, r.choice(['query', 'explain', 'describe_table', 'edit_notebook', 'nothing', 'run_notebook', 'create_notebook']), sql='SELECT 1', table='t')
    k = r.randrange(16); text = json.dumps(m).encode()
    if k == 0: b = bytearray(text); [b.__setitem__(r.randrange(len(b)), r.randrange(256)) for _ in range(r.randint(1, 5))]; text = bytes(b)
    elif k == 1: text = text[:r.randrange(len(text))]
    elif k == 2: text = b'[' * r.choice([10, 1000, 10 ** 5, 10 ** 6]) + r.choice([b'', b'1'])
    elif k == 3: text = b'{"a":' * r.choice([10, 1000, 10 ** 5]) + b'1' + b'}' * r.choice([0, 10, 10 ** 5])
    elif k == 4: text = b'[' + text + b',' + text + b']'
    elif k == 5: text = text + b'\n' + text
    elif k == 6: m['params'] = r.choice([[], 1, None, 'x', True, {}, {'name': 1}, {'name': 'query'}, {'name': 'query', 'arguments': r.choice([[], 1, None, {}, {'sql': 1}, {'sql': None}, {'sql': 'SELECT 1', 'max_rows': r.choice([0, -1, 1e300, 2 ** 70, 1.5, '1', None])}])}]); text = json.dumps(m).encode()
    elif k == 7: m['id'] = r.choice([None, 1.5, [], {}, True, 2 ** 70, 1e5]); text = json.dumps(m).encode()
    elif k == 8: m['method'] = r.choice(['', None, 1, 'x' * 10 ** 5, 'tools/call\n', 'tasks/get', 'tasks/cancel', 'tasks/update', 'subscriptions/listen', 'ping', 'logging/setLevel', 'completion/complete', 'notifications/cancelled', 'server/discover', 'prompts/list', 'resources/templates/list', 'skills/list', 'skills/get', 'initialize']); text = json.dumps(m).encode()
    elif k == 9: m['params']['_meta'] = r.choice([None, 1, [], {}, {META + 'protocolVersion': r.choice([1, None, '', '1999-01-01', 'x' * 10 ** 5])}, {META + 'clientCapabilities': r.choice([1, None, {}, []])}]); text = json.dumps(m).encode()
    elif k == 10: text = json.dumps(m).replace('SELECT 1', r.choice(['\\ud800', '\\u0000', '\\udc00\\ud800', 'SELECT \'\\ud83d\''])).encode()
    elif k == 11: text = text.replace(b'SELECT 1', r.choice([b'\xff\xfe', b'\xc0\x80', b'\xed\xa0\x80', b'\x00', b'\n', b'SELECT \'\xf0\x9f\'']))
    elif k == 12: text = b'\xef\xbb\xbf' + text if r.random() < .5 else text.decode().encode('utf-16')
    elif k == 13: text = text.replace(b'"jsonrpc": "2.0"', r.choice([b'"jsonrpc": "1.0"', b'"jsonrpc": 2.0', b'"x": 1', b'"jsonrpc": "2.0", "jsonrpc": "2.0"', b'"jsonrpc": "2.0", "id": 5']))
    elif k == 14: text = r.choice([b'', b' ', b'null', b'1', b'"x"', b'{}', b'[]', b'nan', b'{"jsonrpc":"2.0"}', b'{"jsonrpc":"2.0","id":1,"result":{}}', b'{"jsonrpc":"2.0","result":{}}'])
    else: m['params']['arguments'] = {f'k{i}': i for i in range(r.choice([1, 1000, 30000]))}; text = json.dumps(m).encode()
    return m, text


def broken(r):
    m, text = broken_text(r); h = headers({'params': {'_meta': {META + 'protocolVersion': 1}}, 'method': str(m['method'])[:50].strip() or 'x'}, events=r.random() < .5) if r.random() < .8 else {}
    h = {k: v for k, v in h.items() if v and '\n' not in v}
    if r.random() < .3: h.pop('Mcp-Method', None); h.pop('MCP-Protocol-Version', None)
    c = connect(); note('broken messages')
    c.request('POST', '/mcp', text, h); res = c.getresponse(); body = res.read()
    if not 200 <= res.status < 504 or res.status == 500: bad(f'status {res.status}', (text[:200], body[:200]))
    try: got = answers(res, body)
    except (ValueError, RecursionError) as e: bad(f'no JSON for a broken message: {e}', (text[:200], body[:300])); return
    if res.status != 202 and not got: bad('no answer', (res.status, text[:200]))
    if r.random() < .3: right(r, c if res.getheader('Connection') != 'close' else None)


def framed(r):
    """HTTP that isn't as it should be."""
    s = socket.create_connection(('127.0.0.1', PORT), 30); m = tool(r, 'query', sql='SELECT 1'); text = json.dumps(m).encode(); k = r.randrange(9); note('broken framing')
    base = b'POST /mcp HTTP/1.1\r\nHost: 127.0.0.1\r\nMCP-Protocol-Version: ' + NOW.encode() + b'\r\nMcp-Method: tools/call\r\nMcp-Name: query\r\nAccept: application/json, text/event-stream\r\n'
    size = b'Content-Length: %d\r\n' % len(text)
    try:
        if k == 0: s.sendall(base + size + b'\r\n' + text[:r.randrange(len(text))])                       # and leaves
        elif k == 1: s.sendall(base + b'Content-Length: ' + r.choice([b'-1', b'99999999999999999999', b'1e3', b'0x10', b'', b'999999999']) + b'\r\n\r\n' + text); s.settimeout(3); s.recv(1000)
        elif k == 2:
            s.sendall(base + b'Transfer-Encoding: chunked\r\n\r\n' + b'%x\r\n' % len(text) + text + b'\r\n0\r\n\r\n'); s.settimeout(5); s.recv(1000)
        elif k == 3: s.sendall((base + size + b'\r\n' + text) * r.choice([2, 20, 300])); s.settimeout(10); s.recv(1000)     # many at once, one read
        elif k == 4:
            for b in range(0, len(text), 40): s.sendall((base + size + b'\r\n' if b == 0 else b'') + text[b:b + 40]); time.sleep(.01)
            s.settimeout(30); got = s.recv(100000)
            if b' 200 ' not in got and b' 503 ' not in got: bad('a slow sender gets no answer', got[:300])
        elif k == 5: s.sendall(base[:r.randrange(len(base))])
        elif k == 6: s.sendall(b'GET /mcp HTTP/1.1\r\nHost: 127.0.0.1\r\nAccept: text/event-stream\r\n\r\n'); s.settimeout(5); s.recv(1000)
        elif k == 7: s.sendall(b'DELETE /mcp HTTP/1.1\r\nHost: 127.0.0.1\r\nMcp-Session-Id: x\r\n\r\n'); s.settimeout(5); s.recv(1000)
        else: s.sendall(base.replace(b'Mcp-Method: tools/call', b'Mcp-Method: ' + r.choice([b'tools/list', b'\xff\xfe', b'x' * 8000, b'', b'tools/call\r\nMcp-Method: tools/call'])) + size + b'\r\n' + text); s.settimeout(5); s.recv(1000)
    except OSError as e:
        if isinstance(e, TimeoutError): note(f'framing {k}: no answer in time')
    finally: s.close()


def leaves(r):
    """Asks for something long and hangs up at any moment, politely or not."""
    m = tool(r, r.choice(['query', 'query', 'explain']), tasks=r.random() < .3, old=r.random() < .3, sql=r.choice([LONG, 'SELECT a, repeat(s, 1000) FROM t', 'SELECT count(*) FROM t x, t y WHERE x.a + y.a = 5']))
    if m['params']['name'] == 'explain': m['params']['arguments']['analyze'] = True
    m['params'].setdefault('_meta', {})['progressToken'] = r.choice([1, 'é"\\\n', 1.5, -2 ** 60])
    note('clients that leave'); c = connect(); c.request('POST', '/mcp', json.dumps(m), headers(m, events=r.random() < .6)); time.sleep(r.choice([0, .001, .02, .3, 2.5]))
    if r.random() < .3: c.sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, b'\x01\0\0\0\0\0\0\0')
    c.sock.close()


def task(r):
    note('tasks'); m = tool(r, 'query', tasks=True, sql=LONG); status, a = ask(m, events=r.random() < .5)
    id = a.get('result', {}).get('taskId')
    if not id:
        if not crowded(status, a) and '--wait-timeout' not in json.dumps(a): bad('no task', a)
        return
    with lock:
        left = r.random() < .5 and len(known) < 3
        if left: known.append(id)
    if left: return                                                                               # left alone, until the end
    for _ in range(r.randint(1, 4)):
        how = r.choice(['tasks/get', 'tasks/get', 'tasks/cancel', 'tasks/update', 'listen'])
        if how == 'listen':
            m = message(r, 'subscriptions/listen', {'notifications': {'taskIds': [id] * r.choice([1, 100])}}, tasks=True)
            c = connect(); c.request('POST', '/mcp', json.dumps(m), headers(m, events=True)); time.sleep(r.random()); c.close(); note('listeners that leave'); continue
        status, a = ask(message(r, how, {'taskId': id, **({'inputResponses': {}} if how == 'tasks/update' else {})}, tasks=True))
        if 'result' not in a: bad(f'{how} of a task', a)
        if how == 'tasks/cancel': break
    end = time.time() + 15
    ask(message(r, 'tasks/cancel', {'taskId': id}, tasks=True))
    while time.time() < end:
        a = ask(message(r, 'tasks/get', {'taskId': id}, tasks=True))[1]
        how = a.get('result', {}).get('status')
        if how == 'cancelled' or KILL and how in ('completed', 'failed') and crowded(200, a): return        # its engine ended first
        time.sleep(.1)
    bad('a cancelled task goes on', a)


def strange_tasks(r):
    note('tasks that are none')
    for id in (r.choice(['', 'x', '0' * 32, 'x' * 10 ** 6, '../..', '\x00', 5, None, [], {}]),):
        status, a = ask(message(r, r.choice(['tasks/get', 'tasks/cancel', 'tasks/update']), {'taskId': id}, tasks=True))
        if 'error' not in a: bad('a task that is none', (id, a))


def huge(r):
    n = r.choice([10 ** 6, 8 * 10 ** 6, 30 * 10 ** 6]); k = r.randrange(7); note('huge messages'); m = tool(r, 'query', sql='SELECT 1')
    if k == 0: m['params']['arguments']['sql'] = 'SELECT ' + ' ' * n + '1'
    elif k == 1: m['id'] = 'x' * n
    elif k == 2: m['params']['arguments']['sql'] = f"SELECT length('{'é' * (n // 2)}')"
    elif k == 3: m['params']['name'] = 'y' * n
    elif k == 4: m['params']['arguments'] = {'sql': '\\' * (n // 2)}
    elif k == 5: m['params']['_meta']['progressToken'] = 'z' * n
    else: m['params']['arguments'] = {'sql': 'SELECT 1', 'x': [[]] * (n // 4)}
    h = headers(m); h.pop('Mcp-Name') if k == 3 else None
    c = connect(120)
    try: c.request('POST', '/mcp', json.dumps(m), h)
    except OSError: note('huge messages cut off'); return
    try: res = c.getresponse(); body = res.read()
    except (OSError, http.client.HTTPException): note('huge messages cut off'); return
    try: got = answers(res, body)
    except ValueError as e: bad(f'huge message {k}: {e}', body[:300]); return
    if res.status == 500 or not got: bad(f'huge message {k}', (res.status, body[:300]))


def notebooks(r):
    note('notebooks'); name = f'n{r.randrange(20)}.sql'; k = r.randrange(4)
    if k == 0: ask(tool(r, 'create_notebook', notebook=name, cells=[{'kind': 'sql', 'text': 'SELECT 1'}] * r.randint(1, 50)))
    elif k == 1:
        a = ask(tool(r, 'read_notebook', notebook=name))[1].get('result', {}).get('structuredContent')
        if a and 'version' in a: ask(tool(r, 'edit_notebook', notebook=name, version=a['version'], edits=[r.choice([{'op': 'insert', 'kind': 'sql', 'text': 'SELECT 2'}, {'op': 'delete', 'cell': r.choice([1, 0, -1, 10 ** 9])}, {'op': 'move', 'cell': 1, 'to': r.choice([1, 2, 99])}])]))
    elif k == 2: ask(tool(r, 'run_notebook', notebook=name))
    else: ask(message(r, 'resources/read', {'uri': f'iceblood://notebook/{r.choice([name, "../x", "%2e%2e/x", "%", "%ff", ""])}'}))


def write(r):
    """A row that is there afterwards if the server said so, and only then."""
    n = r.randrange(10 ** 12); m = tool(r, 'execute', tasks=r.random() < .3, sql=f'INSERT INTO w VALUES ({n})'); note('writes')
    if r.random() < .15:
        c = connect(); c.request('POST', '/mcp', json.dumps(m), headers(m)); time.sleep(r.random() * .2); c.close(); writes[n] = 'unknown'; return
    status, a = ask(m); text = json.dumps(a)
    writes[n] = 'unknown' if '08007' in text else 'done' if 'result' in a and not a['result'].get('isError') else 'failed'
    if writes[n] == 'failed' and not KILL and not crowded(status, a) and '40001' not in text: bad('a write', a)
    elif writes[n] != 'done': note(f'writes {writes[n]}')


def killer(end):
    r = random.Random(SEED)
    while time.time() < end:
        time.sleep(r.random() * 1.5); e = children(server.pid)[1:]
        for p in r.sample(e, min(len(e), r.choice([1, 1, 2, 20]))):
            try: os.kill(p, 9); note('engines killed')
            except OSError: pass


KINDS = [(write, 8), (right, 30), (broken, 30), (framed, 12), (leaves, 12), (task, 3), (strange_tasks, 3), (huge, 1), (notebooks, 6)]


def client(i, end):
    r = random.Random(f'{SEED} {i} {len(all)}')
    while time.time() < end:
        f = r.choices([f for f, _ in KINDS], [w for _, w in KINDS])[0]
        try: f(r)
        except (OSError, http.client.HTTPException) as e: bad(f'{f.__name__}: {type(e).__name__} {e}')


slowest = [0.0]
def watch(end):
    """Others are answered at once."""
    while time.time() < end:
        t = time.time()
        try: c = connect(30); c.request('GET', '/v1/server'); ok = c.getresponse().status == 200
        except OSError as e: ok = False
        took = time.time() - t; slowest[0] = max(slowest[0], took)
        if not ok or took > 5: bad('GET /v1/server', took)
        time.sleep(.1)


def run(seconds):
    end = time.time() + seconds; ts = [threading.Thread(target=client, args=(i, end)) for i in range(CLIENTS)] + [threading.Thread(target=f, args=(end,)) for f in ([watch, killer] if KILL else [watch])]
    for t in ts: t.start()
    for t in ts: t.join()


def settle():
    """Cancels all that is left and waits until the server has nothing to do. Returns what it takes then."""
    r = random.Random(0)
    for id in known: ask(message(r, 'tasks/cancel', {'taskId': id}, tasks=True))
    known.clear(); end = time.time() + 20
    while time.time() < end:
        a = ticks(); time.sleep(.5)
        if ticks() - a < 5: break
    else: bad('the server works on though nobody waits', ticks() - a)
    t = time.time(); right(random.Random(5)); 
    if time.time() - t > 3: bad('slow once all is quiet', time.time() - t)
    return measure()


def ticks():
    n = 0
    for p in children(server.pid):
        try: x = open(f'/proc/{p}/stat').read().rsplit(')', 1)[1].split(); n += int(x[11]) + int(x[12])
        except OSError: pass
    return n


all = []
for part in range(3):
    run(SECONDS / 3); all.append(settle()); print(f'part {part + 1}: front MB, files, threads {all[-1][0]}, {all[-1][2]} engines {all[-1][1]}; slowest look {slowest[0]:.2f} s', flush=True)
    if server.poll() is not None: bad('the server ended', server.returncode); break
got = rows(ask(tool(random.Random(1), 'query', sql='SELECT a FROM w', max_rows=10000))[1]) or []
there = collections.Counter(int(x[0]) for x in got)
for n, how in writes.items():
    if there[n] > 1 or how == 'done' and not there[n] or how == 'failed' and there[n]: bad(f'a write that was {how} is there {there[n]} times', n)
(f1, e1, n1), (f2, e2, n2) = all[0], all[-1]
# Each engine takes 6 to 10 files of the front process, and slow machines start more engines later (see fleet_size).
if f2[1] > f1[1] + 30 + 10 * max(0, n2 - n1): bad('open files grow', all)
if f2[0] > f1[0] + 150: bad('the memory of the front process grows', all)
server.terminate()
try: server.wait(15)
except subprocess.TimeoutExpired: bad('the server does not end'); server.kill()
log.seek(0); text = log.read()
for line in text.splitlines():
    if re.search('trap|panic|abort|overflow|out of bounds' + ('' if KILL else '|crash|signal'), line, re.I): bad('the log says', line)
left = [x for _, _, fs in os.walk(temp) for x in fs if x != 'log']
if left: bad('files left', left[:5])
print(dict(seen)); print(f'{sum(seen.values())} requests, {len(wrong)} wrong')
sys.exit(bool(wrong))
