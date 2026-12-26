"""Random messages for `iceblood mcp` over standard input and output, right and broken, several at once, cut into pieces, cancelled, and
clients that read late or leave. Each request is answered once, with the right rows, in lines of JSON, and the program ends when its
client has gone. pipe.py ICEBLOOD SEED SECONDS [CLIENTS]"""
import collections, json, os, random, subprocess, sys, tempfile, threading, time

BIN, SEED, SECONDS, CLIENTS = os.path.abspath(sys.argv[1]), int(sys.argv[2]), float(sys.argv[3]), int(sys.argv[4]) if len(sys.argv) > 4 else 4
META, NOW = 'io.modelcontextprotocol/', '2026-07-28'
LONG = 'SELECT count(*) FROM range(20000000000) t(a) WHERE (a * 7 + 3) % 11 = 4'
lock, seen, wrong = threading.Lock(), collections.Counter(), []
folder = tempfile.mkdtemp()
subprocess.run([BIN, '--folder', folder, "CREATE TABLE t AS SELECT range AS a, 'v' || range AS s FROM range(100000)"], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def bad(what, got=''):
    with lock:
        wrong.append(what)
        if len(wrong) < 40: print('WRONG', what, str(got)[:600], flush=True)


def note(what, n=1):
    with lock: seen[what] += n


def strict(line):
    def twice(ps):
        if len({k for k, _ in ps}) < len(ps): raise ValueError('a key twice')
        return dict(ps)
    return json.loads(line.decode('utf-8'), object_pairs_hook=twice)


def tool(id, sql, tasks=False, name='query', **more):
    return {'jsonrpc': '2.0', 'id': id, 'method': 'tools/call', 'params': {'name': name, 'arguments': {'sql': sql, **more},
            '_meta': {META + 'protocolVersion': NOW, META + 'clientCapabilities': {'extensions': {META + 'tasks': {}}} if tasks else {}}}}


def broken(r, id):
    """A line that is no right request, and whether it carries an id that an answer can name."""
    text = json.dumps(tool(id, 'SELECT 1')).encode(); m = json.loads(text); k = r.randrange(11)
    if k == 0: return text[:r.randrange(1, len(text))]
    if k == 1: return b'[' * r.choice([10, 10 ** 4, 10 ** 6])
    if k == 2: return b'{"a":' * r.choice([10, 10 ** 5]) + b'1' + b'}' * r.choice([0, 10, 10 ** 5])
    if k == 3: return b'[' + text + b',' + text + b']'
    if k == 4: b = bytearray(text); b[r.randrange(len(b))] = r.choice([0, 13, 34, 92, 128, 255]); return bytes(b)
    if k == 5: m['method'] = r.choice(['', None, 1, 'x' * 10 ** 5, 'nothing', 'tasks/get', 'subscriptions/listen', 'initialize'])
    if k == 6: m['params'] = r.choice([[], 1, None, 'x', {}, {'name': 1}, {'name': 'query'}, {'name': 'query', 'arguments': []}, {'name': 'query', 'arguments': {'sql': 'SELECT 1', 'max_rows': r.choice([-1, 1e300, 2 ** 70, '1'])}}])
    if k == 7: m['id'] = r.choice([None, 1.5, [], {}, True, 2 ** 70])
    if k == 8: return r.choice([b'', b' ', b'\r', b'null', b'1', b'{}', b'[]', b'{"jsonrpc":"2.0"}', b'{"jsonrpc":"2.0","id":1,"result":{}}', b'\xff\xfe', b'\xef\xbb\xbf' + text])
    if k == 9: m['params']['_meta'] = r.choice([None, 1, [], {}, {META + 'protocolVersion': 'x' * 10 ** 5}, {META + 'clientCapabilities': 1}])
    if k == 10: m['params']['arguments']['sql'] = 'SELECT ' + ' ' * r.choice([10 ** 5, 10 ** 7]) + 'x'
    return json.dumps(m).encode()


def session(r):
    note('sessions'); how = r.choice(['reads', 'reads', 'reads', 'late', 'leaves', 'stops reading'])
    p = subprocess.Popen([BIN, 'mcp', '--no-init', '--folder', folder, '--memory', '200', '--queries', str(r.choice([1, 4]))], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    lines, want, gone, size = [], {}, set(), 0
    def read():
        if how in ('late', 'stops reading'): time.sleep(.5)                      # by then both pipes may be full
        if how == 'stops reading': p.stdout.close(); return
        for x in p.stdout: lines.append(x)
    def moan(): ends_of_log.append(p.stderr.read())
    ends_of_log = []; ts = [threading.Thread(target=f, daemon=True) for f in (read, moan)]
    for t in ts: t.start()
    def answered(i): return any(x.startswith(b'{') and strict(x).get('id') == i for x in list(lines))
    try:
        for n in range(r.randint(1, 60)):
            i = r.choice([n, f's{n}', f'é"\\\n{n}', -n - 1000]); k = r.random()
            if k < .5:
                q = r.randrange(4); v = r.randrange(10 ** 6); note('right requests')
                if q == 0: m, want[i] = tool(i, f'SELECT {v}'), [[v]]
                elif q == 1: m, want[i] = tool(i, f'SELECT count(*) FROM t WHERE a < {v % 100000}'), [[v % 100000]]
                elif q == 2: m, want[i] = tool(i, f'SELECT a, s FROM t WHERE a >= {v % 90000} ORDER BY a', max_rows=v % 900 + 1), [[v % 90000 + j, f'v{v % 90000 + j}'] for j in range(v % 900 + 1)]
                else: m, want[i] = tool(i, f'SELECT {v} FROM missing'), 'error'
                text = json.dumps(m).encode()
            elif k < .85: text = broken(r, 'broken'); note('broken messages')
            else:
                text = json.dumps(tool(i, LONG, tasks=False)).encode(); gone.add(i); note('cancelled'); w = r.choice([0, 0, .01, .2])
                p.stdin.write(text + b'\n'); p.stdin.flush(); time.sleep(w)
                text = json.dumps({'jsonrpc': '2.0', 'method': 'notifications/cancelled', 'params': {'requestId': i, **({'reason': 'x'} if r.random() < .5 else {})}}).encode()
            text += r.choice([b'\n', b'\n', b'\r\n'])
            for at in range(0, len(text), size := r.choice([len(text)] * 5 + [max(1, len(text) // 3)])): p.stdin.write(text[at:at + size]); p.stdin.flush()
            if r.random() < .2: time.sleep(r.random() * .02)
        if how == 'leaves': p.stdin.write(json.dumps(tool('last', LONG)).encode() + r.choice([b'\n', b''])); p.stdin.flush(); time.sleep(r.choice([0, .05, .3]))
        end = time.time() + 40
        while how in ('reads', 'late') and time.time() < end and len({i for i in want if answered(i)}) < len(want): time.sleep(.05)
        t = time.time(); p.stdin.close()
        try: p.wait(20)
        except subprocess.TimeoutExpired: bad('goes on without its client', how); p.kill(); return
        if time.time() - t > 6: bad(f'took {time.time() - t:.1f} s to end', how)
    except BrokenPipeError:
        if how != 'stops reading': bad('ended before its client', (how, p.poll()))
    finally:
        if p.poll() is None: p.kill()
    for t in ts: t.join(10)
    if p.returncode not in (0, 1) : bad(f'ended with {p.returncode}', (how, ends_of_log))
    if any(x in str(ends_of_log).lower() for x in ('trap', 'panic', 'overflow')): bad('says', ends_of_log)
    if how not in ('reads', 'late'): return
    times = collections.Counter()
    for x in lines:
        try: a = strict(x)
        except ValueError as e: bad(f'a line that is no JSON: {e}', x[:300]); continue
        if 'method' in a: continue
        i = a.get('id'); times[json.dumps(i)] += 1
        if i in gone and isinstance(i, (str, int)) and rows(a): bad('a cancelled query has rows', a)
        if not isinstance(i, (str, int)) or i not in want: continue
        if want[i] == 'error':
            if not a.get('result', {}).get('isError'): bad('no error', a)
        elif rows(a) != want[i]: bad('other rows', (str(want[i])[:200], str(a)[:300]))
    for i in want:
        if times[json.dumps(i)] != 1: bad(f'{times[json.dumps(i)]} answers', (how, i))
    for i in gone:
        if times[json.dumps(i)] > 1: bad(f'{times[json.dumps(i)]} answers to a cancelled request', i)


def rows(a): return (a.get('result', {}).get('structuredContent') or {}).get('rows')


def client(i, end):
    r = random.Random(f'{SEED} {i}')
    while time.time() < end: session(r)


ts = [threading.Thread(target=client, args=(i, time.time() + SECONDS)) for i in range(CLIENTS)]
for t in ts: t.start()
for t in ts: t.join()
print(dict(seen)); print(f'{sum(seen.values()) - seen["sessions"]} messages, {len(wrong)} wrong'); sys.exit(bool(wrong))
