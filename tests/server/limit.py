"""An engine that takes more memory than it may is ended, and nothing else is. Only Linux can do that.

Starts its own server. The query's result is more than the engine may hold, and isn't counted as what it gathers."""
import http.client, os, resource, subprocess, sys, time

if sys.platform != 'linux': sys.exit(print('only on Linux'))
B = os.environ['ICEBLOOD']
Q = b'select a.*, b.* from s.lineitem a, s.lineitem b'


def ask(path, body=None):
    c = http.client.HTTPConnection('127.0.0.1', 8123, timeout=100)
    c.request('POST' if body else 'GET', path, body)
    r = c.getresponse()
    try: return r.status, r.read()
    except http.client.HTTPException as e: return r.status, repr(e).encode()


def engines(p):
    return set(subprocess.run(['pgrep', '-P', str(p.pid)], capture_output=True, text=True).stdout.split())



p = subprocess.Popen([B, 'serve', '--folder', os.environ.get('ICEBLOOD_TEST_WAREHOUSE', '/tmp/iceblood-test-warehouse'),
                      '--memory', '100', '--engine-memory', '1000'])
try:
    time.sleep(1.5)
    before = engines(p)
    assert before
    for e in before:
        # Workers start when they are needed, or they would take the threads that scans need where a container allows few.
        assert len(os.listdir(f'/proc/{e}/task')) < 50
        assert open(f'/proc/{e}/oom_score_adj').read().strip() == '500'
        limits = open(f'/proc/{e}/limits').read()
        # 1000 MB and the stacks of the 128 threads that wait for slow clients.
        assert str(1_000_000_000 + 128 * 8 * 1024 * 1024) in next(l for l in limits.splitlines() if l.startswith('Max data size')), limits
    assert open(f'/proc/{p.pid}/oom_score_adj').read() == open('/proc/self/oom_score_adj').read()
    # Without other threads that take address space, the engine notices by itself what the query holds, and stays.
    status, body = ask('/v1/query', Q)
    assert status == 500 and b'53200' in body, body[:200]
    assert before <= engines(p)
    # The query goes past a lower limit before the engine looks.
    for e in before: resource.prlimit(int(e), resource.RLIMIT_DATA, (600_000_000, 600_000_000))
    t0 = time.time()
    status, body = ask('/v1/query', Q)
    print(status, body[:200], round(time.time() - t0, 1), 's')
    assert status == 500 and b'crashed' in body
    assert p.poll() is None and before - engines(p), 'an engine is gone, and the server is not'
    for _ in range(8):
        assert ask('/v1/query', b'select 1')[0] == 200
finally:
    p.kill()
    p.wait()
for args, code in ((['--engine-memory', '999'], 2), (['--engine-memory', 'x'], 2)):
    assert subprocess.run([B, 'serve', *args], capture_output=True, timeout=20).returncode == code
print('ok')
